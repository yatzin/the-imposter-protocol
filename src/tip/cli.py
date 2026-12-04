"""Command line: run and replay matches locally, start the match server, control matches on it,
play a seat through it (`tip seat wait` / `tip seat act`), and open the game in a browser
(`tip app`)."""
import asyncio
import codecs
import json
import os
import socket
import sys
import time
import webbrowser
from pathlib import Path
from typing import Annotated, Any, Callable

import httpx
import typer
import yaml

from tip.agents.prompt.render import EventRenderer, default_renderer
from tip.client import TipClient, TipError
from tip.core.config import load_match_config
from tip.core.events import Event
from tip.core.log import MatchLog
from tip.core.registry import SEATS, PluginNotFound, load_plugins
from tip.runner.controller import RunController
from tip.runner.match import SEAT_ERROR
from tip.perception.observe import ObservedEvent
from tip.runner.setup import SetupError, prepare_match
from tip.server.auth import new_token, read_server_info, remove_server_info, write_server_info

app = typer.Typer(no_args_is_help=True)
match_app = typer.Typer(no_args_is_help=True, help="Run, replay and control matches.")
server_app = typer.Typer(no_args_is_help=True, help="The match server.")
seat_app = typer.Typer(no_args_is_help=True, help="Play a seat through the match server.")
app.add_typer(match_app, name="match")
app.add_typer(server_app, name="server")
app.add_typer(seat_app, name="seat")

TRANSPORT: httpx.BaseTransport | None = None  # tests put an in-process transport here
LOOPBACK = ("127.0.0.1", "localhost", "::1")
SEAT_DONE_EXIT = 3
SEAT_REJECTED_EXIT = 2


def parse_sets(items: list[str]) -> dict[str, Any]:
    """`key=value` pairs (dotted keys allowed); values parse as YAML scalars (int, float,
    bool, string...)."""
    out: dict[str, Any] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            raise typer.BadParameter(f"expected key=value, got {item!r}", param_hint="--set")
        out[key.strip()] = yaml.safe_load(raw) if raw.strip() else ""
    return out


def _reconfigure_stdout() -> None:
    """Write UTF-8 to stdout and stderr, so piped prompts stay verbatim on Windows code pages.
    `errors="replace"` only matters for a console that truly cannot encode."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


@app.callback()
def _main() -> None:
    _reconfigure_stdout()


def _watch(log: MatchLog, data: Path) -> None:
    """Print a spectator feed as events are logged: public events as text, each decision as its
    agent and kind (with fallback/retry markers). Agents with a public name show by it, the
    decision lines as `Name (Color)`. Only reads events; the log is unchanged."""
    renderer = EventRenderer(default_renderer(data).templates)  # own copy: it learns the names

    def watched(event: Event) -> None:
        try:
            if event.type == "agent_named":
                renderer.names[event.payload["agent"]] = event.payload["name"]
            if event.type == "decision":
                p = event.payload
                marks = (" [fallback]" if p.get("fallback") else "") + (
                    " [retry]" if p.get("retries") else "")
                agent = p["agent"]
                name = renderer.names.get(agent, agent)
                who = agent if name == agent else f"{name} ({agent})"
                typer.echo(f"[tick {event.tick}] {who} decided: {p['kind']}{marks}")
            elif event.public:
                line = renderer.render(ObservedEvent(
                    seq=event.seq, tick=event.tick, phase=event.phase, type=event.type,
                    actor=event.actor, payload=dict(event.payload)), "spectator")
                if line:
                    typer.echo(line)
        except Exception as e:  # noqa: BLE001  (the feed must never crash a match)
            typer.echo(f"[tick {event.tick}] {event.type} (cannot show: {type(e).__name__})")

    log.subscribe(watched)


SEAT_ERROR_WARN_AFTER = 5   # consecutive failed model calls before the first warning
SEAT_ERROR_WARN_EVERY = 25  # then at most one more warning per this many failures
HEARTBEAT_TICKS = 25


def _monitor(log: MatchLog, heartbeat: bool) -> None:
    """Print progress warnings to stderr as events are logged. Only reads events; the log is
    unchanged. A seat whose decisions keep failing with a seat error (exception or timeout, not a
    bad answer) gets a warning after 5 failed calls in a row, then at most one per 25 more.
    With `heartbeat`, one line every 25 ticks (for runs without `--watch`)."""
    start = time.monotonic()
    streak: dict[str, int] = {}
    warned_at: dict[str, int] = {}
    stats = {"decisions": 0, "fallbacks": 0, "next_beat": HEARTBEAT_TICKS}

    def monitored(event: Event) -> None:
        try:
            if event.type == "decision":
                p = event.payload
                agent, error = str(p.get("agent")), str(p.get("error") or "")
                stats["decisions"] += 1
                stats["fallbacks"] += bool(p.get("fallback"))
                if p.get("fallback") and error.startswith(SEAT_ERROR):
                    streak[agent] = streak.get(agent, 0) + 1 + int(p.get("retries") or 0)
                    if streak[agent] >= SEAT_ERROR_WARN_AFTER and (
                            agent not in warned_at
                            or streak[agent] - warned_at[agent] >= SEAT_ERROR_WARN_EVERY):
                        warned_at[agent] = streak[agent]
                        typer.echo(f"warning: {agent}: {streak[agent]} model calls in a row failed "
                                   f"(last: {error[:100]}) - is the server up?", err=True)
                else:
                    streak.pop(agent, None)
                    warned_at.pop(agent, None)
            if heartbeat and event.tick >= stats["next_beat"]:
                stats["next_beat"] = (event.tick // HEARTBEAT_TICKS + 1) * HEARTBEAT_TICKS
                typer.echo(f"tick {event.tick}, decisions {stats['decisions']}, "
                           f"fallbacks {stats['fallbacks']}, "
                           f"elapsed {int(time.monotonic() - start)}s", err=True)
        except Exception:  # noqa: BLE001  (monitoring must never crash a match)
            pass

    log.subscribe(monitored)


@match_app.command("run")
def run(config: Path,
        seed: Annotated[int | None, typer.Option(help="Override the config's seed.")] = None,
        set_: Annotated[list[str] | None, typer.Option(
            "--set", help="Config override key=value (dotted keys), repeatable.")] = None,
        out: Annotated[Path, typer.Option(help="Folder for match logs.")] = Path("matches"),
        data: Annotated[Path, typer.Option(help="Data folder (maps, presets).")] = Path("data"),
        watch: Annotated[bool, typer.Option(
            "--watch", help="Print a live feed of public events and decisions.")] = False,
        no_ping: Annotated[bool, typer.Option(
            "--no-ping", help="Skip the network check of model servers (commands still checked).")] = False,
        ) -> None:
    """Run one match and print its outcome and log folder."""
    overrides = parse_sets(set_ or [])
    if seed is not None:
        overrides["seed"] = seed
    try:
        cfg = load_match_config(config, overrides, data_dir=data)
    except (OSError, ValueError, PluginNotFound) as e:  # ValidationError, MapError: ValueErrors
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(1) from None
    load_plugins()
    for seat in cfg.seats:  # unknown adapters are reported by prepare_match
        if seat.adapter in SEATS.names() and getattr(SEATS.get(seat.adapter), "external", False):
            typer.echo(f"error: seat {seat.color} ({seat.adapter}) needs the match server: "
                       "tip server start", err=True)
            raise typer.Exit(1)
    try:
        prepared = asyncio.run(prepare_match(cfg, data_dir=data, out=out, ping=not no_ping,
                                             controller=RunController("autopilot")))
    except SetupError as e:
        for warning in e.warnings:
            typer.echo(f"warning: {warning}", err=True)
        for message in e.messages:
            typer.echo(f"error: {message}", err=True)
        raise typer.Exit(1) from None
    for warning in prepared.warnings:
        typer.echo(f"warning: {warning}", err=True)
    cfg, log, runner, io_log = prepared.cfg, prepared.log, prepared.runner, prepared.io_log
    if cfg.run_mode == "step":
        typer.echo("run_mode step ignored by CLI; step control comes with the match server")
    if watch:
        _reconfigure_stdout()
        _watch(log, data)
    _monitor(log, heartbeat=not watch)
    start = time.monotonic()
    try:
        outcome = asyncio.run(runner.run())
    finally:
        io_log.close()
    wall = time.monotonic() - start
    typer.echo(f"winner: {outcome.winner} ({outcome.reason})")
    if outcome.extra_winners:
        typer.echo(f"extra winners: {', '.join(outcome.extra_winners)}")
    typer.echo(f"ticks: {runner.state.tick}")
    typer.echo(f"events: {len(log.events())}")
    decisions = [e.payload for e in log.events() if e.type == "decision"]
    typer.echo(f"decisions: {len(decisions)}, "
               f"fallbacks: {sum(bool(d.get('fallback')) for d in decisions)}, "
               f"retries: {sum(int(d.get('retries') or 0) for d in decisions)}, "
               f"model calls: {io_log.count}, wall: {wall:.1f}s")
    typer.echo(f"log: {log.path}")


@match_app.command("replay")
def replay(match_dir: Path,
           seq: Annotated[int | None, typer.Option(help="Replay up to this event seq.")] = None,
           ) -> None:
    """Fold a match log and print a state summary."""
    try:
        log = MatchLog.load(match_dir)
    except (OSError, ValueError) as e:
        typer.echo(f"error: cannot load match log from {match_dir}: {e}", err=True)
        raise typer.Exit(1) from None
    state = log.replay(seq)
    alive = [a.id for a in state.agents.values() if a.alive]
    typer.echo(f"tick: {state.tick}")
    typer.echo(f"phase: {state.phase.value}")
    typer.echo(f"alive: {', '.join(alive) or '-'}")
    typer.echo("roles: " + (", ".join(f"{a.id}={a.role}" for a in state.agents.values()) or "-"))
    typer.echo("bodies: " + (", ".join(f"{b.victim}@{b.room}" for b in state.bodies.values())
                             or "-"))
    if state.outcome is not None:
        typer.echo(f"winner: {state.outcome.winner} ({state.outcome.reason})")
    else:
        typer.echo("outcome: -")


# -- server --
GRACEFUL_SHUTDOWN_S = 5


def _listen_socket(host: str, port: int) -> socket.socket:
    """A socket bound to host:port, so the port is ours before server.json is written.
    Raises OSError when the port is taken."""
    sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: no other socket may share the port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # POSIX: rebinding right after a restart is fine; a live listener still blocks
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    return sock


def _serve(host: str, port: int, data: Path, out: Path, max_running: int, no_ping: bool,
           on_ready: Callable[[str, Path, Any], None]) -> None:
    """Take the port, write server.json, call `on_ready(url, info_path, web_app)`, then serve
    until stopped and remove server.json. The app answers only to Host 127.0.0.1 / localhost
    on this port."""
    import uvicorn

    from tip.server.app import create_app
    from tip.server.manager import MatchManager
    from tip.server.web import local_hosts

    try:  # take the port first: a second server must not overwrite the running one's token
        sock = _listen_socket(host, port)
    except OSError as e:
        raise _fail(f"cannot listen on {host} port {port}: {e.strerror or e}. Is another match "
                    "server already running? Stop it or pass --port.") from None
    try:
        port = sock.getsockname()[1]  # the real port when --port 0
        token = new_token()
        shown = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
        url = f"http://[{shown}]:{port}" if ":" in shown else f"http://{shown}:{port}"
        manager = MatchManager(data, out, max_running=max_running, ping=not no_ping)
        allowed = local_hosts(port)
        if host in LOOPBACK:  # e.g. [::1]:<port>: still an IP literal, so no rebinding risk
            allowed.add(url.removeprefix("http://"))
        web_app = create_app(manager, token, data, allowed_hosts=allowed)
        # The WebSocket accepts the admin token in ?token=, which an access log would record.
        server = uvicorn.Server(uvicorn.Config(
            web_app, host=host, port=port, access_log=False,
            log_level="warning", timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S))
        info = write_server_info(url, token)
        sock.listen()  # connections made from here on wait until the server takes them
        try:
            on_ready(url, info, web_app)
            server.run(sockets=[sock])
        finally:
            remove_server_info()
    finally:
        sock.close()


@server_app.command("start")
def server_start(
        host: Annotated[str, typer.Option(help="Address to listen on.")] = "127.0.0.1",
        port: Annotated[int, typer.Option(help="Port to listen on.")] = 8765,
        data: Annotated[Path, typer.Option(help="Data folder (maps, presets, texts).")] = Path("data"),
        out: Annotated[Path, typer.Option(help="Folder for match logs.")] = Path("matches"),
        max_running: Annotated[int, typer.Option(help="Matches that may run at once.")] = 1,
        no_ping: Annotated[bool, typer.Option(
            "--no-ping", help="Skip the network check of model servers.")] = False,
        ) -> None:
    """Start the match server. The access token goes to server.json, never to the screen."""
    def ready(url: str, info: Path, _web_app) -> None:
        typer.echo(f"match server: {url}")
        typer.echo(f"token file: {info} (the admin token is in it; keep it private)")
        if host not in LOOPBACK:
            typer.echo(f"warning: listening on {host}, but the server only answers requests "
                       "addressed to 127.0.0.1 or localhost, so other machines cannot connect.",
                       err=True)

    _serve(host, port, data, out, max_running, no_ping, ready)


# -- browser app --
def _open_browser(link: str, no_browser: bool) -> bool:
    """Open the sign-in link; when not opened, print it. True when a browser was opened."""
    if not no_browser and webbrowser.open(link):
        return True
    typer.echo(f"Open this link in your browser within 2 minutes: {link}")
    return False


def _live_client() -> TipClient | None:
    """A client for the server in server.json when that server answers; else None."""
    info = read_server_info() or {}
    url, token = info.get("url"), info.get("token")
    if not (isinstance(url, str) and isinstance(token, str) and url and token):
        return None
    client = TipClient(url, token, transport=TRANSPORT)
    try:
        client.health()
    except TipError:
        return None
    return client


@app.command("app")
def app_command(
        port: Annotated[int, typer.Option(help="Port to listen on.")] = 8765,
        data: Annotated[Path, typer.Option(help="Data folder (maps, presets, texts).")] = Path("data"),
        out: Annotated[Path, typer.Option(help="Folder for match logs.")] = Path("matches"),
        no_browser: Annotated[bool, typer.Option(
            "--no-browser", help="Print the sign-in link instead of opening a browser.")] = False,
        ) -> None:
    """Open the game in your browser, starting the match server if it is not running."""
    client = _live_client()
    if client is not None:
        code = _run(client.login_code)
        if _open_browser(f"{client.server}/login?code={code}", no_browser):
            typer.echo("Opened Impostor Protocol in your browser.")
        return

    def ready(url: str, _info: Path, web_app) -> None:
        _open_browser(f"{url}/login?code={web_app.state.web_sessions.mint_code()}", no_browser)
        typer.echo(f"Impostor Protocol is running at {url}. Close this window to stop it.")

    _serve("127.0.0.1", port, data, out, 1, False, ready)


# -- client helpers --
def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(1)


Server = Annotated[str | None, typer.Option(
    "--server", help="Server URL (default: $TIP_SERVER, then server.json).")]
AdminToken = Annotated[str | None, typer.Option(
    "--token", help="Admin token (default: $TIP_TOKEN, then server.json).")]


def _admin(server: str | None, token: str | None) -> TipClient:
    info = read_server_info() or {}
    url = server or os.environ.get("TIP_SERVER") or info.get("url")
    tok = token or os.environ.get("TIP_TOKEN")
    if not tok and url and url.rstrip("/") == str(info.get("url", "")).rstrip("/"):
        tok = info.get("token")  # the saved token belongs to the saved server only
    if not url:
        raise _fail("no match server known; start it with: tip server start")
    if not tok:
        raise _fail(f"no token for {url}; pass --token or set TIP_TOKEN "
                    "(the saved token is only used for the server in server.json)")
    return TipClient(url, tok, transport=TRANSPORT)


def _seat(server: str | None, token: str) -> TipClient:
    url = server or os.environ.get("TIP_SERVER") or (read_server_info() or {}).get("url")
    if not url:
        raise _fail("no server URL; pass --server")
    return TipClient(url, token, transport=TRANSPORT)


def _run(fn):
    """Call `fn()`; a TipError becomes `error: ...` and exit 1."""
    try:
        return fn()
    except TipError as e:
        raise _fail(str(e)) from None


def _print_status(st: dict) -> None:
    typer.echo(f"id: {st['id']}")
    typer.echo(f"state: {st['state']}")
    if st.get("mode"):
        typer.echo(f"mode: {st['mode']}")
    for key in ("tick", "phase", "events"):
        if key in st:
            typer.echo(f"{key}: {st[key]}")
    for s in st.get("seats", []):
        if s["adapter"] in ("cli", "human"):
            typer.echo(f"seat {s['color']} ({s['adapter']}): "
                       f"joined={s['joined']} waiting={s['waiting']}")
    if "winner" in st:
        typer.echo(f"winner: {st['winner']} ({st.get('reason')})")
    if st.get("error"):
        typer.echo(f"error: {st['error']}")


# -- match control --
@match_app.command("create")
def match_create(config: str,
                 set_: Annotated[list[str] | None, typer.Option(
                     "--set", help="Config override key=value (dotted keys), repeatable.")] = None,
                 server: Server = None, token: AdminToken = None) -> None:
    """Create a match on the server. CONFIG is a YAML file path or a name under data/matches."""
    overrides = parse_sets(set_ or [])
    path = Path(config)
    body: str | dict = config
    if path.is_file():
        try:
            body = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            raise _fail(f"cannot read {path}: {e}") from None
    r = _run(lambda: _admin(server, token).create(body, overrides or None))
    typer.echo(f"created {r['id']}")
    for warning in r.get("warnings", []):
        typer.echo(f"warning: {warning}", err=True)


def _simple(name: str, doc: str) -> None:
    @match_app.command(name, help=doc)
    def command(id: str, server: Server = None, token: AdminToken = None) -> None:
        _print_status(_run(lambda: getattr(_admin(server, token), name)(id)))


for _name, _doc in (("start", "Start a created match."), ("pause", "Pause a running match."),
                    ("resume", "Resume a paused match."), ("stop", "Stop a match."),
                    ("status", "Show a match's status.")):
    _simple(_name, _doc)


@match_app.command("step")
def match_step(id: str, n: Annotated[int, typer.Option(help="Steps to allow.")] = 1,
               server: Server = None, token: AdminToken = None) -> None:
    """Let a step-mode match advance by N steps. A step is one checkpoint: one free-roam tick
    (with every decision in it), one meeting turn, one naming decision, one introduction, or
    one player's final words."""
    _print_status(_run(lambda: _admin(server, token).step(id, n)))


@match_app.command("mode")
def match_mode(id: str, mode: str, server: Server = None, token: AdminToken = None) -> None:
    """Switch a match between autopilot and step."""
    if mode not in ("autopilot", "step"):
        raise typer.BadParameter("must be autopilot or step", param_hint="MODE")
    _print_status(_run(lambda: _admin(server, token).set_mode(id, mode)))


@match_app.command("list")
def match_list(server: Server = None, token: AdminToken = None) -> None:
    """List matches."""
    for m in _run(lambda: _admin(server, token).list_matches()):
        typer.echo(f"{m['id']}  {m['state']}")


@match_app.command("log")
def match_log(id: str,
              agent: Annotated[str | None, typer.Option(help="Only events this agent can see.")] = None,
              type_: Annotated[str | None, typer.Option("--type", help="Only this event type.")] = None,
              since: Annotated[int, typer.Option(help="Only events after this seq.")] = 0,
              server: Server = None, token: AdminToken = None) -> None:
    """Print events, one per line: seq tick type actor payload-json."""
    _reconfigure_stdout()
    for e in _run(lambda: _admin(server, token).events(id, since, agent, type_)):
        typer.echo(f"{e['seq']} {e['tick']} {e['type']} {e.get('actor') or '-'} "
                   f"{json.dumps(e['payload'], ensure_ascii=False)}")


# -- seats --
@seat_app.command("join")
def seat_join(match: str, seat: str, server: Server = None, token: AdminToken = None) -> None:
    """(Admin) Get a seat token for an external seat."""
    r = _run(lambda: _admin(server, token).join(match, seat))
    typer.echo(f"seat {r['seat']} joined match {match}")
    typer.echo(f"Token: {r['token']}")
    typer.echo("Run this to get the first decision:")
    typer.echo(f"tip seat wait --server {r['server']} --token {r['token']}")


def _print_request(req: dict) -> None:
    typer.echo(req["system"])
    typer.echo("")
    typer.echo(req["user"])
    typer.echo("")
    typer.echo("Allowed actions:")
    for a in req["allowed_actions"]:
        typer.echo(f"- {json.dumps(a, ensure_ascii=False)}")
    typer.echo("")
    typer.echo("Response schema:")
    typer.echo(json.dumps(req["response_schema"], ensure_ascii=False))


SeatToken = Annotated[str, typer.Option("--token", help="The seat token from `tip seat join`.")]


def _read_answer(path: Path) -> str:
    """The answer file as text: UTF-8 (with or without a BOM), or UTF-16 with a BOM (what
    PowerShell 5.1 `>` and Out-File write). Anything else fails with a plain message."""
    try:
        data = path.read_bytes()
    except OSError as e:
        raise _fail(f"cannot read {path}: {e}") from None
    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        encoding = "utf-8"
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        raise _fail(f"cannot read {path}: not UTF-8 text; save {path.name} as UTF-8") from None


@seat_app.command("wait")
def seat_wait(token: SeatToken, server: Server = None,
              as_json: Annotated[bool, typer.Option(
                  "--json", help="Print the raw request as JSON.")] = False) -> None:
    """Wait for this seat's next decision. Exit 0: a decision is printed. Exit 3: match over.
    `--json` also shows the request's `request_id` (for `tip seat act --request-id`)."""
    _reconfigure_stdout()
    client = _seat(server, token)
    while True:
        r = _run(lambda: client.seat_wait(25))
        state = r["state"]
        if state == "waiting":
            continue
        if state == "decide":
            if as_json:
                typer.echo(json.dumps(r["request"], ensure_ascii=False))
            else:
                _print_request(r["request"])
            return
        extra = f" winner: {r['winner']} ({r.get('reason')})" if r.get("winner") else ""
        typer.echo(f"match {state}{extra}")
        raise typer.Exit(SEAT_DONE_EXIT)


@seat_app.command("act")
def seat_act(token: SeatToken, server: Server = None,
             json_: Annotated[str | None, typer.Option(
                 "--json", help="The response as a JSON object.")] = None,
             file: Annotated[Path | None, typer.Option(
                 "--file", help="Read the response from this file (UTF-8 or UTF-16).")] = None,
             request_id: Annotated[int | None, typer.Option(
                 "--request-id", help="Only answer if this request (the request_id from "
                 "`tip seat wait --json`) is still the pending one.")] = None,
             say: Annotated[str | None, typer.Option(
                 "--say", help="A message to send with the answer (a free message). On its own "
                 "it answers a quick-reply turn with no new action.")] = None,
             say_to: Annotated[str | None, typer.Option(
                 "--say-to", help="Who the message is for (a player in your room). "
                 "Leave out for everyone in the room.")] = None,
             say_private: Annotated[bool, typer.Option(
                 "--say-private", help="Only the person named by --say-to hears it.")] = False
             ) -> None:
    """Send the answer to the pending decision."""
    _reconfigure_stdout()
    if (say_to is not None or say_private) and say is None:
        raise typer.BadParameter("--say-to and --say-private need a message: add --say TEXT")
    if say_private and say_to is None:
        raise typer.BadParameter("--say-private needs a person: add --say-to PLAYER")
    if json_ is None and file is None and say is not None:
        json_ = "{}"  # a quick reply with only a message
    if (json_ is None) == (file is None):
        raise typer.BadParameter("give exactly one of --json or --file")
    raw = json_ if json_ is not None else _read_answer(file)
    try:
        response = json.loads(raw)
    except ValueError:
        response = raw  # sent as text; the server reports it as rejected
    message = None if say is None else {"to": say_to, "private": say_private, "text": say}
    r = _run(lambda: _seat(server, token).seat_act(response, request_id, message))
    if r["status"] == "accepted":
        typer.echo("accepted")
        return
    typer.echo(f"{'rejected' if r['status'] == 'retry' else 'fallback'}: {r['error']}")
    if r["status"] == "retry":
        if r.get("next"):
            typer.echo("")
            _print_request(r["next"])
        else:
            typer.echo("Run `tip seat wait` to get the retry prompt.")
    raise typer.Exit(SEAT_REJECTED_EXIT)
