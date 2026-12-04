from tests.helpers import call, engine_with, only_impostors
from tip.core.state import SabotageState
from tip.rules.actions.bodies import death_window

ROLES = only_impostors("Yellow", "Orange")


def _types(evs, type_):
    return [e for e in evs if e.type == type_]


def test_camera_sees_corridor_moves_and_fails_on_comms():
    eng, s = engine_with(positions={"Red": "Observation Deck", "Blue": "Bridge", "Green": "Bridge",
                                    "Cyan": "Observation Deck"}, roles=ROLES)
    evs, s = eng.resolve_tick(s, {"Red": call("watch_cameras", ticks=3),
                                  "Blue": call("move", to="Mess Hall")})
    feed = _types(evs, "camera_feed")
    assert len(feed) == 1 and feed[0].visible_to == ("Red",) and not feed[0].public
    assert feed[0].payload["moves"] == [{"who": "Blue", "from": "Bridge", "to": "Mess Hall"}]
    seen = _types(evs, "seen_working")  # others in the room see the work
    assert [(e.visible_to, e.payload) for e in seen] == [(("Cyan",), {"who": "Red", "station": "obsdeck_cameras"})]
    # reverse direction on a camera edge is shown; a move off the camera graph is not
    evs, s = eng.resolve_tick(s, {"Blue": call("move", to="Bridge"), "Green": call("move", to="Comms Array")})
    assert _types(evs, "camera_feed")[0].payload["moves"] == [{"who": "Blue", "from": "Mess Hall", "to": "Bridge"}]
    # third watched tick: empty feed; then done on the next step
    evs, s = eng.resolve_tick(s, {})
    assert _types(evs, "camera_feed")[0].payload["moves"] == []
    evs, s = eng.resolve_tick(s, {})
    assert not _types(evs, "camera_feed") and _types(evs, "intent_done") and s.agents["Red"].intent is None

    # comms starts mid-watch -> intent_failed(comms_down) on the next step
    eng, s = engine_with(positions={"Red": "Observation Deck"}, roles=ROLES)
    evs, s = eng.resolve_tick(s, {"Red": call("watch_cameras", ticks=5)})
    assert s.agents["Red"].intent is not None
    s.sabotages["comms"] = SabotageState(name="comms", started_tick=s.tick)
    evs, s = eng.resolve_tick(s, {})
    failed = _types(evs, "intent_failed")
    assert [(e.actor, e.payload) for e in failed] == [("Red", {"action": "watch_cameras", "reason": "comms_down"})]
    assert not _types(evs, "camera_feed") and s.agents["Red"].intent is None
    assert any(o.type == "move" for o in eng.allowed_actions(s, "Red"))  # decision point, not stuck


def test_ship_map_counts():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Mess Hall",
                                    "Cyan": "Mess Hall"}, roles=ROLES, bodies={"White": "Mess Hall"})
    s.agents["Cyan"].hidden = True
    assert eng.validate(s, "Red", call("read_ship_map")) is None
    evs, s = eng.resolve_tick(s, {"Red": call("read_ship_map")})
    ev = _types(evs, "ship_map")[0]
    assert ev.visible_to == ("Red",) and not ev.public
    expected = {}
    for a in s.agents.values():
        if a.alive:
            expected[a.room] = expected.get(a.room, 0) + 1
    assert ev.payload == expected and ev.payload["Bridge"] == 2   # hidden Cyan counted, dead White not
    assert sum(ev.payload.values()) == 7
    eng2, s2 = engine_with(positions={"Red": "Mess Hall"}, roles=ROLES)
    assert eng2.validate(s2, "Red", call("read_ship_map")) is not None  # no map table there


def test_life_monitor_window_stable_across_reads():
    eng, s = engine_with(positions={"Red": "Infirmary"}, roles=ROLES, bodies={"Green": "Bridge", "Blue": "Cargo Bay"})
    evs1, s = eng.resolve_tick(s, {"Red": call("read_life_monitor")})
    evs2, s = eng.resolve_tick(s, {})
    evs2, s = eng.resolve_tick(s, {"Red": call("read_life_monitor")})
    a, b = _types(evs1, "life_monitor")[0], _types(evs2, "life_monitor")[0]
    assert a.visible_to == ("Red",) and a.payload == b.payload
    assert "Green" not in a.payload["alive"] and "Red" in a.payload["alive"] and len(a.payload["alive"]) == 6
    assert [d["who"] for d in a.payload["dead"]] == ["Blue", "Green"]
    for d in a.payload["dead"]:
        assert d["window"] == death_window(eng.rng, s.bodies[d["who"]])
        lo, hi = d["window"]
        assert -2 <= lo <= 0 <= hi <= 2


def _access_log_run(reliability, *, extra_ticks=0):
    movers = ["Blue", "Green", "Cyan", "White", "Purple"]
    eng, s = engine_with(positions={"Red": "Crew Quarters", **{m: "Cargo Bay" for m in movers}},
                         roles=ROLES, access_log_reliability=reliability)
    _, s = eng.resolve_tick(s, {m: call("move", to="Crew Quarters") for m in movers})
    s.tick += extra_ticks
    evs, s = eng.resolve_tick(s, {"Red": call("read_access_log", room="Crew Quarters")})
    evs2, s = eng.resolve_tick(s, {"Red": call("read_access_log", room="Crew Quarters")})
    return _types(evs, "access_log")[0], _types(evs2, "access_log")[0]


def test_access_log_drops_some_entries_deterministically():
    full, _ = _access_log_run(1.0)
    assert full.visible_to == ("Red",) and full.payload["room"] == "Crew Quarters"
    assert sorted(e["who"] for e in full.payload["entries"]) == ["Blue", "Cyan", "Green", "Purple", "White"]
    assert all(set(e) == {"who", "tick"} for e in full.payload["entries"])
    assert _access_log_run(0.0)[0].payload["entries"] == []
    # half reliability: stable across reads and identical reruns; drops some but not all
    first, second = _access_log_run(0.5)
    assert first.payload == second.payload == _access_log_run(0.5)[0].payload
    assert 0 < len(first.payload["entries"]) < 5
    # entries older than access_log_window are not shown
    old, _ = _access_log_run(1.0, extra_ticks=20)
    assert old.payload["entries"] == []


def test_vent_not_in_access_log():
    eng, s = engine_with(positions={"Yellow": "Comms Array", "Red": "Hydroponics"}, roles=ROLES)
    _, s = eng.resolve_tick(s, {"Yellow": call("vent", to="Hydroponics")})
    assert s.room_entries == []


def test_hidden_agent_unseen_and_unkillable():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Yellow": "Bridge"}, roles=ROLES)
    s.agents["Yellow"].kill_ready_tick = 0
    evs, s = eng.resolve_tick(s, {"Red": call("hide", ticks=2)})
    assert s.agents["Red"].hidden and s.agents["Red"].intent is not None
    assert {o for e in _types(evs, "seen_hide") for o in e.visible_to} == {"Blue", "Yellow"}
    assert all(e.payload == {"who": "Red"} for e in _types(evs, "seen_hide"))
    assert "Red" not in s.alive_in("Bridge") and "Red" in s.alive_in("Bridge", include_hidden=True)
    assert eng.allowed_actions(s, "Red") == []
    assert "hidden" in eng.validate(s, "Red", call("wait"))
    # cannot be killed
    kill = next(o for o in eng.allowed_actions(s, "Yellow") if o.type == "kill")
    assert "Red" not in kill.choices["target"]
    assert eng.validate(s, "Yellow", call("kill", target="Red")) is not None
    # an entrant is not shown the hider's presence, but the hider still perceives the entrant
    s.agents["Green"].room = "Comms Array"
    evs, s = eng.resolve_tick(s, {"Green": call("move", to="Bridge"), "Red": call("wait")})
    assert any(e.type == "action_rejected" and e.actor == "Red" for e in evs)
    enter = _types(evs, "seen_enter")
    assert "Red" in {o for e in enter for o in e.visible_to}
    assert not any(e.type == "seen_hide" for e in evs)
    assert s.agents["Red"].hidden  # the rejected call did not break the hide
    evs, s = eng.resolve_tick(s, {})
    assert not s.agents["Red"].hidden and s.agents["Red"].intent is None and _types(evs, "intent_done")
    assert "Red" in s.alive_in("Bridge")


def test_hidden_cleared_by_meeting():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"}, roles=ROLES, bodies={"Green": "Bridge"})
    _, s = eng.resolve_tick(s, {"Red": call("hide", ticks=5)})
    assert s.agents["Red"].hidden
    _, s = eng.resolve_tick(s, {"Blue": call("report")})
    assert s.meeting is not None and not s.agents["Red"].hidden and s.agents["Red"].intent is None


def test_info_stations_unavailable_during_comms():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Observation Deck", "Green": "Infirmary",
                                    "Cyan": "Crew Quarters"}, roles=ROLES)
    pairs = [("Red", "read_ship_map"), ("Blue", "watch_cameras"), ("Green", "read_life_monitor"),
             ("Cyan", "read_access_log")]
    for agent, kind in pairs:
        assert any(o.type == kind for o in eng.allowed_actions(s, agent))
    s.sabotages["comms"] = SabotageState(name="comms", started_tick=s.tick)
    for agent, kind in pairs:
        assert not any(o.type == kind for o in eng.allowed_actions(s, agent))


def test_life_monitor_dead_survive_body_removal_and_bodyless():
    eng, s = engine_with(positions={"Red": "Infirmary", "Yellow": "Bridge", "Blue": "Bridge"}, roles=ROLES)
    s.agents["Yellow"].kill_ready_tick = 0
    _, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Blue")})
    assert s.death_ticks["Blue"] == s.bodies["Blue"].death_tick
    evs, s = eng.resolve_tick(s, {"Red": call("read_life_monitor")})
    before = _types(evs, "life_monitor")[0].payload["dead"]
    assert [d["who"] for d in before] == ["Blue"] and before[0]["window"] == death_window(eng.rng, s.bodies["Blue"])
    # (a) body cleared (as a meeting will): same window
    del s.bodies["Blue"]
    evs, s = eng.resolve_tick(s, {"Red": call("read_life_monitor")})
    assert _types(evs, "life_monitor")[0].payload["dead"] == before
    # (b) dead with no body and no recorded death tick (e.g. ejected): window null
    s.agents["Green"].alive = False
    evs, s = eng.resolve_tick(s, {"Red": call("read_life_monitor")})
    dead = _types(evs, "life_monitor")[0].payload["dead"]
    assert {"who": "Green", "window": None} in dead and before[0] in dead
