"""Information station plug-ins (STATION bucket; unavailable while a `disables_info` sabotage runs).

Events (all private to the acting agent unless noted):
  camera_feed   {room, moves: [{who, from, to}]}  each watched tick: moves that tick on map.cameras
                edges (either direction), names via perceived_name. Emitted by the end-of-tick
                hook `camera_feed` (order 25) because MOVE resolves after STATION.
  seen_working  perception (others in the room)  {who, station}
  ship_map      {room: count}   alive agents per occupied room (hidden
                included; not those playing dead)
  life_monitor  {alive: [...], dead: [{who, window: [lo, hi] | null}]}   every dead agent; window via
                bodies.death_window from state.death_ticks (null if no recorded death tick)
  access_log    {room, entries: [{who, tick}]}   `moved` entries into `room` within
                access_log_window ticks, each kept with probability access_log_reliability
                (seeded per (who, room, tick), so stable across reads). Vents never log.

`watch_cameras` shows ticks T..T+ticks-1 (one feed each) and ends with `intent_done` on the next
step. If a `disables_info` sabotage is active at a step the intent fails with `comms_down`.
"""
from pydantic import BaseModel, Field

from tip.core.events import NewEvent, Phase
from tip.core.registry import ACTIONS
from tip.core.state import Body, register_noop
from tip.rules.actions.bodies import NoArgs, death_window
from tip.rules.base import (STATION, ActionSpec, any_active, perceive, perceived_name, playing_dead,
                            tick_hook)
from tip.rules.context import ActionContext, ActionOption, Intent, TickContext

register_noop("camera_feed", "ship_map", "life_monitor", "access_log")


def _available(ctx: ActionContext, kind: str) -> bool:
    return bool(ctx.map.stations(ctx.me.room, kind)) and not any_active(ctx.state, "disables_info")


def _private(ctx: ActionContext, type_: str, payload: dict) -> NewEvent:
    return ctx.event(type_, actor=ctx.agent_id, visible_to=(ctx.agent_id,), payload=payload)


class _InstantStation(ActionSpec):
    phases = frozenset({Phase.FREE_ROAM})
    bucket = STATION
    args_model = NoArgs
    kind: str
    hint: str

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not _available(ctx, self.kind):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), hint=self.hint)


@ACTIONS.register("read_ship_map")
class ReadShipMap(_InstantStation):
    name = "read_ship_map"
    kind = "ship_map_table"
    hint = "see how many agents are in each room"

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        counts: dict[str, int] = {}
        for a in ctx.state.agents.values():
            if a.alive and not playing_dead(ctx.state, a.id):  # lying there: not "present"
                counts[a.room] = counts.get(a.room, 0) + 1
        return [_private(ctx, "ship_map", counts)]


@ACTIONS.register("read_life_monitor")
class ReadLifeMonitor(_InstantStation):
    name = "read_life_monitor"
    kind = "life_monitor"
    hint = "see who is alive and a rough time of death for the dead"

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        dead = []
        for a in sorted(ctx.state.agents.values(), key=lambda a: a.id):
            if a.alive:
                continue
            tick = ctx.state.death_ticks.get(a.id)
            window = None if tick is None else death_window(
                ctx.match_rng, Body(victim=a.id, room=a.room, killer="", death_tick=tick))
            dead.append({"who": a.id, "window": window})
        return [_private(ctx, "life_monitor", {"alive": sorted(ctx.state.alive_ids()), "dead": dead})]


class AccessLogArgs(BaseModel, extra="forbid"):
    room: str


@ACTIONS.register("read_access_log")
class ReadAccessLog(ActionSpec):
    name = "read_access_log"
    args_model = AccessLogArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = STATION

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not _available(ctx, "access_log"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"room": list(ctx.map.rooms)},
                            hint="see who recently entered a room (the log can miss entries)")

    def validate(self, ctx: ActionContext, args: AccessLogArgs) -> str | None:
        return None if args.room in ctx.map.rooms else f"unknown room {args.room!r}"

    def start(self, ctx: ActionContext, args: AccessLogArgs) -> list[NewEvent]:
        oldest = ctx.state.tick - ctx.rules.access_log_window
        entries = []
        for e in ctx.state.room_entries:
            if e["room"] != args.room or e["tick"] < oldest:
                continue
            roll = ctx.match_rng.child(f"accesslog:{e['who']}:{e['room']}:{e['tick']}").random()
            if roll < ctx.rules.access_log_reliability:
                entries.append({"who": e["who"], "tick": e["tick"]})
        entries.sort(key=lambda x: (x["tick"], x["who"]))
        return [_private(ctx, "access_log", {"room": args.room, "entries": entries})]


class WatchArgs(BaseModel, extra="forbid"):
    ticks: int = Field(default=1, ge=1)


@ACTIONS.register("watch_cameras")
class WatchCameras(ActionSpec):
    name = "watch_cameras"
    args_model = WatchArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = STATION
    durative = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not _available(ctx, "camera_monitor"):
            return None
        top = ctx.rules.max_intent_ticks
        schema = self.schema()
        schema["properties"]["ticks"]["maximum"] = top
        return ActionOption(type=self.name, args_schema=schema,
                            choices={"ticks": [str(n) for n in range(1, top + 1)]},
                            hint="watch the camera feeds: moves along camera corridors each tick")

    def validate(self, ctx: ActionContext, args: WatchArgs) -> str | None:
        if args.ticks > ctx.rules.max_intent_ticks:
            return f"ticks must be at most {ctx.rules.max_intent_ticks}"
        return None

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        if any_active(ctx.state, "disables_info"):
            return [self.failed(ctx, "comms_down")]
        if ctx.state.tick - intent.started_tick >= intent.args["ticks"]:
            return [self.done(ctx)]
        station = ctx.map.stations(ctx.me.room, "camera_monitor")
        sid = station[0].id if station else ""
        return perceive(ctx, "seen_working", ctx.observers_in(ctx.me.room, exclude=(ctx.agent_id,)),
                        ctx.agent_id, station=sid)


@tick_hook("camera_feed", order=25)
def _camera_feed(ctx: TickContext) -> list[NewEvent]:
    """After all moves: one feed per agent still watching (the watch ends one step after its last feed)."""
    if ctx.state.phase != Phase.FREE_ROAM or any_active(ctx.state, "disables_info"):
        return []
    edges = {frozenset(e) for e in ctx.map.cameras}
    moves = [(e.actor, e.payload["from"], e.payload["to"]) for e in ctx.tick_events
             if e.type == "moved" and frozenset((e.payload["from"], e.payload["to"])) in edges]
    evs = []
    for agent in ctx.state.agents.values():
        it = agent.intent
        if (not agent.alive or it is None or it.action != WatchCameras.name
                or ctx.state.tick - it.started_tick >= it.args["ticks"]):
            continue
        evs.append(ctx.event("camera_feed", actor=agent.id, visible_to=(agent.id,), payload={
            "room": agent.room,
            "moves": [{"who": perceived_name(ctx.state, agent.id, w), "from": f, "to": t}
                      for w, f, t in moves]}))
    return evs
