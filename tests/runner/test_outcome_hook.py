import asyncio

from tests.helpers import COLORS, DATA_DIR, make_config
from tip.agents.seats import ScriptedSeat
from tip.core.log import MatchLog
from tip.runner.match import MatchRunner, build_seats

VALID = {"action": {"type": "wait", "args": {"ticks": 1}}}


class RecordingSeat(ScriptedSeat):
    def __init__(self, responses, **kw):
        super().__init__(responses, **kw)
        self.outcomes = []

    def on_outcome(self, req, status, error):
        self.outcomes.append((status, error))


def _runner(tmp_path, red):
    cfg = make_config(5, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      rules={"max_concurrent_decisions": 1})
    seats = build_seats(cfg)
    seats["Red"] = red
    return MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)


def _first_decision(runner, agent="Red"):
    runner._log_applying(runner.engine.setup())
    try:
        return asyncio.run(runner._decide_many(
            [(agent, "free_roam", "no_intent")], asyncio.Semaphore(1)))
    finally:
        runner.log.close()


def test_on_outcome_statuses(tmp_path):
    red = RecordingSeat(["garbage", VALID])
    _first_decision(_runner(tmp_path / "a", red))
    assert [s for s, _ in red.outcomes] == ["retry", "accepted"]
    assert red.outcomes[0][1] and red.outcomes[1][1] is None

    red = RecordingSeat(["x", "y"])
    _first_decision(_runner(tmp_path / "b", red))
    assert [s for s, _ in red.outcomes] == ["retry", "fallback"]
    assert all(err for _, err in red.outcomes)

    red = RecordingSeat([VALID])
    _first_decision(_runner(tmp_path / "c", red))
    assert red.outcomes == [("accepted", None)]


def test_on_outcome_exception_swallowed(tmp_path):
    class Boom(ScriptedSeat):
        def on_outcome(self, req, status, error):
            raise RuntimeError("hook")

    out = _first_decision(_runner(tmp_path, Boom([VALID])))
    assert out[0][1].action is not None


def test_external_seat_skips_semaphore(tmp_path):
    release = asyncio.Event()
    order = []

    class Ext(ScriptedSeat):
        external = True

        async def decide(self, req):
            order.append("ext_start")
            await release.wait()
            return VALID

    class Bot(ScriptedSeat):
        async def decide(self, req):
            order.append("bot")
            release.set()  # only after the bot ran: proves the bot got the slot
            return VALID

    cfg = make_config(5, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      rules={"max_concurrent_decisions": 1})
    seats = build_seats(cfg)
    seats["Red"], seats["Blue"] = Ext([]), Bot([])
    runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)
    runner._log_applying(runner.engine.setup())

    async def go():
        sem = asyncio.Semaphore(1)
        return await asyncio.wait_for(runner._decide_many(
            [("Red", "free_roam", "no_intent"), ("Blue", "free_roam", "no_intent")], sem), 5)

    try:
        asyncio.run(go())
    finally:
        runner.log.close()
    assert order[:2] == ["ext_start", "bot"]
