import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

import pytest

from tests.helpers import engine_with, make_request
from tip.agents.llm import ModelIOLog
from tip.agents.prompt.template import RenderedPrompt, SessionPrompt
from tip.agents import seat_cli
from tip.agents.seats import SeatContext
from tip.core.config import EndpointConfig, SeatConfig
from tip.core.registry import SEATS, load_plugins
from tip.core.rng import Rng

FAKE = str(Path(__file__).with_name("fake_cli.py"))


def _cmd(*extra):
    return [sys.executable, FAKE, "--system-file", "{system_file}", *extra]


def _seat(options=None, ctx=None, endpoint=None):
    load_plugins()
    sc = SeatConfig(color="Red", adapter="cli_subprocess", endpoint=endpoint,
                    options=options if options is not None else {"command": _cmd()})
    return SEATS.get("cli_subprocess").from_config(sc, Rng(1), ctx)


def _req(prompt: bool = True):
    eng, s = engine_with()
    req = make_request(eng, s, "Red")
    if prompt:
        req = req.model_copy(update={"prompt": RenderedPrompt(id=7, system="SYS", user="USR ü")})
    return req


@pytest.fixture
def out(tmp_path, monkeypatch):
    p = tmp_path / "seen.json"
    monkeypatch.setenv("TIP_FAKE_OUT", str(p))
    return p


def _mode(monkeypatch, mode):
    monkeypatch.setenv("TIP_FAKE_MODE", mode)


def test_prompt_on_stdin_system_in_file(out):
    seat = _seat()
    assert seat.wants_prompt is True and seat.timeout_s == 120
    asyncio.run(seat.decide(_req()))
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["stdin"] == "USR ü"
    assert seen["system"] == "SYS"


def test_cwd_is_empty_temp_and_removed(out):
    asyncio.run(_seat().decide(_req()))
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["listing"] == ["system.txt"]
    assert not os.path.exists(seen["cwd"])


def test_claude_json_envelope():
    assert asyncio.run(_seat().decide(_req())) == '{"vote":"skip"}'


def test_text_output(monkeypatch):
    _mode(monkeypatch, "text")
    seat = _seat({"command": _cmd(), "output": "text"})
    assert asyncio.run(seat.decide(_req())) == "plain reply"


def test_is_error_envelope_raises(monkeypatch):
    _mode(monkeypatch, "is_error")
    with pytest.raises(RuntimeError, match="cli error: error_max_turns"):
        asyncio.run(_seat().decide(_req()))


def test_missing_result_and_bad_json_raise(monkeypatch):
    _mode(monkeypatch, "no_result")
    with pytest.raises(RuntimeError, match="cli error: no result"):
        asyncio.run(_seat().decide(_req()))
    _mode(monkeypatch, "badjson")
    with pytest.raises(RuntimeError, match="cli error: not json"):
        asyncio.run(_seat().decide(_req()))


def test_nonzero_exit_raises_with_stderr(monkeypatch):
    _mode(monkeypatch, "fail")
    with pytest.raises(RuntimeError, match="exit 3: boom happened"):
        asyncio.run(_seat().decide(_req()))


def test_nonzero_exit_empty_stderr_uses_envelope(monkeypatch):
    _mode(monkeypatch, "fail_envelope")
    with pytest.raises(RuntimeError, match="exit 2: error_during_execution"):
        asyncio.run(_seat().decide(_req()))


def test_api_refusal_reports_the_result_text(monkeypatch):
    # claude -p exits 1 with subtype "success"; the reason is only in "result".
    _mode(monkeypatch, "api_refusal")
    with pytest.raises(RuntimeError, match="exit 1: API Error: safeguards flagged"):
        asyncio.run(_seat().decide(_req()))


def test_is_error_with_success_subtype_reports_the_result_text(monkeypatch):
    _mode(monkeypatch, "api_refusal_exit0")
    with pytest.raises(RuntimeError, match="cli error: API Error: safeguards flagged"):
        asyncio.run(_seat().decide(_req()))


def test_utf8_reply_decodes(monkeypatch):
    _mode(monkeypatch, "utf8")
    assert asyncio.run(_seat().decide(_req())) == "café ☃"


def test_command_without_system_file_rejected():
    with pytest.raises(ValueError, match="Red.*system_file"):
        _seat({"command": [sys.executable, FAKE]})


def test_missing_command_message():
    seat = _seat({"command": ["definitely-not-a-cmd-xyz", "{system_file}"]})
    with pytest.raises(FileNotFoundError, match="command not found: definitely-not-a-cmd-xyz"):
        asyncio.run(seat.decide(_req()))


def test_timeout_kills(monkeypatch):
    _mode(monkeypatch, "sleep")
    seat = _seat({"command": _cmd(), "timeout_s": 0.5})
    assert seat.timeout_s == 0.5
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        asyncio.run(seat.decide(_req()))
    assert time.monotonic() - start < 3


def test_no_prompt_raises():
    with pytest.raises(ValueError, match="no prompt"):
        asyncio.run(_seat().decide(_req(prompt=False)))


def test_empty_string_arg_reaches_process(out):
    asyncio.run(_seat({"command": _cmd("--tools", "")}).decide(_req()))
    argv = json.loads(out.read_text(encoding="utf-8"))["argv"]
    assert argv[-2:] == ["--tools", ""]


def test_endpoint_config_merged_with_options():
    ctx = SeatContext(endpoints={"cli": EndpointConfig(adapter="cli_subprocess",
                                                       command=_cmd(), output="text",
                                                       timeout_s=33)})
    seat = _seat({"timeout_s": 44, "bogus": 1}, ctx=ctx, endpoint="cli")
    assert seat.timeout_s == 44 and seat.endpoint.output == "text"


def test_default_command_is_claude():
    seat = _seat({})
    assert seat.endpoint.command is None
    assert seat.command[:3] == ["claude", "-p", "--output-format"]
    assert seat.command[seat.command.index("--tools") + 1] == ""
    assert "{system_file}" in seat.command


def test_model_setting_adds_model_flag():
    seat = _seat({"model": "claude-haiku-5-5"})
    i = seat.command.index("--model")
    assert seat.command[i + 1] == "claude-haiku-5-5"
    assert "{system_file}" in seat.command


def test_no_model_setting_leaves_command_alone():
    assert "--model" not in _seat({}).command


def test_model_already_in_command_is_not_duplicated():
    cmd = [*_cmd(), "--model", "x"]
    seat = _seat({"command": cmd, "model": "claude-haiku-5-5"})
    assert seat.command.count("--model") == 1 and seat.command[-1] == "x"


def test_model_reaches_the_process(out):
    seat = _seat({"command": _cmd(), "model": "claude-haiku-5-5"})
    asyncio.run(seat.decide(_req()))
    argv = json.loads(out.read_text(encoding="utf-8"))["argv"]
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"


def test_io_log_record(tmp_path, monkeypatch):
    log = ModelIOLog(tmp_path / "io.jsonl")
    seat = _seat(ctx=SeatContext(endpoints={}, io_log=log))
    asyncio.run(seat.decide(_req()))
    _mode(monkeypatch, "fail")
    with pytest.raises(RuntimeError):
        asyncio.run(seat.decide(_req()))
    log.close()
    lines = (tmp_path / "io.jsonl").read_text(encoding="utf-8").splitlines()
    ok, bad = [json.loads(x) for x in lines]
    assert ok["seat"] == "Red" and ok["purpose"] == "decision" and ok["prompt_id"] == 7
    assert ok["error"] is None and ok["usage"] == {"input_tokens": 3, "output_tokens": 4}
    assert ok["response"] == '{"vote":"skip"}'
    assert "exit 3" in bad["error"]


@pytest.mark.skipif(os.name != "nt", reason="Windows .cmd shim")
def test_cmd_shim_runs_via_comspec(tmp_path, out):
    d = tmp_path / "with space"
    d.mkdir()
    shim = d / "fakeshim.cmd"
    shim.write_text(f'@echo off\r\n"{sys.executable}" "{FAKE}" %*\r\n', encoding="utf-8")
    seat = _seat({"command": [str(shim), "--system-file", "{system_file}", "--tools", ""]})
    assert asyncio.run(seat.decide(_req())) == '{"vote":"skip"}'
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["argv"][-2:] == ["--tools", ""]
    assert seen["stdin"] == "USR ü" and seen["system"] == "SYS"


@pytest.mark.skipif(os.environ.get("TIP_LIVE_CLAUDE") != "1", reason="set TIP_LIVE_CLAUDE=1")
def test_live_claude():
    from tip.agents.decision import parse_and_validate
    eng, s = engine_with()
    req = make_request(eng, s, "Red", kind="vote")
    prompt = RenderedPrompt(
        id=1, system="You play a social deduction game. Answer with JSON only.",
        user='Vote now. Reply exactly {"vote":"skip"}.')
    raw = asyncio.run(_seat({}).decide(req.model_copy(update={"prompt": prompt})))
    resp, err = parse_and_validate(raw, req, eng, s)
    assert resp is not None, err


# ---- session mode ----

def _sreq(session=True):
    sp = SessionPrompt(system="SSYS", start="START", turn="TURN") if session else None
    return _req().model_copy(update={"prompt": RenderedPrompt(
        id=7, system="SYS", user="USR", session=sp)})


@pytest.fixture
def sess(tmp_path, monkeypatch):
    d = tmp_path / "sess"
    monkeypatch.setattr(seat_cli, "SESSION_DIR", d)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("TIP_FAKE_LOG", str(log))

    def calls():
        if not log.exists():
            return []
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    calls.dir = d
    return calls


def _sseat(extra=None, **opts):
    return _seat({"command": _cmd(), "session": True, **opts}, **(extra or {}))


def _flag(argv, name):
    return argv[argv.index(name) + 1]


def test_session_first_call_starts_then_resumes(sess):
    seat = _sseat()
    asyncio.run(seat.decide(_sreq()))
    asyncio.run(seat.decide(_sreq()))
    c1, c2 = sess()
    u = _flag(c1["argv"], "--session-id")
    assert str(uuid.UUID(u)) == u
    assert c1["stdin"] == "START" and c1["system"] == "SSYS"
    assert _flag(c2["argv"], "--resume") == u and "--session-id" not in c2["argv"]
    assert c2["stdin"] == "TURN" and c2["system"] == "SSYS"
    for c in (c1, c2):
        assert Path(c["cwd"]).resolve() == sess.dir.resolve()
        assert "--no-session-persistence" not in c["argv"]


@pytest.mark.parametrize("mode,opts", [("fail", {}), ("sleep", {"timeout_s": 0.5})])
def test_session_error_starts_over(sess, monkeypatch, mode, opts):
    seat = _sseat(**opts)
    asyncio.run(seat.decide(_sreq()))
    _mode(monkeypatch, mode)
    with pytest.raises((RuntimeError, TimeoutError)):
        asyncio.run(seat.decide(_sreq()))
    _mode(monkeypatch, "ok")
    asyncio.run(seat.decide(_sreq()))
    c1, _, c3 = sess()
    assert c3["stdin"] == "START" and "--resume" not in c3["argv"]
    assert _flag(c3["argv"], "--session-id") != _flag(c1["argv"], "--session-id")


def test_session_restarts_past_size_limit(sess, monkeypatch):
    seat = _sseat()
    _mode(monkeypatch, "big")
    asyncio.run(seat.decide(_sreq()))
    _mode(monkeypatch, "ok")
    asyncio.run(seat.decide(_sreq()))
    asyncio.run(seat.decide(_sreq()))
    c1, c2, c3 = sess()
    assert c2["stdin"] == "START" and "--session-id" in c2["argv"]
    assert _flag(c2["argv"], "--session-id") != _flag(c1["argv"], "--session-id")
    assert c3["stdin"] == "TURN"
    assert _flag(c3["argv"], "--resume") == _flag(c2["argv"], "--session-id")


def test_session_off_unchanged(sess):
    seat = _seat({"command": [*_cmd(), "--no-session-persistence"], "session": False})
    asyncio.run(seat.decide(_sreq()))
    (c,) = sess()
    assert "--no-session-persistence" in c["argv"] and "--session-id" not in c["argv"]
    assert c["stdin"] == "USR" and c["system"] == "SYS"
    assert not os.path.exists(c["cwd"]) and not sess.dir.exists()


def test_session_without_session_texts_uses_full_prompt(sess):
    seat = _seat({"command": [*_cmd(), "--no-session-persistence"], "session": True})
    asyncio.run(seat.decide(_sreq(session=False)))
    (c,) = sess()
    assert "--no-session-persistence" in c["argv"] and "--session-id" not in c["argv"]
    assert c["stdin"] == "USR" and c["system"] == "SYS"


def test_session_removes_every_no_session_persistence(sess):
    seat = _seat({"command": [*_cmd(), "--no-session-persistence",
                              "--no-session-persistence"], "session": True})
    asyncio.run(seat.decide(_sreq()))
    assert "--no-session-persistence" not in sess()[0]["argv"]


def test_session_keeps_model_flag(sess):
    seat = _sseat(model="claude-haiku-5-5")
    asyncio.run(seat.decide(_sreq()))
    assert _flag(sess()[0]["argv"], "--model") == "claude-haiku-5-5"


def test_session_io_log_marks_mode(sess, tmp_path):
    log = ModelIOLog(tmp_path / "io.jsonl")
    ctx = SeatContext(endpoints={}, io_log=log)
    seat = _seat({"command": _cmd(), "session": True}, ctx=ctx)
    asyncio.run(seat.decide(_sreq()))
    asyncio.run(seat.decide(_sreq()))
    off = _seat({"command": _cmd()}, ctx=ctx)
    asyncio.run(off.decide(_sreq()))
    log.close()
    recs = [json.loads(x) for x in (tmp_path / "io.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r.get("session") for r in recs] == ["start", "resume", None]
    assert "session" not in recs[2]


def test_claude_endpoint_default_has_session():
    import yaml
    root = Path(__file__).resolve().parents[2]
    data = yaml.safe_load((root / "data/endpoints/defaults/claude.yaml").read_text(encoding="utf-8"))
    assert EndpointConfig.model_validate(data).session is True
    assert EndpointConfig().session is False and EndpointConfig().session_max_tokens == 60000


@pytest.mark.parametrize("blank", ["start", "turn"])
def test_session_blank_text_uses_plain_path(sess, blank):
    seat = _sseat()
    asyncio.run(seat.decide(_sreq()))  # starts a conversation
    sp = SessionPrompt(system="SSYS", start="  ", turn="	 ")
    req = _req().model_copy(update={"prompt": RenderedPrompt(
        id=8, system="SYS", user="USR", session=sp)})
    if blank == "start":
        seat._session_id = None
    asyncio.run(seat.decide(req))
    c = sess()[-1]
    assert c["stdin"] == "USR" and "--resume" not in c["argv"]
    assert "--session-id" not in c["argv"] and seat._session_id is None
