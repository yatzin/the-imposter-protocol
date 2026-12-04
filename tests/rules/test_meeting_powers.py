"""Powers that ride on any meeting answer (skip meeting, anonymous announcement), the free-roam
announcement, and Play Dead used again and again (unlimited, caught when examined)."""
from tests.helpers import call, drive_meeting, engine_with, make_request, only_impostors, start_meeting
from tip.agents.decision import parse_and_validate
from tip.core.events import Phase


def _types(evs):
    return [e.type for e in evs]


def _with(*pairs):
    def before(s):
        for agent, power in pairs:
            s.agents[agent].powers.append(power)
    return before


def _respond(votes, skipper=None, announce=None):
    """Everyone talks then votes per `votes` (default skip); `skipper` sits out on their first
    turn; `announce` = {agent: text} sent with their first turn."""
    sent = set()

    def respond(turn, s):
        out: dict = {}
        if turn.agent_id == skipper:
            out["skip_meeting"] = True
        if announce and turn.agent_id in announce and turn.agent_id not in sent:
            sent.add(turn.agent_id)
            out["announce"] = announce[turn.agent_id]
        if turn.kind == "vote":
            out["vote"] = votes.get(turn.agent_id, "skip")
        else:
            out["speech"] = "hi"
        return out
    return respond


# -- skip meeting --

def test_sitting_out_is_private_and_takes_no_more_turns():
    eng, s, _ = start_meeting(before=_with(("Blue", "skip_meeting")))
    turns, evs, s = drive_meeting(eng, s, _respond({}, skipper="Blue"))
    skipped = [e for e in evs if e.type == "meeting_skipped"]
    assert len(skipped) == 1 and not skipped[0].public and skipped[0].visible_to == ("Blue",)
    # nothing public mentions it: no event, no speech, no vote from Blue
    assert sum(1 for t in turns if t.agent_id == "Blue") == 1  # only the turn it was used on
    rev = next(e for e in evs if e.type == "votes_revealed")
    assert "Blue" not in rev.payload["votes"]
    assert not any(e.public and e.payload.get("who") == "Blue" for e in evs)
    assert "skip_meeting" not in s.agents["Blue"].powers  # spent
    assert s.phase == Phase.FREE_ROAM and "sit_out" not in s.effects  # cleared after


def test_a_player_sitting_out_cannot_be_voted_out():
    eng, s, _ = start_meeting(before=_with(("Blue", "skip_meeting")))
    votes = {a: "Blue" for a in s.alive_ids() if a != "Blue"}
    _, evs, s = drive_meeting(eng, s, _respond(votes, skipper="Blue"))
    assert s.agents["Blue"].alive and "ejected" not in _types(evs)
    assert set(next(e for e in evs if e.type == "votes_revealed").payload["votes"].values()) == {"skip"}


def test_skip_meeting_needs_the_power():
    eng, s, _ = start_meeting()
    turns, evs, s = drive_meeting(eng, s, _respond({}, skipper="Blue"))
    assert "meeting_skipped" not in _types(evs)
    assert any(t.agent_id == "Blue" and t.kind == "vote" for t in turns)


def test_everyone_else_sitting_out_still_closes_the_meeting():
    alive = ["Red", "Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"]
    eng, s, _ = start_meeting(before=_with(*[(a, "skip_meeting") for a in alive]))
    sent = set()

    def respond(turn, st):
        sent.add(turn.agent_id)
        return {"skip_meeting": True}
    _, evs, s = drive_meeting(eng, s, respond)
    assert "no_ejection" in _types(evs) and s.phase == Phase.FREE_ROAM


# -- anonymous announcement --

def test_meeting_announcement_is_anonymous_and_counts_down():
    eng, s, _ = start_meeting(before=_with(("Green", "anonymous_announcement")), announce_uses=2)
    _, evs, s = drive_meeting(eng, s, _respond({}, announce={"Green": "Yellow did it."}))
    ann = [e for e in evs if e.type == "anonymous_announcement"]
    assert len(ann) == 1 and ann[0].public and ann[0].actor is None
    assert ann[0].payload == {"text": "Yellow did it."}
    assert "anonymous_announcement" in s.agents["Green"].powers  # one use left
    assert s.effects["power_use"]["Green"]["anonymous_announcement"]["left"] == 1


def test_free_roam_announcement_is_a_free_action_and_spends_out():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"), announce_uses=2)
    s.agents["Green"].powers.append("anonymous_announcement")
    assert "announce" in [o.type for o in eng.allowed_actions(s, "Green")]
    assert eng.is_free(call("announce", text="x"))
    for i in range(2):
        evs, s = eng.apply_free(s, "Green", call("announce", text=f"note {i}"))
        ann = [e for e in evs if e.type == "anonymous_announcement"]
        assert len(ann) == 1 and ann[0].public and ann[0].actor is None
    assert "anonymous_announcement" not in s.agents["Green"].powers
    assert "announce" not in [o.type for o in eng.allowed_actions(s, "Green")]


def test_decision_keeps_meeting_powers_only_for_holders():
    eng, s, _ = start_meeting(before=_with(("Blue", "skip_meeting")))
    req = make_request(eng, s, "Blue", kind="speak", reason="meeting_speak")
    resp, err = parse_and_validate('{"speech": "", "skip_meeting": true, "announce": "boo"}', req, eng, s)
    assert err is None and resp.skip_meeting is True and resp.announce is None  # no announcement power
    req = make_request(eng, s, "Green", kind="speak", reason="meeting_speak")
    resp, err = parse_and_validate('{"speech": "", "skip_meeting": true}', req, eng, s)
    assert err is None and resp.skip_meeting is False


# -- play dead: unlimited, caught when examined --

def test_play_dead_is_never_spent():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    s.agents["Green"].powers.append("play_dead")
    evs, s = eng.resolve_tick(s, {"Green": call("play_dead", ticks=1)})
    assert "play_dead_started" in _types(evs) and "power_used" not in _types(evs)
    assert "play_dead" in s.agents["Green"].powers
    for _ in range(3):  # gets up, then can do it again
        evs, s = eng.resolve_tick(s, {})
        if "play_dead" not in s.effects or "Green" not in s.effects.get("play_dead", {}):
            break
    assert "play_dead" in [o.type for o in eng.allowed_actions(s, "Green")]


def test_examining_a_faker_catches_them_and_they_get_up():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    s.agents["Green"].powers.append("play_dead")
    evs, s = eng.resolve_tick(s, {"Green": call("play_dead", ticks=5)})
    evs, s = eng.resolve_tick(s, {"Red": call("inspect_body", victim="Green")})
    result = next(e for e in evs if e.type == "inspection_result")
    assert result.payload["alive"] is True and result.visible_to == ("Red",)
    ended = next(e for e in evs if e.type == "play_dead_ended")
    assert ended.visible_to == ("Green",) and ended.payload["caught_by"]
    assert "Green" not in s.effects.get("play_dead", {}) and not s.agents["Green"].hidden
