"""Body plug-ins: `report`, `report_death`, `emergency_meeting`, `inspect_body`, `drag_body`;
body sighting, meeting start and stall hooks.

Events:
  saw_body           truth (agent only)  {victim, room}     -> seen_bodies[agent] += victim
  meeting_requested  world marker        {caller, reason, body}   (read by the hook; a device call
                                          also sets effects["device_call"], see powers_portable.py;
                                          a device call, made before the tick or between its two
                                          halves, goes ahead of that tick's other requests)
  meeting_started    public truth        {caller, reason, body, alive, room, rotation}
                                          (extras from meeting.meeting_setup)
                     -> state.meeting = MeetingState(...); every intent cleared; alive agents
                        moved to `room` (spawn); bodies and pending_buddy cleared;
                        meetings_held += 1; an emergency caller's emergency_left -= 1 (a device
                        caller's wait starts instead, effects["meeting_device"][caller]);
                        announced_out = every agent not alive; idle_ticks = 0;
                        stall_meeting = (reason == "stall")
                     reasons: report (a body in the room), monitor (`report_death`: a death seen
                        on the life monitor, `body` = that victim), emergency (the button),
                        device (a portable meeting device, `meeting_device`: a free power),
                        stall (the `stall_check` hook; caller "" and `idle` = idle ticks)
  idle_tick          world-only  {}   -> idle_ticks += 1
  idle_reset         world-only  {}   -> idle_ticks = 0, stall_meeting = False
  meeting_allowances world-only          {budgets, hands_left}   right after meeting_started
                                          (per-seat knobs stay out of public events; reducer in
                                          meeting.py)
  phase_changed      public              {phase: meeting}   (emitted right after those;
                                          a second one to voting if meeting_rounds <= 0)
  inspection_result  perception (agent)  {victim, death_window: [lo, hi], moved}; for a player
                     playing dead {victim, alive: true}. A fake body (`fake_bodies_in`, see
                     powers_more.py) is sighted, reported and inspected, but cannot be dragged
  body_moved         world truth         {victim, from, to} -> body.room = to, body.moved = True
  seen_dragging      perception          {who, victim, from, to}   observers in both rooms;
                                          who and victim via perceived_name (lights)

Meeting requests: `report` and `emergency_meeting` only emit a `meeting_requested` marker
(no actor). The `meeting_start` hook (order 85, after `win_check` at 80) picks the first
request of the tick (bucket, then tick order = emission order) whose caller is still alive:
a caller killed later in the tick has its request dropped and the next request wins. The caller
speaks first in the meeting (`meeting_setup`). Other
live requesters get `intent_failed(reason="meeting_already_called")`. No meeting starts if
the match ended this tick.

Stalls: the `stall_check` hook (order 84, free roam only, off when `rules.stall_ticks` is 0)
counts ticks in which nobody did anything: no event other than waiting (`intent_set` of `wait`)
and intent bookkeeping (`intent_done`, `intent_failed`, `intent_cleared`, `action_rejected`),
and talk (`said`, `seen_talking`, `chatter_spent`, `chatter_refilled`): free messages are not
progress, so players who only wait and chat still get the stall meeting.
After `stall_ticks` such ticks in a row the ship's computer calls a meeting (reason `stall`); if
the next `stall_ticks` idle ticks follow that meeting with nothing done in between, the match
ends with winner `timeout`, reason `stalled`.
"""
from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.rng import Rng
from tip.core.state import Body, GameState, MeetingState, Outcome, register_noop
from tip.rules.actions.kill import is_impostor
from tip.rules.actions.meeting import meeting_allowances, meeting_setup
from tip.rules.actions.movement import Wait, hop
from tip.rules.base import (MOVE, REPORT, STATION, ActionSpec, any_active, any_free_use,
                            end_match_events, locked_rooms, perceive, perceived_name, playing_dead,
                            tick_hook)
from tip.rules.context import ActionContext, ActionOption, TickContext

register_noop("inspection_result", "seen_dragging")

# Meeting reasons whose request is refused when a critical sabotage runs by the time the meeting
# would start (the button and the portable device are disabled then; reports are not)
CRITICAL_BLOCKED = frozenset({"emergency", "device"})


def death_window(rng: Rng, body: Body) -> list[int]:
    """[death_tick - d1, death_tick + d2], d1/d2 in [0, 2] from a stream fixed per victim.

    Pass the match-level rng (ctx.match_rng): the window is then the same on every call.
    """
    r = rng.child(f"death:{body.victim}")
    d1, d2 = r.randint(0, 2), r.randint(0, 2)
    return [body.death_tick - d1, body.death_tick + d2]


def fake_bodies_in(state: GameState, room: str) -> list[str]:
    """Players lying in `room` playing dead (power `play_dead`): alive, but they look like a body."""
    return sorted(a for a in state.effects.get("play_dead", {})
                  if playing_dead(state, a) and state.agents[a].room == room)


def forget_body(state: GameState, victim: str) -> None:
    """Nobody counts as having been told about `victim`'s body any more (a fake one that is gone:
    a real body later is sighted again)."""
    for seen in state.seen_bodies.values():
        if victim in seen:
            seen.remove(victim)


def bodies_in(state: GameState, room: str) -> list[str]:
    """Bodies in `room`, real and fake (players playing dead) in one sorted list, so the order
    never tells them apart."""
    return sorted([v for v, b in state.bodies.items() if b.room == room] + fake_bodies_in(state, room))


# -- reducers --

@REDUCERS.register("saw_body")
def _saw_body(state: GameState, event: Event) -> GameState:
    state.seen_bodies.setdefault(event.actor, []).append(event.payload["victim"])
    return state


@REDUCERS.register("meeting_started")
def _meeting_started(state: GameState, event: Event) -> GameState:
    p = event.payload
    state.meeting = MeetingState(caller=p["caller"], reason=p["reason"], body=p["body"],
                                 rotation=p.get("rotation", []))
    for agent in state.agents.values():
        agent.intent = None
        agent.hidden = False
        agent.talk_counts = {}  # private-message caps are per free-roam period
        if agent.alive and p.get("room") is not None:
            agent.room = p["room"]
    state.bodies.clear()  # death_ticks keeps the death windows
    for who in state.effects.pop("play_dead", {}):  # everyone gets up; hidden was cleared above
        if state.agents[who].alive:  # it was not a body after all (a real death stays known)
            forget_body(state, who)
    state.pending_buddy.clear()
    state.meetings_held += 1
    state.effects.pop("device_call", None)
    if p["reason"] == "emergency":
        state.agents[p["caller"]].emergency_left -= 1
    elif p["reason"] == "device":  # the device is not spent: its wait starts with the meeting
        state.effects.setdefault("meeting_device", {})[p["caller"]] = {"last": event.tick}
    state.announced_out = sorted(a.id for a in state.agents.values() if not a.alive)
    state.idle_ticks = 0
    state.stall_meeting = p["reason"] == "stall"
    state.sabotages.clear()
    state.doors_locked.clear()
    return state


@REDUCERS.register("meeting_requested")
def _meeting_requested(state: GameState, event: Event) -> GameState:
    """A marker read by the `meeting_start` hook. A device call is a free action, made before the
    tick's events: it is kept in `effects["device_call"][caller] = {tick}` for the hook."""
    p = event.payload
    if p["reason"] == "device":
        calls = state.effects.setdefault("device_call", {})
        for who in [w for w, e in calls.items() if e["tick"] != event.tick or w == p["caller"]]:
            del calls[who]  # drop stale calls (no meeting came of them); re-insert: event order
        calls[p["caller"]] = {"tick": event.tick}
    return state


@REDUCERS.register("idle_tick")
def _idle_tick(state: GameState, event: Event) -> GameState:
    state.idle_ticks += 1
    return state


@REDUCERS.register("idle_reset")
def _idle_reset(state: GameState, event: Event) -> GameState:
    state.idle_ticks = 0
    state.stall_meeting = False
    return state


@REDUCERS.register("body_moved")
def _body_moved(state: GameState, event: Event) -> GameState:
    body = state.bodies[event.payload["victim"]]
    body.room = event.payload["to"]
    body.moved = True
    return state


# -- meeting requests --

class NoArgs(BaseModel, extra="forbid"):
    pass


def _request(ctx: ActionContext, reason: str, body: str | None) -> list[NewEvent]:
    return [ctx.event("meeting_requested", payload={"caller": ctx.agent_id, "reason": reason, "body": body})]


@ACTIONS.register("report")
class Report(ActionSpec):
    name = "report"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = REPORT

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not bodies_in(ctx.state, ctx.me.room):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="report the body here and call a meeting")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        return _request(ctx, "report", bodies_in(ctx.state, ctx.me.room)[0])


@ACTIONS.register("emergency_meeting")
class EmergencyMeeting(ActionSpec):
    name = "emergency_meeting"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = REPORT

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if (ctx.me.emergency_left <= 0 or not ctx.map.stations(ctx.me.room, "emergency_button")
                # the button is disabled while a critical sabotage runs
                or any_active(ctx.state, "critical")):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="press the emergency button and call a meeting")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        return _request(ctx, "emergency", None)


def unannounced_dead(state: GameState) -> list[str]:
    """Dead agents whose death no meeting has made public yet, earliest death first."""
    out = [a.id for a in state.agents.values()
           if not a.alive and a.id not in state.announced_out and a.id in state.death_ticks]
    return sorted(out, key=lambda a: (state.death_ticks[a], a))


@ACTIONS.register("report_death")
class ReportDeath(ActionSpec):
    """At a life monitor: report a death the monitor shows that no meeting has announced yet."""
    name = "report_death"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = REPORT

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if (not ctx.map.stations(ctx.me.room, "life_monitor") or any_active(ctx.state, "disables_info")
                or not unannounced_dead(ctx.state)):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="report a death the life monitor shows and call a meeting")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        return _request(ctx, "monitor", unannounced_dead(ctx.state)[0])


_REQUEST_ACTION = {"report": Report.name, "emergency": EmergencyMeeting.name,
                   "monitor": ReportDeath.name, "device": "meeting_device"}


def start_meeting_events(ctx: TickContext, request: dict) -> list[NewEvent]:
    """The events that start a meeting for `request` ({caller, reason, body, ...})."""
    evs = [ctx.event("meeting_started", public=True, payload={
        **request, "alive": ctx.state.alive_ids(),
        **meeting_setup(ctx.state, ctx.match_rng, ctx.map.spawn_room,
                       request.get("caller", ""))})]
    evs.append(ctx.event("meeting_allowances", payload=meeting_allowances(ctx.state, ctx.rules)))
    evs.append(ctx.event("phase_changed", public=True, payload={"phase": Phase.MEETING.value}))
    if ctx.rules.meeting_rounds <= 0:  # no discussion: straight to voting
        evs.append(ctx.event("phase_changed", public=True, payload={"phase": Phase.VOTING.value}))
    return evs


@tick_hook("meeting_start", order=85)
def _meeting_start(ctx: TickContext) -> list[NewEvent]:
    if ctx.state.outcome is not None or ctx.state.phase != Phase.FREE_ROAM:
        return []
    requests = [e.payload for e in ctx.tick_events if e.type == "meeting_requested"]
    # a device call is a free action used before the tick: it is not in the tick's events, and
    # goes first (it was made first)
    called = [{"caller": who, "reason": "device", "body": None}
              for who, e in ctx.state.effects.get("device_call", {}).items()
              if e["tick"] == ctx.state.tick
              and not any(r["reason"] == "device" and r["caller"] == who for r in requests)]
    live = [p for p in called + requests if ctx.state.agents[p["caller"]].alive]
    # a button or device call validated before a critical sabotage started later this tick must
    # not count
    critical = any_active(ctx.state, "critical")
    evs = [ctx.event("action_rejected", actor=p["caller"], visible_to=(p["caller"],),
                     payload={"action": _REQUEST_ACTION[p["reason"]], "reason": "critical_sabotage"})
           for p in live if critical and p["reason"] in CRITICAL_BLOCKED]
    live = [p for p in live if not (critical and p["reason"] in CRITICAL_BLOCKED)]
    if not live:
        return evs
    first, rest = live[0], live[1:]
    evs += [ctx.event("intent_failed", actor=p["caller"], visible_to=(p["caller"],),
                     payload={"action": _REQUEST_ACTION[p["reason"]], "reason": "meeting_already_called"})
           for p in rest]
    return evs + start_meeting_events(ctx, first)


# -- stalls --

_IDLE_TYPES = frozenset({"intent_done", "intent_failed", "intent_cleared", "action_rejected",
                        "chatter_spent", "chatter_refilled", "said", "seen_talking"})


def _anyone_active(events) -> bool:
    for e in events:
        if e.type == "intent_set":
            if e.payload.get("action") != Wait.name:
                return True
        elif e.type not in _IDLE_TYPES:
            return True
    return False


@tick_hook("stall_check", order=84)
def _stall_check(ctx: TickContext) -> list[NewEvent]:
    limit = ctx.rules.stall_ticks
    if limit <= 0 or ctx.state.outcome is not None or ctx.state.phase != Phase.FREE_ROAM:
        return []
    if _anyone_active(ctx.tick_events) or any_free_use(ctx.state):  # free uses come before the tick
        reset = ctx.state.idle_ticks or ctx.state.stall_meeting
        return [ctx.event("idle_reset")] if reset else []
    idle = ctx.state.idle_ticks + 1
    if idle < limit:
        return [ctx.event("idle_tick")]
    if ctx.state.stall_meeting:
        return end_match_events(ctx.state, Outcome(winner="timeout", reason="stalled"))
    return start_meeting_events(ctx, {"caller": "", "reason": "stall", "body": None, "idle": idle})


# -- body sighting --

@tick_hook("body_sighting", order=20)
def _body_sighting(ctx: TickContext) -> list[NewEvent]:
    """Tell every alive agent (hidden included) about each body in its room it wasn't told about."""
    if ctx.state.phase != Phase.FREE_ROAM:
        return []
    evs = []
    for agent in ctx.state.agents.values():
        if not agent.alive:
            continue
        seen = ctx.state.seen_bodies.get(agent.id, [])
        evs += [ctx.event("saw_body", actor=agent.id, visible_to=(agent.id,),
                          payload={"victim": v, "room": agent.room})
                for v in bodies_in(ctx.state, agent.room) if v not in seen and v != agent.id]
    return evs


# -- inspection --

class InspectArgs(BaseModel, extra="forbid"):
    victim: str


@ACTIONS.register("inspect_body")
class InspectBody(ActionSpec):
    name = "inspect_body"
    args_model = InspectArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = STATION

    def option(self, ctx: ActionContext) -> ActionOption | None:
        victims = bodies_in(ctx.state, ctx.me.room)
        if not victims:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"victim": victims},
                            hint="examine a body: rough time of death, and whether it was moved")

    def validate(self, ctx: ActionContext, args: InspectArgs) -> str | None:
        if args.victim not in bodies_in(ctx.state, ctx.me.room):
            return f"no body of {args.victim!r} here"
        return None

    def start(self, ctx: ActionContext, args: InspectArgs) -> list[NewEvent]:
        body = ctx.state.bodies.get(args.victim)
        if body is None:  # a player playing dead: caught pretending, they get up
            faker, room = args.victim, ctx.me.room
            return [ctx.event("inspection_result", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                              payload={"victim": faker, "alive": True}),
                    ctx.event("play_dead_ended", actor=faker, visible_to=(faker,), payload={
                        "caught_by": perceived_name(ctx.state, faker, ctx.agent_id)}),
                    *perceive(ctx, "seen_getting_up",
                              ctx.observers_in(room, exclude=(faker, ctx.agent_id)), faker)]
        return [ctx.event("inspection_result", actor=ctx.agent_id, visible_to=(ctx.agent_id,), payload={
            "victim": body.victim, "death_window": death_window(ctx.match_rng, body), "moved": body.moved})]


# -- drag --

class DragArgs(BaseModel, extra="forbid"):
    victim: str
    to: str


@ACTIONS.register("drag_body")
class DragBody(ActionSpec):
    name = "drag_body"
    args_model = DragArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = MOVE

    def _exits(self, ctx: ActionContext) -> list[str]:
        locked = locked_rooms(ctx.state)
        if ctx.me.room in locked:
            return []
        return [r for r in ctx.map.neighbors(ctx.me.room) if r not in locked]

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not ctx.rules.body_drag or not is_impostor(ctx.state, ctx.agent_id):
            return None
        victims = [v for v in bodies_in(ctx.state, ctx.me.room) if v in ctx.state.bodies]
        exits = self._exits(ctx)
        if not victims or not exits:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            choices={"victim": victims, "to": exits},
                            hint="drag a body into a neighboring room")

    def validate(self, ctx: ActionContext, args: DragArgs) -> str | None:
        if args.victim not in ctx.state.bodies or args.victim not in bodies_in(ctx.state, ctx.me.room):
            return f"no body of {args.victim!r} here"
        if args.to not in self._exits(ctx):
            return f"cannot drag into {args.to!r}: not a neighboring room or doors locked"
        return None

    def start(self, ctx: ActionContext, args: DragArgs) -> list[NewEvent]:
        me, here, to = ctx.agent_id, ctx.me.room, args.to
        observers = ctx.observers_in(here, exclude=(me,)) + ctx.observers_in(to, exclude=(me,))
        evs = [ctx.event("body_moved", actor=me, payload={"victim": args.victim, "from": here, "to": to})]
        evs += hop(ctx, me, here, to)
        evs += perceive(ctx, "seen_dragging", observers, me, names={"victim": args.victim},
                        **{"from": here, "to": to})
        return evs
