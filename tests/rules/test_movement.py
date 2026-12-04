from tests.helpers import call, engine_with
from tip.rules.context import ActionCall


def test_move_multi_hop_emits_perception_and_done():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Cargo Bay"})
    evs, s = eng.resolve_tick(s, {"Red": ActionCall(type="move", args={"to": "Engine Room"})})
    assert s.agents["Red"].room == "Cargo Bay"
    assert any(e.type == "seen_enter" and "Blue" in e.visible_to and e.payload["who"] == "Red" for e in evs)
    evs, s = eng.resolve_tick(s, {})
    assert s.agents["Red"].room == "Engine Room" and any(e.type == "intent_done" for e in evs)


def test_move_into_locked_room_fails_intent():           # Review Focus 4
    eng, s = engine_with(positions={"Red": "Mess Hall"}, doors_locked={"Cargo Bay": 99, "Bridge": 99, "Hydroponics": 99, "Infirmary": 99})
    evs, s = eng.resolve_tick(s, {"Red": ActionCall(type="move", args={"to": "Cargo Bay"})})
    assert s.agents["Red"].intent is None and any(e.type == "intent_failed" for e in evs)


def test_illegal_destination_rejected():
    eng, s = engine_with()
    assert eng.validate(s, "Red", ActionCall(type="move", args={"to": "Narnia"})) is not None


def test_move_to_current_room_rejected_and_unknown_action_rejected():
    eng, s = engine_with()
    assert eng.validate(s, "Red", call("move", to="Mess Hall")) is not None
    assert eng.validate(s, "Red", call("teleport", to="Bridge")) is not None
    assert eng.validate(s, "Red", call("move", to="Bridge", speed=2)) is not None
    assert eng.validate(s, "Nobody", call("move", to="Bridge")) is not None
    assert eng.validate(s, "Red", call("move", to="Bridge")) is None


def test_seen_leave_to_old_room_observers_and_moved_is_world_truth():
    eng, s = engine_with()
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Bridge")})
    leave = [e for e in evs if e.type == "seen_leave"]
    assert leave and all("Red" not in e.visible_to for e in leave)
    assert {o for e in leave for o in e.visible_to} == set(s.agents) - {"Red"}
    assert all(e.payload == {"who": "Red", "toward": "Bridge"} and e.actor is None for e in leave)
    moved = next(e for e in evs if e.type == "moved")
    assert moved.visible_to == () and not moved.public
    assert moved.payload == {"from": "Mess Hall", "to": "Bridge"}


def test_locked_destination_mid_route_fails_next_tick():      # Review Focus 4
    eng, s = engine_with()
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Engine Room")})
    assert s.agents["Red"].room == "Cargo Bay"
    s.doors_locked["Engine Room"] = 99  # test-only edit: doors lock between ticks
    evs, s = eng.resolve_tick(s, {})
    fail = next(e for e in evs if e.type == "intent_failed")
    assert fail.payload["reason"] == "blocked" and fail.visible_to == ("Red",)
    assert s.agents["Red"].intent is None and s.agents["Red"].room == "Cargo Bay"


def test_cannot_exit_locked_room_and_lock_expires():
    eng, s = engine_with(positions={"Red": "Cargo Bay"}, doors_locked={"Cargo Bay": 1})
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Mess Hall")})
    assert any(e.type == "intent_failed" for e in evs) and s.agents["Red"].room == "Cargo Bay"
    assert s.tick == 1  # locked only while tick < 1
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Mess Hall")})
    assert s.agents["Red"].room == "Mess Hall"


def test_route_avoids_locked_rooms():
    eng, s = engine_with(doors_locked={"Cargo Bay": 99})
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Engine Room")})
    assert s.agents["Red"].room == "Hydroponics"


def test_passed_in_corridor_both_see_each_other():
    eng, s = engine_with(positions={"Blue": "Cargo Bay"})
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Cargo Bay"), "Blue": call("move", to="Mess Hall")})
    passed = [e for e in evs if e.type == "passed_in_corridor"]
    seen = {(e.visible_to, e.payload["who"]) for e in passed}
    assert seen == {(("Red",), "Blue"), (("Blue",), "Red")}


def test_lights_redact_names_for_non_impostors():
    eng, s = engine_with(positions={"Blue": "Cargo Bay", "Green": "Cargo Bay"},
                         roles={"Blue": "crew", "Green": "impostor"}, sabotages={"lights": {}})
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Cargo Bay")})
    enter = {o: e.payload["who"] for e in evs if e.type == "seen_enter" for o in e.visible_to}
    assert enter == {"Blue": "someone", "Green": "Red"}


def test_wait_observes_corridor_and_finishes():
    eng, s = engine_with(positions={"Green": "Cargo Bay", "Yellow": "Engine Room"})
    evs, s = eng.resolve_tick(s, {"Green": call("wait", ticks=2), "Yellow": call("wait", ticks=2),
                                  "Red": call("move", to="Cargo Bay")})
    corr = [e for e in evs if e.type == "seen_corridor"]
    assert [(e.visible_to, e.payload) for e in corr] == [
        (("Green",), {"who": "Red", "from": "Mess Hall", "to": "Cargo Bay"})]
    assert s.agents["Green"].intent.action == "wait"
    evs, s = eng.resolve_tick(s, {})
    assert {e.actor for e in evs if e.type == "intent_done"} == {"Green", "Yellow"}
    assert s.agents["Green"].intent is None


def test_wait_ticks_bounded_by_rules():
    eng, s = engine_with(max_intent_ticks=3)
    assert eng.validate(s, "Red", call("wait", ticks=3)) is None
    assert eng.validate(s, "Red", call("wait", ticks=4)) is not None
    assert eng.validate(s, "Red", call("wait", ticks=0)) is not None


def test_allowed_actions_list_legal_choices():
    eng, s = engine_with()
    opts = {o.type: o for o in eng.allowed_actions(s, "Red")}
    # Red starts at the button, with everyone else in the room (social actions)
    assert set(opts) == {"move", "wait", "emergency_meeting", "say", "follow", "buddy"}
    assert "Mess Hall" not in opts["move"].choices["to"] and "Engine Room" in opts["move"].choices["to"]
    assert opts["wait"].choices["ticks"] == ["1", "2", "3", "4", "5"]
    assert opts["wait"].args_schema["properties"]["ticks"]["maximum"] == 5
    for o in (opts[t] for t in ("move", "wait", "emergency_meeting")):  # social args need text
        args = {k: v[0] for k, v in o.choices.items()}
        assert eng.validate(s, "Red", ActionCall(type=o.type, args=args)) is None


def test_new_call_replaces_intent():
    eng, s = engine_with()
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Engine Room")})
    evs, s = eng.resolve_tick(s, {"Red": call("wait", ticks=3)})
    assert [e.type for e in evs if e.actor == "Red"][:2] == ["intent_cleared", "intent_set"]
    assert s.agents["Red"].room == "Cargo Bay" and s.agents["Red"].intent.action == "wait"


def test_invalid_call_at_resolve_is_rejected_not_crash():
    eng, s = engine_with()
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Narnia")})
    rej = next(e for e in evs if e.type == "action_rejected")
    assert rej.visible_to == ("Red",) and rej.payload["action"] == "move"
    assert s.agents["Red"].room == "Mess Hall" and s.agents["Red"].intent is None


def test_mover_is_told_each_room_it_walks_into():
    # A multi-hop walk tells the walker every room it passes through, privately.
    eng, s = engine_with(positions={"Red": "Mess Hall"})
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Engine Room")})
    first = [e for e in evs if e.type == "walked_into"]
    assert [(e.payload, e.visible_to, e.public) for e in first] == [
        ({"room": "Cargo Bay", "from": "Mess Hall"}, ("Red",), False)]
    evs, s = eng.resolve_tick(s, {})
    second = [e for e in evs if e.type == "walked_into"]
    assert [e.payload for e in second] == [{"room": "Engine Room", "from": "Cargo Bay"}]
