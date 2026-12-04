"""The seeded draw behind "character keywords": which words a player is dealt.

The word lists are a prompt text (`character_words.yaml`); this module only picks from them.
"""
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
