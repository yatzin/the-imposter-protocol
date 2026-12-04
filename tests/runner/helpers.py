"""Full-match helpers: random-bot matches through the real MatchRunner."""
import asyncio
import tempfile
from pathlib import Path

from tip.core.log import MatchLog
from tip.core.state import Outcome
from tip.runner.controller import RunController
from tip.runner.match import MatchRunner, build_seats

from tests.helpers import COLORS, DATA_DIR, make_config


def random_config(seed: int, invalid_rate: float = 0.0, **cfg_overrides):
    seats = [{"color": c, "adapter": "random", "options": {"invalid_rate": invalid_rate}}
             for c in COLORS]
    return make_config(seed, seats=seats, **cfg_overrides)


def random_runner(seed: int, root: Path, invalid_rate: float = 0.0,
                  controller: RunController | None = None, **cfg_overrides) -> MatchRunner:
    cfg = random_config(seed, invalid_rate, **cfg_overrides)
    return MatchRunner(cfg, build_seats(cfg), MatchLog.create(root, cfg), controller,
                       data_dir=DATA_DIR)


def play_random_match(seed: int, invalid_rate: float = 0.0,
                      tmp: Path | None = None) -> tuple[Outcome, MatchRunner]:
    """Run a full random match. Without `tmp` the log folder is temporary (deleted on return);
    the returned log keeps its events in memory either way. `runner.state` is the final state."""
    if tmp is not None:
        runner = random_runner(seed, tmp, invalid_rate)
        return asyncio.run(runner.run()), runner
    with tempfile.TemporaryDirectory() as root:
        runner = random_runner(seed, Path(root), invalid_rate)
        return asyncio.run(runner.run()), runner


def run_random_match(seed: int, invalid_rate: float = 0.0,
                     tmp: Path | None = None) -> tuple[Outcome, MatchLog]:
    outcome, runner = play_random_match(seed, invalid_rate, tmp)
    return outcome, runner.log
