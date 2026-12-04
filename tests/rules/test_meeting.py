from collections import Counter

from tests.helpers import call, drive_meeting, engine_with, only_impostors, start_meeting
from tip.core.events import Phase
from tip.rules.engine import Turn


def _types(evs):
    return [e.type for e in evs]


def talk_then_skip(turn, s):
    return {"vote": "skip"} if turn.kind == "vote" else {"speech": f"{turn.agent_id} talks"}


def vote_for(target):
    def respond(turn, s):
        return {"vote": target} if turn.kind == "vote" else {}
    return respond


def test_meeting_start_sets_rotation_budgets_hands():
    def before(s):
        s.agents["Blue"].budget_multiplier = 0.1       # round(0.3) = 0 -> at least 1
        s.agents["Green"].budget_multiplier = 2.0
        s.agents["Cyan"].hand_raise_limit = 5          # seat-level override
    eng, s, evs = start_meeting(before=before, message_budget=3, hand_raise_limit=2)
    m = s.meeting
    alive = s.alive_ids()
    assert sorted(m.rotation) == sorted(alive) and len(m.rotation) == 8
    assert m.budgets["Blue"] == 1 and m.budgets["Green"] == 6 and m.budgets["Red"] == 3
    assert m.hands_left["Cyan"] == 5 and m.hands_left["Red"] == 2
    started = next(e for e in evs if e.type == "meeting_started")
    assert {"caller", "reason", "body", "alive"} <= set(started.payload)
    assert eng.next_turn(s) == Turn(agent_id=m.rotation[0], kind="speak")


def test_rotation_budget_and_rounds():
    eng, s, _ = start_meeting(meeting_rounds=3, message_budget=3)
    rotation = list(s.meeting.rotation)
    turns, evs, s = drive_meeting(eng, s, talk_then_skip)
    speaks = [t.agent_id for t in turns if t.kind == "speak"]
    assert speaks == rotation * 3                       # rotation order, 3 full passes
    said = Counter(e.payload["who"] for e in evs if e.type == "meeting_speech")
    assert all(n == 3 for n in said.values()) and len(said) == 8
    votes = [t for t in turns if t.kind == "vote"]
    assert [t.agent_id for t in votes] == rotation      # then one vote per alive agent
    assert turns.index(votes[0]) == len(speaks)


def test_rounds_stop_when_budget_runs_out():
    eng, s, _ = start_meeting(meeting_rounds=3, message_budget=1)
    rotation = list(s.meeting.rotation)
    turns, _, _ = drive_meeting(eng, s, talk_then_skip)
    assert [t.agent_id for t in turns if t.kind == "speak"] == rotation
    # passing (empty speech) uses no budget: everybody keeps getting turns for all rounds
    eng, s, _ = start_meeting(meeting_rounds=2, message_budget=1)
    turns, evs, s2 = drive_meeting(eng, s, lambda t, st: {"vote": "skip"} if t.kind == "vote" else {})
    assert len([t for t in turns if t.kind == "speak"]) == 16
    assert "meeting_speech" not in _types(evs)


def test_long_speech_kept_whole_and_transcript():
    # The speech limit is only asked for in the prompt; a longer speech is never cut.
    eng, s, _ = start_meeting()
    turn = eng.next_turn(s)
    evs, s2 = eng.apply_meeting_response(s, turn, speech="x" * 900)
    speech = next(e for e in evs if e.type == "meeting_speech")
    assert speech.public and len(speech.payload["text"]) == 900
    assert s2.meeting.transcript[-1]["who"] == turn.agent_id
    assert s2.meeting.budgets[turn.agent_id] == s.meeting.budgets[turn.agent_id] - 1
    assert s.meeting.transcript == [] and s.meeting.cursor == 0      # caller state untouched


def test_address_grants_one_reply():
    eng, s, _ = start_meeting(reply_cap=1)
    a, b, c = s.meeting.rotation[:3]
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech="you?", address=b)
    assert next(e for e in evs if e.type == "meeting_speech").payload["address"] == b
    assert eng.next_turn(s) == Turn(agent_id=b, kind="reply")
    before = s.meeting.budgets[b]
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=b, kind="reply"), speech="not me")
    assert s.meeting.budgets[b] == before                # a reply costs no budget
    assert eng.next_turn(s) == Turn(agent_id=b, kind="speak")
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=b, kind="speak"), speech="ok")
    # second address to b in the same meeting: over reply_cap, no reply turn
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=c, kind="speak"), speech="b?", address=b)
    assert "address" not in next(e for e in evs if e.type == "meeting_speech").payload
    assert eng.next_turn(s).kind == "speak" and eng.next_turn(s).agent_id != b


def test_invalid_address_ignored():
    eng, s, _ = start_meeting(bodies={"Green": "Bridge"})
    a = s.meeting.rotation[0]
    for target in (a, "Green", "Nobody"):                # self, dead, unknown
        evs, s2 = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech="hm",
                                             address=target)
        assert s2.meeting.pending_reply is None
        assert eng.next_turn(s2).kind == "speak"


def test_hand_queue_respects_limit():
    eng, s, _ = start_meeting(hand_raise_limit=1)
    a, b = s.meeting.rotation[:2]
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech="hi",
                                        address=b, raise_hand={})
    assert [e.payload for e in evs if e.type == "hand_raised"] == [{"who": a}]
    assert s.meeting.hand_queue == [a] and s.meeting.hands_left[a] == 0
    assert eng.next_turn(s) == Turn(agent_id=b, kind="reply")     # reply before hands
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=b, kind="reply"), speech="hm",
                                        raise_hand={})
    assert s.meeting.hand_queue == [a, b]
    assert eng.next_turn(s) == Turn(agent_id=a, kind="hand")
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=a, kind="hand"), speech="more",
                                        raise_hand={})
    assert "hand_raised" not in _types(evs)                      # no hands left
    assert s.meeting.hand_queue == [b]
    assert eng.next_turn(s) == Turn(agent_id=b, kind="hand")


def test_hand_not_raised_twice_while_queued():
    eng, s, _ = start_meeting(hand_raise_limit=3, reply_cap=2)
    a, b = s.meeting.rotation[:2]
    _, s = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech="b?", address=b,
                                      raise_hand={})
    _, s = eng.apply_meeting_response(s, Turn(agent_id=b, kind="reply"), speech="a?", address=a)
    assert eng.next_turn(s) == Turn(agent_id=a, kind="reply")
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=a, kind="reply"), speech="x",
                                        raise_hand={})
    assert "hand_raised" not in _types(evs)                      # already queued
    assert s.meeting.hand_queue == [a] and s.meeting.hands_left[a] == 2


def test_wrong_turn_ignored():
    eng, s, _ = start_meeting()
    other = s.meeting.rotation[1]
    evs, s2 = eng.apply_meeting_response(s, Turn(agent_id=other, kind="speak"), speech="me first")
    assert evs == [] and s2 == s


def test_everyone_skips_no_ejection():
    eng, s, _ = start_meeting(kill_cooldown=8)
    turns, evs, s = drive_meeting(eng, s, vote_for("skip"))
    casts = [e for e in evs if e.type == "vote_cast"]
    assert len(casts) == 8 and all(not e.public and e.visible_to == () for e in casts)
    types = _types(evs)
    assert types.index("votes_revealed") > types.index("vote_cast")
    revealed = next(e for e in evs if e.type == "votes_revealed")
    assert revealed.public and set(revealed.payload["votes"].values()) == {"skip"}
    assert next(e for e in evs if e.type == "no_ejection").payload == {"reason": "skip"}
    assert s.phase == Phase.FREE_ROAM and s.meeting is None and s.outcome is None
    assert all(a.kill_ready_tick == s.tick + 8 for a in s.agents.values() if a.alive)
    assert "match_ended" not in types


def test_votes_hidden_until_last():
    eng, s, _ = start_meeting(meeting_rounds=0)
    first = eng.next_turn(s)
    assert first.kind == "vote"
    evs, s = eng.apply_meeting_response(s, first, vote="Blue")
    assert [e.type for e in evs] == ["vote_cast"]
    assert s.meeting.votes == {first.agent_id: "Blue"}


def test_invalid_vote_is_skip():
    eng, s, _ = start_meeting(meeting_rounds=0, bodies={"Green": "Bridge"})
    turn = eng.next_turn(s)
    for bad in ("Green", "Nobody", None):
        evs, s2 = eng.apply_meeting_response(s, turn, vote=bad)
        assert s2.meeting.votes[turn.agent_id] == "skip"


def test_tie_no_ejection():
    # 4 alive (Red, Blue, Yellow, Orange; Yellow the only impostor): 2 vs 2 split
    eng, s, _ = start_meeting(roles=only_impostors("Yellow"),
                              bodies={"Green": "Bridge", "Purple": "Bridge", "Cyan": "Bridge",
                                      "White": "Bridge"})
    assert sorted(s.alive_ids()) == ["Blue", "Orange", "Red", "Yellow"]
    split = {"Red": "Yellow", "Blue": "Yellow", "Orange": "Red", "Yellow": "Red"}
    _, evs, s = drive_meeting(eng, s, lambda t, st: {"vote": split[t.agent_id]}
                              if t.kind == "vote" else {})
    assert next(e for e in evs if e.type == "no_ejection").payload == {"reason": "tie"}
    assert "ejected" not in _types(evs) and s.phase == Phase.FREE_ROAM


def test_ejection_reveal_flag():
    eng, s, _ = start_meeting()
    _, evs, s = drive_meeting(eng, s, vote_for("Blue"))
    ejected = next(e for e in evs if e.type == "ejected")
    assert ejected.public and ejected.payload == {"who": "Blue"}
    assert not s.agents["Blue"].alive and "Blue" not in s.bodies
    assert s.death_ticks["Blue"] == ejected.tick
    eng, s, _ = start_meeting(reveal_role_on_eject=True)
    _, evs, s = drive_meeting(eng, s, vote_for("Blue"))
    assert next(e for e in evs if e.type == "ejected").payload == {"who": "Blue", "role": "crew"}


def test_meeting_clears_bodies_and_sabotage():
    def before(s):
        s.agents["Blue"].room = "Bridge"
        s.pending_buddy["Green"] = "Blue"
    eng, s, evs = start_meeting(bodies={"White": "Bridge"}, before=before)
    assert s.bodies == {} and s.pending_buddy == {} and s.sabotages == {}
    assert all(a.room == "Mess Hall" for a in s.agents.values() if a.alive)
    assert s.death_ticks["White"] == 0                  # windows survive the body
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"), sabotages={"lights": {}},
                         doors_locked={"Cargo Bay": 5}, bodies={"White": "Mess Hall"})
    _, s = eng.resolve_tick(s, {"Red": call("report")})
    assert s.sabotages == {} and s.doors_locked == {} and s.bodies == {}


def test_seat_hand_override_zero_means_no_hands():
    def before(s):
        s.agents["Blue"].hand_raise_limit = 0
    eng, s, _ = start_meeting(before=before, hand_raise_limit=2)
    assert s.meeting.hands_left["Blue"] == 0 and s.meeting.hands_left["Red"] == 2
    while (turn := eng.next_turn(s)).agent_id != "Blue":
        _, s = eng.apply_meeting_response(s, turn)
    evs, s = eng.apply_meeting_response(s, turn, speech="hi", raise_hand={})
    assert "hand_raised" not in _types(evs) and s.meeting.hand_queue == []


def test_phase_is_voting_during_votes():
    eng, s, _ = start_meeting(meeting_rounds=1, message_budget=1)
    assert s.phase == Phase.MEETING
    seen = []

    def respond(turn, st):
        seen.append((turn.kind, st.phase))
        return {"vote": "skip"} if turn.kind == "vote" else {"speech": "hi"}
    _, evs, s = drive_meeting(eng, s, respond)
    assert {p for k, p in seen if k == "speak"} == {Phase.MEETING}
    assert {p for k, p in seen if k == "vote"} == {Phase.VOTING}
    phases = [e.payload["phase"] for e in evs if e.type == "phase_changed"]
    assert phases == ["voting", "free_roam"]
    # no discussion at all: the meeting goes straight to voting
    eng, s, evs = start_meeting(meeting_rounds=0)
    assert [e.payload["phase"] for e in evs if e.type == "phase_changed"] == ["meeting", "voting"]
    assert s.phase == Phase.VOTING and eng.next_turn(s).kind == "vote"


def test_non_str_inputs_are_ignored():
    eng, s, _ = start_meeting(meeting_rounds=1)
    a, b = s.meeting.rotation[:2]
    evs, s2 = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech=123)
    assert "meeting_speech" not in _types(evs) and s2.meeting.budgets[a] == s.meeting.budgets[a]
    evs, s2 = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech="hi",
                                         address=["Blue"])
    assert "address" not in next(e for e in evs if e.type == "meeting_speech").payload
    assert s2.meeting.pending_reply is None
    eng, s, _ = start_meeting(meeting_rounds=0)
    turn = eng.next_turn(s)
    for bad in (7, {"who": "Blue"}, ["Blue"]):
        _, s2 = eng.apply_meeting_response(s, turn, vote=bad)
        assert s2.meeting.votes[turn.agent_id] == "skip"


def test_fold_reproduces_full_meeting():
    from tests.helpers import DATA_DIR, make_config, seq
    from tip.core.registry import load_plugins
    from tip.core.rng import Rng
    from tip.core.state import fold
    from tip.rules.engine import Engine
    from tip.core.stores import resolve_map_path
    from tip.world.map import load_map

    load_plugins()
    cfg = make_config(3)
    eng = Engine(cfg, load_map(resolve_map_path(cfg.map, DATA_DIR)), Rng(cfg.seed))
    events = eng.setup()
    s = fold(seq(events))
    evs, s = eng.resolve_tick(s, {"Red": call("emergency_meeting")})
    events += evs
    assert s.phase == Phase.MEETING
    target = next(a.id for a in s.agents.values() if a.role == "crew" and a.id != "Red")
    first, second = s.meeting.rotation[:2]

    def respond(turn, st):
        if turn.kind == "vote":
            return {"vote": target}
        if turn.agent_id == first and turn.kind == "speak" and st.meeting.round == 0:
            return {"speech": "who was where?", "address": second, "raise_hand": {}}
        return {"speech": f"{turn.agent_id} here"}
    turns, evs, s = drive_meeting(eng, s, respond)
    events += evs
    kinds = {t.kind for t in turns}
    assert kinds == {"speak", "reply", "hand", "vote"}
    assert "ejected" in _types(evs) and s.phase == Phase.FREE_ROAM and s.outcome is None
    evs, s = eng.resolve_tick(s, {})
    events += evs
    assert fold(seq(events)) == s


def test_no_hand_turn_without_budget():
    """An agent whose budget is spent cannot queue a hand (its hand turn could say nothing)."""
    eng, s, _ = start_meeting(message_budget=1, hand_raise_limit=2)
    a = s.meeting.rotation[0]
    evs, s = eng.apply_meeting_response(s, Turn(agent_id=a, kind="speak"), speech="last word",
                                        raise_hand={})
    assert s.meeting.budgets[a] == 0
    assert "hand_raised" not in _types(evs) and s.meeting.hand_queue == []
    assert s.meeting.hands_left[a] == 2
    assert eng.next_turn(s) != Turn(agent_id=a, kind="hand")


def test_meeting_allowances_are_world_only():
    def before(s):
        s.agents["Green"].budget_multiplier = 2.0
    eng, s, evs = start_meeting(before=before, message_budget=3)
    for e in evs:
        if e.public or e.visible_to:
            assert not {"budgets", "hands_left"} & set(e.payload), e
    assert s.meeting.budgets["Green"] == 6 and s.meeting.hands_left["Red"] == 2
    from tests.helpers import seq
    from tip.core.state import fold
    assert fold(seq(evs), s.model_copy(update={"meeting": None})).meeting.budgets == s.meeting.budgets


# -- vote powers: Double Vote, Emergency Veto, showing proof --

def _plan(votes, powers=None, **speak):
    """Respond function: everybody votes for themselves unless `votes` says otherwise."""
    powers = powers or {}

    def respond(turn, s):
        if turn.kind == "vote":
            out = {"vote": votes.get(turn.agent_id, turn.agent_id)}
            if turn.agent_id in powers:
                out["vote_power"] = powers[turn.agent_id]
            return out
        return speak.get(turn.agent_id, {})
    return respond


def _with(*pairs):
    def before(s):
        for agent, power in pairs:
            s.agents[agent].powers.append(power)
    return before


def test_double_vote_counts_twice_unnamed():
    # Blue 1 (own) + Red doubled 2 = 3; Cyan 2: without the double it would be a tie
    plan = {"Red": "Blue", "Green": "Cyan"}
    eng, s, _ = start_meeting(before=_with(("Red", "double_vote")))
    _, evs, s = drive_meeting(eng, s, _plan(plan, {"Red": "double_vote"}))
    assert not s.agents["Blue"].alive
    rev = next(e for e in evs if e.type == "votes_revealed")
    assert rev.public and rev.payload["doubled"] is True and "Red" not in str(
        {k: v for k, v in rev.payload.items() if k != "votes"})
    assert "double_vote" not in s.agents["Red"].powers
    eng, s, _ = start_meeting(before=_with(("Red", "double_vote")))
    _, evs, s = drive_meeting(eng, s, _plan(plan))  # no power: a tie
    assert s.agents["Blue"].alive
    assert "doubled" not in next(e for e in evs if e.type == "votes_revealed").payload
    assert "double_vote" in s.agents["Red"].powers


def test_vote_power_ignored_for_a_non_holder():
    eng, s, _ = start_meeting()
    _, evs, s = drive_meeting(eng, s, _plan({"Red": "Blue", "Green": "Cyan"},
                                            {"Red": "double_vote", "Blue": "emergency_veto"}))
    assert s.agents["Blue"].alive  # tie: the vote counted once
    assert "power_used" not in _types(evs)
    assert "doubled" not in next(e for e in evs if e.type == "votes_revealed").payload


def test_vote_power_ignored_outside_a_vote_turn():
    eng, s, _ = start_meeting()
    turn = eng.next_turn(s)
    assert turn.kind == "speak"
    s.agents[turn.agent_id].powers.append("double_vote")
    evs, s = eng.apply_meeting_response(s, turn, speech="hi", vote_power="double_vote")
    assert "double_vote" in s.agents[turn.agent_id].powers
    assert "power_used" not in _types(evs) and "vote_power" not in _types(evs)


def test_veto_cancels_ejection_public():
    eng, s, _ = start_meeting(before=_with(("Red", "emergency_veto")))
    votes = {a: "Blue" for a in s.alive_ids()}
    _, evs, s = drive_meeting(eng, s, _plan(votes, {"Red": "emergency_veto"}))
    assert s.agents["Blue"].alive
    vetoed = next(e for e in evs if e.type == "vote_vetoed")
    assert vetoed.public and vetoed.payload == {"who": "Red"}
    assert "ejected" not in _types(evs) and "emergency_veto" not in s.agents["Red"].powers
    assert s.phase == Phase.FREE_ROAM


def test_veto_kept_on_skip_or_tie():
    skip = {a: "skip" for a in ("Red", "Blue", "Green", "Cyan", "Yellow", "Orange", "Purple", "Pink")}
    tie = {a: "skip" for a in skip} | {"Red": "Blue", "Blue": "Red"}  # 1 vs 1 vs skips...
    for votes in (skip, tie):
        eng, s, _ = start_meeting(before=_with(("Red", "emergency_veto")))
        # everybody abstains but the plan; a tie: Blue 1, Red 1 and skip must not lead
        votes = {a: votes.get(a, "skip") for a in s.alive_ids()}
        if votes is not skip and list(votes.values()).count("skip") >= 2:
            votes = {a: "skip" for a in s.alive_ids()}
            votes.update({"Red": "Blue", "Blue": "Red", "Green": "Blue", "Cyan": "Red"})
            # Blue 2, Red 2, skip 4 -> skip leads; fine: still no ejection
        _, evs, s = drive_meeting(eng, s, _plan(votes, {"Red": "emergency_veto"}))
        assert "emergency_veto" in s.agents["Red"].powers
        assert "vote_vetoed" not in _types(evs) and "power_used" not in _types(evs)
        assert "ejected" not in _types(evs)
    # a true tie between two players
    eng, s, _ = start_meeting(before=_with(("Red", "emergency_veto")))
    ids = s.alive_ids()
    votes = {a: ("Blue" if i % 2 else "Green") for i, a in enumerate(ids)}
    assert list(votes.values()).count("Blue") == list(votes.values()).count("Green")
    _, evs, s = drive_meeting(eng, s, _plan(votes, {"Red": "emergency_veto"}))
    assert next(e for e in evs if e.type == "no_ejection").payload == {"reason": "tie"}
    assert "emergency_veto" in s.agents["Red"].powers and "vote_vetoed" not in _types(evs)


def test_proof_shown_in_meeting():
    def before(s):
        s.effects["proof"] = {"Red": {"id": "p", "tick": 3, "room": "Bridge", "with": ["Blue"],
                                      "shown": False}}
    eng, s, _ = start_meeting(before=before)
    first = eng.next_turn(s).agent_id
    s.effects["proof"][first] = {"id": "p", "tick": 3, "room": "Bridge", "with": ["Blue"],
                                 "shown": False}
    turn = eng.next_turn(s)
    evs, s = eng.apply_meeting_response(s, turn, speech="look", show_proof=True)
    shown = next(e for e in evs if e.type == "proof_shown")
    assert shown.public and shown.payload["who"] == first and shown.payload["with"] == ["Blue"]
    assert s.effects["proof"][first]["shown"] is True
    nxt = eng.next_turn(s)
    s.effects["proof"][nxt.agent_id] = {"id": "q", "tick": 1, "room": "Bridge", "with": [],
                                        "shown": True}
    evs, s = eng.apply_meeting_response(s, nxt, speech="again", show_proof=True)
    assert "proof_shown" not in _types(evs)  # already shown: nothing
    third = eng.next_turn(s)
    evs, s = eng.apply_meeting_response(s, third, speech="none", show_proof=True)
    assert "proof_shown" not in _types(evs)  # no record at all


def test_decision_ignores_a_bad_vote_power_with_a_warning():
    from tests.helpers import make_request
    from tip.agents.decision import parse_and_validate
    eng, s, _ = start_meeting(before=_with(("Red", "double_vote")))
    req = make_request(eng, s, "Red", kind="vote")
    resp, err = parse_and_validate('{"vote": "Blue", "vote_power": "emergency_veto"}', req, eng, s)
    assert err is None and resp.vote_power is None and resp._warnings
    resp, err = parse_and_validate('{"vote": "Blue", "vote_power": "banana"}', req, eng, s)
    assert err is None and resp.vote_power is None and resp._warnings
    resp, err = parse_and_validate('{"vote": "Blue", "vote_power": "double_vote"}', req, eng, s)
    assert err is None and resp.vote_power == "double_vote"
    req = make_request(eng, s, "Blue", kind="vote")
    resp, err = parse_and_validate('{"vote": "Red", "vote_power": "double_vote"}', req, eng, s)
    assert err is None and resp.vote_power is None and resp._warnings
