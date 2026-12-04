from tests.helpers import call, engine_with, only_impostors
from tip.rules.actions.bodies import death_window

ROLES = only_impostors("Yellow", "Orange")


def _seen(evs, type_):
    return {o: e.payload for e in evs if e.type == type_ for o in e.visible_to}


def test_vent_and_drag():
    # vent: Comms Array -> Hydroponics (group A); observers on both sides; no `moved` event
    eng, s = engine_with(positions={"Yellow": "Comms Array", "Blue": "Comms Array",
                                    "Red": "Hydroponics"}, roles=ROLES)
    assert eng.validate(s, "Yellow", call("vent", to="Hydroponics")) is None
    evs, s = eng.resolve_tick(s, {"Yellow": call("vent", to="Hydroponics")})
    assert s.agents["Yellow"].room == "Hydroponics"
    vented = next(e for e in evs if e.type == "vented")
    assert vented.actor == "Yellow" and vented.payload == {"from": "Comms Array", "to": "Hydroponics"}
    assert vented.visible_to == () and not vented.public
    assert not any(e.type == "moved" for e in evs)      # access_log only reads `moved`
    assert _seen(evs, "seen_vent_exit") == {"Blue": {"who": "Yellow"}}
    assert _seen(evs, "seen_vent_enter") == {"Red": {"who": "Yellow"}}

    # drag: Infirmary -> Research Lab; agent and body move; inspection then reports moved
    eng, s = engine_with(positions={"Yellow": "Infirmary", "Blue": "Infirmary", "Red": "Research Lab"},
                         roles=ROLES, bodies={"Green": "Infirmary"})
    evs, s = eng.resolve_tick(s, {"Blue": call("inspect_body", victim="Green")})
    before = next(e for e in evs if e.type == "inspection_result")
    assert before.payload["moved"] is False
    evs, s = eng.resolve_tick(s, {"Yellow": call("drag_body", victim="Green", to="Research Lab")})
    assert s.agents["Yellow"].room == "Research Lab"
    assert s.bodies["Green"].room == "Research Lab" and s.bodies["Green"].moved
    assert next(e for e in evs if e.type == "moved").payload == {"from": "Infirmary", "to": "Research Lab"}
    drag = {"who": "Yellow", "victim": "Green", "from": "Infirmary", "to": "Research Lab"}
    assert _seen(evs, "seen_dragging") == {"Blue": drag, "Red": drag}
    assert _seen(evs, "seen_leave") == {"Blue": {"who": "Yellow", "toward": "Research Lab"}}
    assert _seen(evs, "seen_enter") == {"Red": {"who": "Yellow", "from": "Infirmary"}}

    evs, s = eng.resolve_tick(s, {"Red": call("inspect_body", victim="Green")})
    res = next(e for e in evs if e.type == "inspection_result")
    assert res.visible_to == ("Red",) and res.payload["victim"] == "Green"
    assert res.payload["moved"] is True
    lo, hi = res.payload["death_window"]
    assert -2 <= lo <= 0 <= hi <= 2                      # death_tick 0, d1/d2 in [0, 2]
    assert res.payload["death_window"] == before.payload["death_window"] == death_window(
        eng.rng, s.bodies["Green"])                      # stable per victim


def test_death_window_deterministic_per_victim():
    from tip.core.rng import Rng
    from tip.core.state import Body
    body = Body(victim="Green", room="Bridge", killer="Yellow", death_tick=20)
    windows = {tuple(death_window(Rng(5), body)) for _ in range(3)}
    assert len(windows) == 1
    lo, hi = windows.pop()
    assert 18 <= lo <= 20 <= hi <= 22


def test_vent_rules():
    eng, s = engine_with(positions={"Yellow": "Comms Array", "Red": "Comms Array",
                                    "Orange": "Bridge"}, roles=ROLES)
    assert eng.validate(s, "Red", call("vent", to="Hydroponics")) is not None     # crew
    assert eng.validate(s, "Yellow", call("vent", to="Research Lab")) is not None  # not linked
    assert eng.validate(s, "Orange", call("vent", to="Hydroponics")) is not None   # no vent here
    opts = {o.type: o for o in eng.allowed_actions(s, "Yellow")}
    assert opts["vent"].choices == {"to": ["Hydroponics"]}


def test_drag_rules():
    eng, s = engine_with(positions={"Yellow": "Infirmary", "Red": "Infirmary"}, roles=ROLES,
                         bodies={"Green": "Infirmary"}, doors_locked={"Mess Hall": 99})
    assert eng.validate(s, "Red", call("drag_body", victim="Green", to="Research Lab")) is not None
    assert eng.validate(s, "Yellow", call("drag_body", victim="Green", to="Bridge")) is not None
    assert eng.validate(s, "Yellow", call("drag_body", victim="Green", to="Mess Hall")) is not None
    assert eng.validate(s, "Yellow", call("drag_body", victim="Blue", to="Research Lab")) is not None
    assert eng.validate(s, "Yellow", call("drag_body", victim="Green", to="Research Lab")) is None
    eng, s = engine_with(positions={"Yellow": "Infirmary"}, roles=ROLES,
                         bodies={"Green": "Infirmary"}, body_drag=False)
    assert eng.validate(s, "Yellow", call("drag_body", victim="Green", to="Research Lab")) is not None


def test_inspect_requires_body_in_room():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles=ROLES, bodies={"Green": "Infirmary"})
    assert eng.validate(s, "Red", call("inspect_body", victim="Green")) is not None
    s.agents["Red"].room = "Infirmary"
    assert eng.validate(s, "Red", call("inspect_body", victim="Green")) is None
