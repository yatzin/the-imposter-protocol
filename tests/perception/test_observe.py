from tests.helpers import COLORS, engine_with, only_impostors, seq, setup_events
from tip.core.events import can_see
from tip.core.state import fold
from tip.perception.observe import build_observation


def test_observation_filters_by_visibility():
    evs = seq(setup_events(3))
    state = fold(evs)
    obs = build_observation(state, evs, "Red")
    assert obs.events, "agent should see something"
    by_seq = {e.seq: e for e in evs}
    assert all(can_see(by_seq[o.seq], "Red") for o in obs.events)
    hidden = [e for e in evs if not can_see(e, "Red")]
    assert hidden, "setup must contain events Red cannot see"
    assert not {e.seq for e in hidden} & {o.seq for o in obs.events}
    own = [o for o in obs.events if o.type == "role_assigned"]
    assert {o.actor for o in own} <= {"Red"} | set(obs.self_view.partners)


def test_crew_selfview_has_no_partners_impostor_has():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    crew = build_observation(s, [], "Red").self_view
    imp = build_observation(s, [], "Yellow").self_view
    assert crew.partners == [] and crew.kill_ready_in is None
    assert imp.partners == ["Orange"]
    assert imp.kill_ready_in == max(0, s.agents["Yellow"].kill_ready_tick - s.tick)
    assert crew.role == "crew" and "crew" in build_observation(s, [], "Red").briefing


def test_hidden_agents_not_in_here():
    eng, s = engine_with()
    room = s.agents["Red"].room
    for c in COLORS:
        s.agents[c].room = "elsewhere" if c not in ("Red", "Blue", "Green") else room
    s.agents["Blue"].hidden = True
    assert build_observation(s, [], "Red").self_view.here == ["Green"]
    s.agents["Green"].alive = False
    assert build_observation(s, [], "Red").self_view.here == []


def test_since_seq_incremental():
    evs = seq(setup_events(3))
    state = fold(evs)
    full = build_observation(state, evs, "Red")
    cut = full.events[len(full.events) // 2].seq
    part = build_observation(state, evs, "Red", since_seq=cut)
    assert [e.seq for e in part.events] == [e.seq for e in full.events if e.seq > cut]
    assert build_observation(state, evs, "Red", since_seq=evs[-1].seq).events == []
