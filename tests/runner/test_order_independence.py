"""Game behavior must not depend on plug-in import / registration order."""
import asyncio

from tip.core.config import load_match_config
from tip.core.log import MatchLog
from tip.core.registry import ACTIONS, SABOTAGES, load_plugins
from tip.rules import base
from tip.rules.base import tick_hook
from tip.runner.match import MatchRunner, build_seats

from tests.helpers import DATA_DIR


def _run(tmp_path, name):
    cfg = load_match_config(DATA_DIR / "matches" / "bots-classic.yaml", data_dir=DATA_DIR)
    root = tmp_path / name
    root.mkdir()
    runner = MatchRunner(cfg, build_seats(cfg), MatchLog.create(root, cfg), data_dir=DATA_DIR)
    asyncio.run(runner.run())
    return [e.model_dump(mode="json") for e in runner.log.events()]


def test_hook_ties_broken_by_name(monkeypatch):
    from tests.helpers import engine_with
    ran: list[str] = []
    eng, state = engine_with()
    monkeypatch.setattr(base, "TICK_HOOKS", list(base.TICK_HOOKS))
    for name in ("zz_tie", "aa_tie"):  # registered in reverse name order
        tick_hook(name, order=10_000)(lambda ctx, n=name: ran.append(n) or [])
    eng.resolve_tick(state, {})
    assert ran == ["aa_tie", "zz_tie"]


def test_match_independent_of_registration_order(tmp_path, monkeypatch):
    load_plugins()
    first = _run(tmp_path, "a")
    for reg in (ACTIONS, SABOTAGES):
        monkeypatch.setattr(reg, "_items", dict(reversed(list(reg._items.items()))))
    monkeypatch.setattr(base, "TICK_HOOKS", list(reversed(base.TICK_HOOKS)))
    second = _run(tmp_path, "b")
    assert first == second
