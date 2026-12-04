"""Portable powers: the portable meeting device (`meeting_device`) and the portable teleporter
(`teleport`). Each is offered only to the holder of its power; see tip.rules.powers.

Meeting device (free, no args, free roam, any room, mid-task is fine; allowed while hiding but not
while playing dead): calls a meeting named "<name> called a meeting with a portable device". It
emits the `meeting_requested` marker with reason `device` (caller = holder), like the button, but
spends no emergency meeting and is never spent. It is not offered while a critical sabotage runs,
nor for `meeting_device_cooldown` ticks after the last meeting it called, nor twice in one tick.
A free action resolves before the tick, so the marker is not among the tick's events: its reducer
(bodies.py) keeps it in `state.effects["device_call"][caller] = {tick}` and the `meeting_start`
hook reads it from there. The wait starts when the meeting does (`meeting_started` with reason
`device` sets `state.effects["meeting_device"][caller] = {last}`), so a call dropped by a critical
sabotage that started later in the same tick costs nothing.

Portable teleporter `teleport {to}` (MOVE bucket, instant, free roam; every other room; locked doors
and distance do not matter; works during a critical sabotage; not while hiding or playing dead):
the holder is in `to` at once, using one of `teleporter_uses` charges (`spend_power`).
  teleported  private (holder)  {from, to}  -> agent.room = to
  vanished    perception        {who}       observers in the room left
  appeared    perception        {who}       observers in the room arrived in
A teleport is not a corridor hop: no `moved` (so no camera feed line and no access log entry: the
access log lists corridor entries only), no `seen_enter` / `seen_leave`. Followers lose the holder
("lost", see social.JUMPS). A body in the new room is sighted by the usual hook.
"""
from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.actions.bodies import NoArgs
from tip.rules.actions.movement import MoveArgs
from tip.rules.base import MOVE, REPORT, ActionSpec, any_active, perceive, playing_dead
from tip.rules.context import ActionContext, ActionOption
from tip.rules.powers import holds, spend_power

register_noop("vanished", "appeared")


@REDUCERS.register("teleported")
def _teleported(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].room = event.payload["to"]
    return state


def device_ready(ctx: ActionContext) -> bool:
    """Whether the acting agent's meeting device can be used now (see the module docstring)."""
    state, me = ctx.state, ctx.agent_id
    if any_active(state, "critical") or playing_dead(state, me):
        return False
    if state.effects.get("device_call", {}).get(me, {}).get("tick") == state.tick:
        return False  # already called this tick
    last = state.effects.get("meeting_device", {}).get(me, {}).get("last")
    return last is None or state.tick >= last + ctx.rules.meeting_device_cooldown


@ACTIONS.register("meeting_device")
class MeetingDeviceAction(ActionSpec):
    name = "meeting_device"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = REPORT
    free = True
    while_hidden = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "meeting_device") or not device_ready(ctx):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="call a meeting from anywhere with your portable device; "
                                 f"it needs {ctx.rules.meeting_device_cooldown} ticks to rest "
                                 "after each meeting it calls")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        return [*spend_power(ctx, "meeting_device"),
                ctx.event("meeting_requested", payload={
                    "caller": ctx.agent_id, "reason": "device", "body": None})]


@ACTIONS.register("teleport")
class TeleportAction(ActionSpec):
    name = "teleport"
    args_model = MoveArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = MOVE

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "teleporter"):
            return None
        rooms = [r for r in ctx.map.rooms if r != ctx.me.room]
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"to": rooms},
                            hint="teleport to any other room at once, through locked doors; "
                                 "people in both rooms see you vanish and appear")

    def validate(self, ctx: ActionContext, args: MoveArgs) -> str | None:
        if args.to not in ctx.map.rooms:
            return f"unknown room {args.to!r}"
        if args.to == ctx.me.room:
            return f"already in {args.to}"
        return None

    def start(self, ctx: ActionContext, args: MoveArgs) -> list[NewEvent]:
        me, here, to = ctx.agent_id, ctx.me.room, args.to
        evs = spend_power(ctx, "teleporter")
        evs.append(ctx.event("teleported", actor=me, visible_to=(me,),
                             payload={"from": here, "to": to}))
        evs += perceive(ctx, "vanished", ctx.observers_in(here, exclude=(me,)), me)
        evs += perceive(ctx, "appeared", ctx.observers_in(to, exclude=(me,)), me)
        return evs
