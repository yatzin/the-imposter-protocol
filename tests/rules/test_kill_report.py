from tests.helpers import call, engine_with, only_impostors
from tip.core.events import Phase

ROLES = only_impostors("Yellow", "Orange")


def _tick_order(eng, s):
    return eng.rng.child(f"tick{s.tick}").shuffle(s.alive_ids())


def test_kill_rules_and_witness():
    # default kill_cooldown 8: at tick 0 the impostor's kill is still on cooldown
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge"}, roles=ROLES)
    assert eng.validate(s, "Yellow", call("kill", target="Red")) is not None

    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge", "Blue": "Bridge",
                                    "Orange": "Bridge"}, roles=ROLES, kill_cooldown=0)
    assert eng.validate(s, "Red", call("kill", target="Blue")) is not None       # crew cannot kill
    assert eng.validate(s, "Yellow", call("kill", target="Orange")) is not None  # no impostor victims
    assert eng.validate(s, "Yellow", call("kill", target="Green")) is not None   # not in the room
    assert eng.validate(s, "Yellow", call("kill", target="Red")) is None
    s.agents["Red"].hidden = True
    assert eng.validate(s, "Yellow", call("kill", target="Red")) is not None     # hidden target
    s.agents["Red"].hidden = False

    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    killed = next(e for e in evs if e.type == "killed")
    assert killed.payload["victim"] == "Red" and killed.payload["killer"] == "Yellow"
    assert killed.payload["room"] == "Bridge" and killed.visible_to == () and not killed.public
    assert not s.agents["Red"].alive and s.bodies["Red"].room == "Bridge"
    assert s.bodies["Red"].death_tick == 0 and s.bodies["Red"].killer == "Yellow"
    assert s.agents["Yellow"].kill_ready_tick == 0 + 0
    witness = {o: e.payload["killer"] for e in evs if e.type == "witnessed_kill" for o in e.visible_to}
    assert witness == {"Blue": "Yellow", "Orange": "Yellow"}
    assert all(e.payload["victim"] == "Red" for e in evs if e.type == "witnessed_kill")


def test_kill_sets_cooldown():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge", "Blue": "Bridge"},
                         roles=ROLES, kill_cooldown=3)
    s.agents["Yellow"].kill_ready_tick = 0  # test-only: cooldown elapsed
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    assert s.agents["Yellow"].kill_ready_tick == 0 + 3
    assert eng.validate(s, "Yellow", call("kill", target="Blue")) is not None    # tick 1 < 3


def test_witness_in_lights_sees_someone():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge", "Blue": "Bridge",
                                    "Orange": "Bridge"}, roles=ROLES, sabotages={"lights": {}},
                         kill_cooldown=0)
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    witness = {o: e.payload["killer"] for e in evs if e.type == "witnessed_kill" for o in e.visible_to}
    assert witness == {"Blue": "someone", "Orange": "Yellow"}
    assert all(e.actor is None for e in evs if e.type == "witnessed_kill")


def test_body_sighting_once_per_agent():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge", "Blue": "Bridge"},
                         roles=ROLES, kill_cooldown=0)
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    saw = {e.actor: e.payload for e in evs if e.type == "saw_body"}
    assert saw == {"Yellow": {"victim": "Red", "room": "Bridge"},
                   "Blue": {"victim": "Red", "room": "Bridge"}}
    assert all(e.visible_to == (e.actor,) for e in evs if e.type == "saw_body")
    assert s.seen_bodies == {"Yellow": ["Red"], "Blue": ["Red"]}
    evs, s = eng.resolve_tick(s, {"Green": call("move", to="Bridge")})
    assert [(e.actor, e.payload["victim"]) for e in evs if e.type == "saw_body"] == [("Green", "Red")]


def test_killed_agent_action_dropped():                  # Review Focus 3
    # Yellow and Blue alone in a room with an older body; Yellow kills Blue, Blue tries to report
    eng, s = engine_with(positions={"Yellow": "Infirmary", "Blue": "Infirmary"}, roles=ROLES,
                         bodies={"Green": "Infirmary"}, kill_cooldown=0)
    assert eng.validate(s, "Blue", call("report")) is None
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Blue"), "Blue": call("report")})
    assert any(e.type == "killed" for e in evs)
    assert not any(e.actor == "Blue" for e in evs if e.type != "killed")
    assert not any(e.type == "meeting_started" for e in evs)
    assert s.meeting is None and s.phase == Phase.FREE_ROAM


def test_killed_agent_continuing_intent_dropped():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Blue": "Bridge"}, roles=ROLES,
                         kill_cooldown=0)
    evs, s = eng.resolve_tick(s, {"Blue": call("move", to="Engine Room")})
    s.agents["Yellow"].room = s.agents["Blue"].room  # test-only: catch up with Blue
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Blue")})
    assert not any(e.actor == "Blue" for e in evs if e.type != "killed")
    assert s.agents["Blue"].intent is None and s.bodies["Blue"].room == s.agents["Yellow"].room


def test_killed_shared_task_partner_gives_no_progress():
    # KILL (bucket 20) resolves before STATION (40): the dead partner never works this tick
    eng, s = engine_with(positions={"Red": "Research Lab", "Blue": "Research Lab",
                                    "Yellow": "Research Lab"}, roles=ROLES,
                         tasks={"Red": ["centrifuge"], "Blue": ["centrifuge"]}, kill_cooldown=0)
    both = {"Red": call("do_task", station="lab_centrifuge"),
            "Blue": call("do_task", station="lab_centrifuge")}
    _, s = eng.resolve_tick(s, both)
    assert s.agents["Red"].tasks[0].ticks_done == 1
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Blue")})
    assert [e.actor for e in evs if e.type == "task_worked"] == ["Red"]
    assert s.agents["Red"].tasks[0].ticks_done == 1 and not s.agents["Red"].tasks[0].done
    assert s.task_done == 0 and s.agents["Red"].intent.action == "do_task"


def test_report_starts_meeting_at_end_of_tick():
    eng, s = engine_with(positions={"Red": "Infirmary", "Blue": "Bridge"}, roles=ROLES,
                         bodies={"Green": "Infirmary"})
    assert eng.validate(s, "Blue", call("report")) is not None      # no body in Bridge
    evs, s = eng.resolve_tick(s, {"Red": call("report"), "Blue": call("move", to="Engine Room")})
    req = next(e for e in evs if e.type == "meeting_requested")
    assert req.payload == {"caller": "Red", "reason": "report", "body": "Green"}
    assert req.visible_to == () and not req.public
    started = next(e for e in evs if e.type == "meeting_started")
    assert started.public and started.payload["caller"] == "Red"
    assert started.payload["reason"] == "report" and started.payload["body"] == "Green"
    assert started.payload["alive"] == s.alive_ids()
    assert s.phase == Phase.MEETING and s.meeting.caller == "Red" and s.meeting.body == "Green"
    assert all(a.intent is None for a in s.agents.values())     # Blue's move intent cleared
    types = [e.type for e in evs]
    assert types.index("meeting_started") < types.index("phase_changed") < types.index("tick_ended")


def test_emergency_rules():
    eng, s = engine_with(positions={"Blue": "Bridge"}, roles=ROLES)
    assert eng.validate(s, "Red", call("emergency_meeting")) is None   # Red at the button
    assert eng.validate(s, "Blue", call("emergency_meeting")) is not None
    eng, s = engine_with(roles=ROLES, sabotages={"reactor": {"deadline_tick": 12}})
    assert eng.validate(s, "Red", call("emergency_meeting")) is not None   # critical sabotage
    eng, s = engine_with(roles=ROLES, sabotages={"lights": {}})
    assert eng.validate(s, "Red", call("emergency_meeting")) is None
    evs, s = eng.resolve_tick(s, {"Red": call("emergency_meeting")})
    assert s.meeting.reason == "emergency" and s.meeting.body is None
    assert s.agents["Red"].emergency_left == 0


def test_parity_win_beats_report_same_tick():           # Review Focus 1
    # 2 impostors, 3 crew alive; Yellow's kill makes 2v2 while Blue reports another body
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge", "Blue": "Infirmary"},
                         roles=ROLES, bodies={"Green": "Infirmary", "Purple": "Cargo Bay",
                                              "Cyan": "Cargo Bay"}, kill_cooldown=0)
    assert (len(s.impostors_alive()), len(s.others_alive())) == (2, 3)
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red"), "Blue": call("report")})
    assert any(e.type == "meeting_requested" for e in evs)
    assert s.outcome is not None and s.outcome.winner == "impostors"
    assert s.phase == Phase.ENDED and s.meeting is None
    assert not any(e.type == "meeting_started" for e in evs)
    ended = next(e for e in evs if e.type == "match_ended")
    assert ended.public and ended.payload["outcome"]["winner"] == "impostors"
    phase = [e for e in evs if e.type == "phase_changed"]
    assert [e.payload["phase"] for e in phase] == ["ended"] and phase[0].public


def test_crew_win_when_no_impostors_alive():
    eng, s = engine_with(roles=ROLES, bodies={"Yellow": "Bridge", "Orange": "Bridge"})
    evs, s = eng.resolve_tick(s, {})
    assert s.outcome.winner == "crew" and s.phase == Phase.ENDED
    assert eng.check_win(s) == s.outcome


def test_double_report_one_meeting():                   # Review Focus 2
    callers = set()
    for seed in range(1, 30):
        eng, s = engine_with(positions={"Red": "Infirmary", "Blue": "Mess Hall"}, roles=ROLES,
                             bodies={"Green": "Infirmary"}, seed=seed)
        order = _tick_order(eng, s)
        first, second = sorted(["Red", "Blue"], key=order.index)
        evs, s = eng.resolve_tick(s, {"Red": call("report"), "Blue": call("emergency_meeting")})
        started = [e for e in evs if e.type == "meeting_started"]
        assert len(started) == 1 and started[0].payload["caller"] == first
        assert s.meeting.caller == first
        rejected = [e for e in evs if e.type == "intent_failed"]
        assert [(e.actor, e.payload["reason"], e.visible_to) for e in rejected] == [
            (second, "meeting_already_called", (second,))]
        # a losing emergency call does not use up the button
        assert s.agents["Blue"].emergency_left == (0 if first == "Blue" else 1)
        callers.add(first)
        if callers == {"Red", "Blue"}:
            break
    assert callers == {"Red", "Blue"}   # both orderings exercised


def test_two_reports_one_meeting():
    eng, s = engine_with(positions={"Red": "Infirmary", "Blue": "Infirmary"}, roles=ROLES,
                         bodies={"Green": "Infirmary"})
    first = sorted(["Red", "Blue"], key=_tick_order(eng, s).index)[0]
    evs, s = eng.resolve_tick(s, {"Red": call("report"), "Blue": call("report")})
    assert [e.payload["caller"] for e in evs if e.type == "meeting_started"] == [first]


def test_dead_first_reporter_yields_to_next_request():
    # the first requester is killed later in the tick: the next live request wins
    for seed in range(1, 40):
        eng, s = engine_with(positions={"Red": "Infirmary", "Yellow": "Infirmary",
                                        "Blue": "Mess Hall"}, roles=ROLES,
                             bodies={"Green": "Infirmary"}, seed=seed, kill_cooldown=0)
        order = _tick_order(eng, s)
        if order.index("Red") < order.index("Blue"):
            break
    evs, s = eng.resolve_tick(s, {"Red": call("report"), "Blue": call("emergency_meeting"),
                                  "Yellow": call("kill", target="Red")})
    assert [e.payload["caller"] for e in evs if e.type == "meeting_started"] == ["Blue"]
    assert not any(e.type == "intent_failed" for e in evs)


def test_continuing_intent_in_wrong_phase_fails():
    eng, s = engine_with(roles=ROLES)
    _, s = eng.resolve_tick(s, {"Blue": call("wait", ticks=3)})
    s.phase = Phase.MEETING  # test-only: an intent survived into a phase its action can't run in
    evs, s = eng.resolve_tick(s, {})
    fail = next(e for e in evs if e.type == "intent_failed")
    assert fail.actor == "Blue" and fail.payload["reason"] == "phase"
    assert s.agents["Blue"].intent is None


def test_fold_reproduces_kill_and_meeting():
    from tests.helpers import seq
    from tip.core.state import fold
    eng, s0 = engine_with(positions={"Yellow": "Infirmary", "Red": "Infirmary", "Blue": "Infirmary"},
                          roles=ROLES, kill_cooldown=0)
    evs1, s1 = eng.resolve_tick(s0, {"Yellow": call("kill", target="Red")})
    evs2, s2 = eng.resolve_tick(s1, {"Blue": call("report")})
    assert fold(seq(evs1 + evs2), s0) == s2
    assert s2.meeting.body == "Red"
