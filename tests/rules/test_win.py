from tests.helpers import drive_meeting, engine_with, only_impostors, start_meeting
from tip.core.events import Phase
from tip.core.state import Outcome
from tip.rules.roles import Wildcard


def _vote(target):
    return lambda turn, s: {"vote": target} if turn.kind == "vote" else {}


def test_crew_win_by_tasks_and_by_ejection():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    assert s.task_total > 0
    s.task_done = s.task_total - 1
    assert eng.check_win(s) is None
    s.task_done = s.task_total
    assert eng.check_win(s) == Outcome(winner="crew", reason="tasks_complete")
    evs, s = eng.resolve_tick(s, {})
    assert s.phase == Phase.ENDED and s.outcome.reason == "tasks_complete"
    assert [e.type for e in evs].count("match_ended") == 1

    eng, s, _ = start_meeting(roles=only_impostors("Yellow"))
    _, evs, s = drive_meeting(eng, s, _vote("Yellow"))
    types = [e.type for e in evs]
    assert types.count("match_ended") == 1 and types.index("ejected") < types.index("match_ended")
    assert s.outcome == Outcome(winner="crew", reason="impostors_eliminated")
    assert s.phase == Phase.ENDED
    ended = next(e for e in evs if e.type == "match_ended")
    assert ended.public and "meeting_ended" not in types


def test_no_task_win_without_tasks():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    s.task_total = s.task_done = 0
    assert eng.check_win(s) is None


def test_impostor_win_by_ejection_parity():
    # 1 impostor + 2 crew alive after ejecting a crewmate: parity
    eng, s, _ = start_meeting(roles=only_impostors("Yellow"),
                              bodies={c: "Bridge" for c in ("Green", "Purple", "Cyan", "White", "Orange")})
    _, evs, s = drive_meeting(eng, s, _vote("Blue"))
    assert s.outcome == Outcome(winner="impostors", reason="parity")
    assert s.phase == Phase.ENDED


def test_timeout_outcome():
    # exactly max_ticks ticks are played: the 5th resolve (tick 4) ends the match
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"), max_ticks=5)
    assert s.tick == 0
    for _ in range(4):
        evs, s = eng.resolve_tick(s, {})
        assert s.outcome is None
    assert s.tick == 4 and eng.check_win(s) is None      # 4 ticks completed
    evs, s = eng.resolve_tick(s, {})
    assert s.outcome == Outcome(winner="timeout", reason="max_ticks")
    assert s.phase == Phase.ENDED and [e.type for e in evs].count("match_ended") == 1
    assert s.tick == 5 and eng.check_win(s) == s.outcome


def test_extra_winners_from_roles(monkeypatch):
    monkeypatch.setattr(Wildcard, "extra_win", lambda self, state, outcome, agent_id: outcome.winner == "crew")
    roles = only_impostors("Yellow", "Orange") | {"Green": "wildcard"}
    eng, s = engine_with(roles=roles, bodies={"Yellow": "Bridge", "Orange": "Bridge"})
    assert eng.check_win(s) == Outcome(winner="crew", reason="impostors_eliminated",
                                       extra_winners=["Green"])
