"""Known values for the text fields of the editing forms (GET /api/schema/<kind>).

The config models keep these fields as plain strings, so plug-ins can add values and old files
still load; the forms instead get the values that exist right now, so they can show a drop-down:
- `enum` (with `x-labels`, a plain name per value) for a fixed list, from the registries;
- `x-store` (+ `x-extra`) for a saved item, such as the summary writer's model server;
- `x-from` for a value named elsewhere in the same document (a map's rooms or stations).
Validation is unchanged: the server still checks every value when a file is saved or run.
"""
import copy
from collections.abc import Callable

from tip.core.registry import MEMORIES, MODES, POWERS, PROMPTS, ROLES, SABOTAGES, SALIENCE, SEATS
from tip.rules.roles import WILDCARD_OBJECTIVES
from tip.runner.preflight import load_plugins

# The station types the game acts on (map.py, rules/actions/*); a map may use no others.
STATION_KINDS = ("task", "emergency_button", "camera_monitor", "life_monitor", "access_log",
                 "ship_map_table", "hiding_spot", "sabotage_fix", "vent")

# How a model server is reached; these are the two the game can talk to.
ENDPOINT_ADAPTERS = ("openai_compat", "cli_subprocess")

LABELS = {
    "openai_compat": "Web model server (OpenAI-compatible)",
    "cli_subprocess": "Claude Code on this computer",
    "cli": "Outside agent (command line)",
    "human": "A person, in the browser",
    "random": "Bot: random moves",
    "scripted": "Bot: scripted",
    "full_then_summarize": "Everything, then a summary",
    "self": "The player's own model",
}


def _small_sabotages() -> list[str]:
    """`rules.dead_switch_sabotage` takes only a sabotage that is not critical."""
    return [n for n in SABOTAGES.names() if not getattr(SABOTAGES.get(n), "critical", False)]


Choice = Callable[[], dict]


def _enum(values: Callable[[], list[str]] | tuple[str, ...], labels: dict | None = None) -> Choice:
    def choice() -> dict:
        found = list(values() if callable(values) else values)
        named = {**LABELS, **(labels or {})}
        return {"enum": found, "x-labels": {v: named[v] for v in found if v in named}}
    return choice


# Who plays a seat (the same names as the connection types, said as a player).
PLAYER_LABELS = {"openai_compat": "AI on a web model server", "cli_subprocess": "AI through Claude Code"}


# model class name -> field name -> what the form may offer
CHOICES: dict[str, dict[str, Choice]] = {
    "MatchConfig": {"mode": _enum(MODES.names)},
    "RulesConfig": {"salience": _enum(SALIENCE.names),
                    "wildcard_objectives": _enum(WILDCARD_OBJECTIVES.names),
                    "power_deck": _enum(POWERS.names),
                    "dead_switch_sabotage": _enum(_small_sabotages)},
    "SeatConfig": {"adapter": _enum(SEATS.names, PLAYER_LABELS), "salience": _enum(SALIENCE.names),
                   "role": _enum(ROLES.names)},
    "EndpointConfig": {"adapter": _enum(ENDPOINT_ADAPTERS)},
    "MemoryConfig": {"strategy": _enum(MEMORIES.names),
                     "summarizer": lambda: {"x-store": "endpoints", "x-extra": ["self"]}},
    "PromptConfig": {"template": _enum(PROMPTS.names)},
    "Personality": {"salience_add": _enum(SALIENCE.names),
                    "salience_remove": _enum(SALIENCE.names)},
    "StationDef": {"kind": _enum(STATION_KINDS)},
    "ShipMap": {"spawn_room": lambda: {"x-from": "rooms"}},
    "TaskDef": {"steps": lambda: {"x-from": "stations"}},
}


def _target(prop: dict) -> dict:
    """The string node to mark: the item of a list, the non-empty branch of an optional value."""
    if prop.get("type") == "array" and isinstance(prop.get("items"), dict):
        return _target(prop["items"])
    for branch in prop.get("anyOf", []):
        if branch.get("type") != "null":
            return _target(branch)
    return prop


def _mark(model: dict, fields: dict[str, Choice]) -> None:
    for name, choice in fields.items():
        prop = model.get("properties", {}).get(name)
        if prop is None:
            continue
        extra = choice()
        if "x-extra" in extra:
            extra["x-labels"] = {v: LABELS[v] for v in extra["x-extra"] if v in LABELS}
        _target(prop).update(extra)


def with_choices(schema: dict) -> dict:
    """A copy of a model's JSON schema with the known values added (see the module text)."""
    load_plugins()
    out = copy.deepcopy(schema)
    if out.get("title") in CHOICES:
        _mark(out, CHOICES[out["title"]])
    for name, model in out.get("$defs", {}).items():
        if name in CHOICES:
            _mark(model, CHOICES[name])
    return out
