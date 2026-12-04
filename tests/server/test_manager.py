"""MatchManager: plain asyncio match lifecycle (no HTTP)."""
import asyncio
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from tests.helpers import COLORS, DATA_DIR
from tip.cli import app
from tip.runner.setup import SetupError
from tip.server.manager import Busy, MatchManager, NotRunnable

BOTS = DATA_DIR / "matches" / "defaults" / "bots-classic.yaml"
STEP = 10
WAIT = json.dumps({"action": {"type": "wait", "args": {"ticks": 1}}})


def _doc(adapters=None, **top):
    doc = yaml.safe_load(BOTS.read_text(encoding="utf-8"))
    doc.update(top)
    for color, adapter in (adapters or {}).items():
        doc["seats"][COLORS.index(color)]["adapter"] = adapter
    return doc


def _mgr(tmp_path, **kw):
    return MatchManager(DATA_DIR, tmp_path / "matches", ping=False, **kw)


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, 60))


async def _until(cond, what="condition"):
    for _ in range(int(STEP / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


async def _finish(h):
    await _until(lambda: h.state not in ("created", "running", "paused"), "match end")


def _count_checkpoints(h):
    passed = []
    orig = h.controller.checkpoint

    async def counted(kind):
        await orig(kind)
        passed.append(kind)

    h.controller.checkpoint = counted
    return passed


def test_create_start_runs_to_end(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(BOTS)
        assert h.state == "created" and h.id == h.log.path.name
        m.start(h.id)
        await _finish(h)
        assert h.state == "ended" and h.outcome is not None and h.outcome.winner
        st = h.status()
        assert st["winner"] == h.outcome.winner and st["reason"] == h.outcome.reason
        return h
    h = _run(main())
    offline = tmp_path / "offline"
    r = CliRunner().invoke(app, ["match", "run", str(BOTS), "--out", str(offline), "--data",
                                 str(DATA_DIR)])
    assert r.exit_code == 0, r.output
    folder = next(offline.iterdir())
    assert (folder / "events.jsonl").read_text(encoding="utf-8") == \
        (h.log.path / "events.jsonl").read_text(encoding="utf-8")


def test_create_from_dict_and_overrides(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(), {"seed": 9, "rules.max_ticks": 3})
        assert h.cfg.seed == 9 and h.cfg.rules.max_ticks == 3
    _run(main())


def test_create_bad_map_raises_setup_error(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        with pytest.raises(SetupError):
            await m.create(_doc(map="maps/nope.yaml"))
    _run(main())
    root = tmp_path / "matches"
    assert not root.exists() or not list(root.iterdir())


def test_step_mode_pacing(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(run_mode="step"))
        passed = _count_checkpoints(h)
        m.start(h.id)
        await asyncio.sleep(0.3)
        assert passed == [] and h.state == "running"
        m.step(h.id, 3)
        await _until(lambda: len(passed) == 3, "3 checkpoints")
        await asyncio.sleep(0.3)
        assert len(passed) == 3  # holds
        await m.stop(h.id)
    _run(main())


def test_step_switches_autopilot_to_step(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc())
        h.controller.pause()  # hold it at its first checkpoint, still in autopilot
        passed = _count_checkpoints(h)
        m.start(h.id)
        await asyncio.sleep(0.2)
        assert h.controller.mode == "autopilot" and passed == []
        m.resume(h.id)
        m.step(h.id, 2)
        assert h.controller.mode == "step"
        await _until(lambda: len(passed) >= 2, "2 checkpoints")
        await asyncio.sleep(0.3)
        assert len(passed) <= 3  # the first may pass in autopilot before the switch lands
        n = len(passed)
        await asyncio.sleep(0.3)
        assert len(passed) == n  # holds
        await m.stop(h.id)
    _run(main())


def test_step_validates_range_and_state(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(run_mode="step"))
        with pytest.raises(NotRunnable):
            m.step(h.id, 1)
        with pytest.raises(NotRunnable):
            m.pause(h.id)
        m.start(h.id)
        for bad in (0, 1001):
            with pytest.raises(ValueError):
                m.step(h.id, bad)
        await m.stop(h.id)
    _run(main())


def test_pause_resume(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(run_mode="step"))
        passed = _count_checkpoints(h)
        m.start(h.id)
        m.step(h.id, 100)
        await _until(lambda: len(passed) >= 1, "first checkpoint")
        m.pause(h.id)
        assert h.state == "paused" and h.status()["state"] == "paused"
        await asyncio.sleep(0.1)
        n = len(passed)
        await asyncio.sleep(0.3)
        assert len(passed) == n
        m.resume(h.id)
        assert h.state == "running"
        await _until(lambda: len(passed) > n + 1, "progress after resume")
        await m.stop(h.id)
    _run(main())


def test_set_mode(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(run_mode="step"))
        m.start(h.id)
        m.set_mode(h.id, "autopilot")
        await _finish(h)
        assert h.state == "ended"
    _run(main())


def test_max_running(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        a = await m.create(_doc(run_mode="step"))
        b = await m.create(_doc(seed=2))
        m.start(a.id)
        with pytest.raises(Busy, match=r"^Another game is already running\. Stop it or wait "
                                        r"for it to finish first\.$"):
            m.start(b.id)
        with pytest.raises(NotRunnable):
            m.start(a.id)
        m.set_mode(a.id, "autopilot")
        await _finish(a)
        m.start(b.id)
        await _finish(b)
        assert b.state == "ended"
    _run(main())


def test_stop_while_seat_waits(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))
        seat = h.seats["Orange"]
        m.start(h.id)
        assert await seat.wait_pending(STEP) is not None
        assert h.status()["seats"][COLORS.index("Orange")]["waiting"] is True
        await m.stop(h.id)
        assert h.state == "stopped"
        assert seat.closed_reason == "stopped"
        assert await seat.wait_pending(1) is None
        await m.stop(h.id)  # idempotent
        assert h.state == "stopped"
        moved = h.log.path.with_name(h.log.path.name + "-moved")
        h.log.path.rename(moved)  # log file handle closed: rename works on Windows
        assert moved.exists()
    _run(main())


def test_end_closes_external_seats(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}, rules={"max_ticks": 1}))
        seat = h.seats["Orange"]
        m.start(h.id)
        while h.state == "running":
            if await seat.wait_pending(0.05) is not None:
                try:
                    await seat.submit(WAIT)
                except Exception:  # noqa: BLE001  (a race with the end of the match)
                    pass
        assert h.state == "ended" and seat.closed_reason == "ended"
    _run(main())


def test_failed_match_records_error(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc())

        def boom(*a, **k):
            raise RuntimeError("boom")
        h.runner.engine.resolve_tick = boom
        m.start(h.id)
        await _finish(h)
        assert h.state == "failed" and "boom" in h.error
        assert "boom" in h.status()["error"]
    _run(main())


def test_failed_match_closes_external_seats(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))

        def boom(*a, **k):
            raise RuntimeError("boom")
        h.runner.engine.setup = boom
        m.start(h.id)
        await _finish(h)
        assert h.state == "failed" and h.seats["Orange"].closed_reason == "failed"
    _run(main())


def test_list_includes_archived(tmp_path):
    root = tmp_path / "matches"
    (root / "20200101-000000-1").mkdir(parents=True)
    (root / "20210101-000000-1").mkdir()
    (root / "notamatch").mkdir()

    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc())
        rows = m.list()
        assert rows[0]["id"] == h.id and rows[0]["state"] == "created"
        ids = [r["id"] for r in rows]
        assert ids[1:] == ["20210101-000000-1", "20200101-000000-1"]
        assert rows[1] == {"id": "20210101-000000-1", "state": "archived", "unreadable": True}
        assert "notamatch" not in ids
    _run(main())


def test_get_archived_and_bad_id(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(rules={"max_ticks": 2}))
        m.start(h.id)
        await _finish(h)
        m2 = _mgr(tmp_path)  # a fresh manager sees it as an archived folder
        a = m2.get(h.id)
        assert a.state == "archived" and a.runner is None
        assert len(m2.events(h.id)) == len(h.log.events())
        assert a.status()["state"] == "archived"
        for bad in ("../x", "20261129-000000-1/../..", "nope", "20261129-000000-1\\..", "",
                    h.id + "\n"):
            with pytest.raises(KeyError):
                m2.get(bad)
        with pytest.raises(KeyError):
            m2.get("20991231-235959-5")
    _run(main())


def test_join_rotates_token(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))
        t1 = m.join(h.id, "Orange")
        assert m.seat_for(t1) == (h, "Orange")
        assert h.status()["seats"][COLORS.index("Orange")]["joined"] is True
        t2 = m.join(h.id, "Orange")
        assert t2 != t1 and m.seat_for(t1) is None and m.seat_for(t2) == (h, "Orange")
        assert h.seat_tokens == {t2: "Orange"}
        assert m.seat_for("garbage") is None
    _run(main())


def test_join_bot_seat_rejected(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))
        with pytest.raises(ValueError):
            m.join(h.id, "Red")
        with pytest.raises(ValueError):
            m.join(h.id, "Magenta")
    _run(main())


def test_events_filter_agent_and_type(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc())
        m.start(h.id)
        await _finish(h)
        allev = m.events(h.id)
        assert len(allev) == len(h.log.events()) > 10
        assert m.events(h.id, since=5) == allev[5:]
        decisions = m.events(h.id, type="decision")
        assert decisions and all(e.type == "decision" for e in decisions)
        mine = m.events(h.id, agent="Red")
        assert mine and len(mine) < len(allev)
        assert all(e.public or "Red" in e.visible_to for e in mine)
        assert any(e not in mine for e in allev)
    _run(main())


def test_status_hides_roles_while_running(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc(run_mode="step"))
        m.start(h.id)
        m.step(h.id, 2)
        await asyncio.sleep(0.3)
        text = json.dumps(h.status())
        assert "impostor" not in text and "crew" not in text
        assert h.status()["state"] == "running"
        await m.stop(h.id)
    _run(main())


def test_subscribe_passes_through(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc())
        got = []
        unsub = m.subscribe(h.id, got.append)
        m.start(h.id)
        await _finish(h)
        assert len(got) == len(h.log.events())
        unsub()
    _run(main())


def test_auth_helpers(tmp_path, monkeypatch):
    from tip.server import auth
    monkeypatch.setenv("TIP_HOME", str(tmp_path / "home"))
    assert auth.tip_home() == tmp_path / "home"
    assert auth.read_server_info() is None
    a, b = auth.new_token(), auth.new_token()
    assert a != b and len(a) >= 32
    p = auth.write_server_info("http://127.0.0.1:1234", a)
    assert p == tmp_path / "home" / "server.json"
    info = auth.read_server_info()
    assert info["url"] == "http://127.0.0.1:1234" and info["token"] == a and info["pid"]
    monkeypatch.delenv("TIP_HOME")
    assert auth.tip_home() == Path.home() / ".tip"


def test_stop_immediately_after_start(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))
        b = await m.create(_doc(seed=2))
        m.start(h.id)
        await m.stop(h.id)  # before the task ever stepped
        assert h.state == "stopped" and h.seats["Orange"].closed_reason == "stopped"
        m.start(b.id)  # not wedged by max_running
        await m.stop(b.id)
    _run(main())


def test_close_failure_still_closes_seats_and_records_error(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))

        def bad():
            raise OSError("flush failed")
        h.log.close = bad
        m.start(h.id)
        await m.stop(h.id)
        assert h.state == "stopped" and h.seats["Orange"].closed_reason == "stopped"
        assert "flush failed" in h.error
    _run(main())


class Weird(BaseException):
    pass


def test_base_exception_fails_match(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))

        def boom(*a, **k):
            raise Weird()  # asyncio itself re-raises KeyboardInterrupt, so use a plain one
        h.runner.engine.setup = boom
        m.start(h.id)
        await _until(lambda: h.state != "running", "terminal state")
        await asyncio.gather(h.task, return_exceptions=True)  # retrieve the stored exception
        assert h.state == "failed" and h.seats["Orange"].closed_reason == "failed"
    _run(main())


def test_create_bad_yaml_file_raises_setup_error(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("seats: [unclosed\n  - {", encoding="utf-8")

    async def main():
        m = _mgr(tmp_path)
        with pytest.raises(SetupError):
            await m.create(bad)
    _run(main())


@pytest.mark.parametrize("config", [123, ["a"], None, 1.5])
def test_create_wrong_config_type_raises_setup_error(tmp_path, config):
    async def main():
        m = _mgr(tmp_path)
        with pytest.raises(SetupError):
            await m.create(config)
    _run(main())


def test_join_terminal_match_not_runnable(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}, rules={"max_ticks": 1}))
        m.start(h.id)
        await m.stop(h.id)
        assert h.state == "stopped"
        with pytest.raises(NotRunnable):
            m.join(h.id, "Orange")
        h2 = await m.create(_doc())
        m.start(h2.id)
        await _finish(h2)
        assert h2.state == "ended"
        with pytest.raises(NotRunnable):
            m.join(h2.id, "Orange")
    _run(main())


def test_close_keeps_seat_tokens(tmp_path):
    async def main():
        m = _mgr(tmp_path)
        h = await m.create(_doc({"Orange": "cli"}))
        token = m.join(h.id, "Orange")
        assert m.seat_for(token) == (h, "Orange")
        m.start(h.id)
        await m.stop(h.id)
        assert m.seat_for(token) == (h, "Orange")  # wait still returns the terminal state
    _run(main())
