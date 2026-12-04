"""Rule-side context models: Intent, ActionCall, ActionOption, TickContext, ActionContext.

Imports of state/map/config are type-only: tip.core.state imports Intent from here.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pydantic import BaseModel, SerializerFunctionWrapHandler, model_serializer

from tip.core.events import NewEvent

# Vote answers that mean "skip" (any case, surrounding whitespace ignored). A public name may
# never contain one of them as a whole word, so a vote by name can never read as a skip.
SKIP_WORDS = ("skip", "none", "no one")

if TYPE_CHECKING:
    from tip.core.config import RulesConfig
    from tip.core.rng import Rng
    from tip.core.state import AgentState, GameState
    from tip.world.map import ShipMap


class Intent(BaseModel):
    action: str
    args: dict = {}
    ticks_left: int | None = None
    started_tick: int = 0


class ActionCall(BaseModel):
    """What a seat submits: an action name plus raw (unvalidated) args."""

    type: str
    args: dict = {}


class SayCall(BaseModel, extra="forbid"):
    """A message: `to` None = everyone in the room; `private` only with a person."""

    to: str | None = None
    private: bool = False
    text: str


class ActionOption(BaseModel):
    """An action currently available to an agent. `choices` lists legal values per arg.
    `free`: using it does not take the agent's action for the tick (`ActionSpec.free`); left out
    of the dump when false, so logged requests of ordinary actions keep their bytes."""

    type: str
    args_schema: dict
    hint: str = ""
    choices: dict[str, list[str]] = {}
    free: bool = False

    @model_serializer(mode="wrap")
    def _drop_not_free(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if not self.free:
            data.pop("free", None)
        return data


@dataclass(kw_only=True)
class TickContext:
    """What end-of-tick hooks see. `state` is the live working state of the tick.

    `tick_events` holds the events emitted so far this tick (read-only for plug-ins).
    `mode` is the match's mode name. `match_rng` is the match-level stream: plug-ins only derive
    named children from it (e.g. per victim) for values that must not change from tick to tick.
    """

    state: GameState
    map: ShipMap
    rules: RulesConfig
    rng: Rng
    tick_order: list[str]
    tick_events: list[NewEvent] = field(default_factory=list)
    mode: str
    match_rng: Rng

    def event(self, type_: str, *, actor: str | None = None, payload: dict | None = None,
              visible_to: Iterable[str] = (), public: bool = False) -> NewEvent:
        """A NewEvent stamped with the working state's current tick and phase."""
        return NewEvent(tick=self.state.tick, phase=self.state.phase, type=type_, actor=actor,
                        payload=payload or {}, visible_to=tuple(visible_to), public=public)

    def observers_in(self, room: str, exclude: Iterable[str] = ()) -> tuple[str, ...]:
        """Alive agents in `room`, hidden ones included (perception, not visibility)."""
        skip = set(exclude)
        return tuple(a for a in self.state.alive_in(room, include_hidden=True) if a not in skip)


@dataclass(kw_only=True)
class ActionContext(TickContext):
    """Context for one agent's action. `rng` is a stream private to this agent and tick."""

    agent_id: str

    @property
    def me(self) -> AgentState:
        return self.state.agents[self.agent_id]
