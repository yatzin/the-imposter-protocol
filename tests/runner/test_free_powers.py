"""Free-use powers through the real MatchRunner (scripted seats): a free use does not take the
player's action, Overclock asks for a second action, and the free-use guard."""
import asyncio

from tests.helpers import COLORS, DATA_DIR, make_config
from tip.agents.seats import ScriptedSeat
from tip.core.log import MatchLog
from tip.runner.match import MatchRunner

WAIT = {"action": {"type": "wait", "args": {"ticks": 1}}}


def _runner(tmp_path, answers, seed=11, **rules):
    seats = [{"color": c, "adapter": "scripted"} for c in COLORS]
    cfg = make_config(seed, seats=seats,
                      rules={"self_naming": False, "introductions": False, "backstories": False,
                             "max_ticks": 4, **rules})
    seat_objs = {c: ScriptedSeat(lambda req: answers(req)) for c in COLORS}
    return MatchRunner(cfg, seat_objs, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)


def _run(runner, powers, ticks=1, edit=None):
    async def go():
        runner._log_applying(runner.engine.setup())
        for a in runner.state.agents.values():  # test-only state edits
            a.room = "Mess Hall"
        runner.state.agents["Red"].powers = list(powers)
        if edit is not None:
            edit(runner.state)
        for _ in range(ticks):
            await runner._free_roam_tick()
    asyncio.run(go())


def _two_hops(runner, room="Mess Hall"):
    for far in runner.engine.map.rooms:
        path = runner.engine.map.shortest_path(room, far)
        if path is not None and len(path) == 2:
            return far, path
    raise AssertionError("no room two hops away")


def test_free_use_keeps_the_action_in_the_same_tick(tmp_path):
    asked = []
    target = "Cargo Bay"

    def answers(req):
        if req.agent_id == "Red":
            asked.append((req.reason, req.observation.tick))
            if req.reason == "free_power_used":
                return {"action": {"type": "move", "args": {"to": target}}}
            if req.observation.tick == 0:
                return {"action": {"type": "dossier", "args": {"target": "Blue"}}}
        return WAIT

    runner = _runner(tmp_path, answers)
    _run(runner, ["dossier"])
    log = runner.log.events()
    result = next(e for e in log if e.type == "dossier_result")
    assert result.tick == 0 and result.visible_to == ("Red",)
    moved = [e for e in log if e.type == "moved" and e.actor == "Red"]
    assert len(moved) == 1 and moved[0].tick == 0
    assert asked[:2] == [(asked[0][0], 0), ("free_power_used", 0)]
    assert runner.state.agents["Red"].powers == []
    assert runner.log.replay() == runner.state


def test_free_answer_says_once_with_the_main_call(tmp_path):
    def answers(req):
        if req.agent_id == "Red" and req.observation.tick == 0:
            if req.reason == "free_power_used":
                return {**WAIT, "say": {"text": "second message"}}
            return {"action": {"type": "dossier", "args": {"target": "Blue"}},
                    "say": {"text": "first message"}}
        return WAIT

    runner = _runner(tmp_path, answers)
    _run(runner, ["dossier"])
    said = [e for e in runner.log.events() if e.type == "said" and e.actor == "Red"]
    assert [e.payload["text"] for e in said] == ["first message"]
    assert said[0].tick == 0


def test_overclock_asks_for_a_second_action(tmp_path):
    reasons = []

    def answers(req):
        if req.agent_id == "Red" and req.observation.tick == 0:
            reasons.append(req.reason)
            if req.reason in ("free_power_used", "second_action"):
                return {"action": {"type": "move", "args": {"to": far}}}
            return {"action": {"type": "overclock", "args": {}}}
        return WAIT

    runner = _runner(tmp_path, answers)
    far, path = _two_hops(runner)
    _run(runner, ["overclock"])
    assert reasons[1:] == ["free_power_used", "second_action"]
    moved = [e.payload for e in runner.log.events() if e.type == "moved" and e.actor == "Red"]
    assert moved == [{"from": "Mess Hall", "to": path[0]}, {"from": path[0], "to": far}]
    assert runner.state.agents["Red"].room == far
    assert runner.log.replay() == runner.state


def test_runner_free_guard_stops_after_three(tmp_path):
    frees = iter([{"type": "dossier", "args": {"target": "Blue"}},
                  {"type": "omniscient_window", "args": {}},
                  {"type": "proof_of_presence", "args": {}},
                  {"type": "overclock", "args": {}}])
    reasons = []

    def answers(req):
        if req.agent_id == "Red" and req.observation.tick == 0:
            reasons.append(req.reason)
            nxt = next(frees, None)
            return {"action": nxt} if nxt else WAIT
        return WAIT

    runner = _runner(tmp_path, answers)
    _run(runner, ["dossier", "omniscient_window", "proof_of_presence", "overclock"])
    assert runner.state.agents["Red"].powers == ["overclock"]  # the fourth was refused
    used = [e for e in runner.log.events() if e.type == "power_used" and e.actor == "Red"]
    assert len(used) == 3


def test_quick_reply_offers_no_free_actions(tmp_path):
    offered = {}

    def answers(req):
        if req.kind == "quick_reply":
            offered[req.agent_id] = [o.type for o in req.allowed_actions]
            return {"say": {"text": "ok"}}
        if req.agent_id == "Blue" and req.observation.tick == 0:
            return {**WAIT, "say": {"to": "Red", "text": "hi Red"}}
        return WAIT

    runner = _runner(tmp_path, answers)
    _run(runner, ["dossier"])
    assert "dossier" not in offered["Red"] and "move" in offered["Red"]


def _overclock_script(first, second):
    """Red: overclock, then `first`, then (asked on the state after the first pass) `second`."""
    seen = {}

    def answers(req):
        if req.agent_id == "Red" and req.observation.tick == 0:
            if req.reason == "free_power_used":
                return {"action": first}
            if req.reason == "second_action":
                seen["types"] = [o.type for o in req.allowed_actions]
                return {"action": second}
            return {"action": {"type": "overclock", "args": {}}}
        return WAIT
    return answers, seen


def test_overclock_move_then_kill_in_the_reached_room(tmp_path):
    nxt = "Cargo Bay"

    def edit(s):
        for a in s.agents.values():
            a.role = "crew"
        s.agents["Red"].role = "impostor"
        s.agents["Red"].kill_ready_tick = 0
        s.agents["Blue"].room = nxt

    answers, seen = _overclock_script({"type": "move", "args": {"to": nxt}},
                                      {"type": "kill", "args": {"target": "Blue"}})
    runner = _runner(tmp_path, answers)
    assert nxt in runner.engine.map.neighbors("Mess Hall")
    _run(runner, ["overclock"], edit=edit)
    assert "kill" in seen["types"]  # offered on the state after the move
    assert runner.state.agents["Red"].room == nxt
    assert not runner.state.agents["Blue"].alive
    killed = next(e for e in runner.log.events() if e.type == "killed")
    assert killed.tick == 0 and killed.payload["room"] == nxt


def test_overclock_move_then_do_task_in_the_reached_room(tmp_path):
    from tip.core.state import TaskProgress
    game_map = None
    picked = {}

    def edit(s):
        for room in game_map.neighbors("Mess Hall"):
            stations = game_map.stations(room, "task")
            if stations:
                picked.update(room=room, station=stations[0].id,
                              task=stations[0].params["task"])
                break
        s.agents["Red"].role = "crew"
        s.agents["Red"].tasks = [TaskProgress(task_id=picked["task"], fake=False)]

    def answers(req):
        if req.agent_id == "Red" and req.observation.tick == 0:
            if req.reason == "free_power_used":
                return {"action": {"type": "move", "args": {"to": picked["room"]}}}
            if req.reason == "second_action":
                return {"action": {"type": "do_task", "args": {"station": picked["station"]}}}
            return {"action": {"type": "overclock", "args": {}}}
        return WAIT

    runner = _runner(tmp_path, answers)
    game_map = runner.engine.map
    _run(runner, ["overclock"], edit=edit)
    assert runner.state.agents["Red"].room == picked["room"]
    intent = runner.state.agents["Red"].intent
    worked = [e for e in runner.log.events() if e.actor == "Red" and e.tick == 0
              and e.type in ("task_progress", "task_completed")]
    assert worked or (intent is not None and intent.action == "do_task")
    assert not [e for e in runner.log.events() if e.type == "action_rejected"]
