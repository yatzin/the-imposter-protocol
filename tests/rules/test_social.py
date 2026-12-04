from tests.helpers import call, engine_with, only_impostors
from tip.core.events import Event, Phase
from tip.core.state import apply


def _msg(eng, s, who, type_, **args):
    return eng.resolve_tick(s, {who: call(type_, **args)})


def test_whisper_visibility_and_no_message_cap():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge",
                                    "Yellow": "Infirmary"})
    evs, s = _msg(eng, s, "Red", "say", to="Blue", private=True, text="x" * 500)
    own = next(e for e in evs if e.type == "said" and e.actor == "Red")
    assert own.visible_to == ("Red",) and not own.public
    assert own.payload["to"] == "Blue" and own.payload["private"] and len(own.payload["text"]) == 400
    seen = [e for e in evs if e.type == "seen_talking"]
    assert {o for e in seen for o in e.visible_to} == {"Green"}
    assert all(e.payload == {"a": "Red", "b": "Blue"} and "text" not in e.payload for e in seen)
    for _ in range(4):  # messages are not capped per person (only buddy proposals are)
        _, s = _msg(eng, s, "Red", "say", to="Blue", private=True, text="again")
    assert s.agents["Red"].talk_counts == {}
    assert eng.validate(s, "Red", call("say", to="Blue", private=True, text="hi")) is None
    assert eng.validate(s, "Red", call("say", to="Yellow", text="hi")) is not None  # other room
    assert eng.validate(s, "Red", call("say", to="Red", text="hi")) is not None
    assert eng.validate(s, "Red", call("say", private=True, text="hi")) is not None  # no person
    assert eng.validate(s, "Red", call("say", text="  ")) is not None
    assert eng.validate(s, "Red", call("say", to="Blue", text="hi", topic="x")) is not None
    s.agents["Blue"].hidden = True
    assert eng.validate(s, "Red", call("say", to="Blue", text="hi")) is not None


def test_seen_talking_names_redacted_in_lights():
    # only a seer can address anyone in the dark (lights policy): Red is the impostor here
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge"},
                         roles=only_impostors("Red"), sabotages={"lights": {}})
    evs, s = _msg(eng, s, "Red", "say", to="Blue", private=True, text="hi")
    seen = next(e for e in evs if e.type == "seen_talking")
    assert seen.payload == {"a": "someone", "b": "someone"}


def test_talk_cap_resets_after_meeting():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"})
    for _ in range(2):
        _, s = _msg(eng, s, "Red", "buddy", target="Blue")
        _, s = _msg(eng, s, "Blue", "buddy_decline", **{"from": "Red"})
    assert eng.validate(s, "Red", call("buddy", target="Blue")) is not None
    apply(s, Event(seq=0, tick=s.tick, phase=Phase.FREE_ROAM, type="meeting_started", public=True,
                   payload={"caller": "Blue", "reason": "emergency", "body": None, "alive": s.alive_ids()}))
    assert s.agents["Red"].talk_counts == {}
    s.phase = Phase.FREE_ROAM
    assert eng.validate(s, "Red", call("buddy", target="Blue")) is None


def test_follow_tracks_then_done():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall"})
    assert eng.validate(s, "Red", call("follow", target="Blue", ticks=0)) is not None
    evs, s = eng.resolve_tick(s, {"Red": call("follow", target="Blue", ticks=3),
                                  "Blue": call("move", to="Engine Room")})
    assert s.agents["Blue"].room == "Cargo Bay" and s.agents["Red"].room == "Cargo Bay"
    assert s.agents["Red"].intent is not None
    evs, s = eng.resolve_tick(s, {})
    assert s.agents["Red"].room == s.agents["Blue"].room == "Engine Room"
    assert s.agents["Red"].intent is not None
    evs, s = eng.resolve_tick(s, {})  # Blue stopped; Red stays, ticks run out
    assert s.agents["Red"].intent is None and any(e.type == "intent_done" for e in evs)


def test_follow_stationary_target_lost_and_dead_target_fails():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall", "Yellow": "Mess Hall"},
                         roles=only_impostors("Yellow"), kill_cooldown=0)
    evs, s = eng.resolve_tick(s, {"Red": call("follow", target="Blue", ticks=5)})
    assert s.agents["Red"].intent is not None  # stationary target: still following
    evs, s = eng.resolve_tick(s, {"Red": call("follow", target="Blue", ticks=5),
                                  "Blue": call("move", to="Cargo Bay")})  # Red follows
    s.agents["Yellow"].room = "Cargo Bay"
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Blue")})
    fail = next(e for e in evs if e.type == "intent_failed")
    assert fail.payload["reason"] == "target_dead" and s.agents["Red"].intent is None


def test_follow_is_order_independent_and_finishes():
    for seed in range(1, 8):
        eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall"}, seed=seed)
        evs, s = eng.resolve_tick(s, {"Red": call("follow", target="Blue", ticks=1),
                                      "Blue": call("move", to="Cargo Bay")})
        assert s.agents["Red"].room == "Cargo Bay"
        assert any(e.type == "intent_done" and e.actor == "Red" for e in evs)
        assert s.agents["Red"].intent is None


def test_buddy_accept_only_when_pending():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge"})
    assert eng.validate(s, "Blue", call("buddy_accept", **{"from": "Red"})) is not None
    assert all(o.type not in ("buddy_accept", "buddy_decline") for o in eng.allowed_actions(s, "Blue"))
    evs, s = _msg(eng, s, "Red", "buddy", target="Blue")
    pm = next(e for e in evs if e.type == "private_message")
    assert pm.payload["kind"] == "buddy_proposal" and pm.payload["to"] == "Blue"
    assert pm.visible_to == ("Red", "Blue") and s.pending_buddy == {"Blue": "Red"}
    assert any(e.type == "seen_talking" and e.visible_to == ("Green",) for e in evs)
    assert eng.validate(s, "Green", call("buddy_accept", **{"from": "Red"})) is not None
    assert eng.validate(s, "Blue", call("buddy_accept", **{"from": "Green"})) is not None
    evs, s = eng.resolve_tick(s, {"Blue": call("buddy_accept", **{"from": "Red"})})
    bf = next(e for e in evs if e.type == "buddy_formed")
    assert set(bf.visible_to) == {"Red", "Blue"} and not bf.public
    assert s.buddies == [("Red", "Blue")] and s.pending_buddy == {}
    assert eng.validate(s, "Blue", call("buddy_accept", **{"from": "Red"})) is not None


def test_buddy_decline():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"})
    _, s = _msg(eng, s, "Red", "buddy", target="Blue")
    evs, s = eng.resolve_tick(s, {"Blue": call("buddy_decline", **{"from": "Red"})})
    assert s.buddies == [] and s.pending_buddy == {}
    assert next(e for e in evs if e.type == "buddy_declined").visible_to == ("Red", "Blue")


def test_follow_waits_with_stationary_target_then_follows_then_done():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall"})
    _, s = eng.resolve_tick(s, {"Red": call("follow", target="Blue", ticks=4),
                                "Blue": call("wait", ticks=2)})
    assert s.agents["Red"].room == "Mess Hall" and s.agents["Red"].intent is not None
    evs, s = eng.resolve_tick(s, {})
    assert s.agents["Red"].intent is not None and not any(e.type == "intent_failed" for e in evs)
    evs, s = eng.resolve_tick(s, {"Blue": call("move", to="Cargo Bay")})
    assert s.agents["Red"].room == "Cargo Bay" and s.agents["Red"].intent is not None
    evs, s = eng.resolve_tick(s, {})
    assert s.agents["Red"].intent is None
    assert any(e.type == "intent_done" and e.actor == "Red" for e in evs)


def test_follow_lost_when_target_vents_or_follower_separated():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall"})
    _, s = eng.resolve_tick(s, {"Red": call("follow", target="Blue", ticks=5)})
    s.agents["Blue"].room = "Bridge"  # test-only edit: separated
    evs, s = eng.resolve_tick(s, {})
    fail = next(e for e in evs if e.type == "intent_failed")
    assert fail.payload == {"action": "follow", "reason": "lost"} and fail.visible_to == ("Red",)
    assert s.agents["Red"].intent is None


def _buddy_targets(eng, s, who):
    opt = next((o for o in eng.allowed_actions(s, who) if o.type == "buddy"), None)
    return [] if opt is None else opt.choices["target"]


def test_buddy_proposals_count_toward_talk_cap_and_do_not_repeat():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge"},
                         talk_cap_per_target=2)
    _, s = _msg(eng, s, "Red", "buddy", target="Blue")
    assert s.agents["Red"].talk_counts == {"Blue": 1} and s.pending_buddy == {"Blue": "Red"}
    # pending: no re-proposal to Blue (other targets still fine)
    assert "Blue" not in _buddy_targets(eng, s, "Red") and "Green" in _buddy_targets(eng, s, "Red")
    assert eng.validate(s, "Red", call("buddy", target="Blue")) is not None
    _, s = _msg(eng, s, "Blue", "buddy_decline", **{"from": "Red"})
    assert "Blue" in _buddy_targets(eng, s, "Red")
    _, s = _msg(eng, s, "Red", "buddy", target="Blue")     # 2nd message to Blue: cap reached
    assert s.agents["Red"].talk_counts == {"Blue": 2}
    _, s = _msg(eng, s, "Blue", "buddy_decline", **{"from": "Red"})
    assert "Blue" not in _buddy_targets(eng, s, "Red")
    assert eng.validate(s, "Red", call("buddy", target="Blue")) is not None


def test_no_buddy_proposal_to_an_existing_buddy():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge"}, talk_cap_per_target=5)
    _, s = _msg(eng, s, "Red", "buddy", target="Blue")
    _, s = _msg(eng, s, "Blue", "buddy_accept", **{"from": "Red"})
    assert s.buddies == [("Red", "Blue")]
    assert _buddy_targets(eng, s, "Red") == [] and _buddy_targets(eng, s, "Blue") == []
    assert eng.validate(s, "Blue", call("buddy", target="Red")) is not None
