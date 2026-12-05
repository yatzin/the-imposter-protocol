"""Seat protocol and the two built-in bot seats (scripted, random)."""
import asyncio
import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from tip.agents.decision import DecisionRequest
from tip.agents.llm import ModelIOLog
from tip.core.config import EndpointConfig, MatchConfig, SeatConfig
from tip.core.registry import SEATS
from tip.core.rng import Rng
from tip.rules.actions.meeting import VOTE_POWERS

WORDS = ["hello", "quiet", "suspicious", "task", "saw", "red", "blue", "room", "vent", "alone",
         "moving", "check", "trust", "lying", "where", "body", "fine", "wait", "follow", "alibi"]
# Public names a random bot picks from for the `name` decision (original and neutral).
NAMES = ["Ansel", "Brio", "Calla", "Dax", "Elio", "Fenn", "Gale", "Hollis", "Isla", "Jory",
         "Kestrel", "Lumen", "Marlo", "Nia", "Orrin", "Pax"]
VOTE_POWER_RATE = 0.5  # share of votes in which a bot holding a vote power uses it
FREE_MESSAGE_RATE = 0.3  # share of free-roam answers a random bot adds a message to
QUICK_REPLY_RATE = 0.5  # share of direct messages a random bot answers
GARBAGE = ["not json at all", "{", '{"action": 5}', "```json\n{oops\n```", "[]"]


@dataclass
class SeatContext:
    """Shared resources for seats that talk to endpoints (bots ignore it)."""

    endpoints: dict[str, EndpointConfig]
    io_log: ModelIOLog | None = None
    pools: dict[str, asyncio.Semaphore] = field(default_factory=dict)  # one per endpoint
    transport: httpx.AsyncBaseTransport | None = None  # tests only

    @classmethod
    def build(cls, cfg: MatchConfig, io_log: ModelIOLog | None = None) -> "SeatContext":
        return cls(endpoints=dict(cfg.endpoints), io_log=io_log,
                   pools={n: asyncio.Semaphore(ep.concurrency) for n, ep in cfg.endpoints.items()})


class Seat(Protocol):
    """A registered seat class also provides
    `from_config(seat: SeatConfig, rng: Rng, ctx: SeatContext | None = None) -> Seat`
    (the runner builds seats from `SeatConfig.adapter` through the SEATS registry).
    `wants_prompt`: the runner must set `DecisionRequest.prompt`. `timeout_s`: per-decision
    limit in seconds, or None for no limit. Optional class attribute `has_chat_client = True`:
    instances expose `client` (a `ChatClient`), which `memory.summarizer: self` uses; seat
    classes without it (default False) get their old notes truncated under `self`.
    Optional class attribute `external = True`: the answer comes from outside the process (a
    human or CLI agent), so the runner does not hold a decision slot while waiting for it.
    Optional method `on_outcome(req, status, error)`: called after each attempt with status
    "accepted" (answer valid), "retry" (first attempt failed; `error` says why) or "fallback"
    (retry failed). Exceptions from it are ignored."""

    wants_prompt: bool
    timeout_s: float | None

    async def decide(self, req: DecisionRequest) -> str:
        """Raw text answer to `req`."""
        ...


def _text(item: str | dict) -> str:
    return item if isinstance(item, str) else json.dumps(item)


@SEATS.register("scripted")
class ScriptedSeat:
    """Replays `responses` in order (then "{}", which falls back), or calls a function."""

    wants_prompt = False  # class defaults; the constructor may override per instance
    timeout_s = None

    def __init__(self, responses: list[str | dict] | Callable[[DecisionRequest], str | dict], *,
                 wants_prompt: bool = False, timeout_s: float | None = None):
        self.wants_prompt = wants_prompt
        self.timeout_s = timeout_s
        self._fn = responses if callable(responses) else None
        self._queue = [] if callable(responses) else list(responses)

    @classmethod
    def from_config(cls, seat: SeatConfig, rng: Rng,
                    ctx: SeatContext | None = None) -> "ScriptedSeat":
        """options: {responses: [...]}"""
        return cls(list(seat.options.get("responses", [])))

    async def decide(self, req: DecisionRequest) -> str:
        if self._fn is not None:
            out = self._fn(req)
            if inspect.isawaitable(out):
                out = await out
            return _text(out)
        return _text(self._queue.pop(0)) if self._queue else "{}"


@SEATS.register("random")
class RandomSeat:
    """Picks random legal answers from observation data only; `invalid_rate` mixes in bad ones."""

    wants_prompt = False
    timeout_s = None

    def __init__(self, rng: Rng, invalid_rate: float = 0.0):
        self.rng = rng
        self.invalid_rate = invalid_rate

    @classmethod
    def from_config(cls, seat: SeatConfig, rng: Rng,
                    ctx: SeatContext | None = None) -> "RandomSeat":
        """options: {invalid_rate: float (default 0.0)}"""
        return cls(rng, invalid_rate=float(seat.options.get("invalid_rate", 0.0)))

    def _sentence(self) -> str:
        return " ".join(self.rng.choice(WORDS) for _ in range(self.rng.randint(2, 6)))

    def _arg(self, prop: dict, choices: list[str] | None):
        if choices:
            pick = self.rng.choice(choices)
            return int(pick) if prop.get("type") == "integer" else pick
        if prop.get("enum"):
            return self.rng.choice(prop["enum"])
        if prop.get("type") == "integer":
            lo = prop.get("minimum", 1)
            return self.rng.randint(lo, prop.get("maximum", lo + 2))
        if prop.get("type") == "string":
            return self._sentence()
        return None

    def _say(self, req: DecisionRequest, to: str | None = None) -> dict | None:
        """A message to the room or one person who can be named (`to` first, when it can be);
        None when the `say` action is not on offer (hiding)."""
        opt = next((o for o in req.allowed_actions if o.type == "say"), None)
        if opt is None:
            return None
        here = opt.choices.get("to", [])
        if to is None or to not in here:
            to = self.rng.choice(here) if here and self.rng.random() < 0.5 else None
        return {"to": to, "private": to is not None and self.rng.random() < 0.3,
                "text": self._sentence()}

    def _free_roam(self, req: DecisionRequest) -> dict:
        if not req.allowed_actions:
            return {"action": {"type": "wait", "args": {"ticks": 1}}}
        opt = self.rng.choice(req.allowed_actions)
        args = {}
        for name, prop in opt.args_schema.get("properties", {}).items():
            if (val := self._arg(prop, opt.choices.get(name))) is not None:
                args[name] = val
        out: dict = {"action": {"type": opt.type, "args": args}}
        if self.rng.random() < FREE_MESSAGE_RATE and (say := self._say(req)) is not None:
            out["say"] = say
        return out

    def _quick_reply(self, req: DecisionRequest) -> dict:
        """About half the time, a reply to whoever spoke to this bot last; it keeps its action."""
        speaker = next((e.payload.get("from") for e in reversed(req.observation.events)
                        if e.type == "said" and e.payload.get("to") == req.agent_id), None)
        if self.rng.random() < QUICK_REPLY_RATE and (say := self._say(req, speaker)) is not None:
            return {"say": say}
        return {}

    def _others(self, req: DecisionRequest) -> list[str]:
        rotation = (req.observation.meeting or {}).get("rotation", [])
        return [a for a in rotation if a != req.agent_id]

    def _meeting(self, req: DecisionRequest) -> dict:
        others = self._others(req)
        if req.kind == "vote":
            out = {"vote": self.rng.choice([*others, "skip"])}
            held = [p for p in req.observation.self_view.powers if p in VOTE_POWERS]
            if held and self.rng.random() < VOTE_POWER_RATE:  # draws only while holding one
                out["vote_power"] = self.rng.choice(held)
            return out
        out: dict = {}
        if req.observation.self_view.proof_ready and self.rng.random() < 0.5:
            out["show_proof"] = self.rng.choice(req.observation.self_view.proof_ticks)[0]
        if self.rng.random() < 0.7:
            out["speech"] = self._sentence()
            if others and self.rng.random() < 0.3:
                out["address"] = self.rng.choice(others)
        if req.kind != "reply" and self.rng.random() < 0.3:
            out["raise_hand"] = {}
        return out

    def _name(self, req: DecisionRequest) -> dict:
        """A seeded pick among the NAMES no agent has taken yet (from observed `agent_named`)."""
        taken = {str(e.payload.get("name", "")).casefold() for e in req.observation.events
                 if e.type == "agent_named"}
        free = [n for n in NAMES if n.casefold() not in taken]
        return {"name": self.rng.choice(free)} if free else {}

    def _invalid(self, req: DecisionRequest) -> str:
        if self.rng.random() < 0.5:
            return self.rng.choice(GARBAGE)
        if req.kind == "free_roam":
            return json.dumps({"action": {"type": "no_such_action", "args": {}}})
        if req.kind == "vote":
            return json.dumps({"vote": "nobody"})
        return self.rng.choice(GARBAGE)

    async def decide(self, req: DecisionRequest) -> str:
        if self.invalid_rate and self.rng.random() < self.invalid_rate:
            return self._invalid(req)
        if req.kind == "name":
            return json.dumps(self._name(req))
        if req.kind in ("introduce", "final_words"):
            return "{}"  # bots pass on the introduction and the final words
        if req.kind == "quick_reply":
            return json.dumps(self._quick_reply(req))
        body = self._free_roam(req) if req.kind == "free_roam" else self._meeting(req)
        return json.dumps(body)
