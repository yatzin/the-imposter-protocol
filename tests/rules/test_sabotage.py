from tests.helpers import call, engine_with, only_impostors
from tip.rules.base import any_active, perceived_name

ROLES = only_impostors("Yellow", "Orange")
REACTOR = {"reactor": {"deadline_tick": 12, "params": {"stations": ["engine_fix", "core_fix"]}}}
OXYGEN = {"oxygen": {"deadline_tick": 12}}


def _types(evs):
    return [e.type for e in evs]


def test_reactor_needs_simultaneous_fix():
    eng, s = engine_with(positions={"Red": "Engine Room", "Blue": "Core Chamber"}, roles=ROLES,
                         sabotages=REACTOR)
    # fixes on consecutive ticks: still active
    evs, s = eng.resolve_tick(s, {"Red": call("fix", station="engine_fix")})
    assert "reactor" in s.sabotages and "sabotage_fixed" not in _types(evs)
    evs, s = eng.resolve_tick(s, {"Blue": call("fix", station="core_fix")})
    assert "reactor" in s.sabotages and "sabotage_fixed" not in _types(evs)
    # same tick: fixed, whatever the seeded order
    for seed in range(1, 6):
        eng, s = engine_with(positions={"Red": "Engine Room", "Blue": "Core Chamber"}, roles=ROLES,
                             sabotages=REACTOR, seed=seed)
        evs, s = eng.resolve_tick(s, {"Red": call("fix", station="engine_fix"),
                                      "Blue": call("fix", station="core_fix")})
        fixed = [e for e in evs if e.type == "sabotage_fixed"]
        assert len(fixed) == 1 and fixed[0].public and fixed[0].payload == {"kind": "reactor"}
        assert "reactor" not in s.sabotages


def test_oxygen_two_fixes_any_order():
    steps = [("Red", "hydro_fix"), ("Blue", "lifesupport_fix")]
    for first, second in (steps, steps[::-1]):
        eng, s = engine_with(positions={"Red": "Hydroponics", "Blue": "Life Support"}, roles=ROLES,
                             sabotages=OXYGEN)
        evs, s = eng.resolve_tick(s, {first[0]: call("fix", station=first[1])})
        assert "oxygen" in s.sabotages and s.sabotages["oxygen"].fixed_stations == [first[1]]
        _, s = eng.resolve_tick(s, {})
        _, s = eng.resolve_tick(s, {})
        evs, s = eng.resolve_tick(s, {second[0]: call("fix", station=second[1])})
        assert "oxygen" not in s.sabotages and "sabotage_fixed" in _types(evs)


def test_fix_availability():
    eng, s = engine_with(positions={"Red": "Cargo Bay", "Blue": "Engine Room"}, roles=ROLES,
                         sabotages={"lights": {}})
    assert [o.choices for o in eng.allowed_actions(s, "Red") if o.type == "fix"] == [{"station": ["cargo_fix"]}]
    assert not [o for o in eng.allowed_actions(s, "Blue") if o.type == "fix"]   # reactor not active
    assert eng.validate(s, "Blue", call("fix", station="engine_fix")) is not None
    evs, s = eng.resolve_tick(s, {"Red": call("fix", station="cargo_fix")})
    assert "lights" not in s.sabotages and "sabotage_fixed" in _types(evs)


def test_reactor_deadline_impostor_win():
    eng, s = engine_with(positions={"Yellow": "Bridge"}, roles=ROLES)
    evs, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="reactor")})
    assert s.sabotages["reactor"].deadline_tick == 12
    while s.outcome is None:
        more, s = eng.resolve_tick(s, {})
        evs += more
    assert s.tick == 12 and s.outcome.winner == "impostors" and s.outcome.reason == "reactor_meltdown"
    assert _types(evs).count("match_ended") == 1


def test_deadline_fix_in_last_tick_wins():
    sab = {"reactor": {"deadline_tick": 2, "params": {"stations": ["engine_fix", "core_fix"]}}}
    eng, s = engine_with(positions={"Red": "Engine Room", "Blue": "Core Chamber"}, roles=ROLES,
                         sabotages=sab)
    _, s = eng.resolve_tick(s, {})
    _, s = eng.resolve_tick(s, {"Red": call("fix", station="engine_fix"),
                                "Blue": call("fix", station="core_fix")})
    assert s.outcome is None and "reactor" not in s.sabotages


def test_oxygen_meltdown_reason():
    eng, s = engine_with(roles=ROLES, sabotages={"oxygen": {"deadline_tick": 1}})
    _, s = eng.resolve_tick(s, {})
    assert s.outcome.reason == "oxygen_meltdown"


def test_one_critical_at_a_time_and_cooldown():
    eng, s = engine_with(positions={"Yellow": "Bridge"}, roles=ROLES)
    assert eng.validate(s, "Red", call("sabotage", kind="lights")) is not None      # crew cannot
    assert eng.validate(s, "Yellow", call("sabotage", kind="nope")) is not None
    assert eng.validate(s, "Yellow", call("sabotage", kind="doors")) is not None    # needs room
    assert eng.validate(s, "Yellow", call("sabotage", kind="doors", room="Nowhere")) is not None
    evs, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="lights")})
    alarm = next(e for e in evs if e.type == "alarm")
    assert alarm.public and alarm.payload == {"kind": "lights"}
    assert s.sabotage_ready_tick == 10
    assert eng.validate(s, "Yellow", call("sabotage", kind="reactor")) is not None  # cooldown
    s.tick = 10  # test-only
    assert eng.validate(s, "Yellow", call("sabotage", kind="lights")) is not None   # already active
    assert eng.validate(s, "Yellow", call("sabotage", kind="reactor")) is None
    evs, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="reactor")})
    assert s.sabotages["reactor"].deadline_tick == 10 + 12 and s.sabotage_ready_tick == 20
    s.tick = 20
    assert eng.validate(s, "Yellow", call("sabotage", kind="oxygen")) is not None   # critical active
    assert not [o for o in eng.allowed_actions(s, "Yellow") if o.type == "sabotage"]


def test_doors_block_and_expire():
    eng, s = engine_with(positions={"Yellow": "Bridge"}, roles=ROLES)
    evs, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="doors", room="Cargo Bay"),
                                  "Red": call("move", to="Cargo Bay")})
    alarm = next(e for e in evs if e.type == "alarm")
    assert alarm.payload == {"kind": "doors", "room": "Cargo Bay"}
    assert s.doors_locked == {"Cargo Bay": 3}
    assert s.agents["Red"].room == "Mess Hall" and s.agents["Red"].intent is None   # blocked
    assert any(e.type == "intent_failed" and e.payload["reason"] == "blocked" for e in evs)
    for _ in range(2):
        evs, s = eng.resolve_tick(s, {"Red": call("move", to="Cargo Bay")})
        assert s.agents["Red"].room == "Mess Hall"
    assert s.tick == 3 and "doors" not in s.sabotages and s.doors_locked == {}
    assert any(e.type == "sabotage_expired" for e in evs)
    _, s = eng.resolve_tick(s, {"Red": call("move", to="Cargo Bay")})
    assert s.agents["Red"].room == "Cargo Bay"


def test_comms_flags_and_task_bar():
    eng, s = engine_with(positions={"Red": "Mess Hall"}, roles=ROLES, tasks={"Red": ["restock_rations"]},
                         sabotages={"comms": {}})
    assert any_active(s, "disables_info") and any_active(s, "hides_task_bar")
    assert not any_active(s, "redacts_names") and not any_active(s, "critical")
    evs, s = eng.resolve_tick(s, {"Red": call("do_task", station="messhall_rations")})
    assert "task_completed" in _types(evs) and "task_bar" not in _types(evs)


def test_lights_redaction_uses_flags():
    eng, s = engine_with(roles=ROLES, sabotages={"lights": {}})
    assert any_active(s, "redacts_names")
    assert perceived_name(s, "Red", "Blue") == "someone"
    assert perceived_name(s, "Yellow", "Blue") == "Blue"    # impostor role sees_in_dark


def test_meeting_clears_sabotages_and_doors():
    eng, s = engine_with(positions={"Red": "Mess Hall"}, roles=ROLES, bodies={"Blue": "Mess Hall"},
                         sabotages={"lights": {}, "doors": {}}, doors_locked={"Cargo Bay": 5})
    evs, s = eng.resolve_tick(s, {"Red": call("report")})
    assert s.meeting is not None and s.sabotages == {} and s.doors_locked == {}


def test_emergency_request_dropped_when_critical_starts_same_tick():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Yellow": "Bridge"}, roles=ROLES)
    assert eng.validate(s, "Red", call("emergency_meeting")) is None
    evs, s = eng.resolve_tick(s, {"Red": call("emergency_meeting"),
                                  "Yellow": call("sabotage", kind="reactor")})
    assert s.meeting is None and "reactor" in s.sabotages
    assert not any(e.type == "meeting_started" for e in evs)
    assert any(e.type == "action_rejected" and e.actor == "Red" for e in evs)
    assert s.agents["Red"].emergency_left == 1
    # reports are still allowed during a critical sabotage
    eng, s = engine_with(positions={"Red": "Mess Hall"}, roles=ROLES, bodies={"Blue": "Mess Hall"},
                         sabotages={"reactor": {"deadline_tick": 12}})
    evs, s = eng.resolve_tick(s, {"Red": call("report")})
    assert s.meeting is not None


def test_reactor_end_to_end_via_actions():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Engine Room", "Blue": "Core Chamber"},
                         roles=ROLES)
    _, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="reactor")})
    assert s.sabotages["reactor"].params["stations"] == ["engine_fix", "core_fix"]
    evs, s = eng.resolve_tick(s, {"Red": call("fix", station="engine_fix"),
                                  "Blue": call("fix", station="core_fix")})
    assert "reactor" not in s.sabotages and "sabotage_fixed" in _types(evs) and s.outcome is None


def test_oxygen_end_to_end_via_actions():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Hydroponics", "Blue": "Life Support"},
                         roles=ROLES)
    _, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="oxygen")})
    assert s.sabotages["oxygen"].params["stations"] == ["hydro_fix", "lifesupport_fix"]
    evs, s = eng.resolve_tick(s, {"Red": call("fix", station="hydro_fix")})
    assert "oxygen" in s.sabotages
    evs, s = eng.resolve_tick(s, {"Blue": call("fix", station="lifesupport_fix")})
    assert "oxygen" not in s.sabotages and "sabotage_fixed" in _types(evs)


def test_meltdown_beats_report_on_final_tick():
    eng, s = engine_with(positions={"Red": "Mess Hall"}, roles=ROLES, bodies={"Blue": "Mess Hall"},
                         sabotages={"oxygen": {"deadline_tick": 1}})
    evs, s = eng.resolve_tick(s, {"Red": call("report")})
    assert s.outcome.reason == "oxygen_meltdown" and s.meeting is None
    assert "meeting_started" not in _types(evs)
