"""`hide(ticks)`: durative PASSIVE action at a hiding_spot.

Events:
  hide_started  world truth (agent only)  {}      -> agent.hidden = True
  seen_hide     perception                {who}   others in the room when hiding starts

While hidden an agent is left out of `alive_in` (not seen by entrants, not killable) and the
Engine rejects its calls. It still gets perception of its room (`observers_in` includes hidden).
`hidden` is cleared by the intent-end reducers and by `meeting_started`. Hiding covers the
`ticks` ticks after the start tick; `intent_done` comes on the step after that.
"""
from pydantic import BaseModel, Field

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.base import PASSIVE, ActionSpec, perceive
from tip.rules.context import ActionContext, ActionOption, Intent

register_noop("seen_hide")


@REDUCERS.register("hide_started")
def _hide_started(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].hidden = True
    return state


class HideArgs(BaseModel, extra="forbid"):
    ticks: int = Field(default=1, ge=1)


@ACTIONS.register("hide")
class Hide(ActionSpec):
    name = "hide"
    args_model = HideArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = PASSIVE
    durative = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not ctx.map.stations(ctx.me.room, "hiding_spot"):
            return None
        top = ctx.rules.max_intent_ticks
        schema = self.schema()
        schema["properties"]["ticks"]["maximum"] = top
        return ActionOption(type=self.name, args_schema=schema,
                            choices={"ticks": [str(n) for n in range(1, top + 1)]},
                            hint="hide here: unseen and safe from kills, but you cannot act")

    def validate(self, ctx: ActionContext, args: HideArgs) -> str | None:
        if args.ticks > ctx.rules.max_intent_ticks:
            return f"ticks must be at most {ctx.rules.max_intent_ticks}"
        return None

    def start(self, ctx: ActionContext, args: HideArgs) -> list[NewEvent]:
        evs = super().start(ctx, args)
        evs.append(ctx.event("hide_started", actor=ctx.agent_id, visible_to=(ctx.agent_id,)))
        evs += perceive(ctx, "seen_hide", ctx.observers_in(ctx.me.room, exclude=(ctx.agent_id,)),
                        ctx.agent_id)
        return evs

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        if ctx.state.tick - intent.started_tick >= intent.args["ticks"]:
            return [self.done(ctx)]
        return []
