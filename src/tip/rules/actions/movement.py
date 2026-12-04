"""Movement plug-ins: `move` (durative, one corridor hop per tick) and `wait` (durative, passive).

Events:
  moved              world truth   {from, to}            -> agent.room = to
  walked_into        private       {room, from}          the walker, after every hop
  seen_leave         perception    {who, toward}         observers in the old room
  seen_enter         perception    {who, from}           observers in the new room
  passed_in_corridor perception    {who, between}        two agents swapping rooms on one edge
  seen_corridor      perception    {who, from, to}       waiting agents, moves on edges touching their room
"""
from pydantic import BaseModel, Field

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.base import MOVE, PASSIVE, ActionSpec, locked_rooms, perceive
from tip.rules.context import ActionContext, ActionOption, Intent, TickContext

register_noop("walked_into", "seen_leave", "seen_enter", "passed_in_corridor", "seen_corridor")


def hop(ctx: TickContext, me: str, here: str, nxt: str) -> list[NewEvent]:
    """One corridor hop by `me` with its perception (also used by other walking actions)."""
    evs = [ctx.event("moved", actor=me, payload={"from": here, "to": nxt}),
           # The walker knows each room it passes through, not only where it ends up.
           ctx.event("walked_into", actor=me, payload={"room": nxt, "from": here},
                     visible_to=(me,))]
    evs += perceive(ctx, "seen_leave", ctx.observers_in(here, exclude=(me,)), me, toward=nxt)
    evs += perceive(ctx, "seen_enter", ctx.observers_in(nxt, exclude=(me,)), me, **{"from": here})
    for e in ctx.tick_events:
        if e.type == "moved" and e.payload == {"from": nxt, "to": here}:
            evs += perceive(ctx, "passed_in_corridor", [me], e.actor, between=[here, nxt])
            evs += perceive(ctx, "passed_in_corridor", [e.actor], me, between=[nxt, here])
    return evs


@REDUCERS.register("moved")
def _moved(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].room = event.payload["to"]
    state.room_entries.append({"who": event.actor, "room": event.payload["to"], "tick": event.tick})
    return state


class MoveArgs(BaseModel, extra="forbid"):
    to: str


@ACTIONS.register("move")
class Move(ActionSpec):
    name = "move"
    args_model = MoveArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = MOVE
    durative = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        rooms = [r for r in ctx.map.rooms if r != ctx.me.room]
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"to": rooms},
                            hint="walk to a room, one corridor per tick")

    def validate(self, ctx: ActionContext, args: MoveArgs) -> str | None:
        if args.to not in ctx.map.rooms:
            return f"unknown room {args.to!r}"
        if args.to == ctx.me.room:
            return f"already in {args.to}"
        return None

    def step(self, ctx: ActionContext, intent: Intent) -> list:
        me, here, to = ctx.agent_id, ctx.me.room, intent.args["to"]
        if here == to:
            return [self.done(ctx)]
        locked = locked_rooms(ctx.state)
        path = None if here in locked else ctx.map.shortest_path(here, to, blocked=locked - {here})
        if not path:
            return [self.failed(ctx, "blocked")]
        nxt = path[0]
        evs = hop(ctx, me, here, nxt)
        if nxt == to:
            evs.append(self.done(ctx))
        return evs


class WaitArgs(BaseModel, extra="forbid"):
    ticks: int = Field(default=1, ge=1)


@ACTIONS.register("wait")
class Wait(ActionSpec):
    name = "wait"
    args_model = WaitArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = PASSIVE
    durative = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        top = ctx.rules.max_intent_ticks
        schema = self.schema()
        schema["properties"]["ticks"]["maximum"] = top
        return ActionOption(type=self.name, args_schema=schema,
                            choices={"ticks": [str(n) for n in range(1, top + 1)]},
                            hint="stay put and watch the corridors next to this room")

    def validate(self, ctx: ActionContext, args: WaitArgs) -> str | None:
        if args.ticks > ctx.rules.max_intent_ticks:
            return f"ticks must be at most {ctx.rules.max_intent_ticks}"
        return None

    def step(self, ctx: ActionContext, intent: Intent) -> list:
        me, here = ctx.agent_id, ctx.me.room
        evs = []
        for e in ctx.tick_events:
            if e.type == "moved" and e.actor != me and here in (e.payload["from"], e.payload["to"]):
                evs += perceive(ctx, "seen_corridor", [me], e.actor,
                                **{"from": e.payload["from"], "to": e.payload["to"]})
        if ctx.state.tick - intent.started_tick + 1 >= intent.args["ticks"]:
            evs.append(self.done(ctx))
        return evs
