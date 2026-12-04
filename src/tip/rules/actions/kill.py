"""Kill plug-in: `kill(target)` (instant, impostor team only).

Events:
  killed          world truth   {victim, killer, room, kill_ready_tick}
                  -> victim dead, intent cleared; body created; killer.kill_ready_tick set
  witnessed_kill  perception    {killer, victim}   other alive agents in the room (incl. hidden);
                                                   both names via perceived_name (lights)

The victim's queued action this tick is dropped by the Engine (it skips dead agents), so no
event after `killed` names the victim as actor.
"""
from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS, ROLES
from tip.core.state import Body, GameState, register_noop
from tip.rules.base import KILL, ActionSpec, perceive
from tip.rules.context import ActionContext, ActionOption
from tip.rules.powers import shield_blocks

register_noop("witnessed_kill")


def is_impostor(state: GameState, agent_id: str) -> bool:
    return ROLES.get(state.agents[agent_id].role).team == "impostor"


@REDUCERS.register("killed")
def _killed(state: GameState, event: Event) -> GameState:
    p = event.payload
    victim = state.agents[p["victim"]]
    victim.alive = False
    victim.intent = None
    state.death_ticks[p["victim"]] = event.tick
    state.bodies[p["victim"]] = Body(victim=p["victim"], room=p["room"], killer=p["killer"],
                                     death_tick=event.tick)
    state.agents[p["killer"]].kill_ready_tick = p["kill_ready_tick"]
    return state


def killed_event(ctx: ActionContext, killer: str, victim: str, room: str, kill_ready_tick: int,
                 cause: str | None = None) -> NewEvent:
    """The one place a death by an agent is built (normal kills and nanobots both call it). A
    shield check does not belong here (it must come before any perception): see `shield_blocks`."""
    payload = {"victim": victim, "killer": killer, "room": room, "kill_ready_tick": kill_ready_tick}
    if cause is not None:
        payload["cause"] = cause
    return ctx.event("killed", actor=killer, payload=payload)


def dead_switch_after(ctx: ActionContext, victim: str) -> list[NewEvent]:
    """The Dead Switch events for a victim just killed (see powers_more; imported late because
    that module builds on this one). Call it only after the kill really happened."""
    from tip.rules.actions.powers_more import dead_switch_events
    return dead_switch_events(ctx, victim)


class KillArgs(BaseModel, extra="forbid"):
    target: str


@ACTIONS.register("kill")
class Kill(ActionSpec):
    name = "kill"
    args_model = KillArgs
    room_targets = ("target",)
    phases = frozenset({Phase.FREE_ROAM})
    bucket = KILL

    def _targets(self, ctx: ActionContext) -> list[str]:
        return [a for a in ctx.state.alive_in(ctx.me.room) if a != ctx.agent_id
                and not is_impostor(ctx.state, a)]

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not is_impostor(ctx.state, ctx.agent_id) or ctx.state.tick < ctx.me.kill_ready_tick:
            return None
        targets = self._targets(ctx)
        if not targets:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"target": targets},
                            hint="kill someone in this room; a body stays behind")

    def validate(self, ctx: ActionContext, args: KillArgs) -> str | None:
        if args.target not in self._targets(ctx):
            return f"cannot kill {args.target!r} now"
        return None

    def start(self, ctx: ActionContext, args: KillArgs) -> list[NewEvent]:
        me, room, victim = ctx.agent_id, ctx.me.room, args.target
        ready = ctx.state.tick + ctx.rules.kill_cooldown
        if (blocked := shield_blocks(ctx, me, victim, ready)) is not None:
            return blocked  # a shield pulse: the kill fails, nobody else perceives anything
        evs = [killed_event(ctx, me, victim, room, ready)]
        evs += perceive(ctx, "witnessed_kill", ctx.observers_in(room, exclude=(me, victim)), me,
                        name_field="killer", names={"victim": victim})
        return evs + dead_switch_after(ctx, victim)
