"""More power actions: Echo Recorder (`echo_recorder`) and Play Dead (`play_dead`). Each is offered
only to the holder of its power; see tip.rules.powers.

Echo Recorder (free, no args): planted in the holder's room. `echo_planted` (private, holder)
{room, until} -> state.effects["echo"][holder] = {room, until}; until = use tick + echo_ticks - 1.
Everything said in that room while the recorder runs reaches the holder as `echo_heard` (built by
`social.echo_events`: names as the holder would perceive them standing there). Nobody is told.

Play Dead {ticks} (1..play_dead_ticks, durative like `hide`): the player lies as a fake body in
their room for `ticks` ticks (the tick of use included). They are `hidden` (left out of `alive_in`:
not in anyone's "here" or targets, not killable, cannot act or speak; the Engine does that for
hiding), and `state.effects["play_dead"][agent] = {until, room}` marks the fake body: the body
sighting hook, `report` and `inspect_body` treat it as a body (see bodies.py). The life monitor
and the win check still count them alive; the omniscient window, dossier and proof of presence
show the truth. Events:
  play_dead_started   private (agent)       {until, room}  -> hidden, effect set
  play_dead_ended     private (agent)       {}  end of tick `until` -> getting up: effect and
                                            intent removed, hidden off, the body is forgotten by
                                            everyone who saw it (seen_bodies)
  seen_getting_up     perception            {who}  observers in the room when they get up
  play_dead_revealed  public                {who}  right after a meeting started by reporting the
                                            fake body (the meeting has reason `report` and
                                            body = that player, who is alive: no `killed`)
A meeting ends the effect silently (`meeting_started` clears it).
"""
from pydantic import BaseModel, Field

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.actions.bodies import forget_body
from tip.rules.actions.powers import NoArgs
from tip.rules.base import SOCIAL, ActionSpec, perceive, tick_hook
from tip.rules.context import ActionContext, ActionOption, Intent, TickContext
from tip.rules.powers import charges_left, holds, spend_power

register_noop("echo_heard", "seen_getting_up", "play_dead_revealed", "system_fault",
              "anonymous_announcement", "station_alert")


def dead_switch_events(ctx: ActionContext, victim: str) -> list[NewEvent]:
    """Dead Switch (passive): the events to add right after `victim` was killed (a kill or the
    nanobots; an ejection never calls this). [] when the victim holds none. Otherwise the power is
    spent and the sabotage `dead_switch_sabotage` starts at once, ignoring the sabotage wait,
    announced by the usual public `alarm` and a public `system_fault {sabotage}`; neither names anybody. Already running: only the
    power is spent. Not called for a kill a shield pulse blocked (nobody died)."""
    from tip.rules.actions.sabotage import start_sabotage_events
    if "dead_switch" not in ctx.state.agents[victim].powers:
        return []
    kind = ctx.rules.dead_switch_sabotage
    evs = [ctx.event("power_used", actor=victim, payload={"power": "dead_switch"})]
    if not (started := start_sabotage_events(ctx, kind, free=True)):
        return evs
    return evs + started + [ctx.event("system_fault", public=True, payload={"sabotage": kind})]


@REDUCERS.register("echo_planted")
def _echo_planted(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("echo", {})[event.actor] = {
        "room": event.payload["room"], "until": event.payload["until"]}
    return state


@REDUCERS.register("play_dead_started")
def _play_dead_started(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].hidden = True
    state.effects.setdefault("play_dead", {})[event.actor] = {
        "until": event.payload["until"], "room": event.payload["room"]}
    return state


@REDUCERS.register("play_dead_ended")
def _play_dead_ended(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.actor]
    agent.hidden, agent.intent = False, None
    state.effects.get("play_dead", {}).pop(event.actor, None)
    forget_body(state, event.actor)  # it was not a body after all
    return state


@ACTIONS.register("echo_recorder")
class EchoRecorderAction(ActionSpec):
    name = "echo_recorder"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    free = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "echo_recorder"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint=f"plant a recorder in this room; for {ctx.rules.echo_ticks} ticks "
                                 "you hear everything said here, whispers included, from anywhere")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        me = ctx.agent_id
        return [ctx.event("power_used", actor=me, payload={"power": "echo_recorder"}),
                ctx.event("echo_planted", actor=me, visible_to=(me,), payload={
                    "room": ctx.me.room, "until": ctx.state.tick + ctx.rules.echo_ticks - 1})]


class PlayDeadArgs(BaseModel, extra="forbid"):
    ticks: int = Field(default=1, ge=1)


@ACTIONS.register("play_dead")
class PlayDeadAction(ActionSpec):
    name = "play_dead"
    args_model = PlayDeadArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    durative = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "play_dead"):
            return None
        top = ctx.rules.play_dead_ticks
        schema = self.schema()
        schema["properties"]["ticks"]["maximum"] = top
        return ActionOption(type=self.name, args_schema=schema,
                            choices={"ticks": [str(n) for n in range(1, top + 1)]},
                            hint="lie still and look like a body: you cannot act or speak, and "
                                 "nobody can target you. Anyone who examines you sees you are "
                                 "pretending; if someone reports you, everyone learns it. A meeting "
                                 "gets you up. You can do it again later")

    def validate(self, ctx: ActionContext, args: PlayDeadArgs) -> str | None:
        if args.ticks > ctx.rules.play_dead_ticks:
            return f"ticks must be at most {ctx.rules.play_dead_ticks}"
        return None

    def start(self, ctx: ActionContext, args: PlayDeadArgs) -> list[NewEvent]:
        me = ctx.agent_id
        evs = spend_power(ctx, "play_dead")  # never spent (no event): use it as often as you like
        evs += super().start(ctx, args)
        evs.append(ctx.event("play_dead_started", actor=me, visible_to=(me,), payload={
            "until": ctx.state.tick + args.ticks - 1, "room": ctx.me.room}))
        return evs

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        return []  # the `play_dead_end` hook ends it


ANNOUNCE_CAP = 300  # characters an anonymous announcement may hold


class AnnounceArgs(BaseModel, extra="forbid"):
    text: str = Field(min_length=1, max_length=ANNOUNCE_CAP)


def announcement_event(tick: int, phase: Phase, text: str) -> NewEvent:
    """The public announcement itself: no actor, nothing that names the sender."""
    return NewEvent(tick=tick, phase=phase, type="anonymous_announcement", public=True,
                    payload={"text": text.strip()[:ANNOUNCE_CAP]})


@ACTIONS.register("announce")
class AnnounceAction(ActionSpec):
    """Anonymous Announcement (free, `announce_uses` charges): `announce {text}` sends a message
    to everyone aboard from nobody (public `anonymous_announcement {text}`, no actor). In a
    meeting the same power rides on the meeting answer instead (meeting.py `announce`)."""

    name = "announce"
    args_model = AnnounceArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    free = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "anonymous_announcement"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="send a message to everyone aboard, signed by nobody: nobody "
                                 f"learns it was you ({charges_left(ctx, 'anonymous_announcement')} left)")

    def validate(self, ctx: ActionContext, args: AnnounceArgs) -> str | None:
        return None if args.text.strip() else "the announcement is empty"

    def start(self, ctx: ActionContext, args: AnnounceArgs) -> list[NewEvent]:
        return [*spend_power(ctx, "anonymous_announcement"),
                announcement_event(ctx.state.tick, ctx.state.phase, args.text)]


PROBLEM_CAP = 160  # characters the made-up problem of a distraction may hold


class DistractionArgs(BaseModel, extra="forbid"):
    room: str
    problem: str = Field(default="", max_length=PROBLEM_CAP)


@ACTIONS.register("distraction")
class DistractionAction(ActionSpec):
    """Distraction (free, `distraction_uses` charges): `distraction {room, problem?}` plays a fake
    station alert to everyone: public `station_alert {room, problem}`, no actor, nothing that names
    the sender. There is no emergency: nothing happens in that room and nobody has to go."""

    name = "distraction"
    args_model = DistractionArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    free = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "distraction"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            choices={"room": list(ctx.map.rooms)},
                            hint="play a fake emergency alert to everyone, calling all hands to a "
                                 "room (optionally say what is wrong). Nobody learns it was you, "
                                 "there is no real emergency, and nobody has to go "
                                 f"({charges_left(ctx, 'distraction')} left)")

    def validate(self, ctx: ActionContext, args: DistractionArgs) -> str | None:
        return None if args.room in ctx.map.rooms else f"no room {args.room!r}"

    def start(self, ctx: ActionContext, args: DistractionArgs) -> list[NewEvent]:
        return [*spend_power(ctx, "distraction"),
                NewEvent(tick=ctx.state.tick, phase=ctx.state.phase, type="station_alert", public=True,
                         payload={"room": args.room, "problem": args.problem.strip()[:PROBLEM_CAP]})]


@tick_hook("play_dead_reveal", order=86)
def _play_dead_reveal(ctx: TickContext) -> list[NewEvent]:
    """Right after a meeting started by reporting a fake body: tell everyone who it was."""
    if not any(e.type == "meeting_started" for e in ctx.tick_events):
        return []
    meeting = ctx.state.meeting
    if meeting is None or meeting.reason != "report" or meeting.body not in ctx.state.agents:
        return []
    if not ctx.state.agents[meeting.body].alive:
        return []
    return [ctx.event("play_dead_revealed", public=True, payload={"who": meeting.body})]


@tick_hook("play_dead_end", order=88)
def _play_dead_end(ctx: TickContext) -> list[NewEvent]:
    """End of tick `until`: the player gets up (private notice; observers in the room see it)."""
    state, evs = ctx.state, []
    if state.phase != Phase.FREE_ROAM:
        return evs
    for who, effect in state.effects.get("play_dead", {}).items():
        agent = state.agents[who]
        if not agent.alive or state.tick < effect["until"]:
            continue
        evs.append(ctx.event("play_dead_ended", actor=who, visible_to=(who,), payload={}))
        evs += perceive(ctx, "seen_getting_up", ctx.observers_in(agent.room, exclude=(who,)), who)
    return evs
