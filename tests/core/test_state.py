import pytest

from tests.helpers import seq, setup_events
from tip.core.events import Event, Phase
from tip.core.registry import PluginNotFound
from tip.core.state import GameState, apply, fold


def test_unknown_event_type_raises():
    with pytest.raises(PluginNotFound):
        apply(GameState(), Event(seq=1, tick=0, phase=Phase.SETUP, type="nope"))


def test_fold_does_not_mutate_initial_and_sets_phase():
    init = GameState()
    s = fold(seq(setup_events(seed=1)), init)
    assert init.agents == {} and s.phase == Phase.FREE_ROAM


def test_task_total_counts_crew_steps_only():
    s = fold(seq(setup_events(seed=3)))
    crew_tasks = [t for a in s.agents.values() if a.role == "crew" for t in a.tasks]
    assert all(not t.fake for t in crew_tasks)
    assert s.task_total >= len(crew_tasks)  # multistep tasks count every step
    assert all(t.fake for a in s.agents.values() if a.role == "impostor" for t in a.tasks)


def test_helpers():
    s = fold(seq(setup_events(seed=7)))
    assert len(s.alive_ids()) == 8 and len(s.impostors_alive()) == 2 and len(s.others_alive()) == 6
    assert len(s.alive_in("Mess Hall")) == 8
    s.agents["Red"].hidden = True
    assert "Red" not in s.alive_in("Mess Hall") and "Red" in s.alive_in("Mess Hall", include_hidden=True)
