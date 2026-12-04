"""Tracking bug, camera hack, cloak (name redaction) and the shield pulse."""
from tests.helpers import DATA_DIR, call, engine_with, make_prompt_inputs, only_impostors
from tip.agents.prompt import default_renderer
from tip.perception.observe import ObservedEvent, build_observation, can_see
from tip.rules.base import CLOAKED

CREW = {"Red": "crew", "Blue": "crew", "Green": "crew"}


def _holder(power, roles=None, **rules):
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Medbay"},
                         roles=roles or CREW, **rules)
    s.agents["Red"].powers = [power]
    return eng, s


def _run(eng, s, calls, ticks):
    out = []
    for i in range(ticks):
        evs, s = eng.resolve_tick(s, calls if i == 0 else {})
        out.append(evs)
    return out, s


# -- tracking bug --
def test_bug_reports_exactly_bug_ticks_then_stops_and_target_never_told():
    eng, s = _holder("tracking_bug", bug_ticks=3)
    s.agents["Blue"].intent = None
    per_tick, s = _run(eng, s, {"Red": call("plant_bug", target="Blue")}, 6)
    counts = [len([e for e in evs if e.type == "bug_report"]) for evs in per_tick]
    assert counts == [1, 1, 1, 0, 0, 0]
    assert s.agents["Red"].powers == []
    for evs in per_tick:
        for e in evs:
            if e.type in ("bug_planted", "bug_report"):
                assert e.visible_to == ("Red",) and not e.public
                assert not can_see(_ev(e), "Blue")


def _ev(e):
    from tip.core.events import Event
    return Event(seq=1, **e.model_dump())


def test_bug_report_follows_target_and_action():
    eng, s = _holder("tracking_bug", bug_ticks=3)
    s.agents["Blue"].intent = None
    per_tick, s = _run(eng, s, {"Red": call("plant_bug", target="Blue")}, 1)
    rep = next(e for e in per_tick[0] if e.type == "bug_report")
    assert rep.payload == {"target": "Blue", "room": "Bridge", "action": None}
    evs, s = eng.resolve_tick(s, {"Blue": call("wait", ticks=3)})
    rep = next(e for e in evs if e.type == "bug_report")
    assert rep.payload["action"] == "wait"
    text = default_renderer().render(_obs_event(rep), "Red")
    assert "Blue" in text and "wait" in text
    # a dead target ends the reports quietly
    s.agents["Blue"].alive = False
    evs, s = eng.resolve_tick(s, {})
    assert not [e for e in evs if e.type == "bug_report"]


def _obs_event(e):
    return ObservedEvent(seq=1, tick=e.tick, phase=e.phase, type=e.type, actor=e.actor,
                         payload=dict(e.payload))


# -- camera hack --
def test_camera_hack_feeds_all_rooms_for_its_ticks_with_bodies_and_kills():
    eng, s = _holder("camera_hack", roles=only_impostors("Orange"), camera_hack_ticks=2)
    s.agents["Orange"].room = "Medbay"
    s.agents["Orange"].kill_ready_tick = 0
    per_tick, s = _run(eng, s, {"Red": call("camera_hack"), "Orange": call("kill", target="Green")}, 4)
    feeds = [[e for e in evs if e.type == "camera_hack_feed"] for evs in per_tick]
    assert [len(f) for f in feeds] == [1, 1, 0, 0]
    first = feeds[0][0]
    assert first.visible_to == ("Red",)
    assert set(first.payload["rooms"]) == set(eng.map.rooms)
    assert first.payload["rooms"]["Bridge"] == ["Red", "Blue"]
    assert first.payload["kills"] == [{"killer": "Orange", "victim": "Green", "room": "Medbay"}]
    assert first.payload["bodies"] == {"Medbay": ["Green"]}
    assert feeds[1][0].payload["kills"] == [] and feeds[1][0].payload["bodies"] == {"Medbay": ["Green"]}
    text = default_renderer().render(_obs_event(first), "Red")
    assert "Bridge: you, Blue" in text and "Orange killed Green in Medbay" in text
    assert "camera_hack" not in [o.type for o in eng.allowed_actions(s, "Red")]


# -- cloak --
def _cloaked_state(**kw):
    roles = only_impostors("Orange")
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=roles, **kw)
    s.agents["Red"].powers = ["cloak"]
    return eng, s


def test_cloak_redacts_movement_for_its_duration_then_names_return():
    eng, s = _cloaked_state(cloak_ticks=3)
    evs, s = eng.resolve_tick(s, {"Red": call("cloak")})
    cl = next(e for e in evs if e.type == "cloaked")
    assert cl.visible_to == ("Red",) and cl.payload["until"] == 3
    seen = []
    moves = ["Mess Hall", "Bridge", "Mess Hall", "Bridge"]
    for to in moves:
        evs, s = eng.resolve_tick(s, {"Red": call("move", to=to)})
        seen.append([e.payload["who"] for e in evs if e.type in ("seen_leave", "seen_enter")])
    assert set(seen[0] + seen[1] + seen[2]) == {CLOAKED}  # the 3 ticks after the one it was put on
    assert "Red" in seen[3] and CLOAKED not in seen[3]
    text = default_renderer().render(_fake("seen_enter", {"who": CLOAKED, "from": "Bridge"}), "Blue")
    assert text.endswith("a cloaked figure entered from Bridge.")


def _fake(type_, payload):
    return ObservedEvent(seq=1, tick=0, phase="free_roam", type=type_, actor=None, payload=payload)


def test_cloak_redacts_working_kill_witnesses_and_talking():
    eng, s = _cloaked_state()
    s.agents["Red"].tasks = []
    # a cloaked impostor kills in front of a witness, and a cloaked player talks
    s.agents["Orange"].powers = ["cloak"]
    s.agents["Orange"].kill_ready_tick = 0
    s.agents["Green"].room = "Bridge"
    _, s = eng.resolve_tick(s, {"Orange": call("cloak")})
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Green")})
    wk = {o: e.payload for e in evs if e.type == "witnessed_kill" for o in e.visible_to}
    assert wk["Red"]["killer"] == CLOAKED and wk["Blue"]["killer"] == CLOAKED
    assert wk["Red"]["victim"] == "Green"
    text = default_renderer().render(_obs_event(next(e for e in evs if e.type == "witnessed_kill")), "Red")
    assert "You saw a cloaked figure kill Green." in text


def test_cloak_redacts_working_and_talking():
    eng, s = _cloaked_state()
    s.agents["Red"].powers = ["cloak"]
    s.agents["Blue"].powers = []
    s.agents["Orange"].tasks = []
    s.agents["Blue"].room = "Bridge"
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    # working: Red works at the bridge chart
    from tip.core.state import TaskProgress
    s.agents["Red"].tasks = [TaskProgress(task_id="chart_course", fake=False)]
    evs, s = eng.resolve_tick(s, {"Red": call("do_task", station="bridge_chart")})
    working = {o: e.payload for e in evs if e.type == "seen_working" for o in e.visible_to}
    assert working["Blue"]["who"] == CLOAKED and working["Orange"]["who"] == CLOAKED
    # talking: Red talks to Blue; Orange sees "a" cloaked, "b" Blue
    s.agents["Red"].intent = None
    evs, s = eng.resolve_tick(s, {"Red": call("say", to="Blue", private=True, text="hi")})
    talk = [e for e in evs if e.type == "seen_talking"]
    assert talk and talk[0].payload["a"] == CLOAKED and talk[0].payload["b"] == "Blue"
    msg = next(e for e in evs if e.type == "said" and e.actor is None)
    assert msg.payload["from"] == CLOAKED and msg.visible_to == ("Blue",)


def test_cloak_with_lights_shows_someone_never_the_name():
    eng, s = _cloaked_state(sabotages={"lights": {}})
    s.agents["Red"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    evs, _ = eng.resolve_tick(s, {"Red": call("move", to="Mess Hall")})
    who = {o: e.payload["who"] for e in evs if e.type == "seen_leave" for o in e.visible_to}
    assert who["Blue"] == "someone"  # in the dark: lights win
    assert who["Orange"] == CLOAKED  # sees in the dark: the cloak still hides the name
    assert all("Red" != w for w in who.values())


def test_cloak_in_observation_here_and_prompt():
    from tests.rules.test_powers import eng_prompt
    eng, s = _cloaked_state()
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    obs = build_observation(s, [], "Blue")
    assert set(obs.self_view.here) == {CLOAKED, "Orange"}
    prompt = eng_prompt(make_prompt_inputs(eng, s, "Blue"))
    assert "a cloaked figure" in prompt and CLOAKED not in prompt
    assert "Red" not in build_observation(s, [], "Blue").self_view.here


# -- shield pulse --
def _shield_state(**rules):
    eng, s = engine_with(positions={"Orange": "Bridge", "Blue": "Bridge", "Red": "Bridge"},
                         roles=only_impostors("Orange"), **rules)
    s.agents["Blue"].powers = ["shield_pulse"]
    s.agents["Orange"].kill_ready_tick = 0
    return eng, s


def test_shield_blocks_once_then_second_kill_works():
    eng, s = _shield_state(kill_cooldown=4)
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")})
    assert s.agents["Blue"].alive and s.agents["Blue"].powers == [] and not s.bodies
    assert not [e for e in evs if e.type in ("killed", "witnessed_kill")]
    sb = next(e for e in evs if e.type == "shield_blocked")
    assert sb.visible_to == ("Blue",) and sb.payload == {"attacker": "Orange"}
    kf = next(e for e in evs if e.type == "kill_failed")
    assert kf.visible_to == ("Orange",) and kf.payload["victim"] == "Blue"
    assert s.agents["Orange"].kill_ready_tick == 4  # cooldown as if the kill had worked
    assert "kill" not in [o.type for o in eng.allowed_actions(s, "Orange")]
    s.tick = 4
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")})
    assert not s.agents["Blue"].alive and [e for e in evs if e.type == "killed"]


def test_shield_witnesses_and_everyone_else_see_nothing():
    eng, s = _shield_state()
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")})
    for who in ("Red", "Green", "Yellow"):
        seen = [e for e in evs if can_see(_ev(e), who)]
        assert not [e for e in seen if e.type in ("shield_blocked", "kill_failed", "witnessed_kill")]
    texts = [default_renderer().render(_obs_event(e), "Blue") for e in evs if e.type == "shield_blocked"]
    assert "Orange tried to kill you" in texts[0]
    text = default_renderer().render(_obs_event(next(e for e in evs if e.type == "kill_failed")), "Orange")
    assert "failed" in text


def test_shield_attacker_redacted_by_lights_and_cloak():
    eng, s = _shield_state(sabotages={"lights": {}})
    evs, _ = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")})
    assert next(e for e in evs if e.type == "shield_blocked").payload["attacker"] == "someone"
    eng, s = _shield_state()
    s.agents["Orange"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Orange": call("cloak")})
    evs, _ = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")})
    assert next(e for e in evs if e.type == "shield_blocked").payload["attacker"] == CLOAKED


def test_shield_blocks_nanobot_trigger_and_nanobots_end():
    eng, s = _shield_state()
    s.agents["Orange"].powers = ["nanobots"]
    s.agents["Orange"].kill_ready_tick = 9
    _, s = eng.resolve_tick(s, {"Orange": call("inject_nanobots", target="Blue", text="obey")})
    while s.tick < 4:  # the wait is over: the window is open
        _, s = eng.resolve_tick(s, {})
    s.agents["Blue"].room = "Medbay"
    s.agents["Green"].room = "Medbay"
    evs, s = eng.resolve_tick(s, {"Orange": call("trigger_nanobots")})
    assert s.agents["Blue"].alive and s.agents["Blue"].powers == []
    assert not [e for e in evs if e.type in ("killed", "collapsed", "nanobots_injected")]
    assert [e for e in evs if e.type == "shield_blocked" and e.visible_to == ("Blue",)]
    assert not [e for e in evs if can_see(_ev(e), "Green") and e.type in ("collapsed", "shield_blocked")]
    assert s.agents["Orange"].kill_ready_tick == 9
    assert "trigger_nanobots" not in [o.type for o in eng.allowed_actions(s, "Orange")]


def test_shield_is_passive_and_has_texts():
    import yaml
    eng, s = _shield_state()
    assert "shield_pulse" not in [o.type for o in eng.allowed_actions(s, "Blue")]
    texts = yaml.safe_load((DATA_DIR / "prompts/defaults/powers.yaml").read_text(encoding="utf-8"))
    assert texts["shield_pulse_found"] and "on its own" in texts["shield_pulse_how"]
    from tests.rules.test_powers import eng_prompt
    assert texts["shield_pulse_how"] in eng_prompt(make_prompt_inputs(eng, s, "Blue"))


# -- cloak in action choices and their resolution --
def _figure_state(**rules):
    """Orange (impostor) and Blue in Bridge with a cloaked Red; Red wore the cloak at tick 0."""
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"), **rules)
    s.agents["Red"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    s.agents["Orange"].kill_ready_tick = 0
    return eng, s


def _all_choice_values(eng, s, who):
    return {o.type: [v for vals in o.choices.values() for v in vals]
            for o in eng.allowed_actions(s, who)}


def test_choices_show_a_cloaked_player_only_as_the_token_once():
    eng, s = _figure_state()
    s.agents["Orange"].powers = ["nanobots"]
    s.agents["Blue"].powers = ["tracking_bug"]
    opts = {o.type: o for o in eng.allowed_actions(s, "Orange")}
    assert opts["say"].choices["to"].count(CLOAKED) == 1 and "Red" not in opts["say"].choices["to"]
    for action in ("follow", "buddy", "kill", "inject_nanobots"):
        assert opts[action].choices["target"].count(CLOAKED) == 1, action
        assert "Red" not in opts[action].choices["target"], action
    assert "Blue" in opts["say"].choices["to"]
    bug = {o.type: o for o in eng.allowed_actions(s, "Blue")}["plant_bug"]
    assert CLOAKED in bug.choices["target"] and "Red" not in bug.choices["target"]
    # the wearer's own view: others by their names
    assert "Red" not in str(_all_choice_values(eng, s, "Red"))
    # the prompt shows the words
    from tests.rules.test_powers import eng_prompt
    prompt = eng_prompt(make_prompt_inputs(eng, s, "Orange"))
    assert "a cloaked figure" in prompt and '"target": ["Red"' not in prompt


def _seen(evs, s, who):
    """What `who` is shown of these events (the observation applies the cloak marker)."""
    from tests.helpers import seq
    return build_observation(s, seq(evs), who).events


def test_choosing_the_token_resolves_and_events_never_name_the_real_player():
    eng, s = _figure_state()
    say = call("say", to=CLOAKED, private=True, text="hi")
    assert eng.validate(s, "Orange", say) is None
    evs, s = eng.resolve_tick(s, {"Orange": say})
    mine = _seen(evs, s, "Orange")
    assert "Red" not in str([e.payload for e in mine])
    assert next(e for e in mine if e.type == "said").payload["to"] == CLOAKED
    theirs = next(e for e in _seen(evs, s, "Red") if e.type == "said")
    assert theirs.payload["to"] == "Red" and "_alias" not in theirs.payload
    truth = next(e for e in evs if e.type == "said" and e.actor == "Orange")
    assert truth.payload["to"] == "Red"  # the truth: the real player


def test_kill_by_token_kills_the_figure_without_naming_them_to_the_killer():
    eng, s = _figure_state()
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target=CLOAKED)})
    assert not s.agents["Red"].alive
    # bodies are identified up close (lights policy), so `saw_body` still names the victim
    assert "Red" not in str([e.payload for e in _seen(evs, s, "Orange") if e.type != "saw_body"])
    wk = [e for e in evs if e.type == "witnessed_kill"]
    assert wk and all(e.payload["victim"] == CLOAKED for e in wk)


def test_token_with_nobody_cloaked_is_rejected_and_first_cloaked_wins():
    eng, s = engine_with(positions={"Orange": "Bridge", "Blue": "Bridge"},
                         roles=only_impostors("Orange"))
    assert eng.validate(s, "Orange", call("say", to=CLOAKED, text="x")) is not None
    eng, s = _figure_state()
    s.agents["Blue"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Blue": call("cloak")})
    choices = next(o for o in eng.allowed_actions(s, "Orange") if o.type == "say").choices["to"]
    assert choices.count(CLOAKED) == 1
    evs, s = eng.resolve_tick(s, {"Orange": call("say", to=CLOAKED, private=True, text="x")})
    first = [a for a in s.agents if a in ("Red", "Blue")][0]  # the first in the stable order
    sent = next(e for e in evs if e.type == "said" and e.actor == "Orange")
    assert sent.payload["to"] == first


def test_follow_the_figure_shows_the_token_intent():
    eng, s = _figure_state()
    evs, s = eng.resolve_tick(s, {"Orange": call("follow", target=CLOAKED, ticks=3),
                                  "Red": call("move", to="Mess Hall")})
    assert s.agents["Orange"].room == "Mess Hall"  # tailed the figure
    obs = build_observation(s, [], "Orange")
    assert obs.self_view.intent is not None and obs.self_view.intent.args["target"] == CLOAKED
    assert "Red" not in str([e.payload for e in _seen(evs, s, "Orange")])


def test_nanobots_inject_on_the_figure_and_notices_by_perception():
    eng, s = _figure_state()
    s.agents["Orange"].powers = ["nanobots"]
    evs, s = eng.resolve_tick(s, {"Orange": call("inject_nanobots", target=CLOAKED, text="obey")})
    mine = next(e for e in _seen(evs, s, "Orange") if e.type == "nanobots_injected")
    assert mine.payload["target"] == CLOAKED
    assert s.effects["nanobots"]["Orange"]["target"] == "Red"
    # a cloaked holder is a cloaked figure to the target
    eng, s = _figure_state()
    s.agents["Red"].powers = ["nanobots"]
    evs, s = eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text="obey")})
    theirs = next(e for e in evs if e.type == "nanobots_injected" and e.visible_to == ("Blue",))
    assert theirs.payload["holder"] == CLOAKED


def test_bug_on_the_figure_reports_the_token():
    eng, s = _figure_state()
    s.agents["Blue"].powers = ["tracking_bug"]
    evs, s = eng.resolve_tick(s, {"Blue": call("plant_bug", target=CLOAKED)})
    assert s.effects["bug"]["Blue"]["target"] == "Red"
    assert "Red" not in str([e.payload for e in _seen(evs, s, "Blue")])
    assert next(e for e in evs if e.type == "bug_report").payload["target"] == CLOAKED


# -- nanobots: holder dies, salience, wording --
def test_target_is_told_when_the_window_closes_after_the_holder_died():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"}, roles=CREW)
    s.agents["Red"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text="x")})
    s.agents["Red"].alive = False
    allevs = []
    while s.tick < 8:
        evs, s = eng.resolve_tick(s, {})
        allevs += evs
    exp = [e for e in allevs if e.type == "nanobots_expired"]
    assert [e.visible_to for e in exp] == [("Blue",)] and exp[0].tick == 6
    assert not [e for e in allevs if e.type == "nanobots_armed"]
    assert "nanobots" not in s.effects or "Red" not in s.effects["nanobots"]


def test_power_salience_reasons():
    from tip.agents.schedule import should_decide
    eng, s = _shield_state()
    s.agents["Orange"].powers = ["nanobots"]
    s.agents["Blue"].intent = s.agents["Orange"].intent = None
    evs, s2 = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")})
    log = _seq(evs)
    assert should_decide(s2, "Blue", log, eng.cfg.rules, ["shield_blocked"]) == "shield_blocked"
    assert should_decide(s2, "Orange", log, eng.cfg.rules, ["kill_failed"]) == "kill_failed"
    eng, s = _shield_state()
    s.agents["Orange"].powers = ["nanobots"]
    evs, s2 = eng.resolve_tick(s, {"Orange": call("inject_nanobots", target="Blue", text="x")})
    log = _seq(evs)
    assert should_decide(s2, "Blue", log, eng.cfg.rules, ["nanobots_injected"]) == "nanobots_injected"
    assert should_decide(s2, "Orange", log, eng.cfg.rules, ["nanobots_injected"]) is None
    while s2.tick < 4:
        evs, s2 = eng.resolve_tick(s2, {})
        log = _seq(evs)
    armed = [e for e in log if e.type == "nanobots_armed"]
    assert armed
    s2.agents["Orange"].intent = None
    assert should_decide(s2, "Orange", log, eng.cfg.rules, ["nanobots_armed"]) == "nanobots_armed"
    import yaml
    reasons = yaml.safe_load((DATA_DIR / "prompts/defaults/reasons.yaml").read_text(encoding="utf-8"))
    assert {"nanobots_injected", "nanobots_armed", "shield_blocked", "kill_failed"} <= set(reasons)


def _seq(evs):
    from tests.helpers import seq
    return seq(evs)


def test_bug_report_action_in_plain_words_and_cloaked_text_uses_no_fixed_phrase():
    line = default_renderer().render(_fake("bug_report", {"target": "Blue", "room": "Bridge",
                                                          "action": "do_task"}), "Red")
    assert "do task" in line and "do_task" not in line
    import yaml
    texts = yaml.safe_load((DATA_DIR / "prompts/defaults/event_text.yaml").read_text(encoding="utf-8"))
    assert "cloaked figure" not in texts["cloaked"]
    assert [k for k, v in texts.items() if "cloaked figure" in str(v)] == ["_cloaked"]


def _run_to(eng, s, tick):
    allevs = []
    while s.tick < tick:
        evs, s = eng.resolve_tick(s, {})
        allevs += evs
    return allevs, s


def test_no_real_id_after_the_cloak_ends_for_bug_and_nanobots():
    eng, s = _figure_state(cloak_ticks=1, bug_ticks=6)
    s.agents["Blue"].powers = ["tracking_bug"]
    s.agents["Orange"].powers = ["nanobots"]
    evs, s = eng.resolve_tick(s, {"Blue": call("plant_bug", target=CLOAKED),
                                  "Orange": call("inject_nanobots", target=CLOAKED, text="x")})
    later, s = _run_to(eng, s, 9)
    assert not eng_cloaked(s)  # the cloak is long over
    everything = evs + later
    reports = [e for e in everything if e.type == "bug_report"]
    assert len(reports) == 6 and {e.payload["target"] for e in reports} == {CLOAKED}
    armed = next(e for e in everything if e.type == "nanobots_armed")
    assert armed.payload["target"] == CLOAKED
    exp = [e for e in everything if e.type == "nanobots_expired"]
    assert {e.payload["target"] for e in exp if e.visible_to == ("Orange",)} == {CLOAKED}


def eng_cloaked(s):
    from tip.rules.base import is_cloaked
    return is_cloaked(s, "Red")


def test_trigger_hint_and_target_notice_keep_what_was_seen():
    eng, s = _figure_state(cloak_ticks=1)
    s.agents["Red"].powers = ["nanobots"]
    s.agents["Orange"].powers = []
    s.tick = 0
    _, s = eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text="x")})
    # Red is cloaked: Blue saw "a cloaked figure"; the cloak then ends
    later, s = _run_to(eng, s, 8)
    exp = [e for e in later if e.type == "nanobots_expired" and e.visible_to == ("Blue",)]
    assert exp and exp[0].payload["holder"] == CLOAKED
    # a hint: the holder saw Blue by name
    eng, s = _figure_state()
    s.agents["Orange"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Orange": call("inject_nanobots", target=CLOAKED, text="x")})
    _, s = _run_to(eng, s, 5)
    hint = next(o for o in eng.allowed_actions(s, "Orange") if o.type == "trigger_nanobots").hint
    assert "Red" not in hint and "_cloaked" not in hint and "the person you injected" in hint


def test_real_id_of_a_cloaked_player_is_rejected_like_an_absent_player():
    eng, s = _figure_state()
    # Red (cloaked, in the room) vs Green (not in the room): the same kind of reason
    far = eng.validate(s, "Orange", call("say", to="Green", text="x"))
    near = eng.validate(s, "Orange", call("say", to="Red", text="x"))
    assert near is not None and near.replace("Red", "Green") == far
    kill_near = eng.validate(s, "Orange", call("kill", target="Red"))
    kill_far = eng.validate(s, "Orange", call("kill", target="Green"))
    assert kill_near is not None and kill_near.replace("Red", "Green") == kill_far
    evs, s2 = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    assert s2.agents["Red"].alive
    rej = next(e for e in evs if e.type == "action_rejected")
    assert rej.payload["reason"] == kill_near and "absent" not in rej.payload["reason"]


def test_nanobot_notices_are_not_lost_across_a_meeting():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"}, roles=CREW)
    s.agents["Red"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text="x")})
    from tip.core.events import Phase
    s.phase = Phase.MEETING  # the ticks around the notice tick pass in a meeting
    skipped, s = _run_to(eng, s, 5)
    assert not [e for e in skipped if e.type in ("nanobots_armed", "nanobots_expired")]
    s.phase = Phase.FREE_ROAM
    evs, s = eng.resolve_tick(s, {})
    types = [e.type for e in evs]
    assert "nanobots_armed" in types and "nanobots_expired" not in types  # tick 5: window open


def test_free_roster_args_and_free_text_are_not_aliased():
    eng, s = _figure_state()
    # a text that equals the real id of the cloaked player stays as it was written
    evs, s2 = eng.resolve_tick(s, {"Orange": call("say", to="Blue", private=True, text="Red")})
    msg = next(e for e in _seen(evs, s2, "Orange") if e.type == "said")
    assert msg.payload["text"] == "Red"
    # a free-text arg named like a room target is never read as one
    assert eng.validate(s, "Orange", call("say", to="Blue", text="_cloaked")) is None


def test_intent_keeps_showing_the_token_after_the_cloak_ends():
    eng, s = _figure_state(cloak_ticks=1)
    _, s = eng.resolve_tick(s, {"Orange": call("follow", target=CLOAKED, ticks=5)})
    assert build_observation(s, [], "Orange").self_view.intent.args["target"] == CLOAKED
    from tip.rules.base import is_cloaked
    while is_cloaked(s, "Red"):
        _, s = eng.resolve_tick(s, {})
    assert s.agents["Orange"].intent is not None
    assert build_observation(s, [], "Orange").self_view.intent.args["target"] == CLOAKED


def test_armed_is_not_sent_once_the_window_is_over():
    from tip.core.events import Phase
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"}, roles=CREW)
    s.agents["Red"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text="x")})
    s.phase = Phase.MEETING
    _, s = _run_to(eng, s, 7)  # the whole window passes in a meeting
    s.phase = Phase.FREE_ROAM
    evs, s = eng.resolve_tick(s, {})
    types = [e.type for e in evs]
    assert "nanobots_expired" in types and "nanobots_armed" not in types
