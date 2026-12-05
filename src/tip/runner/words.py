"""The seeded draw behind "character keywords": which words a player is dealt.

The word lists are a prompt text (`character_words.yaml`); this module only picks from them.
"""
import json
from pathlib import Path

from tip.core.rng import Rng

MAIN_CATEGORIES = ("temperament", "wants", "fears", "quirks", "hobbies", "origins")
CURVEBALLS = "curveballs"


def _pick(words: list[str], used: set[str], rng: Rng) -> str | None:
    """One word from `words`, not in `used` while an unused one is left; None for no words."""
    if not words:
        return None
    fresh = [w for w in words if w not in used]
    word = rng.choice(fresh or words)
    used.add(word)
    return word


def draw_character_words(lists: dict[str, list[str]], rng: Rng, used: dict[str, set[str]],
                         curveball_chance: int) -> dict[str, str]:
    """One word per main category, plus a curveball with `curveball_chance` percent. `used`
    (category -> words already dealt this match) is updated, so words do not repeat across players
    while the list has more. The curveball roll is always made, so the draw stays the same
    however the lists are edited."""
    out: dict[str, str] = {}
    for category in MAIN_CATEGORIES:
        word = _pick(lists.get(category) or [], used.setdefault(category, set()), rng)
        if word is not None:
            out[category] = word
    roll = rng.randint(1, 100)
    if roll <= curveball_chance:
        word = _pick(lists.get(CURVEBALLS) or [], used.setdefault(CURVEBALLS, set()), rng)
        if word is not None:
            out[CURVEBALLS] = word
    return out


RECENT_MATCHES = 10  # how many earlier matches' names the naming step asks players not to reuse


def recent_names(out_root: Path, skip: Path | None = None, matches: int = RECENT_MATCHES) -> list[str]:
    """The public names chosen in the latest `matches` earlier matches under `out_root` (newest
    first, each name once), read from their event logs. A model playing every seat tends to pick
    the same few names each match; the naming step lists these so the players choose fresh ones.
    A folder without a readable log is passed over; any error gives what was read so far."""
    names: list[str] = []
    try:
        folders = sorted((p for p in out_root.iterdir() if p.is_dir() and p != skip
                          and (p / "events.jsonl").is_file()), key=lambda p: p.name, reverse=True)
    except OSError:
        return names
    for folder in folders[:matches]:
        try:
            with open(folder / "events.jsonl", encoding="utf-8") as fh:
                for line in fh:
                    if '"agent_named"' not in line:
                        continue
                    event = json.loads(line)
                    payload = event.get("payload") or {}
                    name = payload.get("name")
                    if event.get("type") == "agent_named" and not payload.get("fallback") \
                            and isinstance(name, str) and name.strip() and name not in names:
                        names.append(name)
        except (OSError, ValueError):
            continue
    return names
