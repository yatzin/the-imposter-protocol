from tip.core.registry import POWERS
from tip.core.state import fold
from tests.helpers import call, engine_with, make_prompt_inputs, only_impostors, seq
from tip.agents.prompt import default_renderer
from tip.perception.observe import build_observation
from tip.rules.actions.social import TEXT_MAX

CREW = {"Red": "crew", "Blue": "crew", "Green": "crew"}


def _finish_task(eng, s, who="Red", room="Bridge", station="bridge_chart"):
    s.agents[who].room = room
    return eng.resolve_tick(s, {who: call("do_task", station=station)})


def _crew_state(**rules):
    return engine_with(positions={"Red": "Bridge", "Blue": "Bridge"}, roles=CREW,
                       tasks={"Red": ["chart_course"], "Blue": ["chart_course"]}, **rules)


def test_registry_has_powers():
    from tip.core.registry import load_plugins
    load_plugins()
    assert {"nanobots", "last_words", "tracking_bug", "camera_hack", "cloak",
            "shield_pulse"} <= set(POWERS.names())
    assert POWERS.get("shield_pulse").actions == ()
    assert POWERS.get("nanobots").actions == ("inject_nanobots", "trigger_nanobots")


def test_chance_100_grants_private_and_chance_0_never():
    eng, s = _crew_state(power_chance=100, power_deck=["nanobots"])
    evs, s = _finish_task(eng, s)
    g = [e for e in evs if e.type == "power_granted"]
    assert len(g) == 1 and g[0].visible_to == ("Red",) and not g[0].public
    assert s.agents["Red"].powers == ["nanobots"] and s.powers_granted == 1
    eng, s = _crew_state(power_chance=0)
    evs, s = _finish_task(eng, s)
    assert not [e for e in evs if e.type == "power_granted"]


def _two_final_tasks(**rules):
    eng, s = engine_with(positions={"Red": "Bridge"}, roles=CREW, power_chance=100,
                         tasks={"Red": ["chart_course", "chart_course"]}, **rules)
    done = []
    for _ in range(2):
        evs, s = _finish_task(eng, s)
        done.append([e for e in evs if e.type == "task_completed" and e.payload.get("final")])
        s.agents["Red"].intent = None
    return done, s


def test_caps():
    eng, s = _crew_state(power_chance=100, powers_per_game=1, power_deck=["nanobots", "last_words"])
    _, s = _finish_task(eng, s, "Red")
    evs, s = _finish_task(eng, s, "Blue")
    assert [e for e in evs if e.type == "task_completed" and e.payload.get("final")]
    assert not [e for e in evs if e.type == "power_granted"] and s.powers_granted == 1
    # per-player cap 1: the second final completion really happens, and grants nothing
    done, s = _two_final_tasks(powers_per_game=5)
    assert len(done[0]) == 1 and len(done[1]) == 1
    assert s.agents["Red"].powers_received == 1 and len(s.agents["Red"].powers) == 1
    # control: cap 2 grants twice, two different powers
    done, s = _two_final_tasks(powers_per_game=5, powers_per_player=2)
    assert len(done[0]) == 1 and len(done[1]) == 1
    assert s.agents["Red"].powers_received == 2 and len(set(s.agents["Red"].power_history)) == 2


def test_powers_off_and_seeded():
    eng, s = _crew_state(power_chance=100, powers=False)
    evs, _ = _finish_task(eng, s)
    assert not [e for e in evs if e.type == "power_granted"]
    got = []
    for _ in range(2):
        eng, s = _crew_state(power_chance=100)
        _, s = _finish_task(eng, s)
        got.append(s.agents["Red"].powers)
    assert got[0] == got[1] and len(got[0]) == 1


def _holder(power, **rules):
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge"},
                         roles=CREW, **rules)
    s.agents["Red"].powers = [power]
    return eng, s


def test_actions_only_for_holder_and_unused():
    eng, s = _holder("nanobots")
    assert "inject_nanobots" in [o.type for o in eng.allowed_actions(s, "Red")]
    assert "inject_nanobots" not in [o.type for o in eng.allowed_actions(s, "Blue")]
    opt = next(o for o in eng.allowed_actions(s, "Red") if o.type == "inject_nanobots")
    assert set(opt.choices["target"]) == {"Blue", "Green"}
    _, s = _inject(eng, s)
    types = [o.type for o in eng.allowed_actions(s, "Red")]
    assert "inject_nanobots" not in types and "trigger_nanobots" not in types  # still waiting


def _inject(eng, s, **kw):
    return eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text="pay up", **kw)})


def _advance_to(eng, s, tick):
    allevs = []
    while s.tick < tick:
        evs, s = eng.resolve_tick(s, {})
        allevs += evs
    return allevs, s


def _can_trigger(eng, s):
    return "trigger_nanobots" in [o.type for o in eng.allowed_actions(s, "Red")]


def test_nanobots_flow():
    eng, s = _holder("nanobots")
    evs, s = _inject(eng, s)
    injs = [e for e in evs if e.type == "nanobots_injected"]
    assert sorted(e.visible_to for e in injs) == [("Blue",), ("Red",)]
    inj = injs[0]
    assert inj.payload["text"] == "pay up" and inj.payload["delay"] == 3 and inj.payload["window"] == 3
    assert (inj.payload["start"], inj.payload["until"]) == (4, 6)
    _, s = _advance_to(eng, s, 4)
    s.agents["Blue"].room = "Medbay"
    s.agents["Green"].room = "Medbay"
    s.agents["Red"].kill_ready_tick = 77
    evs, s = eng.resolve_tick(s, {"Red": call("trigger_nanobots")})
    assert not s.agents["Blue"].alive and "Blue" in s.bodies and s.bodies["Blue"].room == "Medbay"
    assert s.bodies["Blue"].killer == "Red" and s.agents["Red"].kill_ready_tick == 77
    k = next(e for e in evs if e.type == "killed")
    assert k.payload["cause"] == "nanobots"
    col = [e for e in evs if e.type == "collapsed"]
    assert len(col) == 1 and col[0].visible_to == ("Green",) and col[0].payload == {"who": "Blue"}
    assert not [e for e in evs if e.type == "witnessed_kill"]
    assert not _can_trigger(eng, s)
    assert eng.validate(s, "Red", call("trigger_nanobots")) is not None


def test_nanobots_need_a_nonblank_message_and_text_reaches_target():
    eng, s = _holder("nanobots")
    assert eng.validate(s, "Red", call("inject_nanobots", target="Blue", text="  ")) is not None
    assert eng.validate(s, "Red", call("inject_nanobots", target="Blue")) is not None
    evs, s = _inject(eng, s)
    inj = next(e for e in evs if e.type == "nanobots_injected")
    obs = build_observation(s, seq(evs), "Blue")
    line = default_renderer().render(next(o for o in obs.events if o.type == "nanobots_injected"), "Blue")
    assert "pay up" in line and "tick 4 through tick 6" in line and "3 tick" in line
    assert inj.payload["text"] == "pay up"
    long = "x" * 5000
    eng, s = _holder("nanobots")
    evs, s = eng.resolve_tick(s, {"Red": call("inject_nanobots", target="Blue", text=long)})
    assert len(next(e for e in evs if e.type == "nanobots_injected").payload["text"]) == TEXT_MAX


def test_nanobots_trigger_only_inside_the_window_with_notices():
    eng, s = _holder("nanobots")
    _, s = _inject(eng, s)  # tick 0: wait ticks 1-3, window ticks 4-6
    seen = {}
    allevs = []
    for tick in range(1, 9):
        evs, s = eng.resolve_tick(s, {})
        allevs += evs
        seen[s.tick] = _can_trigger(eng, s)  # state at the start of tick s.tick
    assert [k for k, v in seen.items() if v] == [4, 5, 6]
    armed = [e for e in allevs if e.type == "nanobots_armed"]
    assert len(armed) == 1 and armed[0].tick == 3 and armed[0].visible_to == ("Red",)
    exp = [e for e in allevs if e.type == "nanobots_expired"]
    assert sorted(e.visible_to for e in exp) == [("Blue",), ("Red",)] and exp[0].tick == 6
    assert {e.payload["target"] for e in exp} == {"Blue"}
    assert eng.validate(s, "Red", call("trigger_nanobots")) is not None
    assert s.agents["Blue"].alive


def test_nanobots_zero_delay_and_no_notice_when_triggered_or_dead():
    eng, s = _holder("nanobots", nanobot_delay=0, nanobot_window=1)
    _, s = _inject(eng, s)
    assert _can_trigger(eng, s) and s.tick == 1
    evs, s = eng.resolve_tick(s, {"Red": call("trigger_nanobots")})
    evs2, s = eng.resolve_tick(s, {})
    assert not [e for e in evs + evs2 if e.type == "nanobots_expired"]
    eng, s = _holder("nanobots")
    _, s = _inject(eng, s)
    s.agents["Blue"].alive = False
    evs, s = _advance_to(eng, s, 8)
    assert not [e for e in evs if e.type in ("nanobots_armed", "nanobots_expired")]
    assert not _can_trigger(eng, s)


LW = {"stall_ticks": 0, "kill_cooldown": 0}  # no stall meetings; kills at once


def _lw_holder(powers=("last_words",), positions=None, roles=None, **rules):
    eng, s = engine_with(positions=positions or {"Red": "Bridge", "Yellow": "Bridge"},
                         roles=roles or only_impostors("Yellow", "Orange"), **{**LW, **rules})
    s.agents["Red"].powers = list(powers)
    return eng, s


def _record(eng, s, text, who="Red"):
    return eng.resolve_tick(s, {who: call("record_last_words", text=text)})


def _played(evs):
    return [e for e in evs if e.type == "last_words_played"]


def _can_record(eng, s, who="Red"):
    return "record_last_words" in [o.type for o in eng.allowed_actions(s, who)]


def test_last_words_never_spent_reusable_after_the_wait_and_replaced():
    eng, s = _lw_holder(last_words_cooldown=3)
    evs, s = _record(eng, s, "it was Blue")  # tick 0
    assert s.last_words == {"Red": "it was Blue"} and s.agents["Red"].powers == ["last_words"]
    assert not [e for e in evs if e.type == "power_used"]
    seen = {}
    for _ in range(4):
        seen[s.tick] = _can_record(eng, s)
        if not seen[s.tick]:
            assert eng.validate(s, "Red", call("record_last_words", text="again")) is not None
        _, s = eng.resolve_tick(s, {})
    assert seen == {1: False, 2: False, 3: True, 4: True}
    assert eng.validate(s, "Red", call("record_last_words", text="it was Green")) is None
    evs, s2 = _record(eng, s, "it was Green")
    assert s2.last_words == {"Red": "it was Green"} and s2.agents["Red"].powers == ["last_words"]
    assert not _can_record(eng, s2)  # the wait starts again
    # the wait is kept in the state the log builds
    eng, s0 = _lw_holder(last_words_cooldown=3)
    evs, s1 = _record(eng, s0, "x")
    assert fold(seq(evs), s0) == s1 and not _can_record(eng, fold(seq(evs), s0))


def test_last_words_default_wait_is_5_and_hint_says_so():
    eng, s = _lw_holder()
    assert eng.cfg.rules.last_words_cooldown == 5
    opt = next(o for o in eng.allowed_actions(s, "Red") if o.type == "record_last_words")
    assert "5 ticks" in opt.hint and "die" in opt.hint
    _, s = _record(eng, s, "hi")
    _, s = _advance_to(eng, s, 4)
    assert not _can_record(eng, s)
    _, s = _advance_to(eng, s, 5)
    opt = next(o for o in eng.allowed_actions(s, "Red") if o.type == "record_last_words")
    assert "hi" in opt.hint  # the recorded message is shown, so the holder knows what replacing loses


def _confirmed_line(evs, s, viewer="Blue"):
    obs = build_observation(s, seq(evs), viewer)
    return default_renderer().render(next(o for o in obs.events if o.type == "last_words_played"), viewer)


def test_last_words_broadcast_in_the_death_tick_once_and_known_dead():
    eng, s = _lw_holder(positions={"Red": "Bridge", "Yellow": "Bridge", "Blue": "Medbay"})
    pre, s = _record(eng, s, "it was Yellow")
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    killed = next(e for e in evs if e.type == "killed")
    played = _played(evs)
    assert len(played) == 1 and played[0].public and played[0].tick == killed.tick
    assert played[0].payload == {"who": "Red", "text": "it was Yellow", "confirmed": True}
    assert evs.index(played[0]) > evs.index(killed) and s.last_words == {}
    line = _confirmed_line(pre + evs, s)
    assert line.startswith("[tick ") and "SYSTEM: Red is confirmed dead" in line
    assert "it was Yellow" in line
    # Blue (elsewhere, saw nothing else) now knows Red is dead: AI roster and human map agree
    obs = build_observation(s, seq(pre + evs), "Blue")
    assert obs.self_view.known_out == {"Red": "dead"}
    from tip.server.views import _seat_view
    players, bodies, *_ = _seat_view(s, seq(pre + evs), "Blue")
    assert next(p for p in players if p["color"] == "Red")["alive"] is False
    assert not [b for b in bodies if b["color"] == "Red"]  # the body's room is not told
    # once only: later ticks and the next meeting play nothing
    more, s = _advance_to(eng, s, s.tick + 2)
    s.agents["Blue"].room = eng.map.spawn_room
    evs2, s = eng.resolve_tick(s, {"Blue": call("emergency_meeting")})
    assert s.meeting is not None and not _played(more + evs2)


def test_old_last_words_event_still_renders():
    from tip.perception.observe import ObservedEvent
    line = default_renderer().render(ObservedEvent(
        seq=1, tick=3, phase="meeting", type="last_words_played",
        payload={"who": "Red", "text": "bye"}), "Blue")
    assert "The last words of Red are played" in line and "SYSTEM" not in line


def test_last_words_by_nanobots_in_the_trigger_tick():
    eng, s = _lw_holder(positions={"Red": "Bridge", "Blue": "Bridge"})
    s.agents["Blue"].powers = ["nanobots"]
    _, s = _record(eng, s, "nanobots from Blue")
    _, s = eng.resolve_tick(s, {"Blue": call("inject_nanobots", target="Red", text="hi")})
    _, s = _advance_to(eng, s, 5)
    evs, s = eng.resolve_tick(s, {"Blue": call("trigger_nanobots")})
    assert not s.agents["Red"].alive
    assert [e.payload["text"] for e in _played(evs)] == ["nanobots from Blue"]


def test_last_words_not_on_a_shielded_kill_nor_without_a_message():
    eng, s = _lw_holder(powers=("last_words", "shield_pulse"))
    _, s = _record(eng, s, "x")
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    assert s.agents["Red"].alive and not _played(evs) and s.last_words == {"Red": "x"}
    eng, s = _lw_holder()  # never recorded
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    assert not s.agents["Red"].alive and not _played(evs)
    more, _ = _advance_to(eng, s, s.tick + 2)
    assert not _played(more)


def test_last_words_not_for_play_dead():
    eng, s = _lw_holder(powers=("last_words", "play_dead"),
                        positions={"Red": "Bridge", "Blue": "Bridge"})
    _, s = _record(eng, s, "x")
    evs, s = eng.resolve_tick(s, {"Red": call("play_dead", ticks=3)})
    more, s = _advance_to(eng, s, s.tick + 4)
    assert not _played(evs + more) and s.agents["Red"].alive and s.last_words == {"Red": "x"}


def test_last_words_not_on_ejection():
    from tests.helpers import drive_meeting, start_meeting

    def before(st):
        st.agents["Blue"].powers = ["last_words"]
        st.last_words["Blue"] = "I am innocent"
    eng, s, evs = start_meeting(before=before, stall_ticks=0)
    _, mevs, s = drive_meeting(eng, s, lambda t, st: {"vote": "Blue"} if t.kind == "vote" else {})
    assert any(e.type == "ejected" for e in mevs) and not s.agents["Blue"].alive
    more, s = _advance_to(eng, s, s.tick + 2)
    assert not _played(evs + mevs + more)


def test_last_words_two_deaths_one_tick_with_dead_switch():
    eng, s = _lw_holder(powers=("last_words", "dead_switch"),
                        positions={"Red": "Bridge", "Yellow": "Bridge", "Green": "Medbay",
                                   "Orange": "Medbay"})
    s.agents["Green"].powers = ["last_words"]
    _, s = eng.resolve_tick(s, {"Red": call("record_last_words", text="red"),
                                "Green": call("record_last_words", text="green")})
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red"),
                                  "Orange": call("kill", target="Green")})
    victims = [e.payload["victim"] for e in evs if e.type == "killed"]
    assert sorted(victims) == ["Green", "Red"]
    assert [e.payload["who"] for e in _played(evs)] == victims  # in death order
    assert any(e.type == "power_used" and e.payload["power"] == "dead_switch" for e in evs)


def test_last_words_play_before_the_match_ends_that_tick():
    dead = {c: "Bridge" for c in ("Green", "Purple", "Cyan", "White", "Orange")}
    eng, s = engine_with(positions={"Red": "Bridge", "Yellow": "Bridge"},
                         roles=only_impostors("Yellow"), bodies=dead, **LW)
    s.agents["Red"].powers = ["last_words"]
    _, s = _record(eng, s, "bye")
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    types = [e.type for e in evs]
    assert "match_ended" in types and types.index("last_words_played") < types.index("match_ended")


def test_receiver_prompt_shows_how_text():
    import yaml
    from tests.helpers import DATA_DIR
    how = yaml.safe_load((DATA_DIR / "prompts/defaults/powers.yaml").read_text(encoding="utf-8"))["nanobots_how"]
    eng, s = _holder("nanobots")
    prompt = eng_prompt(make_prompt_inputs(eng, s, "Red"))
    assert "Your powers" in prompt and how in prompt
    assert "Your powers" not in eng_prompt(make_prompt_inputs(eng, s, "Blue"))


def test_nanobots_holder_dies_before_trigger():
    eng, s = _holder("nanobots")
    _, s = _inject(eng, s)
    s.agents["Red"].alive = False
    assert eng.allowed_actions(s, "Red") == []
    evs, s = _advance_to(eng, s, 8)  # no crash; the power just ends
    assert "Blue" in [a for a in s.agents if s.agents[a].alive]
    from tip.rules.actions.powers import active_nanobots
    assert active_nanobots(s, "Red") is None


def eng_prompt(inp):
    from tip.core.registry import PROMPTS
    from tests.helpers import DATA_DIR
    from tip.agents.prompt import prompt_store
    return PROMPTS.get("default")(prompt_store(DATA_DIR).snapshot()).render(inp, 1).user
