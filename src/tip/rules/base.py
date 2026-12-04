"""Action plug-in base: ActionSpec, resolution buckets, perception helpers, tick hooks,
and the reducers for the intent lifecycle and `tick_ended`.

Intent lifecycle events (truth, visible to the agent only):
  intent_set      payload = Intent fields      -> agent.intent = Intent(...)
  intent_done     payload = {action}           -> agent.intent = None
  intent_failed   payload = {action, reason}   -> agent.intent = None
  intent_cleared  payload = {action, reason}   -> agent.intent = None (a new call replaced it)
`action_rejected` (perception, agent only): a call that failed validation at resolve time.
`free_action_used` (world-only) {action}: a free action was used (`Engine.apply_free`) ->
  state.effects["free_uses"][actor] = {tick, count} (count of this tick; see `free_uses`).
`tick_ended` (world): the tick counter advances; state.tick = event.tick + 1.
`match_ended` (public) {outcome}: state.outcome = Outcome(...); always built by
  `end_match_events` together with a public `phase_changed` to ENDED (emitted by the `win_check`
  hook at order 80, a sabotage meltdown, or the win check after a meeting's vote).

Lights policy (the single statement; plug-ins follow it through the helpers below):
while any running sabotage has `redacts_names`, an observer whose role lacks `sees_in_dark` is
*in the dark* (`in_the_dark`). For such an observer:
  - every perceived agent name is "someone" (`perceived_name`; `perceive` redacts `who` and any
    `names` fields per observer): seen_* events, witnessed_kill killer AND victim, seen_dragging
    who AND victim, seen_talking, camera_feed moves, and `self_view.here` in the observation;
  - social actions offer no named targets: talk / ask / share / accuse_privately / follow and
    buddy replies are unavailable (option None), and their validate rejects a named target with
    "too dark to see who is here", the same whether or not that agent is present. Buddy
    proposals are unavailable to everyone while names are redacted (the recipient could not
    tell who asked) and to a cloaked player (the proposal would name them); a pending proposal
    from a player who has since put on a cloak cannot be answered until the cloak ends;
  - a private message sent to it by a seer: the truth `private_message` goes to the sender
    only, and the recipient gets a `message_received` copy whose `from` is perceived.
Action choices: for every observer but the wearer, a cloaked player is listed in the choices of
any action only as `CLOAKED` (once); choosing it means the first cloaked player in the actor's
room (the Engine resolves it and marks the actor's private events with `payload["_alias"] =
{"who": actor, "map": {real id: CLOAKED}}`: the log keeps the truth, and `build_observation`
shows the actor `CLOAKED` instead, and drops the marker for everyone).
A running cloak (power `cloak`, `state.effects["cloak"]`) redacts the wearer the same way for
every observer who is not in the dark (those already see "someone"): the name becomes `CLOAKED`
everywhere `perceived_name` / `perceive` is used (the wearer's own view of themselves excepted).
Deliberately not redacted: the access log (an electronic door log, independent of lights),
bodies once found (saw_body, inspect_body and report name the victim: a body is identified up
close), and meetings (meeting_started clears every sabotage).
"""
import copy
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import ClassVar

from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import MODES, REDUCERS, ROLES, SABOTAGES
from tip.core.state import GameState, Outcome, register_noop
from tip.rules.context import ActionContext, ActionOption, Intent, TickContext

# The perceived name of a cloaked player. It is a key, not wording: event and prompt text show
# the `_cloaked` text of event_text.yaml in its place.
CLOAKED = "_cloaked"

_SCHEMAS: dict[type[BaseModel], dict] = {}

# Resolution buckets: lower resolves first within a tick.
REPORT = 10
KILL = 20
SABOTAGE = 30
FIX = 35
STATION = 40
SOCIAL = 50
MOVE = 60
PASSIVE = 70


class ActionSpec(ABC):
    """One action plug-in. Register the subclass in ACTIONS; the Engine instantiates it once.

    `validate` and `start` receive `args` as a parsed `args_model` instance. Durative actions
    keep an Intent: `start` emits `intent_set` (plus the first tick's effects) and `step` runs
    on each later tick until it emits `intent_done` or `intent_failed`.
    """

    name: ClassVar[str]
    args_model: ClassVar[type[BaseModel]]
    phases: ClassVar[frozenset[Phase]]
    bucket: ClassVar[int]
    durative: ClassVar[bool] = False
    # Args whose choices are the players in the actor's room (the Engine shows a cloaked one only
    # as `CLOAKED` there and reads `CLOAKED` back). Free-roster args (e.g. a suspect) are not.
    room_targets: ClassVar[tuple[str, ...]] = ()
    # A free action does not take the player's action for the tick: it resolves at once
    # (`Engine.apply_free`) and the player then picks their action as usual. Offered with
    # `ActionOption.free` set.
    free: ClassVar[bool] = False
    # Usable by a player who is hiding (not one playing dead); every other action is not.
    while_hidden: ClassVar[bool] = False

    @abstractmethod
    def option(self, ctx: ActionContext) -> ActionOption | None:
        """The option offered to ctx.agent_id now, or None if unavailable."""

    def validate(self, ctx: ActionContext, args: BaseModel) -> str | None:
        """Rejection reason, or None if the call is legal now."""
        return None

    def start(self, ctx: ActionContext, args: BaseModel) -> list[NewEvent]:
        """First tick. Default for durative actions: set the intent and run its first step."""
        if not self.durative:
            raise NotImplementedError(f"{self.name}: instant actions must implement start()")
        intent = Intent(action=self.name, args=args.model_dump(mode="json"), started_tick=ctx.state.tick)
        return [ctx.event("intent_set", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                          payload=intent.model_dump(mode="json"))] + self.step(ctx, intent)

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        """One later tick of a durative intent."""
        raise NotImplementedError(f"{self.name} is not durative")

    # -- helpers for subclasses --
    def schema(self) -> dict:
        """The args JSON schema (generated once per args model; a fresh copy each call)."""
        if self.args_model not in _SCHEMAS:
            _SCHEMAS[self.args_model] = self.args_model.model_json_schema()
        return copy.deepcopy(_SCHEMAS[self.args_model])

    def done(self, ctx: ActionContext) -> NewEvent:
        return ctx.event("intent_done", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                         payload={"action": self.name})

    def failed(self, ctx: ActionContext, reason: str) -> NewEvent:
        return ctx.event("intent_failed", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                         payload={"action": self.name, "reason": reason})


# -- perception helpers --

def any_active(state: GameState, flag: str) -> bool:
    """Whether any running sabotage has the boolean class attribute `flag` set
    (e.g. redacts_names, disables_info, hides_task_bar, critical)."""
    return any(getattr(SABOTAGES.get(name), flag, False) for name in state.sabotages)


def in_the_dark(state: GameState, observer: str) -> bool:
    """Whether `observer` cannot tell who is who now (lights policy in the module docstring):
    a `redacts_names` sabotage runs and the observer's role does not `sees_in_dark`."""
    return any_active(state, "redacts_names") and not ROLES.get(state.agents[observer].role).sees_in_dark


def is_cloaked(state: GameState, who: str) -> bool:
    """Whether `who` wears a running cloak (`state.effects["cloak"][who]`, lasts through `until`)."""
    effect = state.effects.get("cloak", {}).get(who)
    return effect is not None and state.tick <= effect["until"]


def playing_dead(state: GameState, who: str) -> bool:
    """Whether `who` is alive and lying as a fake body (power `play_dead`,
    `state.effects["play_dead"][who]`; the agent is also `hidden`, so `alive_in` leaves them out)."""
    return who in state.effects.get("play_dead", {}) and state.agents[who].alive


def cloak_name(state: GameState, observer: str, who: str) -> str:
    """`who` as `observer` sees them through a cloak only (`CLOAKED`), ignoring the lights."""
    return CLOAKED if observer != who and is_cloaked(state, who) else who


def perceived_name(state: GameState, observer: str, who: str) -> str:
    """Name redaction: 'someone' while `observer` is in the dark; else, for a cloaked `who` seen
    by someone else, the word `CLOAKED` (a key: the text shows the `_cloaked` wording of
    event_text.yaml); else `who`."""
    if in_the_dark(state, observer):
        return "someone"
    return cloak_name(state, observer, who)


def perceive(ctx: TickContext, type_: str, observers: Iterable[str], who: str, *,
             name_field: str = "who", names: dict[str, str] | None = None,
             **payload) -> list[NewEvent]:
    """Perception events about `who`, one per distinct set of perceived names (lights redaction).

    `who` goes in the `name_field` payload field; `names` maps further payload fields to agent
    ids that are redacted the same way (e.g. a victim). No `actor` is set: recipients see the
    event, and the actor would leak a redacted name.
    """
    extra = names or {}
    groups: dict[tuple[str, ...], list[str]] = {}
    for o in observers:
        key = tuple(perceived_name(ctx.state, o, a) for a in (who, *extra.values()))
        groups.setdefault(key, []).append(o)
    return [ctx.event(type_, visible_to=obs,
                      payload={name_field: key[0], **dict(zip(extra, key[1:])), **payload})
            for key, obs in groups.items()]


def free_uses(state: GameState, agent: str) -> int:
    """How many free actions `agent` used in the current tick (`state.effects["free_uses"]`,
    set by the world-only `free_action_used` event)."""
    entry = state.effects.get("free_uses", {}).get(agent)
    return entry["count"] if entry is not None and entry["tick"] == state.tick else 0


def any_free_use(state: GameState) -> bool:
    """Whether anyone used a free action in the current tick (activity for the stall check)."""
    return any(e["tick"] == state.tick for e in state.effects.get("free_uses", {}).values())


def locked_rooms(state: GameState) -> set[str]:
    """Rooms whose doors are locked now (locked while tick < until_tick)."""
    return {room for room, until in state.doors_locked.items() if state.tick < until}


# -- end-of-tick hooks --

@dataclass(frozen=True)
class TickHook:
    """End-of-tick hook; hooks run by ascending `order` (ties: by name)."""

    name: str
    order: int
    fn: Callable[[TickContext], list[NewEvent]]


TICK_HOOKS: list[TickHook] = []


def tick_hook(name: str, order: int):
    """Decorator registering `fn(ctx: TickContext) -> list[NewEvent]` as an end-of-tick hook."""
    def deco(fn):
        if any(h.name == name for h in TICK_HOOKS):
            raise ValueError(f"tick hook {name!r} already registered")
        TICK_HOOKS.append(TickHook(name, order, fn))
        return fn
    return deco


@tick_hook("win_check", order=80)
def _win_check(ctx: TickContext) -> list[NewEvent]:
    """Ask the match's mode for an outcome; end the match if there is one."""
    if ctx.state.outcome is not None or ctx.state.phase in (Phase.SETUP, Phase.ENDED):
        return []
    # judged as of the end of this tick: state.tick counts completed ticks (as between ticks
    # and after a meeting), so a shallow copy with the tick advanced; max_ticks ticks are played
    ended = ctx.state.model_copy(update={"tick": ctx.state.tick + 1})
    outcome = MODES.get(ctx.mode)().check_win(ended, ctx.rules)
    return [] if outcome is None else end_match_events(ctx.state, outcome)


def end_match_events(state: GameState, outcome: Outcome) -> list[NewEvent]:
    """The single way a match ends: public `match_ended {outcome}` + `phase_changed` to ENDED,
    stamped with the state's current tick and phase. Used by `win_check`, sabotage meltdowns
    and the meeting's post-vote win check."""
    def ev(type_: str, payload: dict) -> NewEvent:
        return NewEvent(tick=state.tick, phase=state.phase, type=type_, payload=payload, public=True)
    return [ev("match_ended", {"outcome": outcome.model_dump(mode="json")}),
            ev("phase_changed", {"phase": Phase.ENDED.value})]


# -- reducers --

register_noop("action_rejected")


@REDUCERS.register("free_action_used")
def _free_action_used(state: GameState, event: Event) -> GameState:
    uses = state.effects.setdefault("free_uses", {})
    old = uses.get(event.actor)
    count = old["count"] + 1 if old is not None and old["tick"] == event.tick else 1
    uses[event.actor] = {"tick": event.tick, "count": count}
    return state


@REDUCERS.register("intent_set")
def _intent_set(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].intent = Intent(**event.payload)
    mark = event.payload.get("_alias")  # how the actor saw a cloaked target when choosing
    shown = state.effects.setdefault("intent_shown", {})
    if mark is not None:
        shown[event.actor] = dict(mark["map"])
    else:
        shown.pop(event.actor, None)
    return state


def _clear_intent(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].intent = None
    state.agents[event.actor].hidden = False  # hiding lasts only as long as its intent
    return state


for _t in ("intent_done", "intent_failed", "intent_cleared"):
    REDUCERS.register(_t)(_clear_intent)


@REDUCERS.register("match_ended")
def _match_ended(state: GameState, event: Event) -> GameState:
    state.outcome = Outcome(**event.payload["outcome"])
    return state


@REDUCERS.register("tick_ended")
def _tick_ended(state: GameState, event: Event) -> GameState:
    state.tick = event.tick + 1
    return state
