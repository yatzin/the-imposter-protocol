import json

import pytest
from hypothesis import given, settings, strategies as st

from tests.helpers import engine_with, make_request, only_impostors, start_meeting
from tip.agents.decision import DecisionResponse, decision_event, fallback, parse_and_validate
from tip.core.events import Event
from tip.core.state import fold


def _free():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    return eng, s, make_request(eng, s, "Red")


@pytest.mark.parametrize("raw", ["not json", '{"action": 5}', "[]",
                                 '{"action": {"type": "kill", "args": {"target": "Blue"}}}',
                                 '{"speech": "no action here"}'])
def test_bad_outputs_rejected_with_message(raw):
    eng, s, req = _free()
    resp, err = parse_and_validate(raw, req, eng, s)
    assert resp is None and err


def test_valid_free_roam_and_fenced_json():
    eng, s, req = _free()
    raw = '```json\n{"reasoning": "r", "action": {"type": "wait", "args": {"ticks": 2}}}\n```'
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and resp.action.type == "wait" and resp.reasoning == "r"


def test_vote_must_be_alive_or_skip():
    eng, s, _ = start_meeting()
    s.agents["White"].alive = False  # test-only edit: White died
    req = make_request(eng, s, "Red", kind="vote", reason="vote")
    assert parse_and_validate('{"vote": "skip"}', req, eng, s)[1] is None
    assert parse_and_validate('{"vote": "Blue"}', req, eng, s)[1] is None
    for bad in ('{"vote": "White"}', '{"vote": "Nobody"}', "{}"):  # dead, unknown, missing
        resp, err = parse_and_validate(bad, req, eng, s)
        assert resp is None and err


def test_speech_kinds_ignore_action_and_accept_pass():
    eng, s, _ = start_meeting()
    for kind in ("speak", "hand", "reply"):
        req = make_request(eng, s, "Red", kind=kind, reason=kind)
        assert parse_and_validate("{}", req, eng, s)[1] is None
        raw = '{"speech": "hi", "action": {"type": "kill", "args": {}}}'
        resp, err = parse_and_validate(raw, req, eng, s)
        assert err is None and resp.speech == "hi"


def test_fallbacks():
    assert fallback("free_roam").action.type == "wait"
    assert fallback("vote").vote == "skip"
    assert fallback("speak").speech == ""


def test_decision_event_reducer_and_privacy():
    eng, s, req = _free()
    resp = DecisionResponse(reasoning="secret", beliefs={"Blue": {"suspicion": 80, "note": "odd"}})
    ne = decision_event(req, "raw", resp, retries=1, used_fallback=False)
    assert ne.visible_to == () and not ne.public and ne.actor == "Red"
    assert ne.payload["request"]["observation"]["agent_id"] == "Red"
    assert ne.payload["parsed"]["reasoning"] == "secret" and "error" not in ne.payload
    ev = Event(seq=1, **{**ne.model_dump(), "tick": 4})
    s3 = fold([ev], s)
    assert s3.agents["Red"].last_decision_tick == 4
    assert s3.beliefs["Red"]["Blue"].suspicion == 80
    assert fold([ev, ev], s).beliefs == s3.beliefs  # deterministic / idempotent
    json.dumps(ne.payload)  # JSON-serializable
    failed = decision_event(req, "x", None, 1, True, error="bad")
    assert failed.payload["parsed"] is None and failed.payload["error"] == "bad"


@pytest.mark.parametrize("raw", [
    '{"action": {"type": "wait", "args": {"ticks": ' + "9" * 5000 + "}}}",
    "9" * 5000,
    "[" * 100000,
    '{"a":' * 5000,
    "[1, 2]",
    '{"action": null}',
    "x" * 20_001,
])
def test_hostile_input_never_raises(raw):
    eng, s, req = _free()
    resp, err = parse_and_validate(raw, req, eng, s)
    assert resp is None and err


def test_raising_plugin_validator_is_caught(monkeypatch):
    eng, s, req = _free()

    def boom(*a, **k):
        raise RuntimeError("plug-in bug")

    monkeypatch.setattr(eng.actions["wait"], "validate", boom)
    resp, err = parse_and_validate('{"action": {"type": "wait", "args": {"ticks": 1}}}', req, eng, s)
    assert resp is None and err == "invalid response: RuntimeError"


def test_beliefs_unknown_keys_dropped_and_note_capped():
    eng, s, req = _free()
    raw = json.dumps({"action": {"type": "wait", "args": {"ticks": 1}},
                      "beliefs": {"Blue": {"note": "n" * 5000}, "Nobody": {"note": "x"}}})
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None
    assert list(resp.beliefs) == ["Blue"] and len(resp.beliefs["Blue"].note) == 200


WAIT = {"type": "wait", "args": {"ticks": 1}}


def test_bad_optional_fields_never_cost_the_legal_action():
    eng, s, req = _free()
    raw = json.dumps({"action": WAIT, "reasoning": {"why": 1}, "plan": 42,
                      "beliefs": {"Blue": {"suspicion": 250, "trust": "high", "mood": "x"},
                                  "Green": {"suspicion": -3.6, "trust": 49.6, "note": None},
                                  "Cyan": "sus", "Nobody": {"suspicion": 1},
                                  "Orange": {"suspicion": True}}})
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and resp.action.type == "wait"
    assert resp.reasoning == '{"why": 1}' and resp.plan == "42"
    assert resp.beliefs["Blue"].suspicion == 100 and resp.beliefs["Blue"].trust is None
    assert resp.beliefs["Green"].suspicion == 0 and resp.beliefs["Green"].trust == 50
    assert resp.beliefs["Orange"].suspicion is None
    assert set(resp.beliefs) == {"Blue", "Green", "Orange"}
    ne = decision_event(req, raw, resp, retries=0, used_fallback=False)
    warnings = ne.payload["warnings"]
    for needle in ("reasoning", "plan", "beliefs.Blue.suspicion", "beliefs.Blue.trust",
                   "beliefs.Blue.mood", "beliefs.Cyan", "beliefs.Nobody", "beliefs.Orange.suspicion"):
        assert any(w.startswith(needle) for w in warnings), (needle, warnings)


def test_long_text_truncated_and_beliefs_not_object_dropped():
    eng, s, req = _free()
    raw = json.dumps({"action": WAIT, "reasoning": "r" * 5000, "plan": "p" * 2000, "beliefs": [1]})
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and len(resp.reasoning) == 4000 and len(resp.plan) == 1000
    assert resp.beliefs == {}
    clean, err = parse_and_validate(json.dumps({"action": WAIT, "reasoning": None}), req, eng, s)
    assert err is None and clean.reasoning == ""
    assert "warnings" not in decision_event(req, "x", clean, 0, False).payload


def test_action_and_vote_stay_strict():
    eng, s, req = _free()
    resp, err = parse_and_validate(json.dumps({"action": {"type": "fly"}, "beliefs": {}}), req, eng, s)
    assert resp is None and err


def test_decision_event_raw_truncated():
    eng, s, req = _free()
    ne = decision_event(req, "x" * 30_000, None, 1, True, error="response too long")
    assert len(ne.payload["raw"]) == 20_000


def _speak():
    eng, s, _ = start_meeting()
    return eng, s, make_request(eng, s, "Red", kind="speak", reason="speak")


def _warned(resp, needle):
    assert any(w.startswith(needle) for w in resp._warnings), (needle, resp._warnings)


def test_json_after_prose():
    eng, s, req = _free()
    raw = 'Sure! {"action": {"type": "wait", "args": {"ticks": 1}}} hope that helps'
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and resp.action.type == "wait"
    _warned(resp, "json")


def test_json_braces_inside_strings():
    eng, s, req = _free()
    raw = 'x {"reasoning": "a } b", "action": {"type":"wait","args":{"ticks":1}}}'
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and resp.reasoning == "a } b"


@pytest.mark.parametrize("raw", ["no braces", 'x {"a": 1', 'x {"a": }', "x " + '{"a":' * 3000, "x " + '{"a":' * 3000 + "}" * 3000])
def test_unextractable_keeps_not_valid_json_error(raw):
    eng, s, req = _free()
    resp, err = parse_and_validate(raw, req, eng, s)
    assert resp is None and err.startswith("not valid JSON")


def test_raise_hand_true():
    eng, s, req = _speak()
    resp, err = parse_and_validate('{"speech": "hi", "raise_hand": true}', req, eng, s)
    assert err is None and resp.raise_hand == {}
    _warned(resp, "raise_hand")


def test_raise_hand_string_false_null_object_other():
    eng, s, req = _speak()
    resp, err = parse_and_validate('{"speech": "hi", "raise_hand": "I object"}', req, eng, s)
    assert err is None and resp.raise_hand == {"reason": "I object"}
    for val in ("false", "null"):
        resp, err = parse_and_validate('{"raise_hand": %s}' % val, req, eng, s)
        assert err is None and resp.raise_hand is None
    resp, err = parse_and_validate('{"raise_hand": {"target": "Blue", "reason": "r"}}', req, eng, s)
    assert resp.raise_hand == {"target": "Blue", "reason": "r"}
    resp, err = parse_and_validate('{"raise_hand": {"target": "Mauve", "reason": "r"}}', req, eng, s)
    assert err is None and resp.raise_hand == {"reason": "r"}
    _warned(resp, "raise_hand.target")
    resp, err = parse_and_validate('{"raise_hand": [1]}', req, eng, s)
    assert err is None and resp.raise_hand is None
    _warned(resp, "raise_hand")


def test_speech_number_coerced():
    eng, s, req = _speak()
    resp, err = parse_and_validate('{"speech": 42}', req, eng, s)
    assert err is None and resp.speech == "42"
    _warned(resp, "speech")
    resp, err = parse_and_validate('{"speech": null}', req, eng, s)
    assert err is None and resp.speech is None and resp._warnings == []


def test_vote_case_insensitive():
    eng, s, _ = start_meeting()
    req = make_request(eng, s, "Red", kind="vote", reason="vote")
    resp, err = parse_and_validate('{"vote": "blue"}', req, eng, s)
    assert err is None and resp.vote == "Blue"
    _warned(resp, "vote")
    for word in ("No One", "none", "  SKIP ", "Skip"):
        resp, err = parse_and_validate(json.dumps({"vote": word}), req, eng, s)
        assert err is None and resp.vote == "skip", word
    for bad in ('{"vote": "Blu"}', '{"vote": 5}'):
        assert parse_and_validate(bad, req, eng, s)[0] is None


def test_address_unknown_dropped_and_case_matched():
    eng, s, req = _speak()
    resp, err = parse_and_validate('{"speech": "hi", "address": "Mauve"}', req, eng, s)
    assert err is None and resp.address is None
    _warned(resp, "address")
    resp, err = parse_and_validate('{"speech": "hi", "address": "blue"}', req, eng, s)
    assert resp.address == "Blue"
    resp, err = parse_and_validate('{"speech": "hi", "address": 7}', req, eng, s)
    assert err is None and resp.address is None
    _warned(resp, "address")


@settings(max_examples=200, deadline=None)
@given(st.lists(st.sampled_from(['{', '}', '"', chr(92), ':', ',', 'a', ' ', 'Sure! ', '"action"',
                                 '{"vote": "blue"}', '[', ']', '\n']), max_size=60).map("".join))
def test_never_raises_fuzz(raw):
    eng, s, req = _free()
    resp, err = parse_and_validate(raw, req, eng, s)
    assert (resp is None) != (err is None)


def test_vote_and_address_ignore_surrounding_whitespace():
    from tests.helpers import start_meeting, make_request
    from tip.agents.decision import parse_and_validate
    eng, s, _ = start_meeting()
    req = make_request(eng, s, "Red", kind="vote", reason="meeting_vote")
    parsed, error = parse_and_validate('{"vote": " Blue "}', req, eng, s)
    assert error is None and parsed.vote == "Blue"
    req = make_request(eng, s, "Red", kind="speak", reason="meeting_speak")
    parsed, error = parse_and_validate('{"speech": "hi", "address": "  blue "}', req, eng, s)
    assert error is None and parsed.address == "Blue"


def _name_req(needs):
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    req = make_request(eng, s, "Red", kind="name", reason="naming")
    return eng, s, req.model_copy(update={"needs": needs})


def test_name_needs_backstory():
    eng, s, req = _name_req(["backstory"])
    resp, err = parse_and_validate('{"name": "Vela"}', req, eng, s)
    assert resp is None and "backstory" in err
    resp, err = parse_and_validate('{"name": "Vela", "backstory": "  "}', req, eng, s)
    assert resp is None and "backstory" in err
    resp, err = parse_and_validate('{"name": "Vela", "backstory": "A pilot."}', req, eng, s)
    assert err is None and resp.backstory == "A pilot."


def test_name_needs_secret_for_impostor():
    eng, s, req = _name_req(["backstory", "secret"])
    resp, err = parse_and_validate('{"name": "Vela", "backstory": "A pilot."}', req, eng, s)
    assert resp is None and "secret" in err
    resp, err = parse_and_validate(
        '{"name": "Vela", "backstory": "A pilot.", "secret": "Owes a debt."}', req, eng, s)
    assert err is None and resp.secret == "Owes a debt."


def test_name_without_needs_unchanged():
    eng, s, req = _name_req([])
    resp, err = parse_and_validate('{"name": "Vela", "backstory": "x", "secret": "y"}', req, eng, s)
    assert err is None and resp.backstory is None and resp.secret is None  # not needed: dropped


def test_crew_secret_dropped_when_only_backstory_needed():
    eng, s, req = _name_req(["backstory"])
    resp, err = parse_and_validate('{"name": "Vela", "backstory": "x", "secret": "y"}', req, eng, s)
    assert err is None and resp.backstory == "x" and resp.secret is None


def test_non_text_backstory_coerced():
    eng, s, req = _name_req(["backstory"])
    resp, err = parse_and_validate('{"name": "Vela", "backstory": {"a": 1}}', req, eng, s)
    assert err is None and resp.backstory == '{"a": 1}'
    assert any("backstory" in w for w in resp._warnings)


def test_introduce_kind():
    eng, s, _ = _free()
    req = make_request(eng, s, "Red", kind="introduce", reason="introductions")
    resp, err = parse_and_validate('{"speech": "Hello"}', req, eng, s)
    assert err is None and resp.speech == "Hello"
    resp, err = parse_and_validate("{}", req, eng, s)
    assert err is None and not resp.speech
    assert fallback("introduce").speech == ""


def test_decision_response_say_parsed():
    eng, s, req = _free()
    raw = ('{"action": {"type": "wait", "args": {"ticks": 1}}, '
           '"say": {"to": "blue", "private": true, "text": "hello"}}')
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and resp.say.to == "Blue" and resp.say.private and resp.say.text == "hello"
    # a bad say is dropped with a warning; the action is still used
    for bad in ('"hello"', '{"text": 5}', '{"to": "Blue"}', '{"text": "  "}',
                '{"text": "x", "extra": 1}'):
        resp, err = parse_and_validate(
            '{"action": {"type": "wait", "args": {"ticks": 1}}, "say": %s}' % bad, req, eng, s)
        assert err is None and resp.say is None and resp.action.type == "wait", bad
        assert any(w.startswith("say") for w in resp._warnings), bad
    event = decision_event(req, raw, resp, 0, False)
    assert "say" not in event.payload["parsed"]


def test_free_roam_say_only_keeps_running_action():
    from tip.rules.context import Intent
    eng, s, req = _free()
    raw = '{"say": {"text": "hi"}}'
    assert parse_and_validate(raw, req, eng, s)[1] == "free roam needs an `action`"
    s.agents["Red"].intent = Intent(action="wait", args={"ticks": 5}, ticks_left=5)
    resp, err = parse_and_validate(raw, req, eng, s)
    assert err is None and resp.action is None and resp.say.text == "hi"


def test_quick_reply_answers():
    eng, s, _ = _free()
    req = make_request(eng, s, "Red", kind="quick_reply", reason="spoken_to")
    resp, err = parse_and_validate("{}", req, eng, s)
    assert err is None and resp.say is None and resp.action is None
    resp, err = parse_and_validate(
        '{"say": {"text": "ok"}, "action": {"type": "wait", "args": {"ticks": 2}}}', req, eng, s)
    assert err is None and resp.say.text == "ok" and resp.action.type == "wait"
    assert parse_and_validate('{"action": {"type": "nope", "args": {}}}', req, eng, s)[1]
    assert fallback("quick_reply") == DecisionResponse()
    # a say in a meeting answer is not used
    eng, s, _ = start_meeting()
    mreq = make_request(eng, s, "Red", kind="speak", reason="meeting_speak")
    resp, _ = parse_and_validate('{"speech": "x", "say": {"text": "y"}}', mreq, eng, s)
    assert resp.say is None
