"""Prompt templates: PromptInputs -> RenderedPrompt (system + user text).

Every word of the prompt comes from the prompt store texts (`data/prompts/`), never from here: a
template class only computes placeholder values and fills `system.md`, `user.md`,
`response_<kind>.md`, `session_start.md`, `session_turn.md`, `retry.md`, `retry_no_answer.md` (a seat error or timeout: no error text, so no host or
adapter detail reaches the prompt) and `vote_threshold.md` with `string.Template.safe_substitute`.

Filling (`fill`): `<!-- ... -->` comments are removed first (notes for whoever edits the text,
never sent). Every text gets the same values (`PLACEHOLDERS`). A line holding a placeholder
whose value is empty is dropped; then a heading (`#` line) whose section is left blank is dropped
too, so an empty section disappears with its heading. Unknown placeholders stay as written
(preflight warns about them).

Two yaml texts hold small pieces: `formats.yaml` (`task`: one unfinished task, with `${task}`,
`${step}`, `${steps}`, `${room}`, `${station}`; the room comes from the public map; `player`:
one roster entry for a player with a public name, with `${name}` and `${color}` (a player
without one shows its color); `player_self`: the viewer's own roster entry; `result_<winner>`,
`result_reason_<code>`, `final_role`, `final_dead` / `final_alive`: the after-the-match truth,
filled only for the `final_words` kind) and
`reasons.yaml` (why the agent is asked: reason code -> text, filled like the other texts; an
unknown code shows with "_" replaced by spaces). Values are inserted once, so text inside a value (speech, memory)
is never treated as a placeholder.

The prompt is built only from PromptInputs: the agent's Observation (already filtered by
`can_see`), the public roster (`players`, `names`: colors and the public names chosen so far),
its memory text, its own earlier beliefs, its seat personality (traits, vote
threshold) and public rules/map text. Adapter, endpoint and options are never read, so every
seat type gets the same prompt.

A seat that keeps one ongoing conversation asks for `session=True`: the rendered prompt then also
carries `session` (`SessionPrompt`): `system` (`system.md` without the answer format), `start`
(`session_start.md`, the first turn) and `turn` (`session_turn.md`, every later turn, with the
`new_events` lines since the player's last turn). A missing session text renders empty.
"""
import json
import re
from pathlib import Path
from string import Template

import yaml
from pydantic import BaseModel

from tip.core.config import SeatConfig
from tip.core.registry import PROMPTS
from tip.core.state import Belief
from tip.core.textstore import TextStore
from tip.perception.observe import Observation
from tip.rules.actions.meeting import SPEECH_CAP
from tip.rules.actions.social import TEXT_MAX
from tip.rules.base import CLOAKED
from tip.rules.context import ActionOption
from tip.world.map import ShipMap

_PH = re.compile(r"\$\{(\w+)\}")
_COMMENT = re.compile(r"<!--.*?-->[ \t]*\n?", re.DOTALL)
TASK_FIELDS = frozenset({"task", "step", "steps", "room", "station"})
PLAYER_FIELDS = frozenset({"name", "color"})
INTRODUCTION_FIELDS = frozenset({"player", "text"})
STATUS_FIELDS = frozenset({"player", "status", "stall_ticks"})
ROUND_FIELDS = frozenset({"round", "rounds"})
FINAL_FIELDS = frozenset({"reason", "player", "role", "secret"})
NAMES_FIELDS = frozenset({"names"})  # formats.yaml recent_names


def prompt_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "prompts", (".md", ".yaml"))


class SessionPrompt(BaseModel):
    system: str
    start: str
    turn: str


class RenderedPrompt(BaseModel):
    id: int
    system: str
    user: str
    session: SessionPrompt | None = None


class PromptInputs(BaseModel):
    observation: Observation
    allowed_actions: list[ActionOption]
    kind: str
    reason: str
    memory_text: str
    seat: SeatConfig
    rules_text: str
    map_text: str
    beliefs: dict[str, Belief]
    game_map: ShipMap
    players: list[str] = []  # every agent id (public roster); empty: no roster, ids shown as is
    reserved_names: list[str] = []  # words a public name may not contain (the `name` kind)
    names: dict[str, str] = {}  # agent id -> public name chosen so far
    recent_names: list[str] = []  # names chosen in recent earlier matches (the `name` kind)
    error: str | None = None
    no_answer: bool = False  # the failed attempt got no answer: retry text names no error
    session: bool = False  # also render the ongoing-conversation texts (RenderedPrompt.session)
    new_events: str = ""  # event lines since the player's last turn (session turn text)
    needs: list[str] = []  # extra fields a `name` answer must carry: "backstory", "secret"
    character: str = ""  # the viewer's own backstory ("" = none)
    secret: str = ""  # the viewer's own secret ("" = none)
    character_words: dict[str, str] = {}  # the viewer's keywords (category -> word), `name` kind
    introductions: list[tuple[str, str]] = []  # (agent id, text), in speaking order
    # known only after the match ended (the `final_words` kind; empty before):
    outcome: dict | None = None  # {winner, reason}
    roles: dict[str, str] = {}  # agent id -> role
    impostors: list[str] = []  # the impostor team


def placeholders(text: str) -> list[str]:
    """The `${name}` placeholder names in `text`, in order (`<!-- -->` comments ignored)."""
    return _PH.findall(_COMMENT.sub("", text))


def _level(line: str) -> int:
    stripped = line.lstrip()
    return len(stripped) - len(stripped.lstrip("#")) if stripped.startswith("#") else 0


def _drop_empty_sections(lines: list[str]) -> list[str]:
    out = []
    for i, line in enumerate(lines):
        level = _level(line)
        if level:
            body = []
            for nxt in lines[i + 1:]:
                if 0 < _level(nxt) <= level:
                    break
                body.append(nxt)
            if not any(b.strip() for b in body):
                continue
        out.append(line)
    return out


def load_yaml_text(name: str, text: str) -> dict:
    """A yaml prompt text as a mapping. Bad YAML or a non-mapping raises ValueError."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"{name}: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{name}: expected a mapping")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def parse_character_words(text: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    """(labels, word lists) from `character_words.yaml`: the heading shown for each category, and
    its words (blank ones dropped). Bad YAML gives nothing (preflight reports it)."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return {}, {}
    if not isinstance(data, dict):
        return {}, {}
    labels = data.get("labels")
    labels = {str(k): str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}
    lists = {str(k): [str(w).strip() for w in v if str(w).strip()] for k, v in data.items()
             if k != "labels" and isinstance(v, list)}
    return labels, lists


def strip_comments(text: str) -> str:
    """`text` without its `<!-- ... -->` editing notes (never sent to a model)."""
    return _COMMENT.sub("", text)


def fill(text: str, values: dict[str, str | None]) -> str:
    text = strip_comments(text)
    kept = [line for line in text.splitlines()
            if all(values[n] for n in placeholders(line) if n in values)]
    squeezed: list[str] = []
    for line in _drop_empty_sections(kept):
        if line.strip() or (squeezed and squeezed[-1].strip()):
            squeezed.append(line.rstrip())
    out = Template("\n".join(squeezed)).safe_substitute({k: v or "" for k, v in values.items()})
    return out.strip()


def map_text(game_map: ShipMap) -> str:
    """One line per room: the room and the rooms its corridors lead to (public layout)."""
    return "\n".join(f"- {room}: {', '.join(game_map.neighbors(room))}" for room in game_map.rooms)


def _arg_values(opt: ActionOption) -> dict:
    props = opt.args_schema.get("properties", {})
    out = {}
    for name, schema in props.items():
        kind = schema.get("type", "string")
        if name in opt.choices:
            values = opt.choices[name]
            out[name] = [int(v) for v in values] if kind == "integer" else list(values)
        elif "enum" in schema:
            out[name] = list(schema["enum"])
        else:
            out[name] = kind
    return out


def _action_line(opt: ActionOption, who=lambda agent: agent) -> str:
    """`who` shows an agent id as the prompt names that player (values that are not agent ids
    pass through unchanged)."""
    args = {k: [who(v) if isinstance(v, str) else v for v in vals] if isinstance(vals, list)
            else vals for k, vals in _arg_values(opt).items()}
    hint = f"{opt.hint} (free: does not use your turn)" if opt.free else opt.hint
    line = f"- {opt.type}: {hint}" if hint else f"- {opt.type}"
    return f"{line} | args: {json.dumps(args, ensure_ascii=False)}" if args else line


def _round_text(formats: dict, m: dict) -> str | None:
    """The discussion round for the prompt, counted from 1 ("2 of 3"; the last one says so, from
    formats.yaml `round` / `round_last`; the vote says `round_voting`). The counter moves past the
    last round when its last speaker has spoken, while a reply or raised hand can still follow,
    so the shown round never exceeds the total. None when there is no meeting."""
    if "round" not in m:
        return None
    if m.get("phase") == "voting":
        return formats.get("round_voting", "") or "Voting"
    n, total = m["round"] + 1, m.get("rounds")
    if not isinstance(total, int):
        return str(n)  # the total is not known here
    n = min(n, total)
    key = "round_last" if n >= total else "round"
    return fill(formats.get(key, ""), {"round": str(n), "rounds": str(total)}) or str(n)


def _belief_line(target: str, belief: Belief, who=lambda agent: agent) -> str:
    data = belief.model_dump(exclude_none=True)
    if not data.get("note"):
        data.pop("note", None)
    return f"- {who(target)}: {json.dumps(data, ensure_ascii=False)}"


def _task_station(game_map: ShipMap, task_id: str, step: int) -> tuple[str, str] | None:
    """(station id, room) of the next station for a task at `step`, from the public map."""
    td = game_map.tasks.get(task_id)
    if td is None:
        return None
    wanted = td.steps[step] if td.steps and step < len(td.steps) else None
    for room, stations in game_map.rooms.items():
        for st in stations:
            if st.kind == "task" and (st.id == wanted if wanted else st.params.get("task") == task_id):
                return st.id, room
    return None


def _task_line(fmt: str, game_map: ShipMap, task_id: str, step: int) -> str:
    td = game_map.tasks.get(task_id)
    where = _task_station(game_map, task_id, step)
    values = {"task": task_id, "step": str(step + 1),
              "steps": str(max(1, len(td.steps))) if td else None,
              "station": where[0] if where else None, "room": where[1] if where else None}
    return fill(fmt, values) or task_id


def _who(formats: dict, inp: PromptInputs, agent: str) -> str:
    """How the prompt shows a player: the viewer by `player_self`, a player with a public name by
    `player` (formats.yaml); a player without one, or a text that is not a player on the roster
    (e.g. "someone"), as it is."""
    if agent not in inp.players:
        return agent
    name = inp.names.get(agent)
    if agent == inp.observation.agent_id:
        return fill(formats.get("player_self", ""), {"name": name, "color": agent}) or agent
    return fill(formats.get("player", ""),
                {"name": name if name != agent else None, "color": agent}) or agent


def nanobots_lines(powers_yaml: dict, entries: list[dict], who) -> list[str]:
    """One line per nanobots injection in the player (`nanobots_inside` of powers.yaml, with
    `${holder}`, `${start}`, `${until}`); `who` shows the holder."""
    text = str(powers_yaml.get("nanobots_inside", ""))
    return [line for e in entries if (line := fill(text, {
        "holder": who(e["holder"]), "start": str(e["start"]), "until": str(e["until"])}))]


def _words(code: str) -> str:
    return code.replace("_", " ")


def _join(items) -> str:
    return ", ".join(str(i) for i in items)


@PROMPTS.register("default")
class DefaultTemplate:
    """The shipped template. Section layout and wording are in the texts; see the module doc."""

    FILES = ("character_backstory.md", "character_words.md", "character_secret.md", "character_rules.md", "system.md", "user.md", "session_start.md", "session_turn.md", "retry.md", "retry_no_answer.md", "vote_threshold.md")
    # None = PLACEHOLDERS
    YAML_FILES = {"reasons.yaml": None, "powers.yaml": frozenset({"holder", "start", "until", "first", "last"}), "character_words.yaml": frozenset(), "formats.yaml": TASK_FIELDS | PLAYER_FIELDS | INTRODUCTION_FIELDS | STATUS_FIELDS | ROUND_FIELDS | FINAL_FIELDS | NAMES_FIELDS}
    PLACEHOLDERS = frozenset({
        "agent_id", "kind", "rules", "map", "briefing", "traits", "threshold", "vote_rule",
        "speech_cap", "response_format", "memory", "tick", "phase", "room", "here",
        "tasks_todo", "tasks_done", "intent", "kill_ready_in", "emergency_left", "beliefs",
        "chatter_left", "chatter_next", "chatter_full",
        "meeting_caller", "meeting_reason", "meeting_body", "meeting_round", "meeting_rotation",
        "meeting_hands", "meeting_alive", "reason", "actions", "error", "retry", "message_max",
        "roster", "self_name", "taken_names", "reserved_names", "recent_names", "new_events",
        "backstory_instructions", "words_instructions", "character_words", "secret_instructions", "character", "secret", "character_rules",
        "introductions", "powers", "vote_power_field", "show_proof_field", "meeting_power_field",
        "match_result", "final_roles", "final_impostors", "final_link", "final_stance",
    })

    def __init__(self, texts: dict[str, str]):
        self.texts = dict(texts)
        try:  # parsed once: the words for a cloaked player (`_cloaked` in event_text.yaml)
            self._cloaked = load_yaml_text("event_text.yaml", self.texts.get("event_text.yaml", "")
                                           ).get("_cloaked") or CLOAKED
        except ValueError:
            self._cloaked = CLOAKED

    @classmethod
    def checks(cls, name: str) -> bool:
        """Whether text `name` is filled by this template (so its placeholders are checked)."""
        return name in cls.FILES or (name.startswith("response_") and name.endswith(".md"))

    def _text(self, name: str) -> str:
        return self.texts.get(name, "")

    def _yaml(self, name: str) -> dict:
        try:
            return load_yaml_text(name, self._text(name))
        except ValueError:  # preflight reports it; a render never crashes
            return {}

    def values(self, inp: PromptInputs) -> dict[str, str | None]:
        obs, me, seat = inp.observation, inp.observation.self_view, inp.seat
        formats = self._yaml("formats.yaml")
        task_fmt = formats.get("task", "")
        todo = [_task_line(task_fmt, inp.game_map, t.task_id, t.step)
                for t in me.tasks if not t.done]
        intent = None
        if me.intent is not None:
            args = {k: self._cloaked if v == CLOAKED else v for k, v in me.intent.args.items()}
            intent = f"{me.intent.action} {json.dumps(args, ensure_ascii=False)}" if args \
                else me.intent.action
        m = obs.meeting or {}

        cloaked = self._cloaked

        def who(agent):
            return cloaked if agent == CLOAKED else _who(formats, inp, agent)

        def who_list(agents):
            return _join(who(a) for a in agents)

        def roster_entry(agent):
            status = me.known_out.get(agent)
            if status is None:
                return who(agent)
            word = formats.get(f"status_{status}", status)
            return fill(formats.get("player_out", ""), {"player": who(agent), "status": word}) or who(agent)

        threshold = seat.vote_evidence_threshold
        v: dict[str, str | None] = {
            "agent_id": obs.agent_id, "kind": inp.kind, "rules": inp.rules_text,
            "map": inp.map_text, "briefing": obs.briefing, "traits": seat.traits.strip(),
            "threshold": None if threshold is None else str(threshold),
            "speech_cap": str(SPEECH_CAP), "message_max": str(TEXT_MAX), "memory": inp.memory_text.strip(),
            "tick": str(obs.tick), "phase": _words(obs.phase.value), "room": me.room,
            "here": who_list(me.here), "tasks_todo": _join(todo),
            "tasks_done": _join(t.task_id for t in me.tasks if t.done), "intent": intent,
            "kill_ready_in": None if me.kill_ready_in is None else str(me.kill_ready_in),
            "emergency_left": str(me.emergency_left),
            # the countdown line shows while a refill is due, the "most you can hold" line otherwise
            "chatter_left": str(me.chatter_left),
            "chatter_next": None if me.chatter_next is None else str(me.chatter_next),
            "chatter_full": str(me.chatter_left) if me.chatter_next is None
            and me.chatter_pool is not None and me.chatter_left >= me.chatter_pool else None,
            "beliefs": "\n".join(_belief_line(t, b, who) for t, b in inp.beliefs.items()),
            "meeting_caller": who(m["caller"]) if m.get("caller") else None,
            "meeting_reason": m.get("reason"),
            "meeting_body": who(m["body"]) if m.get("body") else None,
            "meeting_round": _round_text(formats, m),
            "meeting_rotation": who_list(m.get("rotation", [])),
            "meeting_hands": who_list(m.get("hand_queue", [])),
            "meeting_alive": who_list(m.get("rotation", [])),  # everyone alive is in the rotation
            "reason": None,
            "actions": "\n".join(_action_line(o, who) for o in inp.allowed_actions)
            if inp.kind in ("free_roam", "quick_reply") else "",
            "error": None if inp.no_answer else inp.error,
            "roster": _join(roster_entry(a) for a in inp.players),
            "self_name": inp.names.get(obs.agent_id),
            "taken_names": _join(n for a, n in inp.names.items() if a != obs.agent_id)
            if inp.kind == "name" else None,  # per player: user text only
            "reserved_names": _join(inp.reserved_names),
            "recent_names": (fill(formats.get("recent_names", ""), {"names": _join(inp.recent_names)})
                             if inp.kind == "name" and inp.recent_names else ""),
            "new_events": inp.new_events or None,
        }
        v["reason"] = fill(self._yaml("reasons.yaml").get(inp.reason, ""), v) or _words(inp.reason)
        v["vote_rule"] = fill(self._text("vote_threshold.md"), v) if threshold is not None else ""
        retry_file = "retry_no_answer.md" if inp.no_answer else "retry.md"
        v["retry"] = fill(self._text(retry_file), v) if inp.error else ""
        asking = inp.kind == "name"
        v["backstory_instructions"] = (
            fill(self._text("character_backstory.md"), v)
            if asking and "backstory" in inp.needs else "")
        word_labels, _ = parse_character_words(self._text("character_words.yaml"))
        word_lines = ([f"- {word_labels.get(cat, cat)}: {word}"
                       for cat, word in inp.character_words.items() if str(word).strip()]
                      if asking and "backstory" in inp.needs else [])
        v["character_words"] = "\n".join(word_lines)
        v["words_instructions"] = fill(self._text("character_words.md"), v) if word_lines else ""
        v["secret_instructions"] = (
            fill(self._text("character_secret.md"), v)
            if asking and "secret" in inp.needs else "")
        v["character"] = inp.character.strip()
        v["secret"] = inp.secret.strip()
        v["character_rules"] = fill(self._text("character_rules.md"), v) if inp.character.strip() else ""
        intro_fmt = formats.get("introduction", "")
        lines = [fill(intro_fmt, {"player": who(a), "text": text.strip()}) or text.strip()
                 for a, text in inp.introductions if text.strip()]
        lead = formats.get("introductions_lead", "")
        v["introductions"] = "\n".join(([lead] if lead else []) + lines) if lines else ""
        power_texts = self._yaml("powers.yaml")
        v["powers"] = "\n".join(f"- {text}" for text in [
            *(power_texts.get(f"{p}_how", "").strip() for p in me.powers),
            *nanobots_lines(power_texts, me.nanobots_in_you, who)] if text)
        # one optional answer field per held power that adds one (`<power>_vote_field`), and the
        # field that shows an unshown presence record (`show_proof_field`)
        v["vote_power_field"] = "\n".join(
            text for p in me.powers if (text := power_texts.get(f"{p}_vote_field", "").strip()))
        v["show_proof_field"] = (fill(power_texts.get("show_proof_field", "").strip(), {
            "first": str(me.proof_ticks[0][0]), "last": str(me.proof_ticks[-1][0])})
            if me.proof_ready else "")
        # one optional answer field per held power that works on any meeting turn
        # (`<power>_meeting_field`: skip_meeting, anonymous_announcement)
        v["meeting_power_field"] = "\n".join(
            text for p in me.powers if (text := power_texts.get(f"{p}_meeting_field", "").strip()))
        v.update(self._final_values(formats, inp, who, me.alive, me.role, v["secret"]))
        v["response_format"] = fill(self._text(f"response_{inp.kind}.md"), v)
        return v

    @staticmethod
    def _final_values(formats: dict, inp: PromptInputs, who, alive: bool, role: str = "",
                      secret: str = "") -> dict[str, str]:
        """The after-the-match truth (formats.yaml `result_<winner>` with `${reason}` from
        `result_reason_<code>`, `final_role` per player, `final_dead` / `final_alive`) and how
        this player speaks now (`final_stance_<role>_<won|lost>`, else `final_stance_<role>`,
        with `${secret}`); all empty until the match has an outcome (only the `final_words` kind
        gets one)."""
        out = inp.outcome
        if not out:
            return {"match_result": "", "final_roles": "", "final_impostors": "",
                    "final_link": "", "final_stance": ""}
        team = "impostors" if role == "impostor" else "crew" if role == "crew" else role
        result = "won" if out.get("winner") == team else "lost"
        stance = (formats.get(f"final_stance_{role}_{result}", "")
                  or formats.get(f"final_stance_{role}", ""))
        secret_line = fill(formats.get("final_secret", ""), {"secret": secret}) if secret else ""
        code = str(out.get("reason", ""))
        reason = formats.get(f"result_reason_{code}", "") or _words(code)
        role_fmt = formats.get("final_role", "")
        roles = [fill(role_fmt, {"player": who(a), "role": _words(r)}) or f"- {who(a)}: {_words(r)}"
                 for a, r in inp.roles.items()]
        return {
            "match_result": fill(formats.get(f"result_{out.get('winner')}", ""),
                                 {"reason": reason}) or reason,
            "final_roles": "\n".join(roles),
            "final_impostors": _join(who(a) for a in inp.impostors),
            "final_link": formats.get("final_alive" if alive else "final_dead", ""),
            "final_stance": "\n".join(t for t in (stance, secret_line) if t),
        }

    def render(self, inp: PromptInputs, prompt_id: int) -> RenderedPrompt:
        v = self.values(inp)
        session = None
        if inp.session:
            session = SessionPrompt(
                system=fill(self._text("system.md"), {**v, "response_format": ""}),
                start=fill(self._text("session_start.md"), v),
                turn=fill(self._text("session_turn.md"), v))
        return RenderedPrompt(id=prompt_id, system=fill(self._text("system.md"), v),
                              user=fill(self._text("user.md"), v), session=session)
