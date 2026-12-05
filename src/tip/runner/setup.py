"""prepare_match: the one create path shared by `tip match run` and the match server.

Order: validate (warnings collected), build seats and context, load the map, check commands and
ping endpoints, and only then create the log folder. Any failure raises `SetupError` and leaves
no folder behind (a runner that fails to build removes the folder it was given).
"""
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from tip.agents.llm import ModelIOLog
from tip.agents.seats import Seat, SeatContext
from tip.core.config import MatchConfig
from tip.core.log import MatchLog
from tip.core.registry import SEATS, PluginNotFound
from tip.core.stores import resolve_map_path
from tip.runner.controller import RunController
from tip.runner.match import MatchRunner, build_seats
from tip.runner.preflight import check_commands, ping_endpoints, validate_config
from tip.runner.rotation import impostor_weights
from tip.world.map import load_map


class SetupError(Exception):
    """Setup failed before any log folder was made. `messages`: one line per problem;
    `warnings`: those collected before the failure."""

    def __init__(self, messages: list[str], warnings: list[str] | None = None):
        super().__init__("; ".join(messages))
        self.messages = messages
        self.warnings = warnings or []


@dataclass
class PreparedMatch:
    cfg: MatchConfig  # as written to config.yaml (fairness set)
    log: MatchLog
    runner: MatchRunner
    seats: dict[str, Seat]
    io_log: ModelIOLog
    warnings: list[str] = field(default_factory=list)


async def prepare_match(cfg: MatchConfig, *, data_dir: Path, out: Path, ping: bool = True,
                        controller: RunController | None = None) -> PreparedMatch:
    """Validate `cfg`, build seats, check commands (and endpoints when `ping`), create the log
    folder under `out` and the runner. Raises SetupError; no folder exists in that case."""
    warnings: list[str] = []
    try:
        # unknown plug-in names fail here, before the log folder exists
        warnings = validate_config(cfg, data_dir=data_dir)
        io_log = ModelIOLog()  # path set once the log folder exists; opens on first write
        ctx = SeatContext.build(cfg, io_log)  # one context: seats and summarizer share pools
        seats = build_seats(cfg, ctx)
        game_map = load_map(resolve_map_path(cfg.map, data_dir))  # before the log folder: a bad map leaves none
    except (OSError, ValueError, PluginNotFound) as e:  # ValidationError, MapError: ValueErrors
        raise SetupError([str(e)], warnings) from None
    errors = await ping_endpoints(cfg, ctx) if ping else check_commands(cfg, ctx)
    if errors:
        raise SetupError(errors, warnings)
    if any(getattr(SEATS.get(s.adapter), "external_context", False) for s in cfg.seats):
        cfg = cfg.model_copy(update={"fairness": "external_context"})  # before config.yaml
    if cfg.rules.fair_rotation and not cfg.role_weights:  # before config.yaml, so it is kept
        cfg = cfg.model_copy(update={"role_weights": impostor_weights(cfg, out)})
    try:
        log = MatchLog.create(out, cfg)
    except OSError as e:
        raise SetupError([str(e)], warnings) from None
    io_log.path = log.path / "model_io.jsonl"
    try:
        runner = MatchRunner(cfg, seats, log, controller or RunController(cfg.run_mode),
                             game_map=game_map, data_dir=data_dir, seat_ctx=ctx, io_log=io_log)
    except Exception as e:  # noqa: BLE001  (any failure: undo the folder, report it as setup)
        log.close()
        io_log.close()
        shutil.rmtree(log.path, ignore_errors=True)
        raise SetupError([f"cannot build the match: {type(e).__name__}: {e}"], warnings) from None
    return PreparedMatch(cfg=cfg, log=log, runner=runner, seats=seats, io_log=io_log,
                         warnings=warnings)
