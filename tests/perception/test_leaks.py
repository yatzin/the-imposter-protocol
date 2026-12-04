"""Leak test over full random matches (Task 15's `tests/runner/helpers.py::run_random_match`).

Shapes relied on:
- `run_random_match(seed)` returns `(outcome, log)`; `log.events()` is the full world view.
- Each `decision` event has `actor` = deciding agent and
  `payload["request"]["observation"]` = `Observation.model_dump(mode="json")`, built from the
  state as of the events logged before it (decisions only touch beliefs/last_decision_tick).
- Seat reasoning appears under a `reasoning` key (any depth) of `decision` event payloads.
"""
import json

import pytest

from tip.core.events import can_see
from tip.core.registry import load_plugins
from tip.core.state import GameState, apply
from tip.rules.base import perceived_name

from tests.runner.helpers import run_random_match

WORLD_ONLY = {"killed", "moved", "vented", "decision", "vote_cast"}
BODY_CHOICES = {"victim"}  # bodies are identified up close (lights policy in tip.rules.base)
SEAT_KNOBS = {"budget_multiplier", "hand_raise_limit", "budgets", "hands_left"}


def _keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _keys(v)


def _reasonings(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "reasoning" and isinstance(v, str) and v.strip():
                yield v
            else:
                yield from _reasonings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _reasonings(v)


@pytest.mark.integration
@pytest.mark.parametrize("seed", [2, 4, 5])  # seeds whose random match holds a meeting
def test_observations_never_leak(seed):
    load_plugins()
    _, log = run_random_match(seed)
    events = log.events()
    by_seq = {e.seq: e for e in events}
    true_roles = {e.actor: e.payload["role"] for e in events if e.type == "role_assigned"}
    decisions = [e for e in events if e.type == "decision"]
    assert decisions, "match produced no decision events"
    # per-seat personality knobs never appear in an event an agent can see
    for e in events:
        if e.public or e.visible_to:
            assert not SEAT_KNOBS & set(_keys(e.payload)), e
    assert any(d.payload["request"]["observation"]["meeting"] for d in decisions)
    seat_reasoning = {}
    for d in decisions:
        for text in _reasonings(d.payload):
            seat_reasoning.setdefault(d.actor, set()).add(text)

    state = GameState()
    for d in events:
        if d.type != "decision":
            apply(state, d)
            continue
        agent = d.actor
        obs = d.payload["request"]["observation"]
        # (a) every event passes can_see for the agent, and none is from the future
        for oe in obs["events"]:
            assert oe["seq"] < d.seq and can_see(by_seq[oe["seq"]], agent), (agent, oe)
        # (b) no world-only types; role_assigned only the agent's own or impostor partners'
        partners = set(obs["self_view"]["partners"])
        for oe in obs["events"]:
            assert oe["type"] not in WORLD_ONLY, oe
            if oe["type"] == "role_assigned":
                assert oe["actor"] == agent or oe["actor"] in partners, oe
        # (c) other agents' roles never in self_view unless partners
        sv = obs["self_view"]
        assert sv["role"] == true_roles[agent]
        assert all(true_roles[p] == "impostor" for p in partners)
        assert not partners or true_roles[agent] == "impostor"
        if not partners:
            assert sv["partners"] == []
        # (d) other agents' reasoning text absent from the observation JSON
        blob = json.dumps(obs)
        for other, texts in seat_reasoning.items():
            if other != agent:
                for text in texts - seat_reasoning.get(agent, set()):
                    assert text not in blob, (agent, other)
        # (e) the meeting block never carries votes (they are public only via votes_revealed)
        if obs["meeting"] is not None:
            assert "votes" not in obs["meeting"]
            assert all("vote" not in line for line in obs["meeting"]["transcript"])
        # (f) self_view.here lists exactly the visible (non-hidden) others in the room
        me = state.agents[agent]
        hidden = [a.id for a in state.agents.values()
                  if a.alive and a.hidden and a.room == me.room and a.id != agent]
        assert not set(hidden) & set(sv["here"]), (agent, hidden, sv["here"])
        visible = [a for a in state.alive_in(me.room) if a != agent]
        assert len(sv["here"]) == len(visible), (agent, sv["here"], visible)
        # (g) lights policy: `here` and every agent named in allowed_actions choices is the name
        # this agent perceives right now (no real names offered while it is in the dark)
        assert sv["here"] == [perceived_name(state, agent, a) for a in visible], (agent, sv["here"])
        for opt in d.payload["request"]["allowed_actions"]:
            for key, values in opt["choices"].items():
                for v in values:
                    if key not in BODY_CHOICES and v in state.agents:
                        assert v == perceived_name(state, agent, v), (agent, opt["type"], key, v)
        apply(state, d)
    assert state == log.replay()
