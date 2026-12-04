from tests.helpers import call, engine_with, only_impostors, seq
from tip.agents.schedule import should_decide
from tip.core.events import NewEvent, Phase
from tip.rules.base import CLOAKED
from tip.rules.actions.social import DARK, check_say
from tip.rules.context import SayCall

ROOM = {"Red": "Bridge", "Blue": "Bridge", "Green": "Bridge", "Yellow": "Bridge", "Orange": "Bridge"}


def _said(evs, who=None):
    return [e for e in evs if e.type == "said" and (who is None or who in e.visible_to)]


def _heard(evs):
    return {o for e in _said(evs) if e.actor is None for o in e.visible_to}


def test_open_message_heard_by_room():
    eng, s = engine_with(positions={**ROOM, "Purple": "Cargo Bay"})
    evs, s = eng.resolve_tick(s, {"Red": call("say", text="hello all")})
    assert _heard(evs) == {"Blue", "Green", "Yellow", "Orange"}
    for e in _said(evs):
        assert e.payload["from"] == "Red" and e.payload["to"] is None
        assert e.payload["private"] is False and e.payload["quick"] is False
    assert [e.actor for e in _said(evs)].count("Red") == 1  # the speaker's own copy


def test_open_to_person_heard_by_all():
    eng, s = engine_with(positions=ROOM)
    evs, s = eng.resolve_tick(s, {"Red": call("say", to="Blue", text="you there?")})
    assert _heard(evs) == {"Blue", "Green", "Yellow", "Orange"}
    assert {e.payload["to"] for e in _said(evs)} == {"Blue"}


def test_private_whisper():
    eng, s = engine_with(positions=ROOM)
    evs, s = eng.resolve_tick(s, {"Red": call("say", to="Blue", private=True, text="psst " + "x" * 500)})
    assert _heard(evs) == {"Blue"}
    assert all(len(e.payload["text"]) == 400 for e in _said(evs))
    seen = [e for e in evs if e.type == "seen_talking"]
    assert {o for e in seen for o in e.visible_to} == {"Green", "Yellow", "Orange"}
    assert all(e.payload == {"a": "Red", "b": "Blue"} for e in seen)


def test_dark_open_speech_is_someone():
    eng, s = engine_with(positions=ROOM, roles=only_impostors("Red"), sabotages={"lights": {}})
    evs, s = eng.resolve_tick(s, {"Red": call("say", text="who is here?")})
    heard = [e for e in _said(evs) if e.actor is None]
    assert {o for e in heard for o in e.visible_to} == {"Blue", "Green", "Yellow", "Orange"}
    assert {e.payload["from"] for e in heard} == {"someone"}
    # in the dark nobody can name a person
    eng, s = engine_with(positions=ROOM, sabotages={"lights": {}})
    ctx = eng._ctx(s, "Blue")
    assert check_say(ctx, SayCall(to="Green", text="hi")) == DARK
    assert check_say(ctx, SayCall(text="hi")) is None
    assert eng.validate(s, "Blue", call("say", to="Green", text="hi")) == DARK


def test_cloaked_speaker():
    eng, s = engine_with(positions=ROOM)
    s.effects["cloak"] = {"Red": {"until": s.tick + 5}}
    evs, s = eng.resolve_tick(s, {"Red": call("say", text="boo")})
    heard = [e for e in _said(evs) if e.actor is None]
    assert heard and {e.payload["from"] for e in heard} == {CLOAKED}


def test_cloaked_target_by_token():
    eng, s = engine_with(positions=ROOM)
    s.effects["cloak"] = {"Red": {"until": s.tick + 5}}
    assert eng.validate(s, "Blue", call("say", to=CLOAKED, text="hi")) is None
    evs, s = eng.resolve_tick(s, {"Blue": call("say", to=CLOAKED, text="hi")})
    by = {o: e for e in _said(evs) for o in e.visible_to}
    assert by["Green"].payload["to"] == CLOAKED and by["Red"].payload["to"] == "Red"
    assert eng.validate(s, "Blue", call("say", to="Red", text="hi")) is not None


def test_hidden_cannot_speak():
    eng, s = engine_with(positions=ROOM)
    s.agents["Red"].hidden = True
    assert check_say(eng._ctx(s, "Red"), SayCall(text="hi")) == "you are hiding"
    evs, s = eng.resolve_tick(s, {}, says={"Red": SayCall(text="hi")})
    assert not _said(evs) and s.agents["Red"].chatter_left == 3
    rej = next(e for e in evs if e.type == "action_rejected")
    assert rej.payload == {"action": "say", "reason": "you are hiding"}
    # a hidden player still hears the room
    s.agents["Red"].hidden = True
    evs, s = eng.resolve_tick(s, {"Blue": call("say", text="anyone?")})
    assert "Red" in _heard(evs)
    assert eng.allowed_actions(s, "Red") == []


def test_check_say_reasons():
    eng, s = engine_with(positions={**ROOM, "Purple": "Cargo Bay"})
    ctx = eng._ctx(s, "Red")
    assert check_say(ctx, SayCall(to="Purple", text="hi")) == "cannot speak to 'Purple' here"
    assert check_say(ctx, SayCall(to="Red", text="hi")) is not None
    assert check_say(ctx, SayCall(private=True, text="hi")) == "a private message needs a person"
    assert check_say(ctx, SayCall(text="   ")) == "empty message"


def test_free_message_before_move():
    far = {c: "Engine Room" for c in ("Yellow", "Orange", "Purple", "Cyan", "White", "Green")}
    eng, s = engine_with(positions={**far, "Red": "Mess Hall", "Blue": "Mess Hall"})
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Cargo Bay")},
                              says={"Red": SayCall(text="bye")})
    assert s.agents["Red"].room == "Cargo Bay"
    assert _heard(evs) == {"Blue"}
    spent = [e for e in evs if e.type == "chatter_spent"]
    assert len(spent) == 1 and spent[0].payload == {"who": "Red"} and not spent[0].public
    assert not spent[0].visible_to and s.agents["Red"].chatter_left == 2


def test_pool_spends_and_rejects_when_empty():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall"},
                         chatter_pool=3, chatter_refill_ticks=50)
    for i in range(3):
        evs, s = eng.resolve_tick(s, {}, says={"Red": SayCall(text=f"m{i}")})
        assert _said(evs)
    assert s.agents["Red"].chatter_left == 0
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Cargo Bay")},
                              says={"Red": SayCall(text="m4")})
    rej = [e for e in evs if e.type == "action_rejected"]
    assert rej[0].payload == {"action": "say", "reason": "no free messages left"}
    assert rej[0].visible_to == ("Red",) and not _said(evs)
    assert s.agents["Red"].room == "Cargo Bay"  # the move still happened


def test_pool_refills_one_per_interval_and_never_above_pool():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Mess Hall"},
                         chatter_pool=3, chatter_refill_ticks=2)
    _, s = eng.resolve_tick(s, {}, says={"Red": SayCall(text="a")})  # tick 0: spent, clock starts at 1
    assert s.agents["Red"].chatter_left == 2 and s.agents["Red"].chatter_clock == 1
    _, s = eng.resolve_tick(s, {})  # tick 1: one tick of counting
    assert s.agents["Red"].chatter_left == 2
    _, s = eng.resolve_tick(s, {})  # tick 2: two ticks: refilled, full again, countdown stops
    assert s.agents["Red"].chatter_left == 3 and s.agents["Red"].chatter_clock is None
    for _ in range(6):
        _, s = eng.resolve_tick(s, {})
        assert s.agents["Red"].chatter_left == 3 and s.agents["Blue"].chatter_left == 3


def test_refill_gives_one_at_a_time():
    eng, s = engine_with(positions={"Red": "Mess Hall"}, chatter_pool=3, chatter_refill_ticks=2)
    s.agents["Red"].chatter_left = 0
    s.agents["Red"].chatter_clock = 0
    left = []
    for _ in range(6):
        _, s = eng.resolve_tick(s, {})
        left.append(s.agents["Red"].chatter_left)
    assert left == [0, 1, 1, 2, 2, 3]


def test_say_action_works_with_empty_pool():
    eng, s = engine_with(positions=ROOM, chatter_pool=0)
    assert s.agents["Red"].chatter_left == 0
    assert any(o.type == "say" for o in eng.allowed_actions(s, "Red"))
    evs, s = eng.resolve_tick(s, {"Red": call("say", text="still talking")})
    assert _heard(evs) == {"Blue", "Green", "Yellow", "Orange"}
    assert not [e for e in evs if e.type == "chatter_spent"]


def test_say_action_option_choices():
    eng, s = engine_with(positions={**ROOM, "Purple": "Cargo Bay"})
    opt = next(o for o in eng.allowed_actions(s, "Red") if o.type == "say")
    assert set(opt.choices["to"]) == {"Blue", "Green", "Yellow", "Orange"}


def test_talk_events_do_not_count_as_activity():
    from tip.rules.actions.bodies import _anyone_active
    spent = NewEvent(tick=0, phase=Phase.FREE_ROAM, type="chatter_spent", payload={"who": "Red"})
    refill = NewEvent(tick=0, phase=Phase.FREE_ROAM, type="chatter_refilled",
                      payload={"agents": ["Red"], "full": []})
    said = NewEvent(tick=0, phase=Phase.FREE_ROAM, type="said", actor="Red", payload={})
    seen = NewEvent(tick=0, phase=Phase.FREE_ROAM, type="seen_talking", payload={"a": "Red", "b": "Blue"})
    assert not _anyone_active([spent, refill, said, seen])


def _ev(type_, visible, actor=None, **payload):
    return seq([NewEvent(tick=0, phase=Phase.FREE_ROAM, type=type_, actor=actor, payload=payload,
                         visible_to=tuple(visible))])[0]


def test_addressed_wakes_only_target():
    from tests.agents.test_schedule import _busy
    eng, s = _busy()
    rules = eng.cfg.rules
    to_blue = _ev("said", ("Blue",), **{"from": "Red", "to": "Blue", "private": False,
                                        "text": "hi", "quick": False})
    assert should_decide(s, "Blue", [to_blue], rules) == "addressed"
    room = _ev("said", ("Green",), **{"from": "Red", "to": None, "private": False,
                                      "text": "hi", "quick": False})
    assert should_decide(s, "Green", [room], rules) is None
    other = _ev("said", ("Green",), **{"from": "Red", "to": "Blue", "private": False,
                                       "text": "hi", "quick": False})
    assert should_decide(s, "Green", [other], rules) is None


# -- quick replies --

def _tick_with(says_calls, positions=ROOM, **kw):
    eng, s = engine_with(positions=positions, **kw)
    evs, s = eng.resolve_tick(s, says_calls)
    return eng, s, evs


def test_quick_reply_asked_once():
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="hi")})
    assert eng.quick_reply_asks(s, evs) == ["Blue"]
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="hi"),
                              "Green": call("say", to="Blue", private=True, text="psst")})
    assert eng.quick_reply_asks(s, evs) == ["Blue"]  # two speakers, still one ask
    eng, s, evs = _tick_with({"Red": call("say", text="to the room")})
    assert eng.quick_reply_asks(s, evs) == []  # a room message asks nobody


def test_quick_reply_for_free_message_too():
    eng, s = engine_with(positions=ROOM)
    evs, s = eng.resolve_tick(s, {}, says={"Red": SayCall(to="Blue", text="hi")})
    assert eng.quick_reply_asks(s, evs) == ["Blue"]


def test_quick_reply_never_chains():
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="hi")})
    reply, s2 = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", text="hello back"))
    assert [e.payload["quick"] for e in _said(reply)] == [True] * len(_said(reply)) and reply
    assert eng.quick_reply_asks(s2, [*evs, *reply]) == ["Blue"]  # not Red, and Blue not twice
    assert eng.quick_reply_asks(s2, reply) == []
    # several speakers in one tick: Blue answers Red; nobody else is asked
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="a"),
                              "Green": call("say", to="Blue", text="b")})
    reply, s2 = eng.apply_quick_reply(s, "Blue", SayCall(to="Green", text="c"))
    assert eng.quick_reply_asks(s2, [*evs, *reply]) == ["Blue"]
    # a quick `said` aimed at someone does not wake them (no chain through wake-ups either)
    quick = seq([e.model_copy(update={"visible_to": ("Green",), "actor": None,
                                      "payload": {**e.payload, "to": "Green"}})
                 for e in reply if e.type == "said"][:1])
    assert quick[0].payload["quick"] is True
    from tests.agents.test_schedule import _busy
    eng2, s3 = _busy()
    assert should_decide(s3, "Green", quick, eng2.cfg.rules) is None


def test_no_quick_reply_when_dead_or_hiding():
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="hi")})
    assert eng.quick_reply_asks(s, evs) == ["Blue"]
    s.agents["Blue"].alive = False  # killed later in the same tick
    assert eng.quick_reply_asks(s, evs) == []
    s.agents["Blue"].alive = True
    s.agents["Blue"].hidden = True
    assert eng.quick_reply_asks(s, evs) == []
    s.agents["Blue"].hidden = False
    s.agents["Blue"].chatter_left = 0
    assert eng.quick_reply_asks(s, evs) == []


def test_asked_player_who_walked_away_is_still_asked():
    eng, s = engine_with(positions=ROOM)
    evs, s = eng.resolve_tick(s, {"Red": call("say", to="Blue", text="hi"),
                                  "Blue": call("move", to="Cargo Bay")})
    assert s.agents["Blue"].room != "Bridge"
    assert eng.quick_reply_asks(s, evs) == ["Blue"]
    # Red is no longer in Blue's room: the reply still reaches Red, open or private
    reply, s2 = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", text="wait"))
    said = _said(reply)
    assert said and any("Red" in e.visible_to and e.payload["text"] == "wait" for e in said)
    reply, s3 = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", private=True, text="wait"))
    got = [e for e in _said(reply) if "Red" in e.visible_to]
    assert got and got[0].payload["private"] is True and got[0].visible_to == ("Red",)
    assert s3.agents["Blue"].chatter_left == s.agents["Blue"].chatter_left - 1
    # a dead player cannot be reached
    s.agents["Red"].alive = False
    reply, _ = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", text="wait"))
    assert [e.type for e in reply] == ["action_rejected"]
    s.agents["Red"].alive = True
    # an unknown name is refused too, open or private
    for private in (False, True):
        reply, _ = eng.apply_quick_reply(s, "Blue", SayCall(to="Nobody", private=private, text="x"))
        assert [e.type for e in reply] == ["action_rejected"]


def test_private_quick_reply_to_a_hiding_speaker_is_refused():
    eng, s = engine_with(positions=ROOM)
    evs, s = eng.resolve_tick(s, {"Red": call("say", to="Blue", private=True, text="psst")})
    s.agents["Red"].hidden = True
    reply, _ = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", private=True, text="ok"))
    assert [e.type for e in reply] == ["action_rejected"]


def test_quick_replies_off():
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="hi")}, quick_replies=False)
    assert eng.quick_reply_asks(s, evs) == []


def test_apply_quick_reply_stamp_pool_and_rejections():
    eng, s, evs = _tick_with({"Red": call("say", to="Blue", text="hi")})
    sent_tick = s.tick - 1
    reply, s2 = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", text="yes?"))
    assert {e.tick for e in reply} == {sent_tick} and s2.tick == s.tick
    assert {e.phase for e in reply} == {Phase.FREE_ROAM}
    assert s2.agents["Blue"].chatter_left == 2 and s.agents["Blue"].chatter_left == 3
    assert s2.agents["Blue"].chatter_clock == s.tick
    assert all(e.payload["quick"] for e in _said(reply))
    # an empty pool rejects it
    s.agents["Blue"].chatter_left = 0
    reply, s3 = eng.apply_quick_reply(s, "Blue", SayCall(text="no"))
    assert [e.type for e in reply] == ["action_rejected"]
    assert reply[0].payload["reason"] == "no free messages left"
    # a hiding player cannot reply
    s.agents["Blue"].chatter_left = 3
    s.agents["Blue"].hidden = True
    reply, _ = eng.apply_quick_reply(s, "Blue", SayCall(text="no"))
    assert reply[0].payload["reason"] == "you are hiding"


def test_free_message_only_in_free_roam():
    eng, s = engine_with(positions=ROOM)
    from tip.core.events import Phase as P
    s.phase = P.MEETING
    evs, s2 = eng.resolve_tick(s, {}, says={"Red": SayCall(text="hi")})
    assert not _said(evs) and s2.agents["Red"].chatter_left == 3
    rej = next(e for e in evs if e.type == "action_rejected")
    assert rej.payload["reason"] == "say is not allowed in phase meeting"


def test_fold_reproduces_chatter_state():
    from tip.core.state import fold
    eng, s0 = engine_with(positions=ROOM, chatter_refill_ticks=1)
    start = s0.model_copy(deep=True)
    evs, s = eng.resolve_tick(s0, {"Red": call("say", to="Blue", text="a")},
                              says={"Green": SayCall(text="b"), "Blue": SayCall(text="c")})
    reply, s = eng.apply_quick_reply(s, "Blue", SayCall(to="Red", text="d"))
    evs2, s = eng.resolve_tick(s, {}, says={"Green": SayCall(text="e")})
    log = seq([*evs, *reply, *evs2])
    folded = fold(log, start)
    for a in s.agents:
        assert folded.agents[a].chatter_left == s.agents[a].chatter_left
        assert folded.agents[a].chatter_clock == s.agents[a].chatter_clock
    assert folded.tick == s.tick and folded == s


def test_wants_to_talk_reason():
    from tests.agents.test_schedule import _busy
    eng, s = _busy()
    rules = eng.cfg.rules
    assert should_decide(s, "Orange", [], rules) is None
    assert should_decide(s, "Orange", [], rules, talk_now=True) == "wants_to_talk"
    assert should_decide(s, "Orange", [], rules, salience=["no_intent"], talk_now=True) == "wants_to_talk"
    assert "wants_to_talk" in rules.salience


def test_dark_quick_reply_follows_the_dark_rule():
    eng, s = engine_with(positions=ROOM, roles=only_impostors("Red"), sabotages={"lights": {}})
    # naming a speaker who is still here is rejected, like any named target in the dark
    evs, _ = eng.apply_quick_reply(s, "Blue", SayCall(to="Green", text="hi"))
    assert [e.payload["reason"] for e in evs if e.type == "action_rejected"] == [DARK]
    assert not _said(evs)
    # the speaker walked away: the reply becomes open speech, which is fine in the dark
    s.agents["Green"].room = "Cargo Bay"
    evs, s2 = eng.apply_quick_reply(s, "Blue", SayCall(to="Green", text="hi"))
    assert not [e for e in evs if e.type == "action_rejected"]
    heard = [e for e in _said(evs) if e.actor is None]
    assert {o for e in heard for o in e.visible_to} == {"Red", "Yellow", "Orange"}
    assert {e.payload["from"] for e in heard if "Orange" in e.visible_to} == {"someone"}
    assert all(e.payload["to"] is None and not e.payload["private"] for e in heard)
