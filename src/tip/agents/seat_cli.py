"""`cli_subprocess` seat: one CLI process per decision (default: `claude -p`); with `session`
the seat keeps one resumed conversation per player, otherwise each call is fresh and stateless."""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from tip.agents.decision import DecisionRequest
from tip.agents.seats import SeatContext
from tip.core.config import EndpointConfig, SeatConfig
from tip.core.registry import SEATS
from tip.core.rng import Rng

def _envelope_error(env: dict) -> str:
    """The reason in a failed `claude -p` JSON envelope. An API refusal arrives with
    subtype "success" and the real message only in "result", so a "success" subtype
    never stands in for the reason."""
    subtype = str(env.get("subtype") or "")
    if subtype and subtype != "success":
        return subtype
    result = env.get("result")
    if isinstance(result, str) and result.strip():
        return result.strip()[:300]
    return subtype


DEFAULT_COMMAND = ["claude", "-p", "--output-format", "json", "--tools", "",
                   "--no-session-persistence", "--strict-mcp-config",
                   "--setting-sources", "project", "--disable-slash-commands",
                   "--system-prompt-file", "{system_file}"]

# Where session-mode processes run, so Claude Code keeps their conversations together.
SESSION_DIR = Path.home() / ".tip" / "seat-sessions"


async def _kill_tree(proc: asyncio.subprocess.Process, tree: bool) -> None:
    """Kill the process we started. `tree`: also its children (the cmd.exe shim case)."""
    if proc.returncode is not None:
        return
    if tree and os.name == "nt":
        await asyncio.to_thread(subprocess.run, ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                capture_output=True, check=False)
    try:
        proc.kill()
    except ProcessLookupError:
        pass


@SEATS.register("cli_subprocess")
class CliSubprocessSeat:
    wants_prompt = True
    default_command = DEFAULT_COMMAND  # preflight checks its executable when no command is set
    wants_session = False

    def __init__(self, seat: SeatConfig, ctx: SeatContext | None):
        base: dict = {"adapter": "cli_subprocess"}
        if seat.endpoint is not None:
            if ctx is None or seat.endpoint not in ctx.endpoints:
                raise ValueError(f"seat {seat.color}: unknown endpoint {seat.endpoint!r}")
            base = ctx.endpoints[seat.endpoint].model_dump()
        fields = {k: v for k, v in seat.options.items() if k in EndpointConfig.model_fields}
        self.endpoint = EndpointConfig.model_validate({**base, **fields})
        self.command = list(self.endpoint.command or DEFAULT_COMMAND)
        # The server's "model" setting picks the Claude model; a command that already
        # names one keeps its own.
        if self.endpoint.model and "--model" not in self.command:
            self.command += ["--model", self.endpoint.model]
        if not any("{system_file}" in a for a in self.command):
            raise ValueError(f"seat {seat.color}: command has no {{system_file}} placeholder")
        self.color = seat.color
        self.timeout_s = self.endpoint.timeout_s
        self.io_log = ctx.io_log if ctx is not None else None
        self.wants_session = self.endpoint.session
        self._session_id: str | None = None

    @classmethod
    def from_config(cls, seat: SeatConfig, rng: Rng,
                    ctx: SeatContext | None = None) -> "CliSubprocessSeat":
        """endpoint (adapter cli_subprocess) and/or options: command, output, timeout_s."""
        return cls(seat, ctx)

    def _argv(self, system_file: str, extra: list[str] | None = None,
              drop: tuple[str, ...] = ()) -> tuple[list[str] | str, bool]:
        """(argv, via_shell). A `.cmd`/`.bat` shim on Windows cannot be exec'd directly, so it
        runs as one command line through cmd.exe (`create_subprocess_shell`, which quotes the
        line for `/c`). cmd metacharacters (`&`, `%`, `^`) in config-supplied args or paths are
        interpreted by cmd on that route. Prompt text never goes on the command line."""
        args = [a.replace("{system_file}", system_file) for a in self.command if a not in drop]
        args += extra or []
        resolved = shutil.which(args[0])
        if resolved is None:
            raise FileNotFoundError(f"command not found: {args[0]}")
        if resolved.lower().endswith((".cmd", ".bat")):
            return subprocess.list2cmdline([resolved, *args[1:]]), True
        return [resolved, *args[1:]], False

    async def _run(self, system: str, user: str, cwd: Path | None = None,
                   extra: list[str] | None = None, drop: tuple[str, ...] = ()) -> bytes:
        """`cwd`: where the process runs (default: a fresh empty temp directory)."""
        tmp = tempfile.mkdtemp(prefix="tip-seat-")
        proc = None
        tree = False
        try:
            system_file = Path(tmp) / "system.txt"
            system_file.write_text(system, encoding="utf-8")
            argv, tree = self._argv(str(system_file), extra, drop)
            pipes = {"cwd": str(cwd) if cwd is not None else tmp, "stdin": asyncio.subprocess.PIPE,
                     "stdout": asyncio.subprocess.PIPE, "stderr": asyncio.subprocess.PIPE}
            if tree:
                proc = await asyncio.create_subprocess_shell(argv, **pipes)
            else:
                proc = await asyncio.create_subprocess_exec(*argv, **pipes)
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(user.encode("utf-8")), self.timeout_s)
            except asyncio.TimeoutError:
                raise TimeoutError(f"cli timed out after {self.timeout_s}s") from None
            if proc.returncode != 0:
                msg = stderr.decode("utf-8", "replace").strip()[:200]
                if not msg:
                    out = stdout.decode("utf-8", "replace")
                    try:
                        env = json.loads(out)
                        msg = _envelope_error(env) if isinstance(env, dict) else ""
                    except ValueError:
                        msg = ""
                    msg = msg or out.strip()[:200]
                raise RuntimeError(f"exit {proc.returncode}: {msg}")
            return stdout
        finally:
            if proc is not None:
                # With the cmd.exe shim, taskkill /T takes the whole tree.
                await _kill_tree(proc, tree)
                await proc.wait()
            shutil.rmtree(tmp, ignore_errors=True)

    def _parse(self, text: str, record: dict) -> str:
        if self.endpoint.output == "text":
            return text
        try:
            env = json.loads(text)
        except ValueError:
            raise RuntimeError(f"cli error: {text[:200]}") from None
        if not isinstance(env, dict):
            raise RuntimeError(f"cli error: {text[:200]}")
        if isinstance(env.get("usage"), dict):
            record["usage"] = env["usage"]
        result = env.get("result")
        if env.get("is_error"):
            raise RuntimeError(f"cli error: {_envelope_error(env) or text[:200]}")
        if not isinstance(result, str):
            raise RuntimeError("cli error: no result")
        return result

    @staticmethod
    def _session_tokens(usage: dict) -> int:
        return sum(v for k in ("input_tokens", "cache_read_input_tokens",
                               "cache_creation_input_tokens")
                   if isinstance(v := usage.get(k), int))

    async def decide(self, req: DecisionRequest) -> str:
        if req.prompt is None:
            raise ValueError("no prompt")
        record = {"seat": self.color, "purpose": "decision", "prompt_id": req.prompt.id,
                  "params": {"command": self.command[0], "output": self.endpoint.output,
                             "model": self.endpoint.model},
                  "response": None, "usage": {}, "latency_ms": 0, "error": None}
        sp = req.prompt.session if self.endpoint.session else None
        if sp is not None:
            text = sp.turn if self._session_id is not None else sp.start
            if not text.strip():  # nothing to send: ask plainly, and start over next time
                sp = None
                self._session_id = None
        start = time.monotonic()
        try:
            if sp is None:
                stdout = await self._run(req.prompt.system, req.prompt.user)
            else:
                resume = self._session_id is not None
                sid = self._session_id or str(uuid.uuid4())
                self._session_id = sid
                record["session"] = "resume" if resume else "start"
                SESSION_DIR.mkdir(parents=True, exist_ok=True)
                stdout = await self._run(
                    sp.system, sp.turn if resume else sp.start, cwd=SESSION_DIR,
                    extra=["--resume" if resume else "--session-id", sid],
                    drop=("--no-session-persistence",))
            text = stdout.decode("utf-8", "replace")
            record["response"] = text
            out = self._parse(text, record)
            record["response"] = out
            if sp is not None and (self._session_tokens(record["usage"])
                                   > self.endpoint.session_max_tokens):
                self._session_id = None
            return out
        except BaseException as e:
            if sp is not None:
                self._session_id = None
            record["error"] = str(e) or type(e).__name__
            raise
        finally:
            record["latency_ms"] = int((time.monotonic() - start) * 1000)
            if self.io_log is not None:
                self.io_log.write(record)
