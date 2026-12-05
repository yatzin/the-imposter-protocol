"""MatchRunner: drives one match from setup to outcome, logging every event.

Loop: setup -> naming round (when `rules.self_naming`: each seat, in `cfg.seats` order and one at
a time, makes one `name` decision; the answer goes through `Engine.name_agent`, an invalid name is
retried once, then the agent keeps its color; `checkpoint("naming")` after each; no tick passes;
a prompted seat's request carries `needs` = backstory (+ secret for impostor-team players) when
`rules.backstories`, and a given backstory is logged as a private `character_created`)
-> introductions round (when `rules.introductions`: each seat in `cfg.seats` order makes one
`introduce` decision, an empty answer is a pass; `checkpoint("introduction")` after each)
-> until an outcome (event ticks are not strictly increasing in the log: quick replies and their
decision are logged after `tick_ended`, stamped with the tick before; order everything by seq):
  FREE_ROAM: every agent `should_decide` (with its seat's own salience) names a reason for is
    asked (concurrently, at most `rules.max_concurrent_decisions` at a time); each answer is
    validated, retried once with `error` set, then replaced by the fallback. All first attempts
    of a tick run together, then all retries (so a retry waits for every first attempt of the
    tick), so prompt ids follow the tick's seeded order (`Engine.tick_order`). Decision events (each after its agent's `memory_summary`, if any) are
    logged in that order, then `resolve_tick` runs and its events are logged.
    Agents not asked keep their intents. A `say` in an answer goes out as that agent's free
    message at the start of the tick. After the tick resolves, each player spoken to directly
    (`Engine.quick_reply_asks`) is asked once for a `quick_reply` (reason `spoken_to`); the reply
    is logged at once and its optional action becomes that agent's call at the next tick, where
    the agent is not asked again for the reasons that reply answered. Then `checkpoint("tick")`.
    Free actions: an answer whose action is free (`Engine.is_free`) is applied at once
    (`Engine.apply_free`, logged right after the decision) and the agent is asked again in the
    same tick (reason `free_power_used`), at most `FREE_USES_MAX` times per tick; a `say` in such
    an answer is held and goes out with the tick (the first `say` of the tick wins). When an agent
    has a second action this tick (`extra_action`, an overclock), the tick is split:
    `Engine.first_pass` resolves every first action and is logged, then those agents are asked
    (reason `second_action`) on that intermediate state, then `Engine.finish_tick` resolves the
    second actions, the hooks and `tick_ended` (a fallback answer gives no second action).
    Re-asks run in rounds, in the order of the first asks. Quick replies are offered no free
    actions.
  MEETING / VOTING: `next_turn` -> one decision -> `apply_meeting_response` -> log ->
    `checkpoint("meeting_turn")`.
-> final words (when `rules.final_words`: each prompted seat, out-of-game players first, then
survivors, each group in `cfg.seats` order, makes one `final_words` decision; an empty answer is a
pass, a text is cut to `SPEECH_CAP`; `checkpoint("final_words")` after each; bots are not asked;
the outcome never changes).
A seat can never crash the match: exceptions, timeouts (`seat.timeout_s`) and invalid output
count as invalid answers.

Seats with `wants_prompt` get a memory (built only from their own observations and decisions)
and a rendered prompt per attempt, written to `prompts.jsonl` (id counter from 1). The prompt
texts are read once, when the runner is built; that snapshot (`prompt_texts.json`) and the
resolved seat personalities (`personalities.json`) are saved in the log folder. Seats without
`wants_prompt` (bots) get none of this, so their `events.jsonl` keeps its bytes.

`replace_seat` hands a seat to another adapter mid-match (only when asked: bots-only runs never
call it, so they stay deterministic) and logs a world-only `seat_handover` event.
"""
import asyncio
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from tip.agents.decision import (MAX_RAW, DecisionRequest, DecisionResponse, decision_event,
                                 fallback, parse_and_validate)
from tip.agents.llm import ChatClient, ModelIOLog
from tip.agents.memory import ChatSummarizer, Summarizer, summary_event
from tip.agents.prompt import (EventRenderer, PromptInputs, fill, load_event_templates,
                               load_yaml_text, map_text, parse_character_words,
                               prompt_store, render_event, with_power_texts)
from tip.agents.schedule import should_decide
from tip.agents.seats import Seat, SeatContext
from tip.core.config import EndpointConfig, MatchConfig, SeatConfig
from tip.core.events import NewEvent, Phase
from tip.core.log import MatchLog
from tip.core.registry import MEMORIES, MODES, PROMPTS, ROLES, SEATS, PluginNotFound, load_plugins
from tip.core.rng import Rng
from tip.core.state import GameState, Outcome, apply
from tip.core.stores import resolve_map_path
from tip.perception.observe import build_observation
from tip.rules.actions.meeting import MEETING_PHASES
from tip.rules.context import ActionCall
from tip.rules.engine import FREE_USES_MAX, Engine
from tip.rules.powers import extra_action
from tip.runner.controller import RunController
from tip.runner.preflight import validate_config
from tip.runner.words import draw_character_words, recent_names
from tip.world.map import ShipMap, load_map

SEAT_ERROR = "seat error:"  # error prefix for a seat exception/timeout (not a parse error)
PROMPTS_FILE = "prompts.jsonl"
PROMPT_TEXTS_FILE = "prompt_texts.json"
PERSONALITIES_FILE = "personalities.json"
SEAT_KNOBS = ("traits", "budget_multiplier", "hand_raise_limit", "vote_evidence_threshold",
              "temperature_offset", "salience")


def build_seats(cfg: MatchConfig, ctx: SeatContext | None = None) -> dict[str, Seat]:
    """One seat per SeatConfig via the SEATS registry; each gets `Rng(seed).child("seat:<color>")`
    and the shared `ctx` (default `SeatContext.build(cfg, None)`).
    Raises ValueError naming the seat for an unknown adapter."""
    load_plugins()
    rng = Rng(cfg.seed)
    ctx = ctx or SeatContext.build(cfg, None)
    seats: dict[str, Seat] = {}
    for sc in cfg.seats:
        try:
            cls = SEATS.get(sc.adapter)
        except PluginNotFound:
            raise ValueError(f"seat {sc.color}: unknown adapter {sc.adapter!r} "
                             f"(known: {', '.join(SEATS.names())})") from None
        seats[sc.color] = cls.from_config(sc, rng.child(f"seat:{sc.color}"), ctx)
    return seats


def _yaml_or_empty(name: str, text: str) -> dict:
    """A yaml prompt text as a mapping; {} when it does not parse (preflight reports that)."""
    try:
        return load_yaml_text(name, text)
    except ValueError:
        return {}


# talk after the last words: at most this many reply rounds per match (a person keeps asking)
AFTER_ROUNDS = 50

class _BoundedSummarizer:
    """A summarizer whose calls are cut off after `timeout` seconds (None: no limit). A timeout
    raises, which the memory treats like any failed summary (it truncates instead)."""

    def __init__(self, inner: Summarizer, timeout: float | None):
        self.inner, self.timeout, self.name = inner, timeout, inner.name

    async def summarize(self, text: str) -> str:
        return await asyncio.wait_for(self.inner.summarize(text), self.timeout)


def _summarizer_timeout(summarizer: Summarizer) -> float | None:
    """The `timeout_s` of the endpoint behind a chat summarizer (None: unknown or no limit)."""
    endpoint = getattr(getattr(summarizer, "client", None), "endpoint", None)
    return getattr(endpoint, "timeout_s", None)


@dataclass
class _Decision:
    """One decision in progress: request, attempts so far, and events to log before it."""

    req: DecisionRequest
    prompted: bool
    before: list[NewEvent] = field(default_factory=list)  # memory_summary, logged first
    prompt_id: int | None = None
    raw: str = ""
    parsed: DecisionResponse | None = None
    error: str | None = None
    first_error: str | None = None
    retries: int = 0


class MatchRunner:
    def __init__(self, cfg: MatchConfig, seats: dict[str, Seat], log: MatchLog,
                 controller: RunController | None = None, *, data_dir: Path = Path("data"),
                 game_map: ShipMap | None = None, io_log: ModelIOLog | None = None,
                 summarizers: dict[str, Summarizer] | None = None,
                 seat_ctx: SeatContext | None = None):
        """`game_map` (already loaded) overrides loading `data_dir / cfg.map`. `summarizers`
        (agent -> Summarizer) replaces the ones built from `cfg.memory.summarizer` (tests).
        `seat_ctx`: the seats' shared context (endpoint pools, transport, io_log), reused by
        the memory summarizer. `io_log` defaults to `seat_ctx.io_log`."""
        load_plugins()
        validate_config(cfg, data_dir=data_dir)  # warnings: the CLI already printed them
        missing = [s.color for s in cfg.seats if s.color not in seats]
        if missing:
            raise ValueError(f"no seat for: {', '.join(missing)}")
        self.cfg = cfg
        self.seats = seats
        self.log = log
        self.controller = controller or RunController(cfg.run_mode)
        if game_map is None:
            game_map = load_map(resolve_map_path(cfg.map, Path(data_dir)))
        self.engine = Engine(cfg, game_map, Rng(cfg.seed))
        self.state = GameState()
        self._schema = DecisionResponse.model_json_schema()
        self._observed: dict[str, int] = {}  # agent -> last seq shown in its observation
        self._roam_seq = 0  # last seq before the previous free-roam decision round
        self._quick_calls: dict[str, ActionCall] = {}  # quick-reply actions, taken next tick
        self._quick_answered: set[str] = set()  # answered a quick reply in the last tick
        # Opaque id sent to seats. Not the log folder name (`<ts>-<seed>`): seed + code would
        # reveal every role. Random per runner and never logged, so events stay deterministic.
        self.match_id = uuid.uuid4().hex
        self._seat_cfg = {sc.color: sc for sc in cfg.seats}
        self.io_log = io_log if io_log is not None else (seat_ctx.io_log if seat_ctx else None)
        self.seat_ctx = seat_ctx or SeatContext.build(cfg, self.io_log)  # for replace_seat
        self.memories: dict = {}  # agent -> memory (MEMORIES plug-in), prompted seats only
        self.summarizers: dict[str, Summarizer] = {}
        self._prompt_count = 0
        self._fallback_notes: dict[str, str] = {}  # session seats: failed-answer note for next turn
        self._prompts_fh = None
        self._words_used: dict[str, set[str]] = {}  # category -> character keywords dealt so far
        self._prompted = {c for c, seat in seats.items() if getattr(seat, "wants_prompt", False)}
        if self._prompted:
            self._setup_prompts(Path(data_dir), seat_ctx, summarizers)

    # -- prompt setup (AI matches only) --
    def _setup_prompts(self, data_dir: Path, seat_ctx: SeatContext | None,
                       summarizers: dict[str, Summarizer] | None) -> None:
        """Snapshot the prompt texts once (edits apply from the next match), build the template,
        rules/map text, event renderer and summarizers, and save the snapshot + personalities."""
        cfg = self.cfg
        self._texts = prompt_store(data_dir).snapshot()
        self._template = PROMPTS.get(cfg.prompt.template)(self._texts)
        mode = MODES.get(cfg.mode)()
        self._rules_text = mode.rules_text(cfg, self._texts) if hasattr(mode, "rules_text") else ""
        self._map_text = map_text(self.engine.map)
        self._renderer = EventRenderer(with_power_texts(
            load_event_templates(self._texts.get("event_text.yaml", "")),
            self._texts.get("powers.yaml", "")))
        # self lines in memory show players as the prompt does (formats.yaml `player`)
        self._renderer.player_format = _yaml_or_empty(
            "formats.yaml", self._texts.get("formats.yaml", "")).get("player")
        self._renderer.rough_time = True  # memory says roughly when (event_text.yaml _line_memory)
        self._reserved = self.engine.reserved_words()
        # names from the latest earlier matches in the same folder, so players pick fresh ones
        self._recent_names = recent_names(self.log.path.parent, skip=self.log.path)
        self.summarizers = (dict(summarizers) if summarizers is not None
                            else self._build_summarizers(seat_ctx))
        self._write_json(PROMPT_TEXTS_FILE, self._texts)
        self._write_json(PERSONALITIES_FILE, {sc.color: self._knobs(sc) for sc in cfg.seats})

    def _knobs(self, sc) -> dict:
        """A seat's effective personality knobs: a seat value of None means the rules' value."""
        rules = self.cfg.rules.model_dump(mode="json")
        return {k: rules.get(k) if v is None else v
                for k, v in sc.model_dump(mode="json", include=set(SEAT_KNOBS)).items()}

    def _write_json(self, name: str, data: dict) -> None:
        (self.log.path / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8", newline="\n")

    def _build_summarizers(self, seat_ctx: SeatContext | None) -> dict[str, Summarizer]:
        """`memory.summarizer` names an endpoint with `base_url` and `model`: one neutral
        ChatSummarizer per prompted seat over that endpoint (sharing the seats' pool for it).
        `"self"`: each seat's own `client`, for seat classes with `has_chat_client`. Otherwise
        none (old notes are truncated). A call that fails later is recorded and truncated."""
        name = self.cfg.memory.summarizer
        system = fill(self._texts.get("summarizer.md", ""), {})  # strips the editing notes
        neutral = None
        ep = self.cfg.endpoints.get(name) if name != "self" else None
        if ep is not None and ep.base_url and ep.model:
            pool = (seat_ctx.pools.get(name) if seat_ctx else None) \
                or asyncio.Semaphore(max(1, ep.concurrency))
            neutral = ChatClient(ep, pool, seat_ctx.transport if seat_ctx else None)
        out: dict[str, Summarizer] = {}
        for color in sorted(self._prompted):
            seat = self.seats[color]
            client = getattr(seat, "client", None)                 if name == "self" and getattr(seat, "has_chat_client", False) else None
            if client is not None:
                out[color] = ChatSummarizer(client, "self", self.io_log, color, system)
            elif neutral is not None:
                out[color] = ChatSummarizer(neutral, "neutral", self.io_log, color, system)
        return out

    def replace_seat(self, color: str, seat_cfg: SeatConfig,
                     endpoint: tuple[str, EndpointConfig] | None = None) -> None:
        """Hand `color` to a new seat built from `seat_cfg` (through SEATS, with
        `Rng(seed).child("seat:<color>:handover")` and the runner's seat context, plus
        `endpoint` (name, config) when given). An external old seat delegates to the new one,
        so a decision it is waiting on is answered by the new seat. Logs a world-only
        `seat_handover` event. Raises ValueError (nothing changed) when the seat cannot be built."""
        if color not in self.seats:
            raise ValueError(f"no seat {color!r}")
        try:
            cls = SEATS.get(seat_cfg.adapter)
        except PluginNotFound:
            raise ValueError(f"unknown player type {seat_cfg.adapter!r} "
                             f"(known: {', '.join(SEATS.names())})") from None
        if getattr(cls, "wants_prompt", False) and not self._prompted:
            raise ValueError("this match was started without prompts; "
                             "it can only hand seats to bots")
        ctx = self.seat_ctx
        before = (dict(ctx.endpoints), dict(ctx.pools))
        if endpoint is not None:
            name, ep = endpoint
            ctx.endpoints[name] = ep
            ctx.pools.setdefault(name, asyncio.Semaphore(ep.concurrency))
        try:
            new = cls.from_config(seat_cfg, Rng(self.cfg.seed).child(f"seat:{color}:handover"),
                                  ctx)
        except Exception:
            ctx.endpoints, ctx.pools = before  # nothing changed
            raise
        old = self.seats[color]
        if getattr(old, "external", False):
            old.delegate_to(new)
        self.seats[color] = new
        self._seat_cfg[color] = seat_cfg
        if getattr(new, "wants_prompt", False):
            self._prompted.add(color)
        personality = seat_cfg.personality if isinstance(seat_cfg.personality, str) else None
        self._log_applying([NewEvent(
            tick=self.state.tick, phase=self.state.phase, type="seat_handover",
            payload={"color": color, "adapter": seat_cfg.adapter,
                     "endpoint": endpoint[0] if endpoint is not None else None,
                     "personality": personality})])

    async def run(self) -> Outcome:
        try:
            self._log_applying(self.engine.setup())
            if self.cfg.rules.self_naming:
                await self._naming_round()
            if self.cfg.rules.introductions:
                await self._introductions_round()
            while self.state.outcome is None:
                if self.state.phase == Phase.FREE_ROAM:
                    await self._free_roam_tick()
                    await self.controller.checkpoint("tick")
                elif self.state.phase in MEETING_PHASES:
                    await self._meeting_turn()
                    await self.controller.checkpoint("meeting_turn")
                else:
                    raise RuntimeError(f"no outcome in phase {self.state.phase.value}")
            if self.cfg.rules.final_words:
                await self._final_words_round()
        finally:
            self.log.close()
            if self._prompts_fh is not None:
                self._prompts_fh.close()
                self._prompts_fh = None
        return self.state.outcome

    # -- logging --
    def _log(self, new: list[NewEvent], state: GameState) -> None:
        """Log events the engine already applied to `state`, which becomes the runner state."""
        for ne in new:
            self.log.append(ne)
            self._note_time(ne)
        self.state = state

    def _note_time(self, ne: NewEvent) -> None:
        renderer = getattr(self, "_renderer", None)  # rough times in memory follow the meetings
        if renderer is not None:
            renderer.note(ne.type, ne.tick)

    def _log_applying(self, new: list[NewEvent]) -> None:
        for ne in new:
            apply(self.state, self.log.append(ne))
            self._note_time(ne)

    # -- phases --
    async def _naming_round(self) -> None:
        for sc in self.cfg.seats:
            needs = self._character_needs(sc.color)
            if needs and self.cfg.rules.character_words:
                self._seed_character(sc.color)
            events, parsed = await self._decide(sc.color, "name", "naming", asyncio.Semaphore(1),
                                                needs)
            self._log_applying(events)
            new, error = self.engine.name_agent(self.state, sc.color, parsed.name)
            if error is not None:  # a validated answer is valid; never stall on it anyway
                new, _ = self.engine.name_agent(self.state, sc.color, None)
            self._log_applying(new)
            if parsed.backstory:
                self._log_applying(self.engine.create_character(
                    self.state, sc.color, parsed.backstory,
                    parsed.secret if "secret" in needs else None))
            if self._prompted:
                self._renderer.names = dict(self.state.names)
            await self.controller.checkpoint("naming")

    def _seed_character(self, agent: str) -> None:
        """Deal `agent` its character keywords (seeded; no word repeats across players while
        the list has more) and log them privately, before its naming decision."""
        _, lists = parse_character_words(self._texts.get("character_words.yaml", ""))
        words = draw_character_words(lists, Rng(self.cfg.seed).child(f"words:{agent}"),
                                     self._words_used, self.cfg.rules.curveball_chance)
        if words:
            self._log_applying(self.engine.seed_character(self.state, agent, words))

    def _character_needs(self, agent: str) -> list[str]:
        """The extra fields a prompted seat's `name` answer must carry; bots get none."""
        if not (self.cfg.rules.backstories and agent in self._prompted
                and getattr(self.seats[agent], "wants_prompt", False)):
            return []
        team = ROLES.get(self.state.agents[agent].role)().team
        return ["backstory", "secret"] if team == "impostor" else ["backstory"]

    async def _introductions_round(self) -> None:
        for sc in self.cfg.seats:
            events, parsed = await self._decide(sc.color, "introduce", "introductions",
                                                asyncio.Semaphore(1))
            self._log_applying(events)
            self._log_applying(self.engine.introduce(self.state, sc.color, parsed.speech))
            await self.controller.checkpoint("introduction")

    async def _final_words_round(self) -> None:
        """After the outcome: each prompted seat says one public message; out-of-game players
        first, then the survivors, each group in seat order. Bots are not asked (they would pass),
        so bots-only logs keep their bytes."""
        speakers = [sc.color for sc in self.cfg.seats
                    if sc.color in self._prompted
                    and getattr(self.seats[sc.color], "wants_prompt", False)]
        alive = self.state.agents
        asking: list[str] = []  # people who asked everyone to reply
        for color in ([c for c in speakers if not alive[c].alive]
                      + [c for c in speakers if alive[c].alive]):
            events, parsed = await self._decide(color, "final_words", "final_words",
                                                asyncio.Semaphore(1))
            self._log_applying(events)
            self._log_applying(self.engine.final_words(self.state, color, parsed.speech))
            if self._is_person(color) and parsed.want_replies and (parsed.speech or "").strip():
                asking.append(color)
            await self.controller.checkpoint("final_words")
        await self._after_words(speakers, asking)

    def _is_person(self, color: str) -> bool:
        return self._seat_cfg[color].adapter == "human"

    async def _after_words(self, speakers: list[str], asking: list[str]) -> None:
        """Talk after the last words, for as long as a person wants it: while someone asked for
        replies (`want_replies` with a message), every AI speaker replies once (reason
        `final_reply`), then each person who asked is asked again (reason `final_more`) and may
        ask again. Stops when nobody asks, or after AFTER_ROUNDS rounds."""
        ais = [c for c in speakers if not self._is_person(c)]
        rounds = 0
        while asking and ais and rounds < AFTER_ROUNDS:
            rounds += 1
            for color in ais:
                events, parsed = await self._decide(color, "final_words", "final_reply",
                                                    asyncio.Semaphore(1))
                self._log_applying(events)
                self._log_applying(self.engine.final_words(self.state, color, parsed.speech,
                                                           after=rounds))
                await self.controller.checkpoint("final_words")
            again: list[str] = []
            for color in asking:
                events, parsed = await self._decide(color, "final_words", "final_more",
                                                    asyncio.Semaphore(1))
                self._log_applying(events)
                self._log_applying(self.engine.final_words(self.state, color, parsed.speech,
                                                           after=rounds))
                if parsed.want_replies and (parsed.speech or "").strip():
                    again.append(color)
                await self.controller.checkpoint("final_words")
            asking = again

    # reasons a quick reply that chose an action has already answered
    _ANSWERED = frozenset({"addressed", "no_intent", "intent_failed", "max_idle"})

    def _salience(self, agent: str) -> list[str] | None:
        """The wake-up reasons for `agent` now: its seat's own, minus what its quick reply
        answered last tick (`addressed`; and, when it chose an action, the "decide something"
        reasons)."""
        own = self._seat_cfg[agent].salience
        if agent not in self._quick_answered:
            return own
        skip = self._ANSWERED if agent in self._quick_calls else {"addressed"}
        return [r for r in (self.cfg.rules.salience if own is None else own) if r not in skip]

    async def _free_roam_tick(self) -> None:
        state = self.state
        new_events = self.log.events(since_seq=self._roam_seq)
        self._roam_seq += len(new_events)
        rules = self.cfg.rules
        asks = [(a, reason) for a in self.engine.tick_order(state)
                if (reason := should_decide(
                    state, a, new_events, rules, salience=self._salience(a),
                    talk_now=getattr(self.seats[a], "wants_to_talk", False))) is not None]
        sem = asyncio.Semaphore(max(1, rules.max_concurrent_decisions))
        calls, says = dict(self._quick_calls), {}
        self._quick_calls, self._quick_answered = {}, set()
        chosen: set[str] = set()  # agents whose (first) action this tick is chosen
        free_asks: dict[str, int] = {}
        round_ = [(a, reason) for a, reason in asks]
        while round_:
            decided = await self._decide_many([(a, "free_roam", r) for a, r in round_], sem)
            again = []
            for (agent, _), (events, parsed) in zip(round_, decided, strict=True):
                self._log_applying(events)
                if parsed.say is not None:
                    says.setdefault(agent, parsed.say)  # one free message per tick: the first
                action = parsed.action
                if action is None:
                    continue
                if self.engine.is_free(action):
                    self._log(*self.engine.apply_free(self.state, agent, action))
                    free_asks[agent] = free_asks.get(agent, 0) + 1
                    if free_asks[agent] <= FREE_USES_MAX:
                        again.append((agent, "free_power_used"))
                elif agent not in chosen:
                    calls[agent] = action
                    chosen.add(agent)
            round_ = again
        if not any(extra_action(self.state, a) for a in chosen):
            events, state = self.engine.resolve_tick(self.state, calls, says)
            self._log(events, state)
            await self._quick_replies(events, sem)
            return
        first = self.engine.first_pass(self.state, calls, says)
        self._log(first.events, first.state)
        extra = await self._second_actions(first, sem)
        rest, state = self.engine.finish_tick(self.state, first, extra)
        self._log(rest, state)
        await self._quick_replies(first.events + rest, sem)

    async def _second_actions(self, first, sem: asyncio.Semaphore) -> dict[str, ActionCall]:
        """After the first pass: ask each agent with a second action (reason `second_action`)
        on the intermediate state, so its choices and checks follow its first action. A free
        answer is applied and the agent asked again (within the free-use limit); a fallback
        answer gives no second action."""
        extra: dict[str, ActionCall] = {}
        round_ = self.engine.second_action_asks(self.state, first)
        tries: dict[str, int] = {}
        while round_:
            decided = await self._decide_many([(a, "free_roam", "second_action") for a in round_],
                                              sem)
            again = []
            for agent, (events, parsed) in zip(round_, decided, strict=True):
                self._log_applying(events)  # a `say` now is dropped: one message per tick
                action = parsed.action
                if action is None or events[-1].payload["fallback"]:
                    continue
                if self.engine.is_free(action):
                    self._log(*self.engine.apply_free(self.state, agent, action))
                    tries[agent] = tries.get(agent, 0) + 1
                    if tries[agent] <= FREE_USES_MAX:
                        again.append(agent)
                else:
                    extra[agent] = action
            round_ = again
        return extra

    async def _quick_replies(self, tick_events: list[NewEvent], sem: asyncio.Semaphore) -> None:
        """Ask each player spoken to directly this tick for one quick reply, log the answers in
        order, and keep any action they chose for the next tick."""
        asks = self.engine.quick_reply_asks(self.state, tick_events)
        if not asks:
            return
        decided = await self._decide_many([(a, "quick_reply", "spoken_to") for a in asks], sem)
        for agent, (events, parsed) in zip(asks, decided, strict=True):
            self._log_applying(events)
            if events[-1].payload["fallback"]:
                continue  # a seat error or timeout: the player keeps its `addressed` wake-up
            self._quick_answered.add(agent)
            if parsed.say is not None:
                self._log(*self.engine.apply_quick_reply(self.state, agent, parsed.say))
            if parsed.action is not None and not self.engine.is_free(parsed.action):
                self._quick_calls[agent] = parsed.action  # free actions are not offered here

    async def _meeting_turn(self) -> None:
        turn = self.engine.next_turn(self.state)
        if turn is None:
            raise RuntimeError("meeting phase without a next turn")
        events, parsed = await self._decide(turn.agent_id, turn.kind, f"meeting_{turn.kind}",
                                            asyncio.Semaphore(1))
        self._log_applying(events)
        self._log(*self.engine.apply_meeting_response(
            self.state, turn, speech=parsed.speech, address=parsed.address,
            raise_hand=parsed.raise_hand, vote=parsed.vote, vote_power=parsed.vote_power,
            show_proof=parsed.show_proof, skip_meeting=parsed.skip_meeting,
            announce=parsed.announce))

    # -- decisions --
    async def _ask(self, req: DecisionRequest) -> tuple[str, DecisionResponse | None, str | None]:
        req = self._narrow(req)
        seat = self.seats[req.agent_id]
        timeout = getattr(seat, "timeout_s", None)
        try:
            raw = await asyncio.wait_for(seat.decide(req), timeout)
        except TimeoutError as e:
            if timeout is not None:
                return "", None, f"{SEAT_ERROR} timed out after {timeout}s"
            return "", None, f"{SEAT_ERROR} TimeoutError: {str(e)[:200]}"
        except Exception as e:  # noqa: BLE001  (a seat must never crash the match)
            return "", None, f"{SEAT_ERROR} {type(e).__name__}: {str(e)[:200]}"
        req = self._narrow(req)  # the seat may have been handed over while it was asked
        parsed, error = parse_and_validate(raw, req, self.engine, self.state)
        return (raw if isinstance(raw, str) else repr(raw))[:MAX_RAW], parsed, error

    def _narrow(self, req: DecisionRequest) -> DecisionRequest:
        """Drop `needs` the seat answering now is not asked for (it was handed to a bot)."""
        if req.kind != "name" or not req.needs:
            return req
        keep = [n for n in req.needs if n in self._character_needs(req.agent_id)]
        return req if keep == req.needs else req.model_copy(update={"needs": keep})

    def _prepare(self, agent: str, kind: str, reason: str,
                 needs: list[str] | None = None) -> _Decision:
        """Build the request from what the agent has not seen yet; feed it to its memory."""
        state = self.state
        since = self._observed.get(agent, 0)
        unseen = self.log.events(since_seq=since)
        req = DecisionRequest(
            match_id=self.match_id, agent_id=agent, kind=kind,
            observation=build_observation(state, unseen, agent, since_seq=since,
                                          refill_ticks=self.cfg.rules.chatter_refill_ticks,
                                          chatter_pool=self.cfg.rules.chatter_pool,
                                          meeting_rounds=self.cfg.rules.meeting_rounds,
                                          history=self.log.events()),
            allowed_actions=self._allowed(agent, kind),
            response_schema=self._schema, reason=reason,
            needs=needs or [])
        self._observed[agent] = since + len(unseen)
        d = _Decision(req=req, prompted=agent in self._prompted)
        if d.prompted:
            self._memory(agent).observe(req.observation)
        return d

    def _allowed(self, agent: str, kind: str) -> list:
        """The actions offered: free roam all; a quick reply all but the free ones (its action
        is taken next tick, as the agent's action); other decisions none."""
        if kind == "free_roam":
            return self.engine.allowed_actions(self.state, agent)
        if kind == "quick_reply":
            return [o for o in self.engine.allowed_actions(self.state, agent) if not o.free]
        return []

    def _memory(self, agent: str):
        if agent not in self.memories:
            self.memories[agent] = MEMORIES.get(self.cfg.memory.strategy)(
                agent, self.cfg.memory.budget_tokens, self._renderer)
        return self.memories[agent]

    async def _compact(self, d: _Decision, sem: asyncio.Semaphore) -> None:
        """A summary from compacting the agent's memory becomes a world-only event."""
        if not d.prompted:
            return
        agent, obs = d.req.agent_id, d.req.observation
        async with sem:
            summarizer = self.summarizers.get(agent)
            if summarizer is not None:
                summarizer = _BoundedSummarizer(summarizer, _summarizer_timeout(summarizer))
            summary = await self._memory(agent).compact(summarizer)
        if summary is not None:
            d.before.append(summary_event(summary, obs.tick, obs.phase))

    def _render(self, d: _Decision, retry: bool = False) -> None:
        """Count a retry; for a prompted seat, render the next prompt (new id) and log it."""
        if retry:
            d.retries = 1
        if not d.prompted:
            return
        d.req = req = self._narrow(d.req)
        agent = req.agent_id
        self._prompt_count += 1
        session = bool(getattr(self.seats[agent], "wants_session", False))
        new_events = ""
        if session and not retry:
            lines = [line for ev in req.observation.events
                     if ev.type not in ("introduction", "character_created",
                                         "character_seeded")  # shown in the system text
                     and (line := render_event(ev, agent, self._renderer))]
            if (note := self._fallback_notes.pop(agent, None)):
                lines.insert(0, note)  # plain seats see this in their memory
            new_events = "\n".join(lines)
        prompt = self._template.render(PromptInputs(
            observation=req.observation, allowed_actions=req.allowed_actions, kind=req.kind,
            reason=req.reason, memory_text=self._memory(agent).text(),
            seat=self._seat_cfg[agent], rules_text=self._rules_text, map_text=self._map_text,
            beliefs=self.state.beliefs.get(agent, {}), game_map=self.engine.map,
            players=list(self.state.agents), names=dict(self.state.names),
            reserved_names=self._reserved if req.kind == "name" else [],
            recent_names=getattr(self, "_recent_names", []) if req.kind == "name" else [],
            error=d.error if retry else None,
            no_answer=bool(retry and d.error and d.error.startswith(SEAT_ERROR)),
            session=session, new_events=new_events, needs=list(req.needs),
            character=self.state.characters.get(agent, {}).get("backstory", ""),
            secret=self.state.characters.get(agent, {}).get("secret", ""),
            character_words=dict(self.state.character_words.get(agent, {})),
            introductions=list(self.state.introductions.items()),
            **self._final_facts(req.kind)),
            self._prompt_count)
        d.prompt_id = prompt.id
        if self._prompts_fh is None:
            self._prompts_fh = open(self.log.path / PROMPTS_FILE, "a", encoding="utf-8",
                                    newline="\n")
        record = {"id": prompt.id, "agent": agent, "tick": req.observation.tick,
                  "kind": req.kind, "attempt": d.retries + 1, "system": prompt.system,
                  "user": prompt.user}
        if prompt.session is not None:
            record["session"] = prompt.session.model_dump()
        self._prompts_fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._prompts_fh.flush()
        d.req = req.model_copy(update={"prompt": prompt})

    def _final_facts(self, kind: str) -> dict:
        """The truth told once the match is over (`final_words` prompts only): the outcome, every
        player's role and who was on the impostor team. Never given before the end."""
        outcome = self.state.outcome
        if kind != "final_words" or outcome is None:
            return {}
        agents = self.state.agents
        return {"outcome": outcome.model_dump(mode="json"),
                "roles": {a: s.role for a, s in agents.items()},
                "impostors": [a for a, s in agents.items()
                              if ROLES.get(s.role)().team == "impostor"]}

    async def _attempt(self, d: _Decision, sem: asyncio.Semaphore) -> None:
        """Ask once; the retry carries the first attempt's error. External seats (a human's
        thinking time) do not hold a decision slot."""
        req = d.req.model_copy(update={"error": d.error}) if d.retries else d.req
        if getattr(self.seats[req.agent_id], "external", False):
            d.raw, d.parsed, error = await self._ask(req)
        else:
            async with sem:
                d.raw, d.parsed, error = await self._ask(req)
        if d.retries:
            d.error = error or d.first_error  # the retry's error, else the one that caused it
        else:
            d.error = d.first_error = error
        status = "accepted" if d.parsed is not None else ("fallback" if d.retries else "retry")
        hook = getattr(self.seats[req.agent_id], "on_outcome", None)
        if hook is not None:
            try:
                hook(req, status, error)
            except Exception:  # noqa: BLE001  (a seat hook must never crash the match)
                pass

    def _finish(self, d: _Decision) -> tuple[list[NewEvent], DecisionResponse]:
        used_fallback = d.parsed is None
        parsed = fallback(d.req.kind) if used_fallback else d.parsed
        if d.prompted:
            note = self._memory(d.req.agent_id).record_decision(d.req.kind, parsed, used_fallback)
            if used_fallback and note and getattr(self.seats[d.req.agent_id], "wants_session",
                                                  False):
                self._fallback_notes[d.req.agent_id] = note
        event = decision_event(d.req, d.raw, parsed, d.retries, used_fallback, d.error,
                               prompt_id=d.prompt_id)
        return [*d.before, event], parsed

    async def _decide_many(self, asks: list[tuple[str, str, str]], sem: asyncio.Semaphore,
                           needs: list[str] | None = None
                           ) -> list[tuple[list[NewEvent], DecisionResponse]]:
        """Finished decisions for `asks` ((agent, kind, reason), in order), each as (events to
        log in order: any memory_summary, then the decision event; the response).

        Steps, each over every ask before the next (seat calls at most `sem` at a time):
        prepare in order, compact memories, render first prompts in order, first attempts,
        render retry prompts in order, retries (so a retry waits for every first attempt), then
        fallback. Prompt ids and `prompts.jsonl` lines therefore follow the order of `asks`."""
        pending = [self._prepare(agent, kind, reason, needs) for agent, kind, reason in asks]
        await asyncio.gather(*(self._compact(d, sem) for d in pending))
        for d in pending:
            self._render(d)
        await asyncio.gather(*(self._attempt(d, sem) for d in pending))
        failed = [d for d in pending if d.parsed is None]
        for d in failed:
            self._render(d, retry=True)
        await asyncio.gather(*(self._attempt(d, sem) for d in failed))
        return [self._finish(d) for d in pending]

    async def _decide(self, agent: str, kind: str, reason: str,
                      sem: asyncio.Semaphore, needs: list[str] | None = None
                      ) -> tuple[list[NewEvent], DecisionResponse]:
        """One finished decision (one retry, then fallback); see `_decide_many`."""
        return (await self._decide_many([(agent, kind, reason)], sem, needs))[0]
