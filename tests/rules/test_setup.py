from tests.helpers import DATA_DIR, make_config, seq, setup_events
from tip.core.events import can_see
from tip.core.registry import MODES, ROLES, load_plugins
from tip.core.rng import Rng
from tip.core.state import fold
from tip.core.stores import resolve_map_path
from tip.world.map import load_map


def test_setup_deterministic_and_role_counts():
    ev1, ev2 = setup_events(seed=7), setup_events(seed=7)
    assert ev1 == ev2 and setup_events(seed=8) != ev1
    s = fold(seq(ev1))
    assert sorted(a.role for a in s.agents.values()).count("impostor") == 2
    assert all(a.room == "Mess Hall" and len(a.tasks) == 4 for a in s.agents.values())


def test_impostors_see_each_other_crew_see_only_self():
    evs = seq(setup_events(seed=7))
    s = fold(evs)
    imp = [a for a in s.agents if s.agents[a].role == "impostor"]
    crew = next(a for a in s.agents if s.agents[a].role == "crew")
    assigned = [e for e in evs if e.type == "role_assigned"]
    assert sum(can_see(e, crew) for e in assigned) == 1
    assert sum(can_see(e, imp[0]) for e in assigned) == 2
    mine = next(e for e in assigned if e.actor == imp[0])
    assert mine.payload["partners"] == [imp[1]]


def test_tasks_no_duplicates_and_cooldowns():
    s = fold(seq(setup_events(seed=11, rules={"kill_cooldown": 5, "emergency_meetings_per_agent": 2})))
    for a in s.agents.values():
        assert len({t.task_id for t in a.tasks}) == 4
        assert a.kill_ready_tick == 5 and a.emergency_left == 2


def test_roles_registered_and_teams():
    load_plugins()
    assert {n: ROLES.get(n)().team for n in ("crew", "impostor", "wildcard")} == {
        "crew": "crew", "impostor": "impostor", "wildcard": "neutral"}


def test_map_without_long_or_multistep_does_not_crash():
    load_plugins()
    cfg = make_config(5)
    m = load_map(resolve_map_path(cfg.map, DATA_DIR))
    m.tasks = {k: v for k, v in m.tasks.items() if v.kind not in ("long", "multistep")}
    s = fold(seq(MODES.get("classic")().setup(cfg, m, Rng(5))))
    assert all(len(a.tasks) == 4 for a in s.agents.values())


KNOBS = {"budget_multiplier", "hand_raise_limit", "budgets", "hands_left"}


def _with_test_roles():
    """Test-only roles registered once: an impostor-team and a neutral role with new names."""
    from tip.rules.roles import Impostor, Wildcard
    load_plugins()
    if "test_saboteur" not in ROLES.names():
        ROLES.register("test_saboteur")(type("TestSaboteur", (Impostor,), {"name": "test_saboteur"}))
        ROLES.register("test_jester")(type("TestJester", (Wildcard,), {"name": "test_jester"}))


def test_roles_judged_by_team_not_name():
    _with_test_roles()
    evs = seq(setup_events(seed=7, roles={"crew": 5, "impostor": 1, "test_saboteur": 1,
                                          "test_jester": 1}))
    s = fold(evs)
    sab = next(a for a in s.agents.values() if a.role == "test_saboteur")
    imp = next(a for a in s.agents.values() if a.role == "impostor")
    jester = next(a for a in s.agents.values() if a.role == "test_jester")
    assert sab.id in ROLES.get("impostor")().briefing(s, imp.id, None)   # partner by team
    objs = [e for e in evs if e.type == "objective_assigned"]
    assert [e.actor for e in objs] == [jester.id]                         # neutral team draws
    assert objs[0].payload["target"] != jester.id


def test_per_seat_knobs_never_public():
    """Seat personalities (budget multiplier, hand limit) are world-only; folding still works."""
    seats = [{"color": c, "budget_multiplier": 2.0 if c == "Red" else 1.0,
              "hand_raise_limit": 0 if c == "Blue" else None}
             for c in ("Red", "Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White")]
    evs = seq(setup_events(seed=7, seats=seats))
    for e in evs:
        if e.public or e.visible_to:
            assert not KNOBS & set(e.payload), e
            assert all(not KNOBS & set(a) for a in e.payload.get("agents", []) if isinstance(a, dict)), e
    s = fold(evs)
    assert s.agents["Red"].budget_multiplier == 2.0 and s.agents["Blue"].hand_raise_limit == 0
    assert s.agents["Green"].hand_raise_limit is None
