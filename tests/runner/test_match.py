import asyncio

import pytest

from tip.core.log import MatchLog
from tip.core.state import fold
from tip.runner.controller import RunController
from tip.runner.match import MatchRunner, build_seats

from tests.helpers import COLORS, DATA_DIR, make_config
from tests.runner.helpers import play_random_match, random_runner, run_random_match


def test_full_random_match_completes_and_replays(tmp_path):
    outcome, runner = play_random_match(seed=1, tmp=tmp_path)
    assert outcome.winner in {"crew", "impostors", "timeout"}
    assert runner.log.replay() == runner.state  # fold(log) equals the runner's final state


def test_same_seed_same_log(tmp_path):
    _, a = run_random_match(seed=5, tmp=tmp_path / "a")
    _, b = run_random_match(seed=5, tmp=tmp_path / "b")
    assert (a.path / "events.jsonl").read_bytes() == (b.path / "events.jsonl").read_bytes()


def test_log_folder_config_and_load_round_trip(tmp_path):
    outcome, log = run_random_match(seed=2, tmp=tmp_path)
    stamp, clock, seed = log.path.name.split("-")
    assert log.path.parent == tmp_path and seed == "2" and len(stamp) == 8 and len(clock) == 6
    assert (log.path / "config.yaml").exists()
    loaded = MatchLog.load(log.path)
    assert loaded.events() == log.events()
    assert [e.seq for e in loaded.events()] == list(range(1, len(log.events()) + 1))
    assert loaded.replay().outcome == outcome
    assert loaded.cfg == log.cfg
    mid = len(log.events()) // 2
    assert loaded.replay(upto_seq=mid) == fold(log.events()[:mid])


def test_same_second_same_seed_gets_a_new_folder(tmp_path):
    cfg = make_config(3)
    a, b = MatchLog.create(tmp_path, cfg), MatchLog.create(tmp_path, cfg)
    assert a.path != b.path


def test_decisions_logged_in_tick_order(tmp_path):
    _, runner = play_random_match(seed=3, tmp=tmp_path)
    evs = runner.log.events()
    batch, start = [], 0
    for i, e in enumerate(evs):
        if e.type == "decision" and e.payload["kind"] == "free_roam":
            if not batch:
                start = i
            batch.append(e.actor)
        elif batch:
            order = runner.engine.tick_order(fold(evs[:start]))
            assert batch == [a for a in order if a in batch]
            batch = []


def test_step_mode_waits_for_release(tmp_path):
    async def scenario():
        ctl = RunController("step")
        runner = random_runner(1, tmp_path, controller=ctl)
        task = asyncio.create_task(runner.run())

        async def spin():
            for _ in range(200):
                await asyncio.sleep(0)

        def checkpoints():
            return sum(e.type in ("agent_named", "tick_ended", "turn_taken", "vote_cast")
                       or e.type == "decision" and e.payload["kind"] == "introduce"
                       for e in runner.log.events())

        await spin()
        assert not task.done() and checkpoints() == 1  # blocked at the first checkpoint
        await spin()
        assert checkpoints() == 1
        ctl.release()
        await spin()
        assert checkpoints() == 2
        ctl.release(2)
        await spin()
        assert checkpoints() == 4
        ctl.pause()
        ctl.release(5)
        await spin()
        assert checkpoints() == 4  # paused: released credits wait
        ctl.resume()
        await spin()
        assert checkpoints() == 9
        ctl.set_mode("autopilot")  # wakes the blocked checkpoint; no release needed
        return await task

    assert asyncio.run(scenario()) is not None


def test_set_mode_autopilot_wakes_blocked_checkpoint():
    async def scenario():
        ctl = RunController("step")
        waiter = asyncio.create_task(ctl.checkpoint("tick"))
        for _ in range(10):
            await asyncio.sleep(0)
        assert not waiter.done()
        ctl.set_mode("autopilot")
        await asyncio.wait_for(waiter, 1)

    asyncio.run(scenario())


def test_autopilot_checkpoint_returns():
    asyncio.run(RunController("autopilot").checkpoint("tick"))


def test_unknown_adapter_fails_before_match():
    cfg = make_config(1, seats=[{"color": c, "adapter": "nope" if c == "Red" else "random"}
                                for c in COLORS])
    with pytest.raises(ValueError, match="Red.*'nope'"):
        build_seats(cfg)


def test_seats_get_independent_seeded_rngs():
    cfg = make_config(1)
    a, b = build_seats(cfg), build_seats(cfg)
    assert a["Red"].rng.random() == b["Red"].rng.random()
    assert a["Blue"].rng.random() != a["Red"].rng.random()


def test_garbage_seat_retries_once_then_falls_back(tmp_path):
    cfg = make_config(4, rules={"max_ticks": 12})
    seats = build_seats(cfg)
    errors = []

    class Garbage:
        async def decide(self, req):
            errors.append(req.error)
            return "not json"

    seats["Red"] = Garbage()
    runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)
    assert asyncio.run(runner.run()) is not None
    red = [e for e in runner.log.events() if e.type == "decision" and e.actor == "Red"]
    assert red and all(e.payload["retries"] == 1 and e.payload["fallback"] for e in red)
    assert errors[0] is None and errors[1] is not None  # the retry carries the error
    assert all(e.payload["error"] for e in red)
    free = [e for e in red if e.payload["kind"] == "free_roam"]
    assert free and all(e.payload["parsed"]["action"]["type"] == "wait" for e in free)


def test_seat_exception_does_not_crash(tmp_path):
    cfg = make_config(4, rules={"max_ticks": 6})
    seats = build_seats(cfg)

    class Boom:
        def __init__(self, msg):
            self.msg = msg

        async def decide(self, req):
            raise RuntimeError(self.msg)

    seats["Blue"] = Boom("seat down")
    seats["Green"] = Boom("x" * 1000)
    runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)
    assert asyncio.run(runner.run()) is not None
    blue = [e for e in runner.log.events() if e.type == "decision" and e.actor == "Blue"]
    assert blue and all(e.payload["fallback"] for e in blue)
    assert all(e.payload["error"] == "seat error: RuntimeError: seat down" for e in blue)
    green = [e for e in runner.log.events() if e.type == "decision" and e.actor == "Green"]
    assert green and all(e.payload["error"] == "seat error: RuntimeError: " + "x" * 200
                         for e in green)


def test_missing_seat_rejected(tmp_path):
    cfg = make_config(1)
    seats = build_seats(cfg)
    del seats["White"]
    with pytest.raises(ValueError, match="White"):
        MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)



def test_concurrent_decisions_keep_the_log_identical(tmp_path):
    """Decisions requested concurrently and finishing out of order are logged in tick order."""
    class Slow:
        """Wraps a seat; yields `delay` times first so answers finish out of request order."""
        def __init__(self, inner, delay):
            self.inner, self.delay = inner, delay

        async def decide(self, req):
            for _ in range(self.delay):
                await asyncio.sleep(0)
            return await self.inner.decide(req)

    def events(limit, slow):
        cfg = make_config(6, rules={"max_concurrent_decisions": limit})
        seats = build_seats(cfg)
        if slow:
            seats = {c: Slow(s, 8 - i) for i, (c, s) in enumerate(seats.items())}
        runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path / str(limit), cfg),
                             data_dir=DATA_DIR)
        asyncio.run(runner.run())
        # match_started carries the config hash, which differs with the limit
        return [e for e in runner.log.events() if e.type != "match_started"]

    assert events(1, slow=False) == events(8, slow=True)


def test_match_id_is_opaque_and_never_logged(tmp_path):
    """The seed must not reach seats: match_id is a per-runner random hex, not the folder name."""
    import re
    cfg = make_config(77, rules={"max_ticks": 3})
    seen = []
    seats = build_seats(cfg)
    inner = seats["Red"]

    class Spy:
        async def decide(self, req):
            seen.append(req.match_id)
            return await inner.decide(req)

    seats["Red"] = Spy()
    runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)
    asyncio.run(runner.run())
    assert seen and set(seen) == {runner.match_id}
    assert re.fullmatch(r"[0-9a-f]{32}", runner.match_id)
    assert runner.match_id != runner.log.path.name and runner.log.path.name.endswith("-77")
    assert runner.match_id not in (runner.log.path / "events.jsonl").read_text(encoding="utf-8")
    other = random_runner(77, tmp_path / "b")
    assert other.match_id != runner.match_id
