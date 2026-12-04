"""A real `tip server start` subprocess, driven only through the `tip` CLI."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest

from tests.helpers import DATA_DIR

MAX_ANSWERS = 200  # far more than a 3-tick match needs; a loop past it is a bug


_NAME_ANSWER = {"name": "Quill", "backstory": "A traveler.", "secret": "A grudge."}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.slow
def test_server_subprocess_seat_game(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(DATA_DIR, data, ignore=shutil.ignore_patterns("__pycache__"))
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "TIP_HOME": str(tmp_path / "home"), "PYTHONIOENCODING": "utf-8"}
    for k in ("TIP_SERVER", "TIP_TOKEN"):
        env.pop(k, None)

    server_log = tmp_path / "server.log"

    def server_output() -> str:
        return server_log.read_text(encoding="utf-8", errors="replace")

    def tip(*args, check=True, timeout=60):
        r = subprocess.run([sys.executable, "-m", "tip", *args], env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=timeout)
        if check:
            assert r.returncode == 0, (args, r.stdout, r.stderr, server_output())
        return r

    with server_log.open("w", encoding="utf-8") as log_file:
        server = subprocess.Popen(
            [sys.executable, "-m", "tip", "server", "start", "--port", str(port), "--no-ping",
             "--data", str(data), "--out", str(tmp_path / "matches")],
            env=env, stdout=log_file, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 30
            while True:
                assert server.poll() is None, ("server exited early", server_output())
                if tip("match", "list", check=False).returncode == 0:
                    break
                assert time.monotonic() < deadline, ("server did not come up", server_output())
                time.sleep(0.3)
            out = tip("match", "create", "claude-seat-classic", "--set", "run_mode=autopilot",
                      "--set", "seed=1", "--set", "rules.max_ticks=3").stdout
            mid = out.split()[1]
            token = tip("seat", "join", mid, "Orange").stdout.split("Token: ")[1].split()[0]
            tip("match", "start", mid)
            answered = 0
            for _ in range(MAX_ANSWERS):
                w = tip("seat", "wait", "--server", url, "--token", token, "--json", check=False)
                if w.returncode == 3:
                    break
                assert w.returncode == 0, (w.stdout, w.stderr, server_output())
                req = json.loads(w.stdout)
                kind = req["kind"]
                resp = ({"action": {"type": "wait", "args": {"ticks": 1}}} if kind == "free_roam"
                        else {"vote": "skip"} if kind == "vote"
                        else _NAME_ANSWER if kind == "name" else {"speech": ""})
                a = tip("seat", "act", "--server", url, "--token", token, "--json",
                        json.dumps(resp), "--request-id", str(req["request_id"]))
                assert a.stdout.strip() == "accepted", (a.stdout, a.stderr, server_output())
                answered += 1
            else:
                raise AssertionError(f"no end after {MAX_ANSWERS} answers", server_output())
            assert answered > 0
            assert "ended" in tip("match", "status", mid).stdout
            assert json.loads((tmp_path / "home" / "server.json").read_text())["url"] == url
        finally:
            server.kill()
            server.wait(timeout=10)
