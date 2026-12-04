import pytest

from tests.helpers import COLORS, drive_meeting, engine_with, only_impostors, seq, setup_events, start_meeting
from tip.core.events import can_see
from tip.core.state import fold
from tip.core.registry import ROLES
from tip.rules.roles import WILDCARD_OBJECTIVES, Objective

WILD_ROLES = {"crew": 5, "impostor": 2, "wildcard": 1}


def _wild_roles(wild="Blue"):
    return only_impostors("Yellow", "Orange") | {wild: "wildcard"}


def test_wildcard_disabled_by_default():
    evs = setup_events(7)
    assert not any(e.type == "objective_assigned" for e in evs)
    assert "wildcard" not in {a.role for a in fold(seq(evs)).agents.values()}


def test_wildcard_setup_objective_private_fake_tasks():
    evs = seq(setup_events(7, roles=WILD_ROLES))
    s = fold(evs)
    wild = next(a.id for a in s.agents.values() if a.role == "wildcard")
    objs = [e for e in evs if e.type == "objective_assigned"]
    assert len(objs) == 1 and objs[0].actor == wild
    assert [a for a in COLORS if can_see(objs[0], a)] == [wild]
    assert not objs[0].public
    target = s.agents[wild].objective["target"]
    assert s.agents[wild].objective["type"] == "eject_target"
    assert s.agents[target].role != "wildcard" and target != wild
    assert all(t.fake for t in s.agents[wild].tasks)
    assert setup_events(7, roles=WILD_ROLES) == setup_events(7, roles=WILD_ROLES)


def test_wildcard_objective_private_and_extra_win():
    eng, s, _ = start_meeting(
        roles=_wild_roles(),
        before=lambda st: setattr(st.agents["Blue"], "objective", {"type": "eject_target", "target": "Green"}))
    _, _, s = drive_meeting(eng, s, lambda t, st: {"vote": "Green"} if t.kind == "vote" else {})
    assert not s.agents["Green"].alive
    assert s.agents["Blue"].objective["achieved"] is True
    s.task_done = s.task_total
    outcome = eng.check_win(s)
    assert outcome.winner == "crew" and outcome.extra_winners == ["Blue"]


def test_wildcard_wrong_ejection_no_extra_win():
    eng, s, _ = start_meeting(
        roles=_wild_roles(),
        before=lambda st: setattr(st.agents["Blue"], "objective", {"type": "eject_target", "target": "Green"}))
    _, _, s = drive_meeting(eng, s, lambda t, st: {"vote": "Red"} if t.kind == "vote" else {})
    assert not s.agents["Blue"].objective.get("achieved")
    s.task_done = s.task_total
    assert eng.check_win(s).extra_winners == []


def test_dead_wildcard_does_not_achieve():
    def before(st):
        st.agents["Blue"].objective = {"type": "eject_target", "target": "Green"}
        st.agents["Blue"].alive = False
    eng, s, _ = start_meeting(roles=_wild_roles(), before=before)
    _, _, s = drive_meeting(eng, s, lambda t, st: {"vote": "Green"} if t.kind == "vote" else {})
    assert not s.agents["Blue"].objective.get("achieved")


def test_wildcard_cannot_kill_or_sabotage():
    eng, s = engine_with(roles={"Red": "wildcard"})
    types = {o.type for o in eng.allowed_actions(s, "Red")}
    assert types and "kill" not in types and "sabotage" not in types


def test_wildcard_counts_as_other_for_parity():
    _, s = engine_with(roles=_wild_roles())
    assert "Blue" in s.others_alive() and "Blue" not in s.impostors_alive()


class SurviveObjective(Objective):
    name = "survive"

    def assign(self, agent_id, candidates, rng):
        return {}

    def briefing(self, state, agent):
        return " Secret objective: stay alive until the end."

    def achieved(self, state, agent):
        return agent.alive


@pytest.fixture
def survive_registered(monkeypatch):
    monkeypatch.setitem(WILDCARD_OBJECTIVES._items, "survive", SurviveObjective)


def test_new_objective_plugin_registers_without_core_change(survive_registered):
    evs = seq(setup_events(7, roles=WILD_ROLES, rules={"wildcard_objectives": ["survive"]}))
    s = fold(evs)
    wild = next(a for a in s.agents.values() if a.role == "wildcard")
    assert wild.objective == {"type": "survive"}
    assert SurviveObjective().achieved(s, wild) is True
    assert "stay alive until the end" in ROLES.get("wildcard")().briefing(s, wild.id, None)

    eng, s = engine_with(roles=_wild_roles())
    s.agents["Blue"].objective = {"type": "survive"}
    s.task_done = s.task_total
    assert eng.check_win(s).extra_winners == ["Blue"]
    s.agents["Blue"].alive = False
    assert eng.check_win(s).extra_winners == []


def test_survive_unregistered_after_fixture():
    assert "survive" not in WILDCARD_OBJECTIVES.names()
