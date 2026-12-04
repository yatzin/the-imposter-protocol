"""Final fix wave for secret powers: cloak leaks, meeting-start ordering, validation."""
from tests.helpers import call, engine_with, only_impostors, seq
from tip.perception.observe import build_observation
from tip.rules.base import CLOAKED


def _seen(evs, s, who):
    return build_observation(s, seq(evs), who).events


def test_cloaked_player_cannot_propose_a_buddy_pair():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"))
    s.agents["Red"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    assert "buddy" not in [o.type for o in eng.allowed_actions(s, "Red")]
    assert eng.validate(s, "Red", call("buddy", target="Blue")) is not None
    evs, s = eng.resolve_tick(s, {"Red": call("buddy", target="Blue")})
    assert "Red" not in str([(e.actor, e.payload) for e in _seen(evs, s, "Blue")
                             if e.type != "action_rejected"])
    assert s.pending_buddy == {}


def test_pending_buddy_from_a_player_who_then_cloaks_is_not_answerable_by_real_id():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"))
    s.agents["Red"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Red": call("buddy", target="Blue")})
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    offered = [o.choices for o in eng.allowed_actions(s, "Blue") if o.type.startswith("buddy_")]
    assert "Red" not in str(offered)


def _shield_nanobots():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"), cloak_ticks=1, nanobot_delay=2,
                         nanobot_window=3)
    s.agents["Red"].powers = ["cloak", "shield_pulse"]
    s.agents["Blue"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    _, s = eng.resolve_tick(s, {"Blue": call("inject_nanobots", target=CLOAKED, text="obey")})
    return eng, s


def test_shield_blocking_nanobots_names_nobody_by_real_id_after_the_cloak_ends():
    eng, s = _shield_nanobots()
    for _ in range(6):
        if any(o.type == "trigger_nanobots" for o in eng.allowed_actions(s, "Blue")):
            break
        _, s = eng.resolve_tick(s, {})
    from tip.rules.base import is_cloaked
    assert not is_cloaked(s, "Red")  # the figure is plainly Red now
    evs, s = eng.resolve_tick(s, {"Blue": call("trigger_nanobots")})
    failed = next(e for e in _seen(evs, s, "Blue") if e.type == "kill_failed")
    assert failed.payload["victim"] == CLOAKED
    blocked = next(e for e in _seen(evs, s, "Red") if e.type == "shield_blocked")
    assert blocked.payload["attacker"] == "Blue"  # as Red saw them at injection
    assert s.agents["Red"].alive


def test_cloak_ends_when_a_meeting_starts_and_the_wearer_is_told():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"), bodies={"Green": "Bridge"})
    s.agents["Red"].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    assert s.effects["cloak"]["Red"]
    evs, s = eng.resolve_tick(s, {"Blue": call("report")})
    assert s.meeting is not None
    assert "Red" not in s.effects.get("cloak", {})
    ended = [e for e in evs if e.type == "cloak_ended"]
    assert len(ended) == 1 and ended[0].visible_to == ("Red",)
    revealed = [e for e in evs if e.type == "cloak_revealed"]
    assert len(revealed) == 1 and revealed[0].public and revealed[0].payload == {"who": "Red"}
    assert [e for e in _seen(evs, s, "Blue") if e.type == "cloak_revealed"]
    assert not [e for e in _seen(evs, s, "Blue") if e.type == "cloak_ended"]


def test_two_cloaked_players_the_token_picks_a_valid_one():
    eng, s = engine_with(positions={"Red": "Bridge", "Green": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"))
    for who in ("Red", "Green"):
        s.agents[who].powers = ["cloak"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak"), "Green": call("cloak")})
    s.agents["Red"].hidden = True  # a hiding player cannot be addressed, so the token skips Red
    say = next(o for o in eng.allowed_actions(s, "Orange") if o.type == "say")
    assert say.choices["to"].count(CLOAKED) == 1
    assert eng.validate(s, "Orange", call("say", to=CLOAKED, private=True, text="hi")) is None
    evs, s = eng.resolve_tick(s, {"Orange": call("say", to=CLOAKED, private=True, text="hi")})
    sent = next(e for e in evs if e.type == "said" and e.actor == "Orange")
    assert sent.payload["to"] == "Green"
    # nobody cloaked is left to address: the token is no longer offered
    s.agents["Green"].hidden = True
    say = next(o for o in eng.allowed_actions(s, "Orange") if o.type == "say")
    assert CLOAKED not in say.choices["to"]


def test_record_last_words_rejects_blank_text():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles=only_impostors("Orange"))
    s.agents["Red"].powers = ["last_words"]
    assert eng.validate(s, "Red", call("record_last_words", text="   ")) is not None
    assert eng.validate(s, "Red", call("record_last_words", text="")) is not None
    assert eng.validate(s, "Red", call("record_last_words", text="bye")) is None
    # replacing a recorded message (after the wait) is checked the same way
    eng, s = engine_with(positions={"Red": "Bridge"}, roles=only_impostors("Orange"),
                         last_words_cooldown=0, stall_ticks=0)
    s.agents["Red"].powers = ["last_words"]
    _, s = eng.resolve_tick(s, {"Red": call("record_last_words", text="bye")})
    assert eng.validate(s, "Red", call("record_last_words", text="  ")) is not None
    assert eng.validate(s, "Red", call("record_last_words", text="new")) is None


def test_bug_and_camera_feeds_still_arrive_in_the_tick_a_report_starts_the_meeting():
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Medbay"},
                         roles=only_impostors("Orange"), bodies={"Green": "Bridge"})
    s.agents["Red"].powers = ["tracking_bug", "camera_hack"]
    _, s = eng.resolve_tick(s, {"Red": call("plant_bug", target="Blue")})
    _, s = eng.resolve_tick(s, {"Red": call("camera_hack")})
    evs, s = eng.resolve_tick(s, {"Blue": call("report")})
    assert s.meeting is not None
    types = [e.type for e in evs]
    assert "bug_report" in types and "camera_hack_feed" in types
    assert types.index("bug_report") < types.index("meeting_started")


def test_ai_prompt_lists_nanobots_in_you_and_the_cloak_words_in_the_intent():
    from tests.helpers import make_prompt_inputs
    from tests.rules.test_powers import eng_prompt
    eng, s = engine_with(positions={"Red": "Bridge", "Blue": "Bridge", "Orange": "Bridge"},
                         roles=only_impostors("Orange"), cloak_ticks=5)
    s.agents["Red"].powers = ["cloak"]
    s.agents["Blue"].powers = ["nanobots"]
    _, s = eng.resolve_tick(s, {"Red": call("cloak")})
    _, s = eng.resolve_tick(s, {"Blue": call("inject_nanobots", target=CLOAKED, text="obey"),
                                "Orange": call("follow", target=CLOAKED, ticks=3)})
    red = eng_prompt(make_prompt_inputs(eng, s, "Red"))
    assert "Nanobots are inside you, put there by Blue" in red
    blue = eng_prompt(make_prompt_inputs(eng, s, "Blue"))
    assert "Nanobots are inside you" not in blue
    orange = eng_prompt(make_prompt_inputs(eng, s, "Orange"))
    assert '"target": "a cloaked figure"' in orange and '"_cloaked"' not in orange
    # the window is over: no longer listed
    s.tick = s.effects["nanobots"]["Blue"]["until"] + 1
    assert "Nanobots are inside you" not in eng_prompt(make_prompt_inputs(eng, s, "Red"))
