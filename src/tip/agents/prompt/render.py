"""Observed event -> one line of text, from the viewer's perspective.

Wording lives in `event_text.yaml` (prompt store, editable). Keys:
  <type>                  the line for an event type (string.Template, `${name}` placeholders)
  <type>[cond,...]        a variant, used instead of <type> when every condition holds; the first
                          matching variant in file order wins. Conditions are ANDed, separated
                          by ",". A condition is `field` (present and not empty) or
                          `field=value` (the field's text form equals value: booleans are
                          `true`/`false`); `field=_you` holds when the field is the viewer's id.
                          `field` is a payload field, or `actor` when the payload has none
  <type>.<field>          the text of each item of a list-of-objects payload field (the items
                          are joined with ", " and fill `${field}`)
  <type>.<field> (dict)   the same for a dict field: each entry with a non-empty value, as
                          `${key}` and `${value}`, joined with "; "
  _you                    the word used for the viewer's own agent id
  _cloaked                the words shown for a cloaked player (perception payloads carry the
                          key `_cloaked` instead of a name)
  _line                   wraps every rendered line; `${line}` is the event text, `${tick}` the tick
  _line_memory            the same in a player's memory (the runner's renderer: `rough_time`), with
                          `${when}`, roughly when (`_time_*` keys; see EventRenderer.when)
Placeholders: `${tick}`, `${actor}`, `${payload}` (the whole payload) and every top-level payload
field; list fields also give `${field_0}`, `${field_1}`, ... Values render as text: lists joined
with ", ", objects as "key: value" pairs, booleans as true/false, None as empty. A string equal
to the viewer becomes `_you` (never inside speech `text` or a `topic`); a viewer that is not an
agent id (e.g. "spectator") never matches. Any other string equal to an agent id in the
renderer's `names` (agent id -> public name, set by the runner as agents name themselves) becomes
that public name, with the same exceptions; every top-level text field also gives
`${<field>_words}` (the text with "_" shown as spaces, e.g. an action name) and
`${<field>_color}`, its text as given (for an agent field: the color, not the name). Otherwise
names are used exactly as the payload gives them (perception payloads are already redacted under
lights). A line that renders empty omits the event. Unknown placeholders are left as they are.

Order: a code renderer in EVENT_TEXT (`fn(ev, viewer) -> str | None`, None = not handled), then
the yaml template, then the generic fallback `[tick T] <type>: <compact json payload>`.
"""
import json
import re
from pathlib import Path
from string import Template

import yaml

from tip.agents.prompt.template import placeholders, prompt_store
from tip.core.registry import EVENT_TEXT
from tip.perception.observe import ObservedEvent
from tip.rules.base import CLOAKED

_VARIANT = re.compile(r"^(\w+)\[(.*)\]$")
_NO_YOU = frozenset({"text", "topic"})  # free text: never rewritten
SHIPPED_DATA = Path(__file__).resolve().parents[4] / "data"


def load_event_templates(text: str) -> dict[str, str]:
    """Parse `event_text.yaml` content into {key: template}. Bad YAML raises ValueError."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"event_text.yaml: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("event_text.yaml: expected a mapping")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def with_power_texts(templates: dict[str, str], powers_text: str) -> dict[str, str]:
    """`templates` plus a `power_granted[power=<name>]` line for each `<name>_found` text in
    `powers.yaml` (an event_text key of the same name wins). Bad YAML adds nothing."""
    try:
        data = yaml.safe_load(powers_text) or {}
    except yaml.YAMLError:
        return dict(templates)
    out = dict(templates)
    if isinstance(data, dict):
        for key, text in data.items():
            if str(key).endswith("_found") and text:
                out.setdefault(f"power_granted[power={str(key)[:-6]}]", str(text))
    return out


class EventRenderer:
    def __init__(self, templates: dict[str, str], names: dict[str, str] | None = None):
        self.templates = dict(templates)
        self.names: dict[str, str] = dict(names or {})  # agent id -> public name
        # how `who` shows a named player (formats.yaml `player`: ${name}, ${color}); None: name
        self.player_format: str | None = None
        self._you = self.templates.get("_you", "you")
        self._line = self.templates.get("_line", "${line}")
        # A player's memory (rough_time): lines say roughly when, as a person would remember it,
        # instead of the tick (`_line_memory` with `${when}`; see `when`). The runner turns it on
        # and reports each meeting start and end through `note`.
        self.rough_time = False
        self._meetings: list[list[int | None]] = []  # [start tick, end tick or None]
        self._variants: dict[str, list[tuple[list[str], str]]] = {}
        for key, text in self.templates.items():
            if m := _VARIANT.match(key):
                conds = [c.strip() for c in m.group(2).split(",") if c.strip()]
                self._variants.setdefault(m.group(1), []).append((conds, text))

    def who(self, agent: str) -> str:
        """A player as lists show it: `player_format` for one with a public name, else as given."""
        name = self.names.get(agent)
        if name is None or name == agent:
            return agent
        if not self.player_format:
            return name
        return Template(self.player_format).safe_substitute(name=name, color=agent)

    # -- values --
    def _text(self, value, viewer: str, you: bool = True) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, str):
            if not you:
                return value
            if value == CLOAKED:
                return self.templates.get("_cloaked", value)
            return self._you if value == viewer else self.names.get(value, value)
        if isinstance(value, list):
            return ", ".join(self._text(v, viewer, you) for v in value)
        if isinstance(value, dict):
            return ", ".join(f"{self._text(k, viewer, you)}: {self._text(v, viewer, you)}"
                             for k, v in value.items())
        return str(value)

    def _values(self, payload: dict, viewer: str, item_prefix: str | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, value in payload.items():
            you = key not in _NO_YOU
            item_tpl = self.templates.get(f"{item_prefix}.{key}") if item_prefix else None
            if isinstance(value, dict) and item_tpl is not None:
                items = (Template(item_tpl).safe_substitute(
                    key=self._text(k, viewer, False), value=self._text(v, viewer, you))
                    for k, v in value.items() if v not in (None, "", [], {}))
                out[key] = "; ".join(items)
            elif isinstance(value, list) and item_tpl is not None:
                out[key] = ", ".join(
                    Template(item_tpl).safe_substitute(self._values(v, viewer, None))
                    if isinstance(v, dict) else self._text(v, viewer, you) for v in value)
            else:
                out[key] = self._text(value, viewer, you)
            if isinstance(value, str):
                out[f"{key}_words"] = value.replace("_", " ")  # a code in plain words
            if you and isinstance(value, str):
                out[f"{key}_color"] = value  # the text as given: an agent's color, not its name
            if isinstance(value, list):
                for i, v in enumerate(value):
                    out[f"{key}_{i}"] = self._text(v, viewer, you)
        return out

    # -- template choice --
    def _holds(self, cond: str, ev: ObservedEvent, viewer: str) -> bool:
        field, sep, want = (part.strip() for part in cond.partition("="))
        value = ev.payload.get(field, ev.actor if field == "actor" else None)
        if not sep:
            return value not in (None, "", [], {})
        if want == "_you":
            return value == viewer
        return value is not None and self._text(value, viewer, False) == want

    def _template_for(self, ev: ObservedEvent, viewer: str) -> str | None:
        for conds, text in self._variants.get(ev.type, []):
            if all(self._holds(c, ev, viewer) for c in conds):
                return text
        return self.templates.get(ev.type)

    # -- rough time (a player's memory) --
    def note(self, event_type: str, tick: int) -> None:
        """Follow the meetings, for `when`: call with every logged event (others are ignored)."""
        if event_type == "meeting_started":
            self._meetings.append([tick, None])
        elif event_type == "meeting_ended" and self._meetings and self._meetings[-1][1] is None:
            self._meetings[-1][1] = tick

    def when(self, tick: int, phase=None) -> str:
        """Roughly when `tick` was, the way a person remembers it, anchored on the meetings so a
        line never goes stale: `_time_*` texts of event_text.yaml with `${meeting}` (first,
        second, ... from `_time_ordinals`, else the number)."""
        t = self.templates
        in_meeting = getattr(phase, "value", phase) in ("meeting", "voting")
        before = [m for m in self._meetings if m[0] <= tick]
        if not before:
            key = ("_time_start" if tick <= 3 else "_time_early" if tick <= 10 else "_time_late")
            return t.get(key, "")
        n = len(before)
        ordinals = [w.strip() for w in t.get("_time_ordinals", "").split(",") if w.strip()]
        meeting = ordinals[n - 1] if n <= len(ordinals) else str(n)
        start, end = before[-1]
        if in_meeting or end is None or tick < end:
            return Template(t.get("_time_during", "")).safe_substitute(meeting=meeting)
        gap = tick - end
        key = "_time_right_after" if gap <= 2 else "_time_after" if gap <= 8 else "_time_long_after"
        return Template(t.get(key, "")).safe_substitute(meeting=meeting)

    def _wrap(self, line: str, ev: ObservedEvent) -> str:
        line = line.strip()
        if not line:
            return ""
        if self._you and line.startswith(self._you):  # names stay exactly as given
            line = line[0].upper() + line[1:]
        if self.rough_time and "_line_memory" in self.templates:
            when = self.when(ev.tick, ev.phase)
            if when:
                return Template(self.templates["_line_memory"]).safe_substitute(
                    line=line, tick=ev.tick, when=when)
        return Template(self._line).safe_substitute(line=line, tick=ev.tick)

    def render(self, ev: ObservedEvent, viewer: str) -> str:
        if ev.type in EVENT_TEXT.names():
            line = EVENT_TEXT.get(ev.type)(ev, viewer)
            if line is not None:
                return self._wrap(line, ev)
        text = self._template_for(ev, viewer)
        if text is None:
            body = json.dumps(ev.payload, separators=(",", ":"), ensure_ascii=False)
            if (self.rough_time and "${when}" in self.templates.get("_line_memory", "")
                    and (when := self.when(ev.tick, ev.phase))):
                return f"[{when}] {ev.type}: {body}"
            return f"[tick {ev.tick}] {ev.type}: {body}"
        values = {"tick": str(ev.tick), "actor": self._text(ev.actor, viewer),
                  "payload": self._text(ev.payload, viewer),
                  **self._values(ev.payload, viewer, ev.type)}
        return self._wrap(Template(text).safe_substitute(values), ev)


_defaults: dict[Path | None, EventRenderer] = {}


def default_renderer(data_dir: Path | None = None) -> EventRenderer:
    """A renderer over `data_dir`'s effective `event_text.yaml` (custom edits included), or over
    the shipped default next to this package when `data_dir` is None. Cached per path."""
    key = None if data_dir is None else Path(data_dir).resolve()
    if key not in _defaults:
        store = prompt_store(SHIPPED_DATA) if key is None else prompt_store(key)
        text = store.default("event_text.yaml") if key is None else store.snapshot().get("event_text.yaml")
        powers = (store.default("powers.yaml") if key is None else store.snapshot().get("powers.yaml"))
        _defaults[key] = EventRenderer(with_power_texts(load_event_templates(text or ""), powers or ""))
    return _defaults[key]


def render_event(ev: ObservedEvent, viewer: str, renderer: EventRenderer | None = None) -> str:
    return (renderer or default_renderer()).render(ev, viewer)


def _base(name: str) -> str:
    return re.sub(r"_\d+$", "", name)


def _key_parts(key: str) -> tuple[str, str | None]:
    """(base type, item field or None) of an event_text key; variants map to their type."""
    if m := _VARIANT.match(key):
        return m.group(1), None
    base, _, field = key.partition(".")
    return base, field or None


def event_text_warnings(templates: dict[str, str], defaults: dict[str, str]) -> list[str]:
    """Problems in an (edited) event_text mapping that cannot crash a match.

    A variant or item key whose type has no base template (yaml or EVENT_TEXT) is malformed.
    Known placeholders: `tick`, `actor`, `payload`, plus those the shipped `defaults` use for the
    same type (item keys: for the same item key), plus their `_N` forms. `_line` knows `line` and
    `tick`."""
    known_by: dict[str, set[str]] = {"_line": {"line", "tick"}, "_line_memory": {"line", "tick", "when"},
                                     **{k: {"meeting"} for k in ("_time_during", "_time_right_after",
                                                                 "_time_after", "_time_long_after")},
                                     **{k: set() for k in ("_time_start", "_time_early", "_time_late",
                                                           "_time_ordinals")}}
    for key, text in defaults.items():
        base, field = _key_parts(key)
        scope = f"{base}.{field}" if field else base
        known_by.setdefault(scope, set()).update(placeholders(text))
    has_base = {k for k in templates if not _VARIANT.match(k) and "." not in k}
    has_base |= set(EVENT_TEXT.names())
    out = []
    for key, text in templates.items():
        base, field = _key_parts(key)
        if key.startswith("_"):
            known = known_by.get(key, set())
        else:
            if key not in has_base and base not in has_base:
                out.append(f"event_text.yaml: key {key!r} has no base template {base!r}")
            scope = f"{base}.{field}" if field else base
            known = known_by.get(scope, set()) | ({"tick", "actor", "payload"} if not field else set())
        bases = {_base(k) for k in known}
        for name in dict.fromkeys(placeholders(text)):
            if name not in known and _base(name) not in bases:
                out.append(f"event_text.yaml: {key}: unknown placeholder ${{{name}}} (kept as written)")
    return out
