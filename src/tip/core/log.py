"""MatchLog: one match folder with the resolved `config.yaml` and the append-only `events.jsonl`.

Each line of events.jsonl is one sequenced Event (`model_dump_json`), seq 1, 2, 3, ... Events
carry no wall-clock data, so the same config + seed + seat outputs give byte-identical files
(only the folder name, `<YYYYMMDD-HHMMSS>-<seed>`, depends on the clock).
"""
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import yaml

from tip.core.config import MatchConfig
from tip.core.events import Event, NewEvent
from tip.core.registry import load_plugins
from tip.core.state import GameState, fold

EVENTS_FILE = "events.jsonl"
CONFIG_FILE = "config.yaml"


class MatchLog:
    def __init__(self, path: Path, cfg: MatchConfig, events: list[Event] | None = None):
        self.path = Path(path)
        self.cfg = cfg
        self._events: list[Event] = list(events or [])
        self._file = None
        self._listeners: list[Callable[[Event], None]] = []

    @classmethod
    def create(cls, root: Path, cfg: MatchConfig) -> "MatchLog":
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        base = f"{datetime.now():%Y%m%d-%H%M%S}-{cfg.seed}"
        path, n = root / base, 1
        while True:
            try:
                path.mkdir()
                break
            except FileExistsError:
                n += 1
                path = root / f"{base}.{n}"
        (path / CONFIG_FILE).write_text(
            yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False), encoding="utf-8")
        (path / EVENTS_FILE).touch()
        return cls(path, cfg)

    @classmethod
    def load(cls, path: Path) -> "MatchLog":
        path = Path(path)
        cfg = MatchConfig.model_validate(
            yaml.safe_load((path / CONFIG_FILE).read_text(encoding="utf-8")))
        with open(path / EVENTS_FILE, encoding="utf-8") as f:
            events = [Event.model_validate_json(line) for line in f if line.strip()]
        return cls(path, cfg, events)

    def append(self, ev: NewEvent) -> Event:
        event = Event(seq=len(self._events) + 1, **ev.model_dump())
        if self._file is None:
            self._file = open(self.path / EVENTS_FILE, "a", encoding="utf-8", newline="\n")
        self._file.write(event.model_dump_json() + "\n")
        self._file.flush()
        self._events.append(event)
        for fn in list(self._listeners):
            try:
                fn(event)
            except Exception as e:  # noqa: BLE001  (a listener must never break the log)
                self._listeners = [f for f in self._listeners if f is not fn]
                print(f"log listener removed after error: {type(e).__name__}: {e}",
                      file=sys.stderr)
        return event

    def subscribe(self, fn: Callable[[Event], None]) -> Callable[[], None]:
        """Call `fn(event)` after each append (line flushed), in subscription order. Returns an
        unsubscribe function. A listener that raises is reported on stderr once and removed."""
        self._listeners.append(fn)

        def unsubscribe() -> None:
            self._listeners = [f for f in self._listeners if f is not fn]

        return unsubscribe

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def events(self, since_seq: int = 0) -> list[Event]:
        """Logged events with seq > since_seq (all by default), in seq order."""
        return self._events[since_seq:]

    def replay(self, upto_seq: int | None = None) -> GameState:
        """fold() of the events with seq <= upto_seq (all events when None)."""
        load_plugins()
        return fold(e for e in self._events if upto_seq is None or e.seq <= upto_seq)
