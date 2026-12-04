import pytest

from tests.helpers import call, engine_with, seq
from tip.core.events import NewEvent
from tip.core.rng import Rng
from tip.core.state import fold
from tip.rules import base
from tip.rules.context import ActionCall


def run_ticks(seed: int, n: int):
    eng, s = engine_with(seed=seed)
    pick = Rng(seed).child("bots")
    log = []
    for _ in range(n):
        calls = {}
        for a in s.alive_ids():
            if s.agents[a].intent is None and (opts := eng.allowed_actions(s, a)):
                opt = pick.choice(opts)
                calls[a] = ActionCall(type=opt.type,
                                      args={k: pick.choice(v) for k, v in opt.choices.items()})
        evs, s = eng.resolve_tick(s, calls)
        log += evs
    return [e.model_dump() for e in log], s


def test_resolve_tick_deterministic():
    assert run_ticks(seed=3, n=5) == run_ticks(seed=3, n=5)
    assert run_ticks(seed=3, n=5)[0] != run_ticks(seed=4, n=5)[0]


def test_fold_of_log_equals_returned_state():
    eng, _ = engine_with(seed=3)
    events, final = run_ticks(seed=3, n=8)
    log = list(eng.setup()) + [NewEvent(**e) for e in events]
    assert fold(seq(log)) == final


def test_resolve_tick_does_not_mutate_input_and_increments_tick():
    eng, s = engine_with()
    before = s.model_copy(deep=True)
    evs, s2 = eng.resolve_tick(s, {"Red": call("move", to="Bridge")})
    assert s == before and s2 is not s
    assert s2.tick == s.tick + 1
    assert evs[-1].type == "tick_ended" and all(e.tick == s.tick for e in evs)


def test_tick_hooks_run_in_order_before_tick_ended():
    eng, s = engine_with()
    seen = []

    def make(name):
        def hook(ctx):
            seen.append((name, ctx.state.agents["Red"].room))
            return [ctx.event("observation", payload={"hook": name})]
        return hook

    late, early = base.TickHook("t_late", 90, make("late")), base.TickHook("t_early", 5, make("early"))
    base.TICK_HOOKS.extend([late, early])
    try:
        evs, s = eng.resolve_tick(s, {"Red": call("move", to="Bridge")})
    finally:
        base.TICK_HOOKS.remove(late)
        base.TICK_HOOKS.remove(early)
    assert seen == [("early", "Bridge"), ("late", "Bridge")]
    assert [e.type for e in evs[-3:]] == ["observation", "observation", "tick_ended"]


def test_tick_hook_decorator_rejects_duplicate_name():
    @base.tick_hook("t_dup", order=1)
    def h(ctx):
        return []

    try:
        with pytest.raises(ValueError):
            base.tick_hook("t_dup", order=2)(h)
    finally:
        base.TICK_HOOKS[:] = [t for t in base.TICK_HOOKS if t.name != "t_dup"]


def test_buckets():
    assert (base.REPORT, base.KILL, base.SABOTAGE, base.FIX, base.STATION, base.SOCIAL,
            base.MOVE, base.PASSIVE) == (10, 20, 30, 35, 40, 50, 60, 70)
