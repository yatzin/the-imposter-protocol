"""Free-use powers: the shared free mechanism (`Engine.apply_free`), Overclock (a second action
resolved in a second pass), Dossier, Omniscient Window and Proof of Presence."""
from tests.helpers import call, engine_with, only_impostors
from tip.core.registry import POWERS, load_plugins

CREW = {"Red": "crew", "Blue": "crew", "Green": "crew"}
POS = {"Red": "Bridge", "Blue": "Bridge", "Green": "Infirmary"}


def _holder(*powers, roles=None, positions=None, **rules):
    eng, s = engine_with(positions=positions or POS, roles=roles or CREW, **rules)
    s.agents["Red"].powers = list(powers)
    return eng, s


def _types(evs):
    return [e.type for e in evs]


def _offered(eng, s, agent="Red"):
    return {o.type: o for o in eng.allowed_actions(s, agent)}


def _two_hops(eng, room):
    """A room exactly two corridors from `room`, and the path to it."""
    for far in eng.map.rooms:
        path = eng.map.shortest_path(room, far)
        if path is not None and len(path) == 2:
            return far, path
    raise AssertionError("no room two hops away")


def test_new_powers_registered():
    load_plugins()
    for name in ("overclock", "dossier", "omniscient_window", "proof_of_presence"):
        assert name in POWERS.names()
    assert POWERS.get("proof_of_presence").actions == ("proof_of_presence", "show_proof")


def test_free_options_are_marked():
    eng, s = _holder("dossier")
    opts = _offered(eng, s)
    assert opts["dossier"].free is True
    assert opts["move"].free is False
    assert "free" not in opts["move"].model_dump(mode="json")  # logs keep their bytes
    assert opts["dossier"].model_dump(mode="json")["free"] is True


def test_apply_free_rejects_a_non_free_action():
    eng, s = _holder("dossier")
    evs, s2 = eng.apply_free(s, "Red", call("move", to="Infirmary"))
    assert _types(evs) == ["action_rejected"]
    assert evs[0].visible_to == ("Red",)
    assert s2.agents["Red"].room == "Bridge" and s.agents["Red"].room == "Bridge"


def test_dossier_private_true_role():
    eng, s = _holder("dossier", roles={**CREW, **only_impostors("Orange")})
    s.tick = 4
    evs, s = eng.apply_free(s, "Red", call("dossier", target="Orange"))
    result = next(e for e in evs if e.type == "dossier_result")
    assert result.visible_to == ("Red",) and not result.public
    assert result.payload == {"target": "Orange", "role": "impostor"}
    assert all(e.tick == 4 for e in evs)
    assert s.tick == 4  # no tick passed
    assert s.agents["Red"].powers == []
    assert "dossier" not in _offered(eng, s)
    assert not any(e.public for e in evs)


def test_dossier_target_anywhere_but_not_self():
    eng, s = _holder("dossier")
    choices = _offered(eng, s)["dossier"].choices["target"]
    assert "Green" in choices and "Red" not in choices  # Green is in another room
    evs, _ = eng.apply_free(s, "Red", call("dossier", target="Red"))
    assert _types(evs) == ["action_rejected"]


def test_overclock_two_actions():
    eng, s = _holder("overclock")
    far, path = _two_hops(eng, "Bridge")
    evs, s = eng.apply_free(s, "Red", call("overclock"))
    assert s.agents["Red"].powers == []
    assert "overclock" not in _offered(eng, s)
    evs, s = eng.resolve_tick(s, {"Red": call("move", to=far)},
                              extra_calls={"Red": call("move", to=far)})
    moves = [e.payload for e in evs if e.type == "moved" and e.actor == "Red"]
    assert moves == [{"from": "Bridge", "to": path[0]}, {"from": path[0], "to": far}]
    assert s.agents["Red"].room == far


def test_extra_call_without_overclock_is_rejected():
    eng, s = _holder()
    far, path = _two_hops(eng, "Bridge")
    evs, s = eng.resolve_tick(s, {"Red": call("move", to=far)},
                              extra_calls={"Red": call("move", to=far)})
    assert s.agents["Red"].room == path[0]
    assert any(e.type == "action_rejected" and e.actor == "Red" for e in evs)


def _impostor_with_overclock():
    eng, s = engine_with(positions={"Orange": "Bridge", "Blue": "Bridge", "Green": "Bridge"},
                         roles=only_impostors("Orange"))
    s.agents["Orange"].powers = ["overclock"]
    s.agents["Orange"].kill_ready_tick = 0
    _, s = eng.apply_free(s, "Orange", call("overclock"))
    return eng, s


def test_overclock_kill_then_move():
    eng, s = _impostor_with_overclock()
    nxt = eng.map.neighbors("Bridge")[0]
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")},
                              extra_calls={"Orange": call("move", to=nxt)})
    assert not s.agents["Blue"].alive
    assert s.agents["Orange"].room == nxt
    order = [e.type for e in evs if e.type in ("killed", "moved")]
    assert order == ["killed", "moved"]


def test_overclock_no_double_kill():
    eng, s = _impostor_with_overclock()
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Blue")},
                              extra_calls={"Orange": call("kill", target="Green")})
    assert not s.agents["Blue"].alive and s.agents["Green"].alive
    rejected = [e for e in evs if e.type == "action_rejected" and e.actor == "Orange"]
    assert rejected and rejected[0].payload["action"] == "kill"


def test_omniscient_window_sees_all_and_broadcasts():
    eng, s = _holder("omniscient_window")
    s.effects["cloak"] = {"Red": {"until": 99}}  # cloaked holder: still named truly
    evs, s = eng.apply_free(s, "Red", call("omniscient_window"))
    assert s.agents["Red"].powers == []
    assert "omniscient_window" not in _offered(eng, s)
    assert not any(e.type in ("omniscient_view", "location_broadcast") for e in evs)
    evs, s = eng.resolve_tick(s, {})
    view = next(e for e in evs if e.type == "omniscient_view")
    assert view.visible_to == ("Red",)
    rooms = view.payload["rooms"]
    assert set(rooms) == set(eng.map.rooms)
    assert sorted(a for occupants in rooms.values() for a in occupants) == sorted(s.alive_ids())
    assert "Red" in rooms["Bridge"] and "Green" in rooms["Infirmary"]
    cast = next(e for e in evs if e.type == "location_broadcast")
    assert cast.public and cast.payload == {"who": "Red", "room": "Bridge"}
    evs, s = eng.resolve_tick(s, {})  # only the tick it was used
    assert not any(e.type in ("omniscient_view", "location_broadcast") for e in evs)


def test_proof_record_and_show():
    eng, s = _holder("proof_of_presence")
    assert "show_proof" not in _offered(eng, s)
    evs, s = eng.apply_free(s, "Red", call("proof_of_presence"))
    assert s.agents["Red"].powers == []
    assert "proof_of_presence" not in _offered(eng, s)
    evs, s = eng.resolve_tick(s, {})
    rec = next(e for e in evs if e.type == "presence_record")
    assert rec.visible_to == ("Red",)
    assert {k: rec.payload[k] for k in ("tick", "room", "with")} == {
        "tick": 0, "room": "Bridge", "with": ["Blue"]}
    assert rec.payload["id"]
    assert s.effects["proof"]["Red"]["room"] == "Bridge"
    s.agents["Red"].room = "Infirmary"  # shown later, elsewhere: to the room the holder is in now
    opt = _offered(eng, s)["show_proof"]
    assert opt.free is True
    evs, s = eng.apply_free(s, "Red", call("show_proof"))
    shown = next(e for e in evs if e.type == "proof_shown")
    assert set(shown.visible_to) == {"Red", "Green"}
    assert shown.payload == {"who": "Red", "tick": 0, "room": "Bridge", "with": ["Blue"]}
    assert "show_proof" not in _offered(eng, s)  # shown once
    evs, _ = eng.apply_free(s, "Red", call("show_proof"))
    assert _types(evs) == ["action_rejected"]


def test_free_guard():
    eng, s = _holder("dossier", "omniscient_window", "proof_of_presence", "overclock")
    for c in (call("dossier", target="Blue"), call("omniscient_window"),
              call("proof_of_presence")):
        evs, s = eng.apply_free(s, "Red", c)
        assert "action_rejected" not in _types(evs)
    assert not any(o.free for o in eng.allowed_actions(s, "Red"))  # no fourth offered
    assert eng.validate(s, "Red", call("overclock")) is not None
    evs, s = eng.apply_free(s, "Red", call("overclock"))
    assert _types(evs) == ["action_rejected"]
    assert "overclock" in s.agents["Red"].powers
    _, s = eng.resolve_tick(s, {})  # a new tick: free uses again
    assert eng.validate(s, "Red", call("overclock")) is None


def test_free_use_counts_as_activity_for_the_stall_check():
    eng, s = _holder("dossier", stall_ticks=3)
    for a in s.agents.values():
        a.intent = None
    evs, _ = eng.resolve_tick(s, {})
    assert "idle_tick" in _types(evs)
    _, s = eng.apply_free(s, "Red", call("dossier", target="Blue"))
    evs, _ = eng.resolve_tick(s, {})
    assert "idle_tick" not in _types(evs)


def test_second_action_invalid_after_the_first_is_rejected():
    eng, s = _impostor_with_overclock()
    nxt = eng.map.neighbors("Bridge")[0]
    first = eng.first_pass(s, {"Orange": call("move", to=nxt)})
    assert eng.second_action_asks(first.state, first) == ["Orange"]
    assert first.state.agents["Orange"].room == nxt
    assert not any(e.type == "tick_ended" for e in first.events)
    # Blue stayed on the Bridge: no longer in reach after the move
    assert eng.validate(first.state, "Orange", call("kill", target="Blue")) is not None
    rest, s2 = eng.finish_tick(first.state, first, {"Orange": call("kill", target="Blue")})
    rejected = [e for e in rest if e.type == "action_rejected" and e.actor == "Orange"]
    assert rejected and rejected[0].payload["action"] == "kill"
    assert s2.agents["Blue"].alive
    assert rest[-1].type == "tick_ended" and s2.tick == s.tick + 1


def test_split_tick_equals_one_call_tick():
    eng, s = _impostor_with_overclock()
    calls = {"Orange": call("kill", target="Blue"), "Red": call("wait", ticks=1)}
    extra = {"Orange": call("move", to=eng.map.neighbors("Bridge")[0])}
    whole, s1 = eng.resolve_tick(s, calls, extra_calls=extra)
    first = eng.first_pass(s, calls)
    rest, s2 = eng.finish_tick(first.state, first, extra)
    assert first.events + rest == whole and s1 == s2


# -- echo recorder, play dead --
from tip.rules.base import CLOAKED  # noqa: E402
from tip.rules.context import SayCall  # noqa: E402

ECHO_POS = {"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge"}


def _echo_set_up(**rules):
    """Red plants an echo recorder on the Bridge, then walks off to the Infirmary."""
    eng, s = _holder("echo_recorder", positions=ECHO_POS, **rules)
    evs, s = eng.apply_free(s, "Red", call("echo_recorder"))
    assert s.agents["Red"].powers == [] and not any(e.public for e in evs)
    s.agents["Red"].room = "Infirmary"
    return eng, s


def _echoes(evs, who="Red"):
    return [e for e in evs if e.type == "echo_heard" and e.visible_to == (who,)]


def test_echo_hears_room_and_whispers():
    eng, s = _echo_set_up()
    assert s.effects["echo"]["Red"]["room"] == "Bridge"
    evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="hello all"),
                                           "Green": SayCall(to="Blue", private=True, text="psst")})
    got = [e.payload for e in _echoes(evs)]
    assert {"room": "Bridge", "from": "Blue", "to": None, "private": False,
            "text": "hello all"} in got
    assert {"room": "Bridge", "from": "Green", "to": "Blue", "private": True,
            "text": "psst"} in got
    assert len(got) == 2  # the whisper is not echoed twice (its `seen_talking` is the same one)


def test_echo_ignores_other_rooms_and_the_holder_in_the_room():
    eng, s = _echo_set_up()
    s.agents["Green"].room = "Mess Hall"
    evs, s = eng.resolve_tick(s, {}, says={"Green": SayCall(text="elsewhere")})
    assert not _echoes(evs)
    s.agents["Red"].room = "Bridge"  # the holder is there: hears it as anyone, no echo copy
    evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="hi")})
    assert not _echoes(evs)
    assert any(e.type == "said" and e.visible_to == ("Red",) for e in evs)


def test_echo_dark_redaction():
    eng, s = _echo_set_up()
    from tip.core.state import SabotageState
    s.sabotages["lights"] = SabotageState(name="lights", started_tick=0)
    evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="x")})
    echo = _echoes(evs)[0].payload
    assert echo["from"] == "someone" and echo["to"] is None
    del s.sabotages["lights"]
    s.effects["cloak"] = {"Blue": {"until": 99}}
    evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="x")})
    assert _echoes(evs)[0].payload["from"] == CLOAKED


def test_echo_stops_after_ticks_and_on_death():
    eng, s = _echo_set_up(echo_ticks=2)
    assert s.effects["echo"]["Red"]["until"] == 1
    for _ in range(2):
        evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="a")})
        assert len(_echoes(evs)) == 1
    evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="a")})
    assert not _echoes(evs)
    eng, s = _echo_set_up()
    s.agents["Red"].alive = False
    evs, s = eng.resolve_tick(s, {}, says={"Blue": SayCall(text="a")})
    assert not _echoes(evs)


def test_echo_buddy_proposal_is_heard_as_talking():
    eng, s = _echo_set_up()
    evs, s = eng.resolve_tick(s, {"Blue": call("buddy", target="Green")})
    got = [e.payload for e in _echoes(evs)]
    assert got == [{"room": "Bridge", "from": "Blue", "to": "Green", "private": True, "text": None}]


def _dead_set_up(ticks=3, **rules):
    eng, s = engine_with(
        positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge", "Green": "Infirmary"},
        roles={**only_impostors("Orange")}, **rules)
    s.agents["Red"].powers = ["play_dead"]
    s.agents["Orange"].kill_ready_tick = 0
    evs, s = eng.resolve_tick(s, {"Red": call("play_dead", ticks=ticks)})
    return eng, s, evs


def test_play_dead_looks_dead():
    eng, s, evs = _dead_set_up()
    assert s.agents["Red"].powers == [] and s.agents["Red"].alive
    saw = [e for e in evs if e.type == "saw_body"]
    assert {e.actor for e in saw} == {"Blue", "Orange"}  # not Red, who lies there
    assert all(e.payload == {"victim": "Red", "room": "Bridge"} for e in saw)
    assert not any(e.type in ("killed", "seen_hide") for e in evs)
    assert "Red" not in s.alive_in("Bridge")
    opts = {o.type: o for o in eng.allowed_actions(s, "Orange")}
    assert "Red" not in opts["kill"].choices["target"]
    assert eng.validate(s, "Orange", call("kill", target="Red")) is not None
    assert eng.validate(s, "Blue", call("buddy", target="Red")) is not None
    assert eng.validate(s, "Blue", call("say", to="Red", text="hi")) is not None
    assert "Red" not in opts["say"].choices["to"]
    assert eng.allowed_actions(s, "Red") == []
    assert eng.validate(s, "Red", call("move", to="Mess Hall")) is not None
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    assert s.agents["Red"].alive


def test_play_dead_blocks_talking():
    eng, s, _ = _dead_set_up()
    evs, s = eng.resolve_tick(s, {}, says={"Red": SayCall(text="I am here")})
    assert any(e.type == "action_rejected" and e.actor == "Red" for e in evs)
    assert not any(e.type == "said" and e.payload["from"] == "Red" for e in evs)
    assert eng.validate(s, "Red", call("say", text="hi")) is not None


def test_play_dead_is_not_a_listed_person_for_observers():
    from tip.perception.observe import build_observation
    eng, s, _ = _dead_set_up()
    obs = build_observation(s, [], "Blue")
    assert obs.self_view.here == ["Orange"]


def test_play_dead_hidden_from_camera_ship_map_and_bug():
    eng, s = engine_with(
        positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge", "Green": "Infirmary"},
        roles={**only_impostors("Orange")})
    s.agents["Red"].powers = ["play_dead"]
    s.agents["Green"].powers = ["camera_hack"]
    s.agents["Orange"].powers = ["tracking_bug"]
    _, s = eng.resolve_tick(s, {"Green": call("camera_hack"),
                                "Orange": call("plant_bug", target="Red")})
    evs, s = eng.resolve_tick(s, {"Red": call("play_dead", ticks=3)})
    assert not any(e.type == "bug_report" for e in evs)  # no sign of life
    evs2, s = eng.resolve_tick(s, {"Blue": call("read_ship_map")})
    evs += evs2
    ship = next(e for e in evs if e.type == "ship_map")
    assert ship.payload.get("Bridge") == 2  # Blue and Orange
    feed = next(e for e in evs if e.type == "camera_hack_feed")
    assert "Red" not in feed.payload["rooms"]["Bridge"]
    assert "Red" in feed.payload["bodies"]["Bridge"]  # it looks dead on camera
    assert not any(e.type == "bug_report" for e in evs)  # no sign of life


def test_play_dead_window_and_dossier_show_the_truth():
    eng, s, _ = _dead_set_up()
    s.agents["Blue"].powers = ["omniscient_window", "dossier"]
    evs, s = eng.apply_free(s, "Blue", call("dossier", target="Red"))
    assert any(e.type == "dossier_result" for e in evs)
    evs, s = eng.apply_free(s, "Blue", call("omniscient_window"))
    evs, s = eng.resolve_tick(s, {})
    view = next(e for e in evs if e.type == "omniscient_view")
    assert "Red" in view.payload["rooms"]["Bridge"]


def test_play_dead_life_monitor_truthful():
    eng, s, _ = _dead_set_up()
    evs, s = eng.resolve_tick(s, {"Green": call("read_life_monitor")})
    mon = next(e for e in evs if e.type == "life_monitor")
    assert "Red" in mon.payload["alive"] and mon.payload["dead"] == []


def test_play_dead_counts_as_idle_only_when_nothing_else_happens():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles=only_impostors("Orange"),
                         stall_ticks=3)
    for a in s.agents.values():
        a.intent = None
    s.agents["Red"].powers = ["play_dead"]
    evs, s = eng.resolve_tick(s, {"Red": call("play_dead", ticks=4)})
    assert "idle_tick" not in _types(evs)  # starting it is an action
    evs, s = eng.resolve_tick(s, {})
    assert "idle_tick" in _types(evs)


def test_report_fake_body_reveals():
    eng, s, _ = _dead_set_up()
    evs, s = eng.resolve_tick(s, {"Blue": call("report")})
    started = next(i for i, e in enumerate(evs) if e.type == "meeting_started")
    assert evs[started].payload["reason"] == "report" and evs[started].payload["body"] == "Red"
    revealed = [e for e in evs if e.type == "play_dead_revealed"]
    assert len(revealed) == 1 and revealed[0].public and revealed[0].payload == {"who": "Red"}
    assert evs.index(revealed[0]) > started
    assert not any(e.type == "killed" for e in evs)
    assert s.agents["Red"].alive and "Red" not in s.death_ticks
    assert s.meeting is not None and "Red" in s.meeting.rotation
    assert not s.effects.get("play_dead") and not s.agents["Red"].hidden


def test_report_real_body_has_no_reveal():
    eng, s = engine_with(positions={"Blue": "Bridge"}, bodies={"Green": "Bridge"},
                         roles=only_impostors("Orange"))
    evs, _ = eng.resolve_tick(s, {"Blue": call("report")})
    assert "play_dead_revealed" not in _types(evs)


def test_inspect_fake_body_alive():
    eng, s, _ = _dead_set_up()
    assert "Red" in {o for o in next(o for o in eng.allowed_actions(s, "Blue")
                                     if o.type == "inspect_body").choices["victim"]}
    evs, s = eng.resolve_tick(s, {"Blue": call("inspect_body", victim="Red")})
    res = next(e for e in evs if e.type == "inspection_result")
    assert res.visible_to == ("Blue",)
    assert res.payload == {"victim": "Red", "alive": True}
    assert s.agents["Red"].alive


def test_fake_body_cannot_be_dragged():
    eng, s, _ = _dead_set_up(body_drag=True)
    assert eng.validate(s, "Orange", call("drag_body", victim="Red", to="Mess Hall")) is not None


def test_play_dead_ends_and_gets_up():
    eng, s, _ = _dead_set_up(ticks=2)
    evs, s = eng.resolve_tick(s, {})  # second lying tick (tick 1): it ends at the end of it
    ended = [e for e in evs if e.type == "play_dead_ended"]
    assert len(ended) == 1 and ended[0].visible_to == ("Red",) and ended[0].actor == "Red"
    ups = [e for e in evs if e.type == "seen_getting_up"]
    assert {o for e in ups for o in e.visible_to} == {"Blue", "Orange"}
    assert all(e.payload == {"who": "Red"} for e in ups)
    assert not s.agents["Red"].hidden and s.agents["Red"].intent is None
    assert "Red" in s.alive_in("Bridge")
    assert eng.allowed_actions(s, "Red")
    assert eng.validate(s, "Orange", call("kill", target="Red")) is None
    evs, s = eng.resolve_tick(s, {})
    assert not any(e.type in ("play_dead_ended", "seen_getting_up") for e in evs)


def test_play_dead_ticks_are_limited_by_the_setting():
    eng, s = engine_with(positions={"Red": "Bridge"}, play_dead_ticks=2)
    s.agents["Red"].powers = ["play_dead"]
    opt = next(o for o in eng.allowed_actions(s, "Red") if o.type == "play_dead")
    assert opt.choices["ticks"] == ["1", "2"] and not opt.free
    assert eng.validate(s, "Red", call("play_dead", ticks=3)) is not None
    assert eng.validate(s, "Red", call("play_dead", ticks=2)) is None


def test_play_dead_and_echo_are_registered_and_in_the_deck():
    load_plugins()
    from tip.core.config import RulesConfig
    for name in ("echo_recorder", "play_dead"):
        assert name in POWERS.names() and name in RulesConfig().power_deck
    assert POWERS.get("play_dead").actions == ("play_dead",)
    assert RulesConfig().echo_ticks == 5 and RulesConfig().play_dead_ticks == 5


# -- a fake body stops counting as dead once the observer has later evidence --
def _known_out(s, evs, who):
    from tests.helpers import seq
    from tip.perception.observe import known_out
    return known_out(s, seq(evs), who)


def test_known_out_fake_body_marks_dead_then_inspection_alive_clears():
    eng, s, evs = _dead_set_up()
    assert _known_out(s, evs, "Blue") == {"Red": "dead"}
    ev2, s = eng.resolve_tick(s, {"Blue": call("inspect_body", victim="Red")})
    assert _known_out(s, evs + ev2, "Blue") == {}


def test_known_out_other_meeting_clears_the_fake_body():
    eng, s, evs = _dead_set_up()
    from tip.core.state import Body
    s.agents["Green"].alive, s.agents["Green"].room = False, "Bridge"  # a real body: reported
    s.bodies["Green"] = Body(victim="Green", room="Bridge", killer="Orange", death_tick=0)
    ev2, s = eng.resolve_tick(s, {"Blue": call("report")})
    assert any(e.type == "meeting_started" and e.payload["body"] == "Green" for e in ev2)
    assert not any(e.type == "play_dead_revealed" for e in ev2)
    assert "Red" not in _known_out(s, evs + ev2, "Blue")
    assert "Red" not in s.seen_bodies.get("Blue", [])


def test_known_out_seeing_them_later_clears_it_but_a_real_death_stays():
    from tip.perception.observe import known_out  # noqa: F401
    eng, s, evs = _dead_set_up(ticks=1)  # it ends at the end of the same tick
    s.agents["Blue"].room = "Bridge"
    ev2, s = eng.resolve_tick(s, {"Blue": call("move", to="Mess Hall")})
    ev3, s = eng.resolve_tick(s, {"Red": call("move", to="Mess Hall")})
    ev4, s = eng.resolve_tick(s, {"Red": call("move", to="Bridge")})
    out = _known_out(s, evs + ev2 + ev3 + ev4, "Blue")
    assert "Red" not in out  # Blue sees Red enter Mess Hall
    # evidence only counts when it comes after: a later real death marks dead again
    from tip.core.events import NewEvent
    died = NewEvent(tick=9, phase=s.phase, type="saw_body", actor="Blue", visible_to=("Blue",),
                    payload={"victim": "Red", "room": "Bridge"})
    assert _known_out(s, evs + ev2 + ev3 + ev4 + [died], "Blue") == {"Red": "dead"}


def test_known_out_never_clears_an_ejection():
    from tests.helpers import seq
    from tip.core.events import NewEvent
    from tip.perception.observe import known_out
    eng, s, evs = _dead_set_up()
    out_ev = NewEvent(tick=5, phase=s.phase, type="ejected", public=True, payload={"who": "Red"})
    said = NewEvent(tick=6, phase=s.phase, type="said", visible_to=("Blue",),
                    payload={"from": "Red", "to": None, "private": False, "text": "x", "quick": False})
    assert known_out(s, seq([out_ev, said]), "Blue") == {"Red": "ejected"}


def test_meeting_forgets_the_fake_body_so_a_real_death_is_sighted():
    eng, s, evs = _dead_set_up()
    assert "Red" in s.seen_bodies["Blue"]
    ev2, s = eng.resolve_tick(s, {"Blue": call("report")})  # reveal meeting
    assert any(e.type == "play_dead_revealed" for e in ev2)
    assert all("Red" not in v for v in s.seen_bodies.values())
    from tip.core.state import Body
    s.phase = type(s.phase).FREE_ROAM
    s.meeting = None
    for a in s.agents.values():
        a.room = "Bridge"
    s.agents["Red"].alive = False
    s.bodies["Red"] = Body(victim="Red", room="Bridge", killer="Orange", death_tick=s.tick)
    ev3, s = eng.resolve_tick(s, {})
    assert any(e.type == "saw_body" and e.actor == "Blue" for e in ev3)


def test_seat_view_does_not_show_a_gone_fake_body_as_dead():
    from tip.server.views import _seat_view
    eng, s, evs = _dead_set_up()
    players, _, _, _, _ = _seat_view(s, [], "Blue", eng.cfg.rules)
    assert next(p for p in players if p["color"] == "Red")["alive"] is False  # lying there
    s.agents["Green"].alive, s.agents["Green"].room = False, "Bridge"
    from tip.core.state import Body
    s.bodies["Green"] = Body(victim="Green", room="Bridge", killer="Orange", death_tick=0)
    _, s = eng.resolve_tick(s, {"Blue": call("report")})
    players, _, _, _, _ = _seat_view(s, [], "Blue", eng.cfg.rules)
    assert next(p for p in players if p["color"] == "Red")["alive"] is not False


# -- Dead Switch --

def _dead_switch(**rules):
    eng, s = engine_with(positions={"Red": "Bridge", "Orange": "Bridge", "Blue": "Infirmary"},
                         roles=only_impostors("Orange"), **rules)
    s.agents["Red"].powers = ["dead_switch"]
    s.agents["Orange"].kill_ready_tick = 0
    s.sabotage_ready_tick = 999  # the sabotage wait is far from over
    return eng, s


def test_dead_switch_on_kill():
    eng, s = _dead_switch()
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    assert not s.agents["Red"].alive and "dead_switch" not in s.agents["Red"].powers
    assert "lights" in s.sabotages
    assert s.sabotage_ready_tick == 999  # ignores the wait without resetting it
    fault = next(e for e in evs if e.type == "system_fault")
    assert fault.public and fault.payload == {"sabotage": "lights"}
    assert "Red" not in str(fault.payload) and fault.actor is None
    alarm = next(e for e in evs if e.type == "alarm")
    assert alarm.public and alarm.payload == {"kind": "lights"}
    assert all(e.actor is None for e in evs if e.type in ("sabotage_started", "alarm"))
    assert not any("Red" in str(e.payload) or "Orange" in str(e.payload) for e in evs
                   if e.type in ("alarm", "system_fault", "sabotage_started"))


def test_dead_switch_on_nanobots_death():
    eng, s = engine_with(positions={"Red": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"), nanobot_delay=1, nanobot_window=3)
    s.agents["Red"].powers = ["dead_switch"]
    s.agents["Orange"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Orange": call("inject_nanobots", target="Red", text="x")})
    for _ in range(6):
        if any(o.type == "trigger_nanobots" for o in eng.allowed_actions(s, "Orange")):
            break
        _, s = eng.resolve_tick(s, {})
    s.sabotage_ready_tick = 999
    evs, s = eng.resolve_tick(s, {"Orange": call("trigger_nanobots")})
    assert not s.agents["Red"].alive and "lights" in s.sabotages
    assert [e.payload for e in evs if e.type == "system_fault"] == [{"sabotage": "lights"}]


def test_dead_switch_not_on_eject():
    from tests.helpers import drive_meeting, start_meeting
    eng, s, _ = start_meeting(before=lambda st: st.agents["Red"].powers.append("dead_switch"),
                              roles=only_impostors("Orange"))
    _, evs, s = drive_meeting(eng, s, lambda t, st: (
        {"vote": "Red"} if t.kind == "vote" else {}))
    assert not s.agents["Red"].alive and "dead_switch" in s.agents["Red"].powers
    assert not s.sabotages and "system_fault" not in _types(evs)


def test_dead_switch_sabotage_already_running():
    eng, s = engine_with(positions={"Red": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"),
                         sabotages={"lights": {"deadline_tick": None, "params": {}}})
    s.agents["Red"].powers = ["dead_switch"]
    s.agents["Orange"].kill_ready_tick = 0
    started = s.sabotages["lights"].started_tick
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    assert not s.agents["Red"].alive and "dead_switch" not in s.agents["Red"].powers  # spent
    assert "system_fault" not in _types(evs) and "sabotage_started" not in _types(evs)
    assert s.sabotages["lights"].started_tick == started


def test_dead_switch_blocked_by_shield_does_not_fire():
    eng, s = _dead_switch()
    s.agents["Red"].powers = ["dead_switch", "shield_pulse"]
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    assert s.agents["Red"].alive and "dead_switch" in s.agents["Red"].powers
    assert not s.sabotages and "system_fault" not in _types(evs)


def test_dead_switch_uses_the_setting():
    eng, s = _dead_switch(dead_switch_sabotage="comms")
    _, s = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    assert "comms" in s.sabotages and "lights" not in s.sabotages


def test_dead_switch_sabotage_is_heard_by_crew_seats_and_wakes_agents():
    from tip.agents.schedule import SALIENCE
    from tip.perception.observe import build_observation
    from tip.server.views import _heard_sabotage
    eng, s = _dead_switch()
    evs, s = eng.resolve_tick(s, {"Orange": call("kill", target="Red")})
    from tests.helpers import seq
    seen = seq(evs)
    assert [x["name"] for x in _heard_sabotage(seen, "Blue")] == ["lights"]
    obs = build_observation(s, seen, "Blue")
    assert any(e.type == "alarm" for e in obs.events)
    from tip.agents.schedule import SalienceContext
    ctx = SalienceContext(state=s, agent_id="Blue", me=s.agents["Blue"], mine=list(obs.events),
                          rules=eng.cfg.rules)
    assert SALIENCE.get("alarm")(ctx) is True


# -- final fix wave --

def test_seat_view_shows_a_fake_body_exactly_like_a_real_one():
    from tip.core.state import Body
    from tip.server.views import _seat_view
    eng, s, _ = _dead_set_up()  # Red fakes in Bridge; Blue and Orange saw it
    s.agents["Green"].room = "Bridge"
    s.agents["Green"].alive = False
    s.bodies["Green"] = Body(victim="Green", room="Bridge", killer="Orange", death_tick=0)
    s.seen_bodies.setdefault("Blue", []).append("Green")
    _, bodies, _, _, _ = _seat_view(s, [], "Blue", eng.cfg.rules)
    assert sorted(bodies, key=lambda b: b["color"]) == [
        {"color": "Green", "room": "Bridge"}, {"color": "Red", "room": "Bridge"}]
    assert bodies == sorted(bodies, key=lambda b: b["color"])  # one order, fake or real
    assert all(set(b) == {"color", "room"} for b in bodies)


def test_seat_view_fake_body_hidden_from_a_seat_that_was_not_told():
    from tip.server.views import _seat_view
    eng, s, _ = _dead_set_up()
    _, bodies, _, _, _ = _seat_view(s, [], "Green", eng.cfg.rules)  # elsewhere, saw nothing
    assert bodies == []


def test_a_hidden_agent_is_not_asked_for_a_second_action():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Mess Hall"},
                         roles=only_impostors("Orange"))
    s.agents["Red"].powers = ["overclock", "play_dead"]
    _, s = eng.apply_free(s, "Red", call("overclock"))
    first = eng.first_pass(s, {"Red": call("play_dead", ticks=2)})
    assert "Red" not in eng.second_action_asks(first.state, first)


def test_bodies_in_order_does_not_separate_fake_from_real():
    from tip.core.state import Body
    from tip.rules.actions.bodies import bodies_in
    eng, s, _ = _dead_set_up()  # Red lies there playing dead
    s.agents["Yellow"].room, s.agents["Yellow"].alive = "Bridge", False
    s.bodies["Yellow"] = Body(victim="Yellow", room="Bridge", killer="Orange", death_tick=0)
    assert bodies_in(s, "Bridge") == ["Red", "Yellow"]  # one sorted list: the fake does not come last
    opt = next(o for o in eng.allowed_actions(s, "Blue") if o.type == "inspect_body")
    assert opt.choices["victim"] == ["Red", "Yellow"]


def test_meeting_keeps_a_real_death_of_a_player_who_lay_dead_when_nanobots_killed_them():
    eng, s, _ = _dead_set_up()
    assert "Red" in s.seen_bodies["Blue"]
    s.agents["Red"].alive = False  # really died while lying there
    s.agents["Red"].hidden = False
    from tip.core.state import Body
    s.agents["Green"].alive, s.agents["Green"].room = False, "Bridge"
    s.bodies["Green"] = Body(victim="Green", room="Bridge", killer="Orange", death_tick=0)
    ev, s = eng.resolve_tick(s, {"Blue": call("report")})
    assert any(e.type == "meeting_started" for e in ev)
    assert "Red" in s.seen_bodies["Blue"]


def test_full_view_shows_a_proof_shown_in_free_roam():
    from tip.server.views import POWER_NOTICES
    assert "proof_shown" in POWER_NOTICES


def test_dead_switch_sabotage_setting_is_checked_when_the_engine_is_built():
    import pytest
    for bad in ("nonsense", "reactor"):
        with pytest.raises(ValueError, match="dead_switch_sabotage"):
            engine_with(dead_switch_sabotage=bad)
