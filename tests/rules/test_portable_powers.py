"""Portable meeting device (`meeting_device`: free, never spent, a cooldown) and portable
teleporter (`teleporter`: `teleport {to}`, `teleporter_uses` charges)."""
import json

from tests.helpers import DATA_DIR, call, engine_with, only_impostors, seq
from tip.agents.prompt import default_renderer
from tip.core.config import RulesConfig
from tip.core.events import Phase
from tip.core.registry import POWERS, load_plugins
from tip.core.state import fold
from tip.perception.observe import ObservedEvent
from tip.rules.base import CLOAKED

ROLES = only_impostors("Yellow", "Orange")
NOW = {"stall_ticks": 0}  # no stall meetings in these tests


def _holder(power, positions=None, roles=None, **rules):
    eng, s = engine_with(positions=positions or {"Red": "Bridge", "Blue": "Bridge"},
                         roles=roles or ROLES, **{**NOW, **rules})
    s.agents["Red"].powers = [power]
    return eng, s


def _opts(eng, s, who="Red"):
    return {o.type: o for o in eng.allowed_actions(s, who)}


def _types(evs):
    return [e.type for e in evs]


def _end_meeting(s):
    """Test-only: back to free roam as if the meeting ended with nobody ejected."""
    s.meeting = None
    s.phase = Phase.FREE_ROAM
    return s


def _text(type_, payload, viewer="Blue"):
    ev = ObservedEvent(seq=1, tick=0, phase="free_roam", type=type_, actor=None, payload=payload)
    return default_renderer().render(ev, viewer)


# -- registry, settings, deck --

def test_both_powers_registered_with_settings_and_in_the_default_deck():
    load_plugins()
    rules = RulesConfig()
    for name in ("meeting_device", "teleporter"):
        assert name in POWERS.names() and name in rules.power_deck
    assert POWERS.get("meeting_device").actions == ("meeting_device",)
    assert POWERS.get("teleporter").actions == ("teleport",)
    assert rules.meeting_device_cooldown == 5 and rules.teleporter_uses == 2
    assert len(rules.power_deck) == 20 and len(POWERS.names()) == 20  # + skip_meeting, anonymous_announcement, distraction


def test_existing_powers_stay_single_use():
    load_plugins()
    for name in POWERS.names():
        if name not in ("meeting_device", "teleporter", "last_words"):
            assert POWERS.get(name).charges(RulesConfig()) == 1, name
    assert POWERS.get("meeting_device").charges(RulesConfig()) is None
    assert POWERS.get("last_words").charges(RulesConfig()) is None  # never spent (a wait instead)
    assert POWERS.get("teleporter").charges(RulesConfig(teleporter_uses=3)) == 3


# -- meeting device --

def test_device_is_a_free_action_in_any_room_only_for_its_holder():
    eng, s = _holder("meeting_device", positions={"Red": "Engine Room"})
    opt = _opts(eng, s)["meeting_device"]
    assert opt.free is True and opt.model_dump(mode="json")["free"] is True
    assert "meeting_device" not in _opts(eng, s, "Blue")
    s.phase = Phase.MEETING
    assert eng.allowed_actions(s, "Red") == [] or "meeting_device" not in _opts(eng, s)


def test_device_call_starts_a_meeting_with_the_caller_first_and_is_not_spent():
    for seed in range(1, 6):
        eng, s = engine_with(positions={"Red": "Engine Room"}, roles=ROLES, seed=seed, **NOW)
        s.agents["Red"].powers = ["meeting_device"]
        free, s = eng.apply_free(s, "Red", call("meeting_device"))
        assert _types(free) == ["meeting_requested", "free_action_used"]
        marker = free[0]
        assert marker.payload == {"caller": "Red", "reason": "device", "body": None}
        assert not any(e.type == "power_used" for e in free)
        evs, s = eng.resolve_tick(s, {})
        started = next(e for e in evs if e.type == "meeting_started")
        assert started.payload["reason"] == "device" and started.payload["caller"] == "Red"
        assert started.payload["rotation"][0] == "Red" and started.public
        assert s.meeting.reason == "device" and s.phase == Phase.MEETING
        assert s.agents["Red"].emergency_left == 1  # the button is untouched
        assert s.agents["Red"].powers == ["meeting_device"]  # never spent
        assert not any(e.type == "action_rejected" for e in evs)


def test_device_public_text_names_the_caller_and_reason_device():
    payload = {"caller": "Red", "reason": "device", "body": None, "room": "Mess Hall",
               "alive": ["Red", "Blue"], "rotation": ["Red", "Blue"]}
    line = _text("meeting_started", payload)
    assert "called a meeting with a portable device" in line and "emergency" not in line
    assert "Speaking order: " in line
    assert "called an emergency meeting" in _text("meeting_started", {**payload, "reason": "emergency"})


def test_device_works_mid_task_and_ends_the_task():
    eng, s = engine_with(positions={"Red": "Research Lab", "Blue": "Bridge"}, roles=ROLES,
                         tasks={"Red": ["analyze_samples"]}, **NOW)
    s.agents["Red"].powers = ["meeting_device"]
    _, s = eng.resolve_tick(s, {"Red": call("do_task", station="lab_analyze")})
    assert s.agents["Red"].intent is not None and s.agents["Red"].intent.action == "do_task"
    assert "meeting_device" in _opts(eng, s)
    free, s = eng.apply_free(s, "Red", call("meeting_device"))
    evs, s = eng.resolve_tick(s, {"Red": call("wait", ticks=1)})
    assert s.meeting is not None and s.meeting.reason == "device"
    assert s.agents["Red"].intent is None


def test_device_cooldown_counts_ticks_since_the_last_meeting_it_called():
    eng, s = _holder("meeting_device", meeting_device_cooldown=5)
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    _, s = eng.resolve_tick(s, {})
    used = s.tick - 1  # the tick of use
    assert s.meeting is not None
    s = _end_meeting(s)
    offered = {}
    for _ in range(7):
        offered[s.tick - used] = "meeting_device" in _opts(eng, s)
        _, s = eng.resolve_tick(s, {})
    # not offered for 5 ticks after the use tick's end, offered again from the fifth
    assert offered == {1: False, 2: False, 3: False, 4: False, 5: True, 6: True, 7: True}


def test_device_cooldown_setting_is_used():
    eng, s = _holder("meeting_device", meeting_device_cooldown=2)
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    _, s = eng.resolve_tick(s, {})
    s = _end_meeting(s)
    assert "meeting_device" not in _opts(eng, s)
    _, s = eng.resolve_tick(s, {})
    assert "meeting_device" in _opts(eng, s)


def test_device_cannot_be_called_twice_in_one_tick():
    eng, s = _holder("meeting_device", meeting_device_cooldown=0)
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    assert "meeting_device" not in _opts(eng, s)
    evs, s = eng.apply_free(s, "Red", call("meeting_device"))
    assert _types(evs) == ["action_rejected"]


def test_device_blocked_during_reactor_and_oxygen():
    for kind in ("reactor", "oxygen"):
        eng, s = _holder("meeting_device", sabotages={kind: {"deadline_tick": 12}})
        assert "meeting_device" not in _opts(eng, s)
        evs, _ = eng.apply_free(s, "Red", call("meeting_device"))
        assert _types(evs) == ["action_rejected"]
    eng, s = _holder("meeting_device", sabotages={"lights": {}})  # a small sabotage does not block
    assert "meeting_device" in _opts(eng, s)


def test_device_request_dropped_when_a_critical_sabotage_starts_the_same_tick():
    eng, s = _holder("meeting_device", positions={"Red": "Bridge", "Yellow": "Bridge"})
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    evs, s = eng.resolve_tick(s, {"Yellow": call("sabotage", kind="reactor")})
    assert s.meeting is None and "reactor" in s.sabotages
    assert "meeting_started" not in _types(evs)
    rej = [e for e in evs if e.type == "action_rejected" and e.actor == "Red"]
    assert [e.payload["reason"] for e in rej] == ["critical_sabotage"]
    assert rej[0].payload["action"] == "meeting_device" and rej[0].visible_to == ("Red",)
    # no meeting happened, so the wait did not start
    s.sabotages.clear()
    assert "meeting_device" in _opts(eng, s)


def test_device_beats_other_requests_of_the_same_tick_without_spending_their_button():
    eng, s = _holder("meeting_device", positions={"Red": "Bridge", "Blue": "Mess Hall"})
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    evs, s = eng.resolve_tick(s, {"Blue": call("emergency_meeting")})
    started = [e for e in evs if e.type == "meeting_started"]
    assert len(started) == 1 and started[0].payload["caller"] == "Red"
    failed = [e for e in evs if e.type == "intent_failed"]
    assert [(e.actor, e.payload["reason"]) for e in failed] == [("Blue", "meeting_already_called")]
    assert s.agents["Blue"].emergency_left == 1


def test_device_request_dropped_when_the_caller_is_killed_the_same_tick():
    eng, s = _holder("meeting_device", positions={"Red": "Bridge", "Yellow": "Bridge"},
                     kill_cooldown=0)
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    assert not s.agents["Red"].alive
    assert [e.payload["caller"] for e in evs if e.type == "meeting_started"] == []


def test_device_usable_while_hiding_but_not_while_playing_dead():
    eng, s = _holder("meeting_device", positions={"Red": "Bridge", "Blue": "Bridge"})
    spot = next((r for r in eng.map.rooms if eng.map.stations(r, "hiding_spot")), None)
    s.agents["Red"].room = spot
    _, s = eng.resolve_tick(s, {"Red": call("hide", ticks=4)})
    assert s.agents["Red"].hidden
    assert [o.type for o in eng.allowed_actions(s, "Red")] == ["meeting_device"]
    evs, s2 = eng.apply_free(s, "Red", call("meeting_device"))
    assert _types(evs) == ["meeting_requested", "free_action_used"]
    evs, s2 = eng.resolve_tick(s2, {})
    assert s2.meeting is not None and s2.meeting.caller == "Red" and not s2.agents["Red"].hidden
    # a hiding player cannot do anything else
    assert eng.validate(s, "Red", call("move", to="Bridge")) is not None

    eng, s = _holder("meeting_device", positions={"Red": "Bridge", "Blue": "Bridge"})
    s.agents["Red"].powers = ["meeting_device", "play_dead"]
    _, s = eng.resolve_tick(s, {"Red": call("play_dead", ticks=3)})
    assert s.agents["Red"].hidden and eng.allowed_actions(s, "Red") == []
    evs, _ = eng.apply_free(s, "Red", call("meeting_device"))
    assert _types(evs) == ["action_rejected"]


def test_device_replays_from_the_log():
    eng, s0 = _holder("meeting_device")
    free, s1 = eng.apply_free(s0, "Red", call("meeting_device"))
    evs, s2 = eng.resolve_tick(s1, {})
    assert fold(seq(free + evs), s0) == s2
    s2 = _end_meeting(s2)
    assert "meeting_device" not in _opts(eng, s2)  # the wait is in the state the log builds


def test_device_use_counts_as_activity_for_the_stall_check():
    eng, s = _holder("meeting_device", stall_ticks=3)
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    evs, s = eng.resolve_tick(s, {})
    assert s.meeting.reason == "device"


# -- teleporter --

def _far(eng, room):
    return next(r for r in eng.map.rooms if r != room and r not in eng.map.neighbors(room))


def test_teleporter_is_a_normal_move_bucket_action_with_every_other_room():
    eng, s = _holder("teleporter")
    opt = _opts(eng, s)["teleport"]
    assert opt.free is False and "free" not in opt.model_dump(mode="json")
    assert sorted(opt.choices["to"]) == sorted(r for r in eng.map.rooms if r != "Bridge")
    assert "teleport" not in _opts(eng, s, "Blue")


def test_teleport_moves_at_once_ignoring_locked_doors_and_distance():
    eng, s = _holder("teleporter", doors_locked={})
    far = _far(eng, "Bridge")
    s.doors_locked.update({"Bridge": 99, far: 99})
    assert eng.validate(s, "Red", call("move", to=far)) is None  # walking is only blocked in play
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to=far)})
    assert s.agents["Red"].room == far
    t = next(e for e in evs if e.type == "teleported")
    assert t.payload == {"from": "Bridge", "to": far} and t.visible_to == ("Red",) and not t.public
    assert s.agents["Red"].intent is None


def test_teleport_works_during_a_critical_sabotage():
    eng, s = _holder("teleporter", sabotages={"reactor": {"deadline_tick": 12}})
    assert "teleport" in _opts(eng, s)


def test_two_uses_then_the_power_is_gone():
    eng, s = _holder("teleporter")
    rooms = [r for r in eng.map.rooms if r != "Bridge"]
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to=rooms[0])})
    used = [e for e in evs if e.type == "power_used"]
    assert [e.payload for e in used] == [{"power": "teleporter", "left": 1}]
    assert s.agents["Red"].powers == ["teleporter"]
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to=rooms[1])})
    assert [e.payload for e in evs if e.type == "power_used"] == [{"power": "teleporter", "left": 0}]
    assert s.agents["Red"].powers == [] and s.agents["Red"].room == rooms[1]
    assert "teleport" not in _opts(eng, s)
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to=rooms[2])})
    assert any(e.type == "action_rejected" for e in evs) and s.agents["Red"].room == rooms[1]


def test_teleporter_uses_setting():
    eng, s = _holder("teleporter", teleporter_uses=1)
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    assert s.agents["Red"].powers == []
    eng, s = _holder("teleporter", teleporter_uses=3)
    for to in ("Research Lab", "Bridge", "Research Lab"):
        _, s = eng.resolve_tick(s, {"Red": call("teleport", to=to)})
    assert s.agents["Red"].powers == [] and s.agents["Red"].room == "Research Lab"


def test_teleporter_charges_replay_from_the_log():
    eng, s0 = _holder("teleporter")
    evs1, s1 = eng.resolve_tick(s0, {"Red": call("teleport", to="Research Lab")})
    assert fold(seq(evs1), s0) == s1 and s1.agents["Red"].powers == ["teleporter"]
    evs2, s2 = eng.resolve_tick(s1, {"Red": call("teleport", to="Bridge")})
    assert fold(seq(evs1 + evs2), s0) == s2 and s2.agents["Red"].powers == []
    # a replay from the middle also knows the charge that is left
    assert "teleport" in _opts(eng, fold(seq(evs1), s0))


def test_teleport_perception_vanished_and_appeared():
    eng, s = _holder("teleporter", positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Research Lab",
                                              "Cyan": "Infirmary"})
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    gone = {o: e.payload for e in evs if e.type == "vanished" for o in e.visible_to}
    came = {o: e.payload for e in evs if e.type == "appeared" for o in e.visible_to}
    assert gone == {"Blue": {"who": "Red"}} and came == {"Green": {"who": "Red"}}
    assert not any(e.public for e in evs if e.type in ("vanished", "appeared"))
    assert _text("vanished", {"who": "Red"}).endswith("Red vanished in a flash.")
    assert _text("appeared", {"who": "Red"}).endswith("Red appeared in a flash.")
    assert _text("vanished", {"who": CLOAKED}).endswith("a cloaked figure vanished in a flash.")


def test_teleport_names_redacted_in_the_dark_and_under_a_cloak():
    pos = {"Red": "Bridge", "Blue": "Bridge", "Green": "Research Lab", "Yellow": "Research Lab",
           "Orange": "Bridge"}
    eng, s = _holder("teleporter", positions=pos, sabotages={"lights": {}})
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    gone = {o: e.payload for e in evs if e.type == "vanished" for o in e.visible_to}
    came = {o: e.payload for e in evs if e.type == "appeared" for o in e.visible_to}
    assert gone == {"Blue": {"who": "someone"}, "Orange": {"who": "Red"}}
    assert came == {"Green": {"who": "someone"}, "Yellow": {"who": "Red"}}

    eng, s = _holder("teleporter", positions=pos, cloak_ticks=3)
    s.agents["Red"].powers = ["cloak", "teleporter"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    seen = [e.payload["who"] for e in evs if e.type in ("vanished", "appeared")]
    assert seen and set(seen) == {CLOAKED}


def test_teleport_is_not_a_corridor_move_and_leaves_no_access_log_entry():
    eng, s = _holder("teleporter", positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Research Lab"})
    entries = list(s.room_entries)
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    types = set(_types(evs))
    assert not types & {"moved", "walked_into", "seen_enter", "seen_leave", "passed_in_corridor",
                        "seen_corridor"}
    # a teleport leaves NO access-log entry (the log lists corridor entries by `moved` only)
    assert s.room_entries == entries


def test_teleport_into_a_room_with_a_body_sights_it():
    eng, s = _holder("teleporter", bodies={"Cyan": "Research Lab"})
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    seen = [e for e in evs if e.type == "saw_body" and e.actor == "Red"]
    assert [e.payload["victim"] for e in seen] == ["Cyan"]


def test_followers_lose_the_teleporting_target():
    eng, s = _holder("teleporter", positions={"Red": "Bridge", "Blue": "Bridge"})
    _, s = eng.resolve_tick(s, {"Blue": call("follow", target="Red", ticks=5)})
    evs, s = eng.resolve_tick(s, {"Red": call("teleport", to="Research Lab")})
    lost = [e for e in evs if e.type == "intent_failed" and e.actor == "Blue"]
    assert [e.payload["reason"] for e in lost] == ["lost"]
    assert s.agents["Blue"].room == "Bridge" and s.agents["Red"].room == "Research Lab"


def test_teleport_not_offered_while_hiding_or_playing_dead():
    eng, s = _holder("teleporter", positions={"Red": "Bridge", "Blue": "Bridge"})
    s.agents["Red"].powers = ["teleporter", "play_dead"]
    _, s = eng.resolve_tick(s, {"Red": call("play_dead", ticks=3)})
    assert eng.allowed_actions(s, "Red") == []
    assert eng.validate(s, "Red", call("teleport", to="Research Lab")) is not None
    eng, s = _holder("teleporter")
    spot = next(r for r in eng.map.rooms if eng.map.stations(r, "hiding_spot"))
    s.agents["Red"].room = spot
    _, s = eng.resolve_tick(s, {"Red": call("hide", ticks=3)})
    assert s.agents["Red"].hidden and "teleport" not in {o.type for o in eng.allowed_actions(s, "Red")}
    assert eng.validate(s, "Red", call("teleport", to="Research Lab")) is not None


def test_teleport_rejects_the_current_or_an_unknown_room():
    eng, s = _holder("teleporter")
    assert eng.validate(s, "Red", call("teleport", to="Bridge")) is not None
    assert eng.validate(s, "Red", call("teleport", to="Nowhere")) is not None
    assert eng.validate(s, "Red", call("teleport", to="Research Lab")) is None


def test_one_power_per_player_cap_still_holds_with_the_new_powers():
    from tests.helpers import setup_events  # noqa: F401  (the cap itself is covered in test_powers)
    eng, s = engine_with(roles=ROLES, power_chance=100, power_deck=["teleporter", "meeting_device"],
                         powers_per_game=5, powers_per_player=1)
    s.agents["Red"].powers_received = 1
    from tip.rules.powers import grant_power
    from tip.rules.context import TickContext
    ctx = TickContext(state=s, map=eng.map, rules=eng.cfg.rules, rng=eng.rng.child("t"),
                      tick_order=[], tick_events=[], mode="classic", match_rng=eng.rng)
    assert grant_power(ctx, "Red") == []


# -- texts and seat view --

def test_power_texts_exist_and_never_appear_in_the_rules():
    import yaml
    texts = yaml.safe_load((DATA_DIR / "prompts/defaults/powers.yaml").read_text(encoding="utf-8"))
    for name in ("meeting_device", "teleporter"):
        assert texts[f"{name}_found"].strip() and texts[f"{name}_how"].strip()
    assert "not use your action" in texts["meeting_device_how"] or "does not cost" in texts["meeting_device_how"]
    rules = (DATA_DIR / "prompts/defaults/rules_classic.md").read_text(encoding="utf-8").lower()
    assert "teleport" not in rules and "portable" not in rules


def test_seat_request_marks_the_device_free_and_the_teleporter_not():
    from tests.helpers import make_prompt_inputs
    from tip.agents.decision import DecisionRequest
    from tip.server.app import seat_request

    eng, s = engine_with(roles=ROLES, **NOW)
    s.agents["Blue"].powers = ["meeting_device"]
    s.agents["Green"].powers = ["teleporter"]

    def request(agent):
        inp = make_prompt_inputs(eng, s, agent, kind="free_roam")
        return json.loads(json.dumps(seat_request(DecisionRequest(
            match_id="m", agent_id=agent, kind="free_roam", observation=inp.observation,
            allowed_actions=inp.allowed_actions, response_schema={}, reason="no_intent"), 1)))

    blue = {a["type"]: a for a in request("Blue")["allowed_actions"]}
    assert blue["meeting_device"]["free"] is True and "teleport" not in blue
    green = {a["type"]: a for a in request("Green")["allowed_actions"]}
    assert "free" not in green["teleport"] and "meeting_device" not in green
    assert s.agents["Green"].room not in green["teleport"]["choices"]["to"]


def test_web_ui_knows_the_device_and_the_settings():
    from pathlib import Path
    web = Path(__file__).resolve().parents[2] / "src" / "tip" / "web"
    groups = (web / "views" / "NewGame.js").read_text(encoding="utf-8")
    for key in ("meeting_device_cooldown", "teleporter_uses"):
        assert f'"{key}"' in groups
    transcript = (web / "components" / "Transcript.js").read_text(encoding="utf-8")
    assert 'p.reason === "device"' in transcript and "portable device" in transcript


def test_stale_device_calls_are_dropped_and_same_tick_calls_go_in_event_order():
    eng, s = _holder("meeting_device", positions={"Red": "Bridge", "Blue": "Bridge"})
    s.agents["Blue"].powers = ["meeting_device"]
    # Red called on an earlier tick but no meeting came of it (stale entry)
    s.effects["device_call"] = {"Red": {"tick": s.tick - 1}}
    _, s = eng.apply_free(s, "Blue", call("meeting_device"))
    _, s = eng.apply_free(s, "Red", call("meeting_device"))
    assert list(s.effects["device_call"]) == ["Blue", "Red"]  # event order, stale entry gone
    evs, s = eng.resolve_tick(s, {})
    started = next(e for e in evs if e.type == "meeting_started")
    assert started.payload["caller"] == "Blue"
