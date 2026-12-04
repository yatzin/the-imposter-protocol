"""Personalities: editable data (defaults and custom) that fill unset seat knobs."""
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from tip.core.config import RulesConfig, SeatConfig
from tip.core.textstore import TextStore


class Personality(BaseModel, extra="forbid"):
    name: str = Field(..., title="Name", description="The personality's name, as shown in lists.")
    traits: str = Field(..., title="Traits", description="A few words describing how this player "
                        "thinks, talks and acts.")
    message_budget_multiplier: float = Field(1.0, title="Talkativeness", description="Scales how "
                                             "many messages this player may send in a meeting "
                                             "(2 means twice as many).")
    hand_raise_limit: int | None = Field(None, title="Hand raises", description="How many times "
                                         "this player may raise a hand in a meeting; empty uses "
                                         "the match rule.")
    vote_evidence_threshold: int | None = Field(None, title="Evidence needed to vote",
                                                description="How much evidence this player wants "
                                                "before voting someone out.")
    salience_add: list[str] = Field([], title="Extra wake-up reasons", description="Events that "
                                    "also make this player stop and decide, on top of the match "
                                    "rule.")
    salience_remove: list[str] = Field([], title="Ignored wake-up reasons", description="Events "
                                       "that no longer make this player stop and decide.")
    temperature_offset: float = Field(0.0, title="Creativity shift", description="Added to the "
                                      "model's creativity setting for this player only.")


def personality_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "personalities", (".yaml",))


def load_personality(ref: str | dict, data_dir: Path) -> Personality:
    if isinstance(ref, dict):
        return Personality.model_validate(ref)
    store = personality_store(data_dir)
    known = [n.removesuffix(".yaml") for n in store.names()]
    if ref not in known:
        raise ValueError(f"unknown personality {ref!r} (known: {', '.join(known)})")
    try:
        data = yaml.safe_load(store.get(f"{ref}.yaml"))
    except yaml.YAMLError as e:
        raise ValueError(f"personality {ref!r} is not valid YAML: {e}") from e
    return Personality.model_validate(data)


def apply_personality(seat: SeatConfig, p: Personality, rules: RulesConfig) -> SeatConfig:
    """Fill only seat fields not explicitly set; an explicit seat value always wins."""
    unset = lambda f: f not in seat.model_fields_set  # noqa: E731
    update: dict = {}
    if unset("budget_multiplier"):
        update["budget_multiplier"] = p.message_budget_multiplier
    if unset("hand_raise_limit"):
        update["hand_raise_limit"] = p.hand_raise_limit
    if unset("vote_evidence_threshold"):
        update["vote_evidence_threshold"] = p.vote_evidence_threshold
    if unset("temperature_offset"):
        update["temperature_offset"] = p.temperature_offset
    if unset("traits"):
        update["traits"] = p.traits
    if unset("salience") and (p.salience_add or p.salience_remove):
        merged = [s for s in [*rules.salience, *p.salience_add] if s not in p.salience_remove]
        update["salience"] = list(dict.fromkeys(merged))
    return seat.model_copy(update=update)
