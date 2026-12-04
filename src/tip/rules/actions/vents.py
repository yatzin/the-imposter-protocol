"""Vent plug-in: `vent(to)` (instant, impostor team, from a room with a `vent` station).

Events:
  vented           world truth   {from, to}   -> agent.room = to
  seen_vent_exit   perception    {who}        observers in the source room
  seen_vent_enter  perception    {who}        observers in the destination room

Venting emits no `moved` event, so corridor watchers and the access log never record it.
"""
from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.actions.kill import is_impostor
from tip.rules.base import MOVE, ActionSpec, perceive
from tip.rules.context import ActionContext, ActionOption

register_noop("seen_vent_exit", "seen_vent_enter")


@REDUCERS.register("vented")
def _vented(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].room = event.payload["to"]
    return state


class VentArgs(BaseModel, extra="forbid"):
    to: str


@ACTIONS.register("vent")
class Vent(ActionSpec):
    name = "vent"
    args_model = VentArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = MOVE

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not is_impostor(ctx.state, ctx.agent_id):
            return None
        links = ctx.map.vent_links(ctx.me.room)
        if not links:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"to": links},
                            hint="crawl through the vent to a linked room, unseen in the corridors")

    def validate(self, ctx: ActionContext, args: VentArgs) -> str | None:
        if args.to not in ctx.map.vent_links(ctx.me.room):
            return f"no vent link from {ctx.me.room} to {args.to!r}"
        return None

    def start(self, ctx: ActionContext, args: VentArgs) -> list[NewEvent]:
        me, here, to = ctx.agent_id, ctx.me.room, args.to
        evs = [ctx.event("vented", actor=me, payload={"from": here, "to": to})]
        evs += perceive(ctx, "seen_vent_exit", ctx.observers_in(here, exclude=(me,)), me)
        evs += perceive(ctx, "seen_vent_enter", ctx.observers_in(to, exclude=(me,)), me)
        return evs
