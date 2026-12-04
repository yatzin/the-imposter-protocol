"""Lights policy (see tip.rules.base): observers in the dark get no named social targets, and
every name they perceive (including private-message senders and kill/drag victims) is "someone"."""
from tests.helpers import call, engine_with, only_impostors, seq
from tip.agents.schedule import should_decide
from tip.perception.observe import build_observation
from tip.rules.actions.social import check_say
from tip.rules.base import in_the_dark
from tip.rules.context import SayCall

ROLES = only_impostors("Yellow", "Orange")
DARK = {"lights": {}}
SOCIAL = {"buddy", "follow", "buddy_accept", "buddy_decline"}


def _seen(evs, type_):
    return {o: e.payload for e in evs if e.type == type_ for o in e.visible_to}


def test_in_the_dark_only_for_non_seers_while_lights_run():
    eng, s = engine_with(roles=ROLES, sabotages=DARK)
    assert in_the_dark(s, "Red") and not in_the_dark(s, "Yellow")
    eng, s = engine_with(roles=ROLES)
    assert not in_the_dark(s, "Red")


def test_crew_in_lights_gets_no_named_social_targets():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Yellow": "Bridge"},
                         roles=ROLES, sabotages=DARK)
    s.pending_buddy["Red"] = "Blue"  # a proposal made before the lights went out
    opts = {o.type for o in eng.allowed_actions(s, "Red")}
    assert not SOCIAL & opts, opts
    # the engine's reason is the same whether the named agent is here or not: no oracle
    for action, key, args in [("say", "to", {"text": "hi"}), ("follow", "target", {}),
                              ("buddy", "target", {})]:
        present = eng.validate(s, "Red", call(action, **{key: "Blue"}, **args))
        absent = eng.validate(s, "Red", call(action, **{key: "Green"}, **args))
        assert present is not None and present == absent and "Blue" not in present
    # open speech to the room still works in the dark, with nobody to pick
    assert next(o for o in eng.allowed_actions(s, "Red") if o.type == "say").choices["to"] == []
    assert eng.validate(s, "Red", call("say", text="hello?")) is None
    reply = eng.validate(s, "Red", call("buddy_accept", **{"from": "Blue"}))
    assert reply is not None and "Blue" not in reply
    # a direct validate call gives the generic darkness reason
    ctx = eng._ctx(s, "Red")
    assert check_say(ctx, SayCall(to="Blue", text="x")) == "too dark to see who is here"


def test_impostor_in_lights_sees_real_names_but_nobody_proposes_buddies():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Yellow": "Bridge"},
                         roles=ROLES, sabotages=DARK)
    opts = {o.type: o for o in eng.allowed_actions(s, "Yellow")}
    assert set(opts["say"].choices["to"]) == {"Red", "Blue"}
    assert set(opts["follow"].choices["target"]) == {"Red", "Blue"}
    assert "buddy" not in opts
    assert eng.validate(s, "Yellow", call("say", to="Red", text="hi")) is None


def test_whisper_sender_redacted_for_recipient_in_lights():
    eng, s = engine_with(positions={"Red": "Bridge", "Yellow": "Bridge"}, roles=ROLES,
                         sabotages=DARK)
    evs, s2 = eng.resolve_tick(s, {"Yellow": call("say", to="Red", private=True, text="psst")})
    own = [e for e in evs if e.type == "said" and e.actor == "Yellow"]
    assert len(own) == 1 and own[0].visible_to == ("Yellow",) and own[0].payload["from"] == "Yellow"
    got = next(e for e in evs if e.type == "said" and e.actor is None)
    assert got.visible_to == ("Red",)
    assert got.payload == {"from": "someone", "to": "Red", "private": True, "text": "psst",
                           "quick": False}
    rules = eng.cfg.rules.model_copy(update={"salience": ["addressed"]})
    assert should_decide(s2, "Red", seq(evs), rules) == "addressed"
    obs = build_observation(s2, seq(evs), "Red")
    assert "Yellow" not in obs.model_dump_json()


def test_witnessed_kill_names_redacted_in_lights():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge", "Blue": "Bridge",
                                    "Orange": "Bridge"}, roles=ROLES, sabotages=DARK, kill_cooldown=0)
    evs, s = eng.resolve_tick(s, {"Yellow": call("kill", target="Red")})
    seen = _seen(evs, "witnessed_kill")
    assert seen["Blue"] == {"killer": "someone", "victim": "someone"}
    assert seen["Orange"] == {"killer": "Yellow", "victim": "Red"}


def test_drag_names_redacted_in_lights():
    eng, s = engine_with(positions={"Yellow": "Infirmary", "Blue": "Infirmary", "Orange": "Infirmary",
                                    "Red": "Research Lab"},
                         roles=ROLES, bodies={"Green": "Infirmary"}, sabotages=DARK)
    evs, s = eng.resolve_tick(s, {"Yellow": call("drag_body", victim="Green", to="Research Lab")})
    seen = _seen(evs, "seen_dragging")
    dark = {"who": "someone", "victim": "someone", "from": "Infirmary", "to": "Research Lab"}
    assert seen["Blue"] == dark and seen["Red"] == dark
    assert seen["Orange"] == {"who": "Yellow", "victim": "Green", "from": "Infirmary",
                              "to": "Research Lab"}


def test_vent_names_redacted_in_lights():
    eng, s = engine_with(positions={"Yellow": "Comms Array", "Blue": "Comms Array",
                                    "Red": "Hydroponics", "Orange": "Hydroponics"},
                         roles=ROLES, sabotages=DARK)
    evs, s = eng.resolve_tick(s, {"Yellow": call("vent", to="Hydroponics")})
    assert _seen(evs, "seen_vent_exit") == {"Blue": {"who": "someone"}}
    assert _seen(evs, "seen_vent_enter") == {"Red": {"who": "someone"}, "Orange": {"who": "Yellow"}}


def test_here_redacted_in_lights():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Yellow": "Bridge"},
                         roles=ROLES, sabotages=DARK)
    assert build_observation(s, [], "Red").self_view.here == ["someone", "someone"]
    assert sorted(build_observation(s, [], "Yellow").self_view.here) == ["Blue", "Red"]
