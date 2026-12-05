"""Decision schema, validation and the world-only `decision` log event.

Event:
  decision  world-only (visible_to=(), public False), actor = deciding agent
            {agent, kind, reason, raw (first MAX_RAW chars), parsed (DecisionResponse dump or
             None), retries, fallback, error?, warnings?, request: {observation,
             allowed_actions, kind, reason}}
            `warnings` lists what the lenient parse of optional fields fixed or dropped.
            Reducer: agent.last_decision_tick = event.tick; parsed beliefs are merged into
            state.beliefs[agent] (per target, latest wins).

Agent references (`vote`, `address`, `raise_hand.target`, `beliefs` keys, and action args whose
allowed values are agent ids) accept an agent id or its public name (`agent_named`), ignoring
case and surrounding whitespace, and are normalized to the agent id before validation.

Validation: `action` (free roam; may be left out when a `say` is given and an action is
running, which then keeps running; optional in a `quick_reply`, where it replaces the running
action from the next tick), `vote` and `name` (`Engine.validate_name`) are strict. The
optional fields are lenient, so a bad one never costs the agent its legal action: `reasoning` /
`plan` are coerced to text and truncated (REASONING_MAX / PLAN_MAX); `beliefs` drops unknown
agents, non-object entries, non-numeric scales and unknown keys, and clamps numeric scales to
0..100. Each fix is a warning.

Messy meeting output is repaired too (Ruling Y):
  json         text that is not JSON falls back to the first balanced top-level `{...}` object
               (string/escape aware, one linear pass), so prose or trailing text around it is ok
  speech       non-text is converted to JSON text; null stays None (`name` likewise)
  address      non-text or an unknown agent is dropped; the match to an agent ignores case
  raise_hand   true -> {}; false -> None; text -> {"reason": text}; an object keeps its keys but
               loses a `target` that is not an agent; anything else is dropped
  say          anything but an object, or one that is not a valid message (unknown fields, no
               text), is dropped; `to` is matched to an agent; used in free roam and quick replies
  vote         text is matched to an agent ignoring case; "skip", "none", "no one" (any case,
               surrounding whitespace ignored) mean "skip"; legality is still checked strictly
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, PrivateAttr, ValidationError

from tip.agents.prompt.template import RenderedPrompt
from tip.core.events import Event, NewEvent
from tip.core.registry import REDUCERS
from tip.core.state import Belief, GameState
from tip.perception.observe import Observation
from tip.rules.context import SKIP_WORDS, ActionCall, ActionOption, SayCall
from tip.rules.engine import Engine

__all__ = ["Belief", "DecisionRequest", "DecisionResponse", "parse_and_validate", "fallback",
           "decision_event"]

Kind = Literal["free_roam", "quick_reply", "speak", "hand", "reply", "vote", "name",
             "introduce", "final_words"]


class DecisionRequest(BaseModel):
    match_id: str
    agent_id: str
    kind: Kind
    observation: Observation
    allowed_actions: list[ActionOption]
    response_schema: dict
    error: str | None = None
    reason: str  # why the agent is being asked
    prompt: RenderedPrompt | None = None  # the rendered prompt, for seats that read text
    needs: list[str] = []  # `name` kind: extra fields the answer must carry ("backstory", "secret")


class DecisionResponse(BaseModel):
    reasoning: str = ""
    action: ActionCall | None = None
    say: SayCall | None = None  # a message (free roam: a free message; quick_reply: the reply)
    plan: str | None = None
    speech: str | None = None
    address: str | None = None
    raise_hand: dict | None = None
    vote: str | None = None
    vote_power: Literal["double_vote", "emergency_veto"] | None = None  # `vote` kind: a power held
    show_proof: int | None = None  # discussion kinds: a tick to prove where I was (proof_of_presence)
    skip_meeting: bool = False  # meeting kinds: sit this meeting out (power skip_meeting)
    want_replies: bool = False  # `final_words` from a person: ask every AI player to reply, then ask again
    announce: str | None = None  # meeting kinds: an anonymous announcement (power anonymous_announcement)
    beliefs: dict[str, Belief] = {}
    name: str | None = None  # the `name` kind: the agent's chosen public name
    backstory: str | None = None  # the `name` kind: the character's backstory (when needed)
    secret: str | None = None  # the `name` kind: an impostor-team player's secret (when needed)
    _warnings: list[str] = PrivateAttr(default_factory=list)  # set by parse_and_validate


_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n?(.*?)\n?\s*```$", re.DOTALL)


def _strip_fences(raw: str) -> str:
    text = raw.strip()
    m = _FENCE.match(text)
    return m.group(1).strip() if m else text


MAX_RAW = 20_000
REASONING_MAX = 4000
PLAN_MAX = 1000
_SKIP_WORDS = SKIP_WORDS
_DISPLAY = re.compile(r"^(.+?)\s*\(([^()]+)\)$")  # "Name (Color)", as prompts show players
_BELIEF_KEYS = ("suspicion", "trust", "note")


def _text(value, limit: int, field: str, warnings: list[str]) -> str:
    if not isinstance(value, str):
        value = json.dumps(value)
        warnings.append(f"{field}: not text, converted")
    if len(value) > limit:
        warnings.append(f"{field}: truncated to {limit} chars")
        value = value[:limit]
    return value


def _belief(target: str, raw, warnings: list[str]) -> dict | None:
    if not isinstance(raw, dict):
        warnings.append(f"beliefs.{target}: not an object, dropped")
        return None
    out: dict = {}
    for key, value in raw.items():
        where = f"beliefs.{target}.{key}"
        if key not in _BELIEF_KEYS:
            warnings.append(f"{where}: unknown key, dropped")
        elif key == "note":
            out["note"] = value if isinstance(value, str) else "" if value is None else json.dumps(value)
        elif value is None:
            out[key] = None
        elif isinstance(value, bool) or not isinstance(value, int | float) or value != value:
            warnings.append(f"{where}: not a number, dropped")
        else:
            clamped = int(round(min(100.0, max(0.0, value))))
            if clamped != value:
                warnings.append(f"{where}: {value!r} clamped to {clamped}")
            out[key] = clamped
    return out


def _agent_id(value: str, state: GameState) -> str | None:
    """The agent whose id or public name equals `value` ignoring case and surrounding
    whitespace, else None (no fuzziness). Ids win over names. The display form
    `Name (Color)` works too when the name and the color agree."""
    value = value.strip()
    if value in state.agents:
        return value
    folded = value.casefold()
    found = (next((a for a in state.agents if a.casefold() == folded), None)
             or next((a for a, n in state.names.items() if n.casefold() == folded), None))
    if found is None and (m := _DISPLAY.match(value)):
        agent, shown = _agent_id(m.group(2), state), m.group(1).strip().casefold()
        if agent is not None and state.names.get(agent, agent).casefold() == shown:
            found = agent
    return found


def _say(value, state: GameState, warnings: list[str]) -> dict | None:
    """A `say` answer as a message dict, or None (dropped, with a warning) when it is not one."""
    if value is None:
        return None
    if not isinstance(value, dict):
        warnings.append("say: not an object, dropped")
        return None
    out = dict(value)
    to = out.get("to")
    if isinstance(to, str):
        match = _agent_id(to, state) if to.strip() else None
        if match is not None and match != to:
            warnings.append(f"say.to: {to!r} matched to {match!r}")
        out["to"] = match if match is not None else (to if to.strip() else None)
    try:
        say = SayCall.model_validate(out)
    except ValidationError as e:
        err = e.errors()[0]
        loc = ".".join(str(p) for p in err["loc"]) or "say"
        warnings.append(f"say: {loc}: {err['msg']}, dropped")
        return None
    if not say.text.strip():
        warnings.append("say: empty text, dropped")
        return None
    return say.model_dump()


def _raise_hand(value, state: GameState, warnings: list[str]) -> dict | None:
    if value is None or isinstance(value, dict) and "target" not in value:
        return value
    if value is True:
        warnings.append("raise_hand: true, converted to {}")
        return {}
    if value is False:
        warnings.append("raise_hand: false, dropped")
        return None
    if isinstance(value, str):
        warnings.append("raise_hand: text, converted to a reason")
        return {"reason": value}
    if isinstance(value, dict):
        target = value["target"]
        match = _agent_id(target, state) if isinstance(target, str) else None
        if match == target:
            return value
        if match is not None:
            warnings.append(f"raise_hand.target: {target!r} matched to {match!r}")
            return {**value, "target": match}
        warnings.append("raise_hand.target: not an agent id, dropped")
        return {k: v for k, v in value.items() if k != "target"}
    warnings.append("raise_hand: not an object, dropped")
    return None


def _first_object(text: str) -> str | None:
    """The first balanced top-level `{...}` substring of `text`, or None. One linear pass,
    ignoring braces inside JSON strings."""
    start = text.find("{")
    if start < 0:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def _lenient(data: dict, state: GameState, warnings: list[str]) -> dict:
    """A copy of `data` with the optional fields made valid (see the module docstring)."""
    data = dict(data)
    if "reasoning" in data:
        data["reasoning"] = ("" if data["reasoning"] is None
                             else _text(data["reasoning"], REASONING_MAX, "reasoning", warnings))
    if data.get("plan") is not None:
        data["plan"] = _text(data["plan"], PLAN_MAX, "plan", warnings)
    if data.get("speech") is not None and not isinstance(data["speech"], str):
        data["speech"] = json.dumps(data["speech"])
        warnings.append("speech: not text, converted")
    if data.get("name") is not None and not isinstance(data["name"], str):
        data["name"] = json.dumps(data["name"])
        warnings.append("name: not text, converted")
    for field in ("backstory", "secret"):
        if data.get(field) is not None and not isinstance(data[field], str):
            data[field] = json.dumps(data[field])
            warnings.append(f"{field}: not text, converted")
    if data.get("address") is not None:
        address = data["address"]
        match = _agent_id(address, state) if isinstance(address, str) else None
        if match is None:
            warnings.append("address: not an agent id, dropped")
        elif match != address:
            warnings.append(f"address: {address!r} matched to {match!r}")
        data["address"] = match
    if "say" in data:
        data["say"] = _say(data["say"], state, warnings)
    if "raise_hand" in data:
        data["raise_hand"] = _raise_hand(data["raise_hand"], state, warnings)
    if isinstance(data.get("vote"), str):
        vote = data["vote"]
        if vote.strip().casefold() in _SKIP_WORDS:
            match = "skip"
        else:
            match = _agent_id(vote, state) or vote
        if match != vote:
            warnings.append(f"vote: {vote!r} matched to {match!r}")
        data["vote"] = match
    if data.get("vote_power") is not None and data["vote_power"] not in ("double_vote",
                                                                        "emergency_veto"):
        warnings.append("vote_power: not a vote power, ignored")
        data["vote_power"] = None
    if "show_proof" in data:
        tick = data["show_proof"]
        if isinstance(tick, str) and tick.strip().isdigit():
            tick = int(tick.strip())
        if tick is not None and (isinstance(tick, bool) or not isinstance(tick, int)):
            if tick is not False:
                warnings.append("show_proof: not a tick number, ignored")
            tick = None
        data["show_proof"] = tick
    if "want_replies" in data and not isinstance(data["want_replies"], bool):
        warnings.append("want_replies: not true or false, ignored")
        data["want_replies"] = False
    if "skip_meeting" in data and not isinstance(data["skip_meeting"], bool):
        warnings.append("skip_meeting: not true or false, ignored")
        data["skip_meeting"] = False
    if "announce" in data and data["announce"] is not None and (
            not isinstance(data["announce"], str) or not data["announce"].strip()):
        warnings.append("announce: not a message, ignored")
        data["announce"] = None
    if "beliefs" in data:
        beliefs = data["beliefs"]
        if beliefs is None:
            beliefs = {}
        elif not isinstance(beliefs, dict):
            warnings.append("beliefs: not an object, dropped")
            beliefs = {}
        kept = {}
        for key, raw in beliefs.items():
            target = _agent_id(key, state) if isinstance(key, str) else None
            if target is None:
                warnings.append(f"beliefs.{key}: unknown agent, dropped")
            elif (belief := _belief(target, raw, warnings)) is not None:
                if target != key:
                    warnings.append(f"beliefs.{key}: matched to {target!r}")
                kept[target] = belief
        data["beliefs"] = kept
    return data


def _agent_args(data: dict, req: DecisionRequest, state: GameState, warnings: list[str]) -> dict:
    """`data` with free-roam action args normalized to agent ids: an arg whose allowed values
    (`ActionOption.choices`) do not include the given text, but include the agent it names."""
    action = data.get("action")
    if not isinstance(action, dict) or not isinstance(action.get("args"), dict):
        return data
    opt = next((o for o in req.allowed_actions if o.type == action.get("type")), None)
    if opt is None:
        return data
    args = dict(action["args"])
    for key, value in args.items():
        choices = opt.choices.get(key)
        if not choices or not isinstance(value, str) or value in choices:
            continue
        match = _agent_id(value, state)
        if match is not None and match in choices:
            warnings.append(f"action.args.{key}: {value!r} matched to {match!r}")
            args[key] = match
    return {**data, "action": {**action, "args": args}}


def parse_and_validate(raw: str, req: DecisionRequest, engine: Engine,
                       state: GameState) -> tuple[DecisionResponse | None, str | None]:
    """(response, None) when `raw` is a legal answer to `req`, else (None, error message).

    Never raises, whatever the seat sent (hostile text, failing plug-in validators)."""
    try:
        return _parse_and_validate(raw, req, engine, state)
    except Exception as e:  # noqa: BLE001  (a seat must never be able to crash the match)
        return None, f"invalid response: {type(e).__name__}"


def _parse_and_validate(raw: str, req: DecisionRequest, engine: Engine,
                        state: GameState) -> tuple[DecisionResponse | None, str | None]:
    if not isinstance(raw, str):
        return None, "response must be text"
    if len(raw) > MAX_RAW:
        return None, "response too long"
    warnings: list[str] = []
    text = _strip_fences(raw)
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError) as e:
        error = f"not valid JSON: {type(e).__name__}"
        chunk = _first_object(text)
        if chunk is None:
            return None, error
        try:
            data = json.loads(chunk)
        except (ValueError, TypeError, RecursionError):
            return None, error
        warnings.append("json: extracted the first object from surrounding text")
    if not isinstance(data, dict):
        return None, "response must be a JSON object"
    if req.kind in ("free_roam", "quick_reply"):
        data = _agent_args(data, req, state, warnings)
    try:
        resp = DecisionResponse.model_validate(_lenient(data, state, warnings))
    except ValidationError as e:
        err = e.errors()[0]
        loc = ".".join(str(p) for p in err["loc"]) or "response"
        return None, f"invalid response: {loc}: {err['msg']}"
    resp._warnings = warnings
    if resp.say is not None and req.kind not in ("free_roam", "quick_reply"):
        warnings.append(f"say: not used in {req.kind}, dropped")
        resp.say = None
    me = state.agents.get(req.agent_id)
    if resp.vote_power is not None and (
            req.kind != "vote" or me is None or resp.vote_power not in me.powers):
        warnings.append(f"vote_power: {resp.vote_power!r} cannot be used now, ignored")
        resp.vote_power = None
    if resp.show_proof is not None and req.kind not in ("speak", "hand", "reply"):
        warnings.append(f"show_proof: not used in {req.kind}, ignored")
        resp.show_proof = None
    if resp.show_proof is not None and resp.show_proof not in {
            t for t, _ in req.observation.self_view.proof_ticks}:
        warnings.append(f"show_proof: no record for tick {resp.show_proof}, ignored")
        resp.show_proof = None
    meeting_kinds = ("speak", "hand", "reply", "vote")
    if resp.skip_meeting and (req.kind not in meeting_kinds or me is None
                              or "skip_meeting" not in me.powers):
        warnings.append("skip_meeting: cannot be used now, ignored")
        resp.skip_meeting = False
    if resp.want_replies and req.kind != "final_words":
        warnings.append(f"want_replies: not used in {req.kind}, ignored")
        resp.want_replies = False
    if resp.announce is not None and (req.kind not in meeting_kinds or me is None
                                      or "anonymous_announcement" not in me.powers):
        warnings.append("announce: cannot be used now, ignored")
        resp.announce = None
    if req.kind == "free_roam":
        if resp.action is None:
            if resp.say is None or me is None or me.intent is None:
                return None, "free roam needs an `action`"
        elif (reason := engine.validate(state, req.agent_id, resp.action)) is not None:
            return None, reason
    elif req.kind == "quick_reply":
        if (resp.action is not None
                and (reason := engine.validate(state, req.agent_id, resp.action)) is not None):
            return None, reason
    elif req.kind == "vote":
        agent = state.agents.get(resp.vote) if resp.vote is not None else None
        if resp.vote != "skip" and (agent is None or not agent.alive):
            return None, f"`vote` must be an alive agent id or \"skip\", got {resp.vote!r}"
    elif req.kind == "name":
        if not isinstance(resp.name, str):
            return None, "`name` is required"
        if (reason := engine.validate_name(state, req.agent_id, resp.name)) is not None:
            return None, reason
        for field in req.needs:
            value = getattr(resp, field, None)
            if not isinstance(value, str) or not value.strip():
                return None, f"`{field}` is required"
        for field in ("backstory", "secret"):
            if field not in req.needs:
                setattr(resp, field, None)
    return resp, None


def fallback(kind: str) -> DecisionResponse:
    if kind == "free_roam":
        return DecisionResponse(action=ActionCall(type="wait", args={"ticks": 1}))
    if kind == "vote":
        return DecisionResponse(vote="skip")
    if kind == "quick_reply":
        return DecisionResponse()  # no reply, no new action
    if kind == "name":
        return DecisionResponse()  # no name: the agent keeps its color
    return DecisionResponse(speech="")


def decision_event(req: DecisionRequest, raw: str, parsed: DecisionResponse | None, retries: int,
                   used_fallback: bool, error: str | None = None,
                   prompt_id: int | None = None) -> NewEvent:
    """The world-only `decision` event for one finished decision (shared with the runner).
    `prompt_id` (the final attempt's line in `prompts.jsonl`) is omitted when None, so seats that
    take no prompt keep their event bytes."""
    obs = req.observation
    dump = parsed.model_dump(mode="json") if parsed is not None else None
    if dump is not None:  # character and say fields appear only when given, so older logs keep their bytes
        for key in ("backstory", "secret", "say", "vote_power", "announce", "show_proof"):
            if dump[key] is None:
                del dump[key]
        for key in ("skip_meeting", "want_replies"):
            if dump[key] is False:
                del dump[key]
    payload = {
        "agent": req.agent_id, "kind": req.kind, "reason": req.reason, "raw": raw[:MAX_RAW],
        "parsed": dump,
        "retries": retries, "fallback": used_fallback,
        "request": {"observation": obs.model_dump(mode="json"),
                    "allowed_actions": [o.model_dump(mode="json") for o in req.allowed_actions],
                    "kind": req.kind, "reason": req.reason},
    }
    if prompt_id is not None:
        payload["prompt_id"] = prompt_id
    if error is not None:
        payload["error"] = error
    if parsed is not None and parsed._warnings:
        payload["warnings"] = list(parsed._warnings)
    return NewEvent(tick=obs.tick, phase=obs.phase, type="decision", actor=req.agent_id,
                    payload=payload)


@REDUCERS.register("decision")
def _decision(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.payload["agent"]]
    agent.last_decision_tick = event.tick
    parsed = event.payload.get("parsed")
    if parsed and parsed.get("beliefs"):
        mine = state.beliefs.setdefault(agent.id, {})
        for target, belief in parsed["beliefs"].items():
            mine[target] = Belief.model_validate(belief)
    return state
