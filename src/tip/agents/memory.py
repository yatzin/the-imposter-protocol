"""Per-agent memory: what an agent saw and did, compacted by a neutral summarizer when it grows.

Memory is built only from the agent's own `Observation`s (already filtered by `can_see`) and its
own decisions, so a summarizer's input obeys the same no-leak rule as a prompt. Wording of the
summary comes from `summarizer.md` in the prompt store, passed in by the caller.
"""
import time
from typing import Literal, Protocol

from pydantic import BaseModel

from tip.agents.decision import DecisionResponse
from tip.agents.llm import ChatClient, LLMError, ModelIOLog, strip_think
from tip.agents.prompt.render import EventRenderer, render_event
from tip.core.events import NewEvent, Phase
from tip.core.registry import MEMORIES
from tip.perception.observe import Observation

TARGET_FRACTION = 0.6
_MEETING_PHASES = (Phase.MEETING, Phase.VOTING)
_NOT_REMEMBERED = ("character_created", "character_seeded", "introduction")  # they live in the system text
# What a failed decision looks like in the agent's own notes, per kind (wording kept in Python
# for now; moves to the prompt texts later).
_NO_ANSWER = {"free_roam": "(no valid answer; you waited)",
              "speak": "(no valid answer; you stayed silent)",
              "reply": "(no valid answer; you stayed silent)",
              "hand": "(no valid answer; you stayed silent)",
              "vote": "(no valid answer; you skipped the vote)",
              "quick_reply": "(you did not reply)"}


class MemoryEntry(BaseModel):
    kind: Literal["obs", "self", "meeting", "summary"]
    tick: int
    text: str


class MemorySummary(BaseModel):
    agent: str
    method: Literal["neutral", "self", "truncate"]
    first_tick: int
    last_tick: int
    entries: int
    input: str  # the exact summarizer input
    text: str
    error: str | None = None


class Summarizer(Protocol):
    name: Literal["neutral", "self"]

    async def summarize(self, text: str) -> str: ...


class ChatSummarizer:
    """Summarizes through a chat endpoint. Holds no wording: `system` is the summarizer.md text."""

    def __init__(self, client: ChatClient, name: Literal["neutral", "self"],
                 io_log: ModelIOLog | None, seat_label: str, system: str):
        self.client = client
        self.name = name
        self.io_log = io_log
        self.seat_label = seat_label
        self.system = system

    async def summarize(self, text: str) -> str:
        ep = self.client.endpoint
        record = {"seat": self.seat_label, "purpose": "summary",
                  "params": {"model": ep.model, "temperature": 0.0,
                             "max_tokens": ep.max_tokens, "json_mode": False},
                  "input": text, "response": None, "finish_reason": None, "usage": {},
                  "latency_ms": 0, "error": None}
        start = time.monotonic()
        try:
            reply = await self.client.chat(self.system, text, temperature=0.0, json_mode=False)
            record.update(response=reply.content, finish_reason=reply.finish_reason,
                          usage=reply.usage, latency_ms=reply.latency_ms)
            if reply.reasoning_chars is not None:
                record["reasoning_chars"] = reply.reasoning_chars
            if reply.finish_reason == "length":
                raise LLMError("summary truncated at max_tokens")
            out = strip_think(reply.content)
            if not out:
                raise LLMError("empty summary")
            return out
        except BaseException as e:
            record["error"] = str(e) or type(e).__name__
            if isinstance(e, LLMError) and e.body:
                record["error_body"] = e.body
            record["latency_ms"] = record["latency_ms"] or int((time.monotonic() - start) * 1000)
            raise
        finally:
            if self.io_log is not None:
                self.io_log.write(record)


def _length(texts: list[str]) -> int:
    return sum(len(t) for t in texts) + max(0, len(texts) - 1)


@MEMORIES.register("full_then_summarize")
class FullThenSummarize:
    def __init__(self, agent_id: str, budget_tokens: int, renderer: EventRenderer | None = None):
        self.agent_id = agent_id
        self.budget_tokens = budget_tokens
        self.renderer = renderer
        self.entries: list[MemoryEntry] = []
        self._tick = 0

    def observe(self, obs: Observation) -> None:
        self._tick = obs.tick
        for ev in obs.events:
            if ev.type in _NOT_REMEMBERED:
                continue
            line = render_event(ev, self.agent_id, self.renderer)
            if line:
                kind = "meeting" if ev.phase in _MEETING_PHASES else "obs"
                self.entries.append(MemoryEntry(kind=kind, tick=ev.tick, text=line))

    def record_decision(self, kind: str, resp: DecisionResponse, fallback: bool) -> str | None:
        """Remember the decision; returns the note stored (None for a name)."""
        if kind == "introduce":
            return None  # the public `introduction` event is shown under Introductions instead
        if kind == "final_words":
            return None  # the match is over: nothing is asked after it
        if kind == "name":
            return None  # the public `agent_named` event that follows is remembered instead
        if fallback:
            text = _NO_ANSWER.get(kind, _NO_ANSWER["free_roam"])
        elif kind == "vote":
            text = f"You voted: {self._who(resp.vote or 'skip')}"
        elif resp.action is not None:
            args = "".join(f" {k}={self._who(v) if isinstance(v, str) else v}"
                           for k, v in resp.action.args.items())
            plan = f" (plan: {resp.plan})" if resp.plan else ""
            text = f"You chose: {resp.action.type}{args}{plan}"
        elif resp.speech:
            text = f"You said: {resp.speech}"
        elif resp.say is not None:
            text = f"You said: {resp.say.text}"
        elif resp.raise_hand:
            text = "You raised your hand"
        else:
            text = _NO_ANSWER.get(kind, _NO_ANSWER["free_roam"])
        self.entries.append(MemoryEntry(kind="self", tick=self._tick, text=text))
        return text

    def _who(self, agent: str) -> str:
        """An agent id as prompts show players (`Name (Color)`); other text unchanged."""
        return self.renderer.who(agent) if self.renderer is not None else agent

    def _ordered(self) -> list[MemoryEntry]:
        return ([e for e in self.entries if e.kind == "summary"]
                + [e for e in self.entries if e.kind != "summary"])

    def text(self) -> str:
        return "\n".join(e.text for e in self._ordered())

    def tokens(self) -> int:
        return len(self.text()) // 4

    def _pick(self) -> list[MemoryEntry]:
        """Oldest obs/self entries, then meeting entries, then old summaries, until the rest
        fits in 60% of the budget."""
        target = int(self.budget_tokens * TARGET_FRACTION) * 4 + 3  # len // 4 <= target tokens
        remaining = [e.text for e in self._ordered()]
        picked: list[MemoryEntry] = []
        tiers = (("obs", "self"), ("meeting",), ("summary",))
        for kinds in tiers:
            for e in [e for e in self._ordered() if e.kind in kinds]:
                if _length(remaining) <= target:
                    return picked
                remaining.remove(e.text)
                picked.append(e)
        return picked

    async def compact(self, summarizer: Summarizer | None) -> MemorySummary | None:
        if self.tokens() <= self.budget_tokens:
            return None
        picked = self._pick()
        if not picked:
            return None
        text_in = "\n".join(e.text for e in picked)
        notes = sum(1 for e in picked if e.kind != "summary")
        method, error = "truncate", None
        out = f"({notes} older notes dropped)"
        if summarizer is not None:
            try:
                out, method = await summarizer.summarize(text_in), summarizer.name
            except Exception as e:  # model output must never crash a match
                error = str(e) or type(e).__name__
        else:
            error = "no summarizer"
        ids = {id(e) for e in picked}
        self.entries = [e for e in self.entries if id(e) not in ids]
        room = self.budget_tokens * 4 - _length([e.text for e in self._ordered()]) - 1
        out = out[:max(0, room)]  # the memory must end within the budget
        ticks = [e.tick for e in picked]
        at = sum(1 for e in self.entries if e.kind == "summary")  # after older summaries
        self.entries.insert(at, MemoryEntry(kind="summary", tick=max(ticks), text=out))
        return MemorySummary(agent=self.agent_id, method=method, first_tick=min(ticks),
                             last_tick=max(ticks), entries=notes, input=text_in,
                             text=out, error=error)


def summary_event(s: MemorySummary, tick: int, phase: Phase) -> NewEvent:
    return NewEvent(tick=tick, phase=phase, type="memory_summary", actor=s.agent,
                    payload=s.model_dump(), visible_to=(), public=False)
