import hashlib
import re
from pathlib import Path

from typer.testing import CliRunner

from tip.cli import app

ROOT = Path(__file__).resolve().parents[1]
CONFIG = str(ROOT / "data" / "matches" / "bots-classic.yaml")
DATA = str(ROOT / "data")


def _run(tmp_path, *extra):
    r = CliRunner().invoke(app, ["match", "run", CONFIG, "--out", str(tmp_path), "--data", DATA,
                                 *extra])
    assert r.exit_code == 0, r.output
    return r


def test_cli_run_and_replay(tmp_path):
    r = _run(tmp_path)
    assert "winner" in r.stdout
    folder = re.search(r"log: (.+)", r.stdout).group(1).strip()
    assert Path(folder).parent == tmp_path
    ticks = re.search(r"ticks: (\d+)", r.stdout).group(1)
    winner = re.search(r"winner: (\w+)", r.stdout).group(1)
    rp = CliRunner().invoke(app, ["match", "replay", folder])
    assert rp.exit_code == 0, rp.output
    assert f"tick: {ticks}" in rp.stdout and f"winner: {winner}" in rp.stdout
    assert "alive:" in rp.stdout and "roles:" in rp.stdout and "bodies:" in rp.stdout
    early = CliRunner().invoke(app, ["match", "replay", folder, "--seq", "5"])
    assert early.exit_code == 0 and "phase: setup" in early.stdout


def test_cli_seed_and_set_overrides(tmp_path):
    r = _run(tmp_path, "--seed", "9", "--set", "rules.max_ticks=3", "--set",
             "rules.reveal_role_on_eject=true")
    assert re.search(r"log: .+-9\s*$", r.stdout, re.M)
    folder = Path(re.search(r"log: (.+)", r.stdout).group(1).strip())
    cfg = (folder / "config.yaml").read_text(encoding="utf-8")
    assert "max_ticks: 3" in cfg and "reveal_role_on_eject: true" in cfg and "seed: 9" in cfg


def test_parse_set_values():
    from tip.cli import parse_sets
    assert parse_sets(["a.b=3", "c=1.5", "d=true", "e=False", "f=hello", "g=x=y"]) == {
        "a.b": 3, "c": 1.5, "d": True, "e": False, "f": "hello", "g": "x=y"}


def test_cli_run_brief_form(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    r = CliRunner().invoke(app, ["match", "run", "data/matches/bots-classic.yaml", "--out",
                                 str(tmp_path)])
    assert r.exit_code == 0 and "winner" in r.stdout


def test_cli_bad_config_errors(tmp_path):
    r = CliRunner().invoke(app, ["match", "run", CONFIG, "--out", str(tmp_path), "--data", DATA,
                                 "--set", "seats=[]"])
    assert r.exit_code != 0


def test_cli_step_run_mode_runs_on_autopilot(tmp_path):
    r = _run(tmp_path, "--set", "run_mode=step", "--set", "rules.max_ticks=5")
    assert "run_mode step ignored by CLI; step control comes with the match server" in r.stdout
    assert "winner" in r.stdout


def test_cli_missing_config_errors(tmp_path):
    r = CliRunner().invoke(app, ["match", "run", str(tmp_path / "nope.yaml"), "--out",
                                 str(tmp_path / "out"), "--data", DATA])
    assert r.exit_code == 1 and "error:" in r.output and "nope.yaml" in r.output
    assert not (tmp_path / "out").exists()


def test_cli_bad_map_leaves_no_folder(tmp_path):
    r = CliRunner().invoke(app, ["match", "run", CONFIG, "--out", str(tmp_path / "out"),
                                 "--data", DATA, "--set", "map=maps/missing.yaml"])
    assert r.exit_code == 1 and "error:" in r.output
    assert not (tmp_path / "out").exists()


def test_cli_replay_missing_folder_errors(tmp_path):
    r = CliRunner().invoke(app, ["match", "replay", str(tmp_path / "gone")])
    assert r.exit_code == 1 and "cannot load match log" in r.output


import pytest  # noqa: E402


@pytest.mark.parametrize("sets", [
    ["mode=foo"],
    ["roles.impostor=0", "roles.imposter=2"],
    ["roles.crew=5", "roles.wildcard=1", "rules.wildcard_objectives=[nope]"],
    ["rules.salience=[no_intent, telepathy]"],
    ["preset=nonexistent"],
])
def test_cli_unknown_plugin_names_exit_1_without_folder(tmp_path, sets):
    args = [a for s in sets for a in ("--set", s)]
    r = CliRunner().invoke(app, ["match", "run", CONFIG, "--out", str(tmp_path / "out"),
                                 "--data", DATA, *args])
    assert r.exit_code == 1 and "error:" in r.output, r.output
    assert not (tmp_path / "out").exists()


def test_cli_prints_prompt_placeholder_warnings(tmp_path):
    import shutil
    data = tmp_path / "data"
    shutil.copytree(ROOT / "data", data, ignore=shutil.ignore_patterns("custom"))
    (data / "prompts" / "custom").mkdir()
    (data / "prompts" / "custom" / "retry.md").write_text("Again: ${oops}", encoding="utf-8")
    r = CliRunner().invoke(app, ["match", "run", CONFIG, "--out", str(tmp_path / "out"),
                                 "--data", str(data), "--set", "rules.max_ticks=2"])
    assert r.exit_code == 0, r.output
    assert "warning: prompt text retry.md: unknown placeholder ${oops}" in r.stderr


def _invoke(*args):
    return CliRunner().invoke(app, ["match", "run", *args, "--data", DATA])


def test_cli_ping_failure_no_folder(tmp_path):
    out = tmp_path / "m"
    r = _invoke(str(ROOT / "data" / "matches" / "local-classic.yaml"), "--out", str(out),
                "--set", "endpoints.local.base_url=http://127.0.0.1:9/v1")
    assert r.exit_code == 1
    assert "error: endpoint local:" in r.stderr
    assert not out.exists() or list(out.iterdir()) == []


def test_cli_missing_cli_command(tmp_path):
    out = tmp_path / "m"
    r = _invoke(str(ROOT / "data" / "matches" / "claude-vs-local.yaml"), "--out", str(out),
                "--set", 'endpoints.claude.command=["no-such-tool-xyz", "{system_file}"]',
                "--set", "endpoints.local.base_url=http://127.0.0.1:9/v1")
    assert r.exit_code == 1
    assert "error: endpoint claude: command not found: no-such-tool-xyz" in r.stderr
    assert not out.exists() or list(out.iterdir()) == []


def test_cli_no_ping_still_checks_commands(tmp_path):
    out = tmp_path / "m"
    r = _invoke(str(ROOT / "data" / "matches" / "claude-vs-local.yaml"), "--out", str(out),
                "--set", 'endpoints.claude.command=["no-such-tool-xyz", "{system_file}"]',
                "--no-ping")
    assert r.exit_code == 1 and "no-such-tool-xyz" in r.stderr
    assert not out.exists() or list(out.iterdir()) == []


def test_cli_watch_survives_renderer_error(tmp_path, monkeypatch):
    from tip.agents.prompt.render import EventRenderer

    def boom(self, ev, viewer):
        raise RuntimeError("boom")
    monkeypatch.setattr(EventRenderer, "render", boom)
    r = _run(tmp_path, "--watch")
    assert "cannot show: RuntimeError" in r.stdout and "decisions:" in r.stdout


def test_cli_watch_bots(tmp_path):
    plain = _run(tmp_path / "a")
    watched = _run(tmp_path / "b", "--watch")
    assert any(line.startswith("[tick") for line in watched.stdout.splitlines())
    assert re.search(r"decisions: \d+, fallbacks: \d+, retries: \d+, model calls: 0, wall: ",
                     watched.stdout)
    # the feed shows public names: the naming lines, then decisions as `Name (Color)`
    named = re.findall(r"\] (\w+) chose the public name ([\w' -]+)\.", watched.stdout)
    assert len(named) == 8
    color, name = named[0]
    assert f"{name} ({color}) decided: free_roam" in watched.stdout

    def sha(r):
        folder = Path(re.search(r"log: (.+)", r.stdout).group(1).strip())
        assert not (folder / "model_io.jsonl").exists()
        return hashlib.sha256((folder / "events.jsonl").read_bytes()).hexdigest()
    assert sha(plain) == sha(watched)
    assert sha(plain).startswith("c130af056c3e1f41")


class _FakeLog:
    def __init__(self):
        self.seen = []
        self.listeners = []

    def subscribe(self, fn):
        self.listeners.append(fn)
        return lambda: self.listeners.remove(fn)

    def append(self, ev):
        self.seen.append(ev)
        for fn in list(self.listeners):
            fn(ev)
        return ev


def _decision(agent, tick, error=None, fallback=False, retries=0):
    from tip.core.events import Event, Phase
    return Event(seq=1, tick=tick, phase=Phase.FREE_ROAM, type="decision", actor=agent,
                 payload={"agent": agent, "kind": "free_roam", "error": error,
                          "fallback": fallback, "retries": retries})


def test_monitor_warns_after_five_seat_errors_then_every_25(capsys):
    from tip.cli import _monitor
    log = _FakeLog()
    _monitor(log, heartbeat=False)
    err = "seat error: LLMError: connect failed: models.example"
    for i in range(3):  # 3 decisions x 2 calls = 6 failed calls
        log.append(_decision("Red", i, err, fallback=True, retries=1))
    out = capsys.readouterr().err
    assert out.count("warning: Red: ") == 1
    assert "model calls in a row failed" in out and "connect failed" in out
    assert "is the server up?" in out
    for i in range(3, 20):  # 34 more failed calls: one repeat at 30+, not each time
        log.append(_decision("Red", i, err, fallback=True, retries=1))
    assert capsys.readouterr().err.count("warning: Red: ") == 1
    log.append(_decision("Blue", 20, err, fallback=True, retries=1))  # per seat
    assert capsys.readouterr().err.count("warning: Blue: ") == 0  # only 2 calls so far


def test_monitor_parse_errors_and_success_reset(capsys):
    from tip.cli import _monitor
    log = _FakeLog()
    _monitor(log, heartbeat=False)
    for i in range(10):  # parse errors are not seat errors
        log.append(_decision("Red", i, "free roam needs an `action`", fallback=True, retries=1))
    assert capsys.readouterr().err == ""
    err = "seat error: timed out after 120s"
    log.append(_decision("Red", 11, err, fallback=True, retries=1))
    log.append(_decision("Red", 12))  # success resets
    log.append(_decision("Red", 13, err, fallback=True, retries=1))
    log.append(_decision("Red", 14, err, fallback=True, retries=1))
    assert capsys.readouterr().err == ""


def test_monitor_heartbeat_every_25_ticks(capsys):
    from tip.cli import _monitor
    log = _FakeLog()
    _monitor(log, heartbeat=True)
    log.append(_decision("Red", 3))
    log.append(_decision("Red", 25, fallback=True))
    log.append(_decision("Red", 26))
    log.append(_decision("Red", 51))
    lines = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("tick ")]
    assert len(lines) == 2
    assert re.fullmatch(r"tick 25, decisions 2, fallbacks 1, elapsed \d+s", lines[0])
    _monitor(log2 := _FakeLog(), heartbeat=False)
    log2.append(_decision("Red", 60))
    assert "tick " not in capsys.readouterr().err


def test_cli_stderr_hooks_keep_bots_identical(tmp_path):
    def sha(r):
        folder = Path(re.search(r"log: (.+)", r.stdout).group(1).strip())
        return hashlib.sha256((folder / "events.jsonl").read_bytes()).hexdigest()
    plain = _run(tmp_path / "a")
    watched = _run(tmp_path / "b", "--watch")
    long_plain = _run(tmp_path / "c", "--set", "seed=2")  # 25+ ticks: one heartbeat line
    long_watched = _run(tmp_path / "d", "--set", "seed=2", "--watch")
    assert "tick 25" in long_plain.stderr  # heartbeat only without --watch
    assert not any(ln.startswith("tick ") for ln in long_watched.stderr.splitlines())
    assert not any(ln.startswith("tick ") for ln in watched.stderr.splitlines())
    assert sha(plain) == sha(watched)
    assert sha(plain).startswith("c130af056c3e1f41")


# -- tip app (no real server, no real browser) --

def _app_env(tmp_path, monkeypatch):
    import webbrowser
    home = tmp_path / "home"
    monkeypatch.setenv("TIP_HOME", str(home))
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    return home, opened


def test_app_reuses_running_server(tmp_path, monkeypatch):
    import json

    import httpx
    import uvicorn

    import tip.cli
    home, opened = _app_env(tmp_path, monkeypatch)
    home.mkdir()
    (home / "server.json").write_text(json.dumps(
        {"url": "http://127.0.0.1:8765", "token": "LIVE", "pid": 1}), encoding="utf-8")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/api/health":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/api/login-codes" and request.method == "POST":
            return httpx.Response(200, json={"code": "CODE123"})
        return httpx.Response(404, json={"detail": "no"})

    monkeypatch.setattr(tip.cli, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: pytest.fail("started"))
    r = CliRunner().invoke(app, ["app", "--no-browser"])
    assert r.exit_code == 0, r.output
    assert ("POST", "/api/login-codes", "Bearer LIVE") in calls
    assert opened == []
    assert "http://127.0.0.1:8765/login?code=CODE123" in r.stdout

    calls.clear()
    r = CliRunner().invoke(app, ["app"])
    assert r.exit_code == 0, r.output
    assert opened == ["http://127.0.0.1:8765/login?code=CODE123"]
    assert r.stdout.strip() == "Opened Impostor Protocol in your browser."
    assert "LIVE" not in r.output and "CODE123" not in r.output


def _check_served_app(app_obj, port: int, login_url: str | None = None):
    """The app the CLI built guards the Host header for its own port only."""
    from fastapi.testclient import TestClient
    good = TestClient(app_obj, base_url=f"http://127.0.0.1:{port}")
    assert good.get("/api/health").status_code == 200
    assert TestClient(app_obj, base_url=f"http://localhost:{port}").get("/").status_code == 200
    assert TestClient(app_obj).get("/api/health").status_code == 400  # Host: testserver
    if login_url is not None:
        r = good.get(login_url, follow_redirects=False)
        assert r.status_code == 303 and "tip_session" in r.cookies


def test_app_starts_server_when_none_running(tmp_path, monkeypatch):
    import json

    import httpx
    import uvicorn

    import tip.cli
    home, opened = _app_env(tmp_path, monkeypatch)
    home.mkdir()  # a stale server.json: its server is gone
    (home / "server.json").write_text(json.dumps(
        {"url": "http://127.0.0.1:1", "token": "OLD", "pid": -1}), encoding="utf-8")

    def refused(request):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(tip.cli, "TRANSPORT", httpx.MockTransport(refused))
    seen = {}

    def fake_run(self, sockets=None):
        (sock,) = sockets
        seen["port"] = sock.getsockname()[1]
        seen["info"] = json.loads((home / "server.json").read_text(encoding="utf-8"))
        assert len(opened) == 1  # the browser is opened before serving starts
        _check_served_app(self.config.app, seen["port"], opened[0])

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    r = CliRunner().invoke(app, ["app", "--port", "0", "--data", DATA,
                                 "--out", str(tmp_path / "matches")])
    assert r.exit_code == 0, r.output
    port = seen["port"]
    assert seen["info"]["url"] == f"http://127.0.0.1:{port}" and seen["info"]["token"] != "OLD"
    assert opened[0].startswith(f"http://127.0.0.1:{port}/login?code=")
    assert r.stdout.strip() == (f"Impostor Protocol is running at http://127.0.0.1:{port}. "
                                "Close this window to stop it.")
    assert seen["info"]["token"] not in r.output
    assert not (home / "server.json").exists()


def test_server_start_passes_allowed_hosts(tmp_path, monkeypatch):
    import uvicorn
    monkeypatch.setenv("TIP_HOME", str(tmp_path / "home"))
    seen = {}

    def fake_run(self, sockets=None):
        seen["port"] = sockets[0].getsockname()[1]
        _check_served_app(self.config.app, seen["port"])

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    r = CliRunner().invoke(app, ["server", "start", "--port", "0", "--no-ping", "--data", DATA,
                                 "--out", str(tmp_path / "matches")])
    assert r.exit_code == 0, r.output
    assert seen["port"] > 0


def test_server_start_ipv6_loopback_allows_its_own_host(tmp_path, monkeypatch):
    """`--host ::1`: the CLI's own client sends `Host: [::1]:<port>`, which must be served."""
    import socket

    import uvicorn
    from fastapi.testclient import TestClient
    try:
        probe = socket.socket(socket.AF_INET6)
        probe.bind(("::1", 0))
        probe.close()
    except OSError:
        pytest.skip("no IPv6 loopback here")
    monkeypatch.setenv("TIP_HOME", str(tmp_path / "home"))
    seen = {}

    def fake_run(self, sockets=None):
        port = sockets[0].getsockname()[1]
        seen["port"] = port
        client = TestClient(self.config.app, base_url=f"http://[::1]:{port}")
        assert client.get("/api/health").status_code == 200
        r = client.get("/api/health", headers={"Host": f"evil.example:{port}"})
        assert r.status_code == 400
        _check_served_app(self.config.app, port)

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    r = CliRunner().invoke(app, ["server", "start", "--host", "::1", "--port", "0", "--no-ping",
                                 "--data", DATA, "--out", str(tmp_path / "matches")])
    assert r.exit_code == 0, r.output
    assert seen["port"] > 0
