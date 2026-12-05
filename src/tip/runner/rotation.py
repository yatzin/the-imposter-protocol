"""Fair impostor turns (`rules.fair_rotation`): how much more likely each seat is to be dealt an
impostor-team role, from who was an impostor in the latest earlier matches in the same folder.

A seat is followed across matches by its color, except a person's seat (the `human` player type),
which is followed as one player whatever color it takes. Each match a player sat in without an
impostor-team role, counted back from the newest, adds STEP to the weight, up to MAX_WEIGHT; a
player who was an impostor in their latest match keeps weight 1. The weights are written into the
match config (`role_weights`) before config.yaml is saved, and classic mode deals by them.
"""
import json
from pathlib import Path

import yaml

from tip.core.config import MatchConfig
from tip.core.registry import ROLES

RECENT_MATCHES = 12  # how many earlier matches are read
STEP = 0.5  # weight added per match in a row without an impostor turn
MAX_WEIGHT = 4.0  # at most 4 times the plain chance's weight
HUMAN = "human"


def seat_key(adapter: str, color: str) -> str:
    return HUMAN if adapter == HUMAN else color


def _is_team(role: str) -> bool:
    try:
        return ROLES.get(role).team == "impostor"
    except Exception:  # noqa: BLE001  (a role from a plug-in that is gone: not counted)
        return False


def _history(out_root: Path, skip: Path | None) -> list[dict[str, bool]]:
    """Newest first: for each earlier match, seat key -> had an impostor-team role."""
    try:
        folders = sorted((p for p in out_root.iterdir() if p.is_dir() and p != skip
                          and (p / "events.jsonl").is_file() and (p / "config.yaml").is_file()),
                         key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    out: list[dict[str, bool]] = []
    for folder in folders[:RECENT_MATCHES]:
        try:
            cfg = yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8")) or {}
            keys = {s["color"]: seat_key(s.get("adapter", ""), s["color"])
                    for s in cfg.get("seats", []) if isinstance(s, dict) and "color" in s}
            roles: dict[str, bool] = {}
            with open(folder / "events.jsonl", encoding="utf-8") as fh:
                for line in fh:
                    if '"role_assigned"' not in line:
                        continue
                    e = json.loads(line)
                    if e.get("type") == "role_assigned" and e.get("actor") in keys:
                        roles[keys[e["actor"]]] = _is_team((e.get("payload") or {}).get("role", ""))
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
            continue
        if roles:
            out.append(roles)
    return out


def impostor_weights(cfg: MatchConfig, out_root: Path, skip: Path | None = None) -> dict[str, float]:
    """seat color -> weight for this match ({} when every weight is 1: the plain shuffle)."""
    history = _history(out_root, skip)
    weights: dict[str, float] = {}
    for seat in cfg.seats:
        key = seat_key(seat.adapter, seat.color)
        streak = 0
        for match in history:
            if key not in match:
                continue
            if match[key]:
                break
            streak += 1
        weights[seat.color] = min(1.0 + STEP * streak, MAX_WEIGHT)
    return weights if any(w != 1.0 for w in weights.values()) else {}
