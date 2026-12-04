import asyncio
import json

from tests.helpers import engine_with, make_request, only_impostors, start_meeting
from tip.agents.decision import parse_and_validate
from tip.agents.seats import RandomSeat, ScriptedSeat
from tip.core.registry import SEATS, load_plugins
from tip.core.rng import Rng


def test_registered():
    load_plugins()
    assert SEATS.get("scripted") is ScriptedSeat and SEATS.get("random") is RandomSeat


def test_scripted_list_and_callable():
    eng, s = engine_with()
    req = make_request(eng, s, "Red")
    seat = ScriptedSeat(["raw text", {"action": {"type": "wait"}}])
    assert asyncio.run(seat.decide(req)) == "raw text"
    assert json.loads(asyncio.run(seat.decide(req)))["action"]["type"] == "wait"
    assert asyncio.run(seat.decide(req)) == "{}"
    fn = ScriptedSeat(lambda r: {"vote": r.agent_id})
    assert json.loads(asyncio.run(fn.decide(req))) == {"vote": "Red"}


def test_random_seat_only_picks_allowed_when_invalid_rate_zero():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    seat = RandomSeat(Rng(5), invalid_rate=0.0)
    types = set()
    for agent in ("Red", "Yellow"):
        req = make_request(eng, s, agent)
        for _ in range(150):
            raw = asyncio.run(seat.decide(req))
            resp, err = parse_and_validate(raw, req, eng, s)
            assert err is None, (raw, err)
            types.add(resp.action.type)
    assert {"move", "say", "wait", "follow"} <= types


def test_random_seat_meeting_answers_valid():
    eng, s, _ = start_meeting()
    seat = RandomSeat(Rng(9))
    for kind in ("speak", "hand", "reply", "vote"):
        req = make_request(eng, s, "Red", kind=kind, reason=kind)
        for _ in range(40):
            resp, err = parse_and_validate(asyncio.run(seat.decide(req)), req, eng, s)
            assert err is None
            if kind == "vote":
                assert resp.vote is not None and resp.vote != "Red"


def test_random_seat_invalid_rate_and_determinism():
    eng, s = engine_with()
    req = make_request(eng, s, "Red")
    bad = RandomSeat(Rng(3), invalid_rate=1.0)
    for _ in range(30):
        raw = asyncio.run(bad.decide(req))
        assert parse_and_validate(raw, req, eng, s)[0] is None
    a, b = RandomSeat(Rng(4), 0.3), RandomSeat(Rng(4), 0.3)
    assert ([asyncio.run(a.decide(req)) for _ in range(20)]
            == [asyncio.run(b.decide(req)) for _ in range(20)])


def test_random_seat_never_votes_for_dead():
    def kill_white(st):
        st.agents["White"].alive = False

    eng, s, _ = start_meeting(before=kill_white)
    assert "White" not in s.meeting.rotation
    req = make_request(eng, s, "Red", kind="vote", reason="vote")
    seat = RandomSeat(Rng(2))
    for _ in range(100):
        assert json.loads(asyncio.run(seat.decide(req)))["vote"] != "White"


def test_random_seat_adds_a_valid_free_message_about_30_percent_of_the_time():
    eng, s = engine_with()
    req = make_request(eng, s, "Red")
    seat = RandomSeat(Rng(9))
    said = 0
    for _ in range(300):
        raw = asyncio.run(seat.decide(req))
        resp, err = parse_and_validate(raw, req, eng, s)
        assert err is None, (raw, err)
        said += resp.say is not None
        if resp.say is not None:
            assert resp.say.text and (resp.say.to is not None or not resp.say.private)
    assert 60 <= said <= 120  # about 30%


def test_random_seat_free_message_in_the_dark_names_nobody():
    eng, s = engine_with(sabotages={"lights": {}})
    req = make_request(eng, s, "Blue")
    seat = RandomSeat(Rng(2))
    says = []
    for _ in range(100):
        resp, err = parse_and_validate(asyncio.run(seat.decide(req)), req, eng, s)
        assert err is None
        says += [resp.say] if resp.say else []
    assert says and all(x.to is None and not x.private for x in says)


def test_random_seat_answers_quick_replies():
    from tip.perception.observe import ObservedEvent
    from tip.core.events import Phase
    eng, s = engine_with(positions={c: "Bridge" for c in ("Red", "Blue", "Green", "Yellow", "Orange")})
    req = make_request(eng, s, "Blue", kind="quick_reply", reason="spoken_to")
    heard = ObservedEvent(seq=1, tick=0, phase=Phase.FREE_ROAM, type="said", payload={
        "from": "Red", "to": "Blue", "private": False, "text": "hi", "quick": False})
    req = req.model_copy(update={"observation": req.observation.model_copy(
        update={"events": [heard]})})
    seat = RandomSeat(Rng(4))
    replies = []
    for _ in range(100):
        resp, err = parse_and_validate(asyncio.run(seat.decide(req)), req, eng, s)
        assert err is None
        assert resp.action is None  # a bot keeps what it was doing
        replies.append(resp.say)
    answered = [r for r in replies if r is not None]
    assert 20 <= len(answered) <= 80
    assert all(r.to in (None, "Red") for r in answered)
    assert any(r.to == "Red" for r in answered)
