"""Opt-in tests against the real local model server. Skipped unless TIP_LIVE=1."""
import asyncio
import os

import pytest

from tests.helpers import DATA_DIR
from tip.agents.llm import ModelIOLog
from tip.agents.seats import SeatContext
from tip.core.config import load_match_config
from tip.core.log import MatchLog
from tip.runner.controller import RunController
from tip.runner.match import MatchRunner, build_seats

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(os.environ.get("TIP_LIVE") != "1",
                                 reason="live test: set TIP_LIVE=1 to run")]
CONFIG = DATA_DIR / "matches" / "local-classic.yaml"


def _runner(tmp_path, **overrides):
    cfg = load_match_config(CONFIG, overrides, data_dir=DATA_DIR)
    log = MatchLog.create(tmp_path, cfg)
    io_log = ModelIOLog(log.path / "model_io.jsonl")
    ctx = SeatContext.build(cfg, io_log)
    runner = MatchRunner(cfg, build_seats(cfg, ctx), log, RunController("autopilot"),
                         data_dir=DATA_DIR, seat_ctx=ctx, io_log=io_log)
    return runner, io_log


def test_live_local_one_decision(tmp_path):
    runner, io_log = _runner(tmp_path, **{"rules.max_ticks": 1})
    try:
        asyncio.run(runner.run())
    finally:
        io_log.close()
    first = next(e.payload for e in runner.log.events() if e.type == "decision")
    assert not first["fallback"], first.get("error")
    assert first["parsed"] is not None and io_log.count >= 1


def test_live_local_short_match(tmp_path):
    runner, io_log = _runner(tmp_path, **{"rules.max_ticks": 8})
    try:
        outcome = asyncio.run(runner.run())
    finally:
        io_log.close()
    decisions = [e.payload for e in runner.log.events() if e.type == "decision"]
    fallbacks = sum(bool(d["fallback"]) for d in decisions)
    assert outcome is not None and decisions
    assert fallbacks / len(decisions) < 0.25, f"{fallbacks}/{len(decisions)} fallbacks"
