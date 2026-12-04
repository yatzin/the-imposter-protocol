from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tip.core.registry import ROLES, load_plugins

from tests.runner.helpers import run_random_match

# World/meta event types whose actor may legitimately be dead (or that name no acting agent).
META_TYPES = {"decision", "tick_ended", "match_ended", "phase_changed"}


def first_seq_of_death(evs) -> dict[str, int]:
    dead: dict[str, int] = {}
    for e in evs:
        who = (e.payload.get("victim") if e.type == "killed"
               else e.payload.get("who") if e.type == "ejected" else None)
        if who is not None:
            dead.setdefault(who, e.seq)
    return dead


def state_role(evs, agent: str) -> str:
    return next(e.payload["role"] for e in evs if e.type == "role_assigned" and e.actor == agent)


def team(role: str) -> str:
    load_plugins()
    return ROLES.get(role).team


# 100 examples (not 200): 200 took ~2 min alone, pushing the suite past 2 min.
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10**6), invalid=st.sampled_from([0.0, 0.3]))
def test_fuzz_invariants(seed, invalid):
    outcome, log = run_random_match(seed, invalid_rate=invalid)
    evs = log.events()
    dead_at = first_seq_of_death(evs)
    killed_tick = {e.payload["victim"]: e.tick for e in evs if e.type == "killed"}
    for e in evs:
        # a dead switch is spent by the death it answers: its `power_used` follows that actor's
        # own kill or nanobots death in the same tick
        spent_by_death = (e.type == "power_used" and e.payload.get("power") == "dead_switch"
                          and e.actor in killed_tick and killed_tick[e.actor] == e.tick)
        if e.actor in dead_at and e.type not in META_TYPES and not spent_by_death:
            assert e.seq < dead_at[e.actor], (e.type, e.actor, e.seq, dead_at[e.actor])
        # meeting events name their agent in the payload; decisions are asked of the living only
        # (ejected and last_words_played name the dead on purpose)
        who = e.payload.get("who") if e.type not in ("ejected", "last_words_played") else None
        for agent in {who, e.actor if e.type == "decision" else None} - {None}:
            assert agent not in dead_at or e.seq < dead_at[agent], (e.type, agent, e.seq)
    assert all(team(state_role(evs, e.actor)) == "impostor" for e in evs
               if e.type == "killed" and e.payload.get("cause") != "nanobots")  # crew may hold them
    # last words are broadcast once, in the tick their holder was killed (never for a vote-out)
    played = [e for e in evs if e.type == "last_words_played"]
    assert len({e.payload["who"] for e in played}) == len(played)
    assert all(killed_tick.get(e.payload["who"]) == e.tick and e.payload.get("confirmed")
               for e in played)
    assert outcome is not None
    assert sum(e.type == "match_ended" for e in evs) == 1
    assert log.replay().outcome == outcome
