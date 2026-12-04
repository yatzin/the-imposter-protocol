"""Quick replies and free messages through the real MatchRunner (scripted seats)."""
import asyncio

from tests.helpers import COLORS, DATA_DIR, make_config
from tip.agents.seats import ScriptedSeat
from tip.core.log import MatchLog
from tip.runner.match import MatchRunner

WAIT = {"action": {"type": "wait", "args": {"ticks": 1}}}


def _runner(tmp_path, answers, seed=11, **rules):
    """All seats scripted; `answers(req)` gives each seat's answer."""
    seats = [{"color": c, "adapter": "scripted"} for c in COLORS]
    cfg = make_config(seed, seats=seats,
                      rules={"self_naming": False, "introductions": False, "backstories": False,
                             "max_ticks": 4, **rules})
    seat_objs = {c: ScriptedSeat(lambda req: answers(req)) for c in COLORS}
    return MatchRunner(cfg, seat_objs, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)


def _together(runner):
    """Put everyone in one room before the match starts (test-only state edit)."""
    for a in runner.state.agents.values():
        a.room = "Mess Hall"


def _run(runner, ticks=1):
    async def go():
        runner._log_applying(runner.engine.setup())
        _together(runner)
        for _ in range(ticks):
            await runner._free_roam_tick()
    asyncio.run(go())


def test_quick_reply_flow(tmp_path):
    seen = {"asked": [], "kinds": []}

    def answers(req):
        seen["kinds"].append((req.agent_id, req.kind, req.reason))
        if req.kind == "quick_reply":
            return {"say": {"to": "Red", "text": "right here"},
                    "action": {"type": "move", "args": {"to": "Cargo Bay"}}}
        if req.agent_id == "Red" and req.observation.tick == 0:
            return {**WAIT, "say": {"to": "Blue", "text": "hi Blue"}}
        return WAIT

    runner = _runner(tmp_path, answers)
    _run(runner, ticks=2)
    log = runner.log.events()
    said = [e for e in log if e.type == "said" and e.actor is not None]
    assert [(e.payload["from"], e.payload["quick"], e.tick) for e in said] == [
        ("Red", False, 0), ("Blue", True, 0)]  # the reply is in the same tick
    assert [k for k in seen["kinds"] if k[1] == "quick_reply"] == [("Blue", "quick_reply", "spoken_to")]
    # Blue moves at the next tick and is not asked again for being addressed
    assert runner.state.agents["Blue"].room == "Cargo Bay"
    tick1_blue = [k for k in seen["kinds"] if k[0] == "Blue" and k[1] == "free_roam"]
    assert len(tick1_blue) == 1  # only the first tick's free-roam decision
    assert runner.log.replay() == runner.state


def test_quick_reply_without_action_does_not_ask_again(tmp_path):
    kinds = []

    def answers(req):
        kinds.append((req.agent_id, req.kind, req.reason, req.observation.tick))
        if req.kind == "quick_reply":
            return {"say": {"text": "ok"}}
        if req.agent_id == "Red" and req.observation.tick == 0:
            return {**WAIT, "say": {"to": "Blue", "text": "hi"}}
        return {"action": {"type": "wait", "args": {"ticks": 5}}}  # a long wait: only being addressed wakes Blue

    runner = _runner(tmp_path, answers)
    _run(runner, ticks=2)
    blue_t1 = [k for k in kinds if k[0] == "Blue" and k[3] == 1 and k[1] == "free_roam"]
    assert not any(k[2] == "addressed" for k in blue_t1)
    reply = next(e for e in runner.log.events() if e.type == "said" and e.payload["quick"]
                 and e.actor == "Blue")
    assert reply.payload["to"] is None  # no `to`: said to the room, so nobody is woken


def test_quick_replies_off_asks_nobody(tmp_path):
    kinds = []

    def answers(req):
        kinds.append(req.kind)
        if req.agent_id == "Red" and req.observation.tick == 0:
            return {**WAIT, "say": {"to": "Blue", "text": "hi"}}
        return WAIT

    runner = _runner(tmp_path, answers, quick_replies=False)
    _run(runner)
    assert "quick_reply" not in kinds


def test_failed_quick_reply_keeps_the_addressed_wake_up(tmp_path):
    kinds = []

    def answers(req):
        kinds.append((req.agent_id, req.kind, req.reason, req.observation.tick))
        if req.kind == "quick_reply":
            raise RuntimeError("seat is down")  # an error: logged as a fallback
        if req.agent_id == "Red" and req.observation.tick == 0:
            return {**WAIT, "say": {"to": "Blue", "text": "hi"}}
        return {"action": {"type": "wait", "args": {"ticks": 3}}}

    runner = _runner(tmp_path, answers)
    _run(runner, ticks=2)
    blue_t1 = [k for k in kinds if k[0] == "Blue" and k[3] == 1 and k[1] == "free_roam"]
    assert [k[2] for k in blue_t1] == ["addressed"]


def test_ejected_player_stays_marked_out_in_later_requests(tmp_path):
    """The roster must keep showing a player as out after the ejection was already shown once."""
    from tests.runner.test_naming_round import _scripted_runner
    from tip.core.events import NewEvent
    from tests.helpers import engine_with
    runner = _scripted_runner(tmp_path)
    runner.engine, runner.state = engine_with()
    s = runner.state
    ev = NewEvent(tick=s.tick, phase=s.phase, type="ejected", payload={"who": "Blue"}, public=True)
    runner.log.append(ev)
    first = runner._prepare("Red", "free_roam", "turn")
    assert first.req.observation.self_view.known_out == {"Blue": "ejected"}
    later = runner._prepare("Red", "free_roam", "turn")  # the ejection is no longer "unseen"
    assert later.req.observation.self_view.known_out == {"Blue": "ejected"}
