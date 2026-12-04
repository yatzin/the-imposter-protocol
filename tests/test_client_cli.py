"""The `tip` server-facing commands, run through CliRunner against the app in-process."""
import json
import os

import pytest
from typer.testing import CliRunner

import tip.cli
from tests.helpers import ADMIN, DATA_DIR, api_client

runner = CliRunner()


_NAME_ANSWER = {"name": "Quill", "backstory": "A traveler.", "secret": "A grudge."}


@pytest.fixture
def served(tmp_path, monkeypatch):
    """The app behind the CLI's client (no network). Yields the admin option list."""
    client, _, _ = api_client(tmp_path)
    with client:
        monkeypatch.setattr(tip.cli, "TRANSPORT", client._transport)
        monkeypatch.setenv("TIP_HOME", str(tmp_path / "home"))
        monkeypatch.delenv("TIP_SERVER", raising=False)
        monkeypatch.delenv("TIP_TOKEN", raising=False)
        yield ["--server", "http://testserver", "--token", ADMIN]


def invoke(*args, expect=0):
    r = runner.invoke(tip.cli.app, list(args))
    assert r.exit_code == expect, r.output
    return r


def _created(served, *sets):
    args = ["match", "create", "claude-seat-classic", "--set", "run_mode=autopilot",
            "--set", "seed=1",
            "--set", "rules.max_ticks=6", *[x for s in sets for x in ("--set", s)], *served]
    out = invoke(*args).stdout
    mid = out.split()[1]
    return mid


def _joined(served, mid):
    out = invoke("seat", "join", mid, "Orange", *served).stdout
    token = out.split("Token: ")[1].split()[0]
    assert f"tip seat wait --server http://testserver --token {token}" in out
    return token


def test_create_start_status_log(served):
    mid = _created(served)
    assert mid[0].isdigit()
    invoke("match", "start", mid, *served)
    st = invoke("match", "status", mid, *served).stdout
    assert mid in st and "state:" in st
    log = invoke("match", "log", mid, "--type", "decision", *served).stdout.strip().splitlines()
    assert invoke("match", "list", *served).stdout.count(mid) == 1
    for line in log:
        seq, tick, typ, actor, payload = line.split(" ", 4)
        assert typ == "decision" and seq.isdigit() and tick.isdigit()
        json.loads(payload)
    invoke("match", "stop", mid, *served)


def test_seat_wait_prints_prompt_then_act_accepted(served):
    mid = _created(served)
    token = _joined(served, mid)
    invoke("match", "start", mid, *served)
    j = invoke("seat", "wait", "--token", token, "--server", "http://testserver", "--json")
    req = json.loads(j.stdout)
    assert req["request_id"] == 1 and "prompt_id" not in req
    r = invoke("seat", "wait", "--token", token, "--server", "http://testserver")
    assert r.stdout.startswith(req["system"] + "\n\n" + req["user"] + "\n")
    assert "Allowed actions:" in r.stdout and "Response schema:" in r.stdout
    for action in req["allowed_actions"]:
        assert json.dumps(action, ensure_ascii=False) in r.stdout
    assert json.dumps(req["response_schema"], ensure_ascii=False) in r.stdout
    assert req["kind"] and req["system"] and req["user"]
    resp = ({"action": {"type": "wait", "args": {"ticks": 1}}} if req["kind"] == "free_roam"
            else {"vote": "skip"} if req["kind"] == "vote"
            else _NAME_ANSWER if req["kind"] == "name" else {"speech": ""})
    stale = invoke("seat", "act", "--token", token, "--server", "http://testserver",
                   "--json", json.dumps(resp), "--request-id", "9", expect=1)
    assert "tip seat wait" in stale.output
    a = invoke("seat", "act", "--token", token, "--server", "http://testserver",
               "--json", json.dumps(resp), "--request-id", str(req["request_id"]))
    assert a.stdout.strip() == "accepted"
    invoke("match", "stop", mid, *served)


def test_seat_act_rejected_exit_2_prints_retry_prompt(served):
    mid = _created(served)
    token = _joined(served, mid)
    invoke("match", "start", mid, *served)
    invoke("seat", "wait", "--token", token, "--server", "http://testserver")
    r = invoke("seat", "act", "--token", token, "--server", "http://testserver",
               "--json", "garbage", expect=2)
    assert r.stdout.startswith("rejected: ") and "Allowed actions" in r.stdout
    invoke("match", "stop", mid, *served)


def test_seat_wait_exit_3_when_stopped(served):
    mid = _created(served)
    token = _joined(served, mid)
    invoke("match", "start", mid, *served)
    invoke("match", "stop", mid, *served)
    r = invoke("seat", "wait", "--token", token, "--server", "http://testserver", expect=3)
    assert "stopped" in r.stdout


def test_admin_command_without_server_friendly_error(tmp_path, monkeypatch):
    monkeypatch.setenv("TIP_HOME", str(tmp_path / "nohome"))
    monkeypatch.delenv("TIP_SERVER", raising=False)
    monkeypatch.delenv("TIP_TOKEN", raising=False)
    import httpx

    def refused(request):
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(tip.cli, "TRANSPORT", httpx.MockTransport(refused))
    r = runner.invoke(tip.cli.app, ["match", "list"])
    assert r.exit_code == 1 and "tip server start" in r.output
    r = runner.invoke(tip.cli.app, ["match", "list", "--server", "http://127.0.0.1:1",
                                    "--token", "x"])
    assert r.exit_code == 1 and "cannot reach the match server" in r.output


def test_server_option_alone_does_not_send_saved_token(tmp_path, monkeypatch):
    """server.json holds the local admin token; it must not go to a different server."""
    import httpx
    home = tmp_path / "home"
    home.mkdir()
    (home / "server.json").write_text(json.dumps({"url": "http://127.0.0.1:8765",
                                                  "token": "LOCAL-SECRET", "pid": 1}))
    monkeypatch.setenv("TIP_HOME", str(home))
    monkeypatch.delenv("TIP_TOKEN", raising=False)
    monkeypatch.delenv("TIP_SERVER", raising=False)
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json=[])

    monkeypatch.setattr(tip.cli, "TRANSPORT", httpx.MockTransport(handler))
    r = runner.invoke(tip.cli.app, ["match", "list", "--server", "http://other:8765"])
    assert r.exit_code == 1 and "--token" in r.output and not seen
    monkeypatch.setenv("TIP_SERVER", "http://other:8765")
    r = runner.invoke(tip.cli.app, ["match", "list"])
    assert r.exit_code == 1 and not seen
    # the saved server still works with the saved token
    monkeypatch.delenv("TIP_SERVER")
    assert runner.invoke(tip.cli.app, ["match", "list"]).exit_code == 0
    assert seen == ["Bearer LOCAL-SECRET"]


def test_seat_wait_writes_utf8_to_a_cp1252_pipe():
    """Non-cp1252 characters in a prompt must reach a piped stdout as UTF-8, not '?'."""
    import os
    import subprocess
    import sys
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    system = "caf\u00e9 \u2014 done \u2713"
    body = json.dumps({"state": "decide", "request": {
        "match_id": "m", "request_id": 1, "kind": "vote", "attempt": 1, "system": system,
        "user": "u", "allowed_actions": [], "response_schema": {}, "error": None}}).encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
        r = subprocess.run([sys.executable, "-m", "tip", "seat", "wait", "--token", "t",
                            "--server", f"http://127.0.0.1:{srv.server_port}"],
                           env=env, capture_output=True, timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()
    assert r.returncode == 0, r.stderr
    assert system in r.stdout.decode("utf-8")


def _act_capture(monkeypatch, tmp_path):
    """A MockTransport behind `tip seat act`; returns the list of JSON bodies it received."""
    import httpx
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "accepted", "error": None, "next": None})

    monkeypatch.setattr(tip.cli, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setenv("TIP_HOME", str(tmp_path / "home"))
    return sent


ANSWER = {"reasoning": "caf\u00e9 \u2014 ok", "vote": "skip"}


@pytest.mark.parametrize("encode", [
    lambda t: t.encode("utf-8"),
    lambda t: t.encode("utf-8-sig"),  # Notepad / PowerShell 7 with BOM
    lambda t: t.encode("utf-16"),  # PowerShell 5.1 `>` and Out-File: UTF-16 LE with BOM
    lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
], ids=["utf-8", "utf-8-bom", "utf-16-le-bom", "utf-16-be-bom"])
def test_seat_act_file_encodings(tmp_path, monkeypatch, encode):
    sent = _act_capture(monkeypatch, tmp_path)
    path = tmp_path / "answer.json"
    path.write_bytes(encode(json.dumps(ANSWER, ensure_ascii=False)))
    r = invoke("seat", "act", "--token", "t", "--server", "http://s", "--file", str(path))
    assert r.stdout.strip() == "accepted"
    assert sent == [{"response": ANSWER}]


def test_seat_act_file_not_utf8_fails_cleanly(tmp_path, monkeypatch):
    sent = _act_capture(monkeypatch, tmp_path)
    path = tmp_path / "answer.json"
    path.write_bytes('{"vote": "caf\u00e9"}'.encode("cp1252"))
    r = invoke("seat", "act", "--token", "t", "--server", "http://s", "--file", str(path),
               expect=1)
    assert "save answer.json as UTF-8" in r.output and "Traceback" not in r.output
    assert r.exception is None or isinstance(r.exception, SystemExit)
    assert sent == []


def test_seat_act_request_id_is_sent(tmp_path, monkeypatch):
    sent = _act_capture(monkeypatch, tmp_path)
    invoke("seat", "act", "--token", "t", "--server", "http://s", "--json", "{}",
           "--request-id", "4")
    assert sent == [{"response": {}, "request_id": 4}]


def test_seat_act_say_flags_are_sent_as_a_message(tmp_path, monkeypatch):
    sent = _act_capture(monkeypatch, tmp_path)
    invoke("seat", "act", "--token", "t", "--server", "http://s", "--json", "{}",
           "--say", "Where were you?", "--say-to", "Red", "--say-private")
    invoke("seat", "act", "--token", "t", "--server", "http://s", "--json", "{}",
           "--say", "Hello all")
    assert sent == [
        {"response": {}, "say": {"to": "Red", "private": True, "text": "Where were you?"}},
        {"response": {}, "say": {"to": None, "private": False, "text": "Hello all"}}]


def test_seat_act_say_alone_is_a_quick_reply(tmp_path, monkeypatch):
    sent = _act_capture(monkeypatch, tmp_path)
    invoke("seat", "act", "--token", "t", "--server", "http://s", "--say", "On my way",
           "--say-to", "Red")
    assert sent == [{"response": {}, "say": {"to": "Red", "private": False, "text": "On my way"}}]


def test_seat_act_say_flags_need_a_message(tmp_path, monkeypatch):
    sent = _act_capture(monkeypatch, tmp_path)
    r = invoke("seat", "act", "--token", "t", "--server", "http://s", "--json", "{}",
               "--say-to", "Red", expect=2)
    assert "--say" in r.output
    invoke("seat", "act", "--token", "t", "--server", "http://s", "--json", "{}",
           "--say", "psst", "--say-private", expect=2)  # private needs a person
    assert sent == []


# -- tip server start (uvicorn's run is replaced: no real server) --

@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    monkeypatch.setenv("TIP_HOME", str(path))
    return path


def _server_args(tmp_path, port):
    return ["server", "start", "--port", str(port), "--no-ping", "--data", str(DATA_DIR),
            "--out", str(tmp_path / "matches")]


def test_server_start_writes_info_once_bound_and_removes_it(tmp_path, home, monkeypatch):
    import socket

    import uvicorn
    seen = {}

    def fake_run(self, sockets=None):
        (sock,) = sockets
        seen["port"] = sock.getsockname()[1]
        seen["info"] = json.loads((home / "server.json").read_text(encoding="utf-8"))
        seen["graceful"] = self.config.timeout_graceful_shutdown
        probe = socket.socket()
        try:  # the port is already taken by the server's socket
            with pytest.raises(OSError):
                probe.bind(("127.0.0.1", seen["port"]))
        finally:
            probe.close()

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    r = invoke(*_server_args(tmp_path, 0))
    info = seen["info"]
    assert info["url"] == f"http://127.0.0.1:{seen['port']}" and seen["port"] > 0
    assert info["token"] and info["pid"] == os.getpid()
    assert seen["graceful"] == 5
    assert info["token"] not in r.stdout and info["token"] not in r.stderr  # never printed
    assert f"match server: {info['url']}" in r.stdout
    assert not (home / "server.json").exists()  # clean shutdown removes our file
    assert not list(home.glob("*.tmp"))


def test_server_start_leaves_another_servers_file(tmp_path, home, monkeypatch):
    import uvicorn

    def fake_run(self, sockets=None):
        (home / "server.json").write_text(json.dumps({"url": "u", "token": "t", "pid": -1}))

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    invoke(*_server_args(tmp_path, 0))
    assert json.loads((home / "server.json").read_text())["pid"] == -1


def test_second_server_start_keeps_running_servers_token(tmp_path, home, monkeypatch):
    """Port in use: exit 1 with a plain message, and server.json (the live server's token)
    stays as it was."""
    import socket

    import uvicorn
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: pytest.fail("ran"))
    live = socket.socket()
    live.bind(("127.0.0.1", 0))
    live.listen()
    port = live.getsockname()[1]
    home.mkdir()
    saved = json.dumps({"url": f"http://127.0.0.1:{port}", "token": "LIVE", "pid": 1})
    (home / "server.json").write_text(saved)
    try:
        r = invoke(*_server_args(tmp_path, port), expect=1)
    finally:
        live.close()
    assert f"port {port}" in r.output and "Traceback" not in r.output
    assert (home / "server.json").read_text() == saved


def test_write_server_info_is_atomic_and_private(home):
    from tip.server import auth
    p = auth.write_server_info("http://127.0.0.1:1", "tok")
    assert json.loads(p.read_text(encoding="utf-8"))["token"] == "tok"
    p2 = auth.write_server_info("http://127.0.0.1:2", "tok2")  # replaces an existing file
    assert p2 == p and json.loads(p.read_text(encoding="utf-8"))["token"] == "tok2"
    assert [x.name for x in home.iterdir()] == ["server.json"]  # no temp file left
    if os.name != "nt":
        assert (p.stat().st_mode & 0o777) == 0o600
    auth.remove_server_info()
    assert not p.exists()
    auth.remove_server_info()  # missing: no error
