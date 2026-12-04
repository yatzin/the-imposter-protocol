"""MatchManager: match lifecycle on one asyncio loop (no HTTP). Creates matches through
`prepare_match`, runs each as a task, paces them through their RunController, and hands out
seat tokens for external seats."""
from __future__ import annotations

import asyncio
import re
import secrets
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from tip.agents.personality import apply_personality, load_personality
from tip.core.config import MatchConfig, SeatConfig, load_match_config, load_match_config_doc
from tip.core.events import Event
from tip.core.log import MatchLog
from tip.core.registry import SEATS, PluginNotFound
from tip.core.stores import load_endpoint, resolve_map_path
from tip.core.state import Outcome
from tip.runner.controller import Mode, RunController
from tip.runner.match import MatchRunner
from tip.runner.setup import SetupError, prepare_match
from tip.server.views import (SETUP_FILE, handovers, history_extras, history_seats,
                              read_setup_name, seat_handover_fields)
from tip.world.map import ShipMap, load_map

MatchState = Literal["created", "running", "paused", "ended", "stopped", "failed", "archived"]
ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9]+(\.[0-9]+)?$")
MAX_STEP = 1000
LIVE = ("running", "paused")
TRASH = ".trash"
TRASHABLE = ("archived", "ended", "stopped", "failed")


class Busy(RuntimeError):
    """Too many matches are running."""


class NotRunnable(RuntimeError):
    """The match is not in a state that allows this call."""


@dataclass(eq=False)
class MatchHandle:
    id: str
    cfg: MatchConfig
    log: MatchLog
    controller: RunController | None
    runner: MatchRunner | None
    seats: dict = field(default_factory=dict)
    state: MatchState = "created"
    outcome: Outcome | None = None
    error: str | None = None
    seat_tokens: dict[str, str] = field(default_factory=dict)  # token -> color
    task: asyncio.Task | None = None
    io_log: object | None = None
    closed: bool = False
    warnings: list[str] = field(default_factory=list)
    setup: str | None = None  # the setup file it was started from (None: not recorded)

    def status(self) -> dict:
        """Public status. Never includes roles while the match runs."""
        out: dict = {"id": self.id, "state": self.state}
        if self.runner is None:  # archived: read-only
            state = self.log.replay()
            out.update(mode=None, tick=state.tick, phase=state.phase.value,
                       events=len(self.log.events()))
            outcome = state.outcome
        else:
            state = self.runner.state
            out.update(mode=self.controller.mode, tick=state.tick,
                       phase=state.phase.value, events=len(self.log.events()))
            outcome = self.outcome
        joined = set(self.seat_tokens.values())
        out.update(history_extras(self.id, self.cfg, state, self.setup))
        handed = handovers(self.log.events())
        out["seats"] = [
            {"color": s.color, "name": state.names.get(s.color), "adapter": s.adapter,
             "joined": s.color in joined,
             "waiting": getattr(self.seats.get(s.color), "pending", lambda: None)() is not None,
             **seat_handover_fields(s.color, self.log.cfg, handed)}
            for s in self.cfg.seats]
        if outcome is not None and self.state in ("ended", "archived"):
            out.update(winner=outcome.winner, reason=outcome.reason)
        if self.state == "failed":
            out["error"] = self.error
        return out


class MatchManager:
    def __init__(self, data_dir: Path, matches_root: Path, *, max_running: int = 1,
                 ping: bool = True):
        self.data_dir = Path(data_dir)
        self.matches_root = Path(matches_root)
        self.max_running = max_running
        self.ping = ping
        self._matches: dict[str, MatchHandle] = {}

    # -- create / start / stop --
    async def create(self, config: Path | str | dict, overrides: dict | None = None,
                     setup: str | None = None) -> MatchHandle:
        """Raises SetupError (also for a config that does not load). `setup`: the name of the
        setup it came from, written next to the log for the history list (not part of the
        config, so the config hash is unchanged)."""
        if not isinstance(config, dict | str | Path):
            raise SetupError([f"config must be a document or a file path, not {type(config).__name__}"])
        try:
            cfg = (load_match_config_doc(config, overrides, self.data_dir)
                   if isinstance(config, dict)
                   else load_match_config(Path(config), overrides, self.data_dir))
        except (OSError, ValueError, yaml.YAMLError) as e:  # ValidationError, PluginNotFound: ValueErrors
            raise SetupError([str(e)]) from None
        p = await prepare_match(cfg, data_dir=self.data_dir, out=self.matches_root,
                                ping=self.ping)
        h = MatchHandle(id=p.log.path.name, cfg=p.cfg, log=p.log, controller=p.runner.controller,
                        runner=p.runner, seats=p.seats, io_log=p.io_log, warnings=p.warnings,
                        setup=setup or None)
        if h.setup:
            try:
                (p.log.path / SETUP_FILE).write_text(h.setup, encoding="utf-8")
            except OSError:
                pass  # only a label for the history list
        self._matches[h.id] = h
        return h

    def start(self, id: str) -> None:
        h = self._live(id)
        if h.state != "created":
            raise NotRunnable(f"match is {h.state}, not created")
        if sum(m.state in LIVE for m in self._matches.values()) >= self.max_running:
            raise Busy("Another game is already running. Stop it or wait for it to finish first.")
        h.state = "running"
        h.task = asyncio.get_running_loop().create_task(self._drive(h))

    async def _drive(self, h: MatchHandle) -> None:
        reason = "failed"
        try:
            h.outcome = await h.runner.run()
            h.state, reason = "ended", "ended"
        except asyncio.CancelledError:
            h.state, reason = "stopped", "stopped"
            raise
        except Exception as e:  # noqa: BLE001  (engine bugs fail the match, not the server)
            h.state, h.error = "failed", f"{type(e).__name__}: {e}"
        finally:
            if h.state in LIVE:  # any other BaseException: never leave a match "running"
                h.state = "failed"
            self._close(h, reason)

    @staticmethod
    def _close(h: MatchHandle, reason: str) -> None:
        """Idempotent. Seats first (waiting clients must be released), then each resource in its
        own try; a close failure is recorded in `h.error` and never skips the rest."""
        if h.closed:
            return
        h.closed = True
        failures = []
        for seat in h.seats.values():
            if getattr(seat, "external", False):
                try:
                    seat.close(reason)
                except Exception as e:  # noqa: BLE001
                    failures.append(f"seat close: {type(e).__name__}: {e}")
        for name, res in (("log", h.log), ("io_log", h.io_log)):
            if res is not None:
                try:
                    res.close()
                except Exception as e:  # noqa: BLE001
                    failures.append(f"{name} close: {type(e).__name__}: {e}")
        if failures:
            h.error = "; ".join(filter(None, [h.error, *failures]))

    async def stop(self, id: str) -> None:
        """Cancel and await the match. Idempotent."""
        h = self._live(id)
        if h.task is not None:
            h.task.cancel()
            await asyncio.gather(h.task, return_exceptions=True)
        if h.state in LIVE or h.state == "created":  # cancelled before the task ever ran
            h.state = "stopped"
        if h.state == "stopped":
            self._close(h, "stopped")

    async def stop_all(self) -> None:
        """Server shutdown: stop every created, running or paused match (closes their logs)."""
        for id, h in list(self._matches.items()):
            if h.state in ("created", *LIVE):
                await self.stop(id)

    # -- pacing --
    def pause(self, id: str) -> None:
        h = self._pacing(id)
        h.controller.pause()
        h.state = "paused"

    def resume(self, id: str) -> None:
        h = self._pacing(id)
        h.controller.resume()
        h.state = "running"

    def set_mode(self, id: str, mode: Mode) -> None:
        self._pacing(id).controller.set_mode(mode)

    def step(self, id: str, n: int = 1) -> None:
        if not 1 <= n <= MAX_STEP:
            raise ValueError(f"n must be between 1 and {MAX_STEP}")
        h = self._pacing(id)
        if h.controller.mode != "step":
            h.controller.set_mode("step")
        h.controller.release(n)

    def _pacing(self, id: str) -> MatchHandle:
        h = self._live(id)
        if h.state not in LIVE:
            raise NotRunnable(f"match is {h.state}, not running")
        return h

    def _live(self, id: str) -> MatchHandle:
        """An in-memory match; an archived one raises NotRunnable, an unknown id KeyError."""
        h = self.get(id)
        if h.state == "archived":
            raise NotRunnable("match is archived")
        return h

    # -- reading --
    def list(self) -> list[dict]:
        rows = {i: h.status() for i, h in self._matches.items()}
        if self.matches_root.is_dir():
            for p in self.matches_root.iterdir():
                if p.is_dir() and ID_RE.fullmatch(p.name) and p.name not in rows:
                    rows[p.name] = self._folder_row(p)
        return [rows[i] for i in sorted(rows, reverse=True)]

    @staticmethod
    def _folder_row(path: Path) -> dict:
        """A summary of an on-disk match, or an `unreadable` marker (a crashed run, a truncated
        events line, a missing config): never raises."""
        try:
            log = MatchLog.load(path)
            state = log.replay()
            return {"id": path.name, "state": "archived", "tick": state.tick,
                    "phase": state.phase.value, "events": len(log.events()),
                    **history_extras(path.name, log.cfg, state, read_setup_name(path)),
                    "seats": history_seats(log.cfg, state, log.events())}
        except Exception:  # noqa: BLE001  (any damage to the folder: list it, flagged)
            return {"id": path.name, "state": "archived", "unreadable": True}

    def trash(self, id: str) -> None:
        """Move a finished or archived match folder to `<matches>/.trash/<id>`. KeyError for an
        unknown id; NotRunnable while the match is created or live."""
        if not isinstance(id, str) or not ID_RE.fullmatch(id):
            raise KeyError(id)
        h = self._matches.get(id)
        if h is not None and h.state not in TRASHABLE:
            raise NotRunnable(f"match is {h.state}; stop it before deleting")
        src = self.matches_root / id
        if not src.is_dir():
            raise KeyError(id)
        if h is not None:
            self._close(h, h.state)
        dest_root = self.matches_root / TRASH
        dest_root.mkdir(exist_ok=True)
        dest, n = dest_root / id, 1
        while dest.exists():
            n += 1
            dest = dest_root / f"{id}-{n}"
        shutil.move(str(src), str(dest))
        self._matches.pop(id, None)

    def game_map(self, id: str) -> ShipMap:
        """The map this match used (with its layout). KeyError for an unknown match,
        FileNotFoundError / MapError when the map file is gone or broken."""
        return load_map(resolve_map_path(self.get(id).cfg.map, self.data_dir))

    def get(self, id: str) -> MatchHandle:
        if not isinstance(id, str) or not ID_RE.fullmatch(id):
            raise KeyError(id)
        h = self._matches.get(id)
        if h is not None:
            return h
        path = self.matches_root / id
        if not path.is_dir():
            raise KeyError(id)
        try:
            log = MatchLog.load(path)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise KeyError(id) from e
        h = MatchHandle(id=id, cfg=log.cfg, log=log, controller=None, runner=None,
                        state="archived", setup=read_setup_name(path))
        self._matches[id] = h
        return h

    def events(self, id: str, since: int = 0, agent: str | None = None,
               type: str | None = None) -> list[Event]:
        out = self.get(id).log.events(since)
        if agent is not None:
            out = [e for e in out if e.public or agent in e.visible_to]
        if type is not None:
            out = [e for e in out if e.type == type]
        return out

    def subscribe(self, id: str, fn: Callable[[Event], None]) -> Callable[[], None]:
        return self.get(id).log.subscribe(fn)

    # -- seats --
    def join(self, id: str, color: str) -> str:
        """A new token for an external seat; the previous token stops working."""
        h = self._live(id)
        if h.state not in ("created", *LIVE):
            raise NotRunnable(f"match is {h.state}")
        seat = next((s for s in h.cfg.seats if s.color == color), None)
        if seat is None:
            raise ValueError(f"no seat {color!r}")
        if not getattr(SEATS.get(seat.adapter), "external", False):
            raise ValueError(f"seat {color} ({seat.adapter}) is not an external seat")
        h.seat_tokens = {t: c for t, c in h.seat_tokens.items() if c != color}
        token = secrets.token_urlsafe(24)
        h.seat_tokens[token] = color
        return token

    def handover(self, id: str, color: str, adapter: str, endpoint: str | None,
                 personality: str | None) -> None:
        """Hand an external seat of a live match to an AI or bot (`adapter`). A decision the
        seat is waiting on is answered by the new player. The endpoint comes from the match
        config, else the endpoint library. The seat's tokens stop working and the match runs
        on autopilot. NotRunnable unless the match is running or paused; ValueError (nothing
        changed) for a seat that is not external, an unknown player type, endpoint or
        personality, or a person as the new player."""
        h = self._pacing(id)
        index = next((i for i, s in enumerate(h.cfg.seats) if s.color == color), None)
        if index is None:
            raise ValueError(f"no seat {color!r}")
        if not getattr(h.runner.seats.get(color), "external", False):
            raise ValueError(f"seat {color} is not played by a person or an outside agent, "
                             "so there is nothing to hand over")
        try:
            cls = SEATS.get(adapter)
        except PluginNotFound:
            raise ValueError(f"unknown player type {adapter!r} "
                             f"(known: {', '.join(SEATS.names())})") from None
        if getattr(cls, "external", False):
            raise ValueError("a seat can be handed only to an AI or a bot")
        ep = None
        if endpoint is not None:
            found = h.cfg.endpoints.get(endpoint) or load_endpoint(endpoint, self.data_dir)
            if found is None:
                raise ValueError(f"unknown model server {endpoint!r}")
            ep = (endpoint, found)
        seat_cfg = SeatConfig(color=color, adapter=adapter, endpoint=endpoint,
                              personality=personality)
        if personality is not None:
            seat_cfg = apply_personality(seat_cfg, load_personality(personality, self.data_dir),
                                         h.cfg.rules)
        h.runner.replace_seat(color, seat_cfg, ep)
        h.seats[color] = h.runner.seats[color]  # the same dict for prepared matches
        seats = list(h.cfg.seats)
        seats[index] = seat_cfg
        h.cfg = h.cfg.model_copy(update={"seats": seats})  # status + join see the new player
        h.seat_tokens = {t: c for t, c in h.seat_tokens.items() if c != color}
        h.controller.set_mode("autopilot")

    def seat_for(self, token: str) -> tuple[MatchHandle, str] | None:
        """Called from the auth dependencies, which run in a worker thread while the event loop
        may add matches or tokens: iterate over snapshots, never the live dicts."""
        found = None
        for h in list(self._matches.values()):
            for t, color in list(h.seat_tokens.items()):
                if secrets.compare_digest(t.encode(), token.encode()) and found is None:
                    found = (h, color)
        return found
