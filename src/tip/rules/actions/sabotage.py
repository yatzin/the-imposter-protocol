"""Sabotage plug-ins: `SabotageSpec` (registered in SABOTAGES) and the `sabotage` / `fix` actions.

Each sabotage kind is a SabotageSpec subclass with class flags other rules query through
`tip.rules.base.any_active(state, flag)`, so no rule checks a kind by name:
  critical        a countdown sabotage: blocks new sabotages and emergency meetings
  redacts_names   perceived_name hides names from observers whose role lacks `sees_in_dark`
  disables_info   information stations (Task 9) are unavailable
  hides_task_bar  the public `task_bar` event is suppressed

Events:
  sabotage_started       world truth  {kind, started_tick, deadline_tick, params, ready_tick}
                         -> state.sabotages[kind]; sabotage_ready_tick = ready_tick;
                            params["locks"] ({room: until_tick}) are merged into doors_locked
  alarm                  public       {kind, room?}   (no state effect)
  sabotage_fix_progress  world truth  {kind, station, tick}
                         -> fixed_stations += station; params["fix_ticks"][station] = tick
  sabotage_fixed         public       {kind}   -> sabotage and its door locks removed
  sabotage_expired       public       {kind}   -> same, for a sabotage that ends on its own (doors)
  meeting_started clears every sabotage and door lock (reducer in bodies.py).

Timing: a sabotage started in tick t with countdown N has deadline_tick t + N and is active for
ticks t .. t+N-1; at the end of tick t+N-1 (state.tick + 1 >= deadline_tick) it is over.

Reactor: `fix` only records a fix tick; the `sabotage_countdown` hook (order 70, before the
win check at 80 and the meeting start at 85) completes the fix if every station was fixed in
this very tick, so it does not depend on the seeded action order. A fix at the last tick wins
over the meltdown. A meltdown ends the match from that hook (`match_ended` + `phase_changed`,
the same events `win_check` emits); `win_check` then sees the outcome and does nothing, so a
single `match_ended` is logged and a meltdown takes precedence over a parity win in that tick.
"""
from typing import ClassVar

from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS, SABOTAGES
from tip.core.state import GameState, Outcome, SabotageState, register_noop
from tip.rules.actions.kill import is_impostor
from tip.rules.base import FIX, SABOTAGE, ActionSpec, any_active, end_match_events, tick_hook
from tip.rules.context import ActionContext, ActionOption, TickContext
from tip.world.map import ShipMap

register_noop("alarm")


def fix_stations(game_map: ShipMap, kind: str) -> list[str]:
    """Ids of every `sabotage_fix` station for `kind`, in map order."""
    return [s.id for stations in game_map.rooms.values() for s in stations
            if s.kind == "sabotage_fix" and s.params.get("sabotage") == kind]


def _event(state: GameState, type_: str, payload: dict, public: bool = False,
           actor: str | None = None) -> NewEvent:
    return NewEvent(tick=state.tick, phase=state.phase, type=type_, actor=actor,
                    payload=payload, public=public)


class SabotageArgs(BaseModel, extra="forbid"):
    kind: str
    room: str | None = None


class SabotageSpec:
    """Base class of sabotage kinds. Subclass, set the flags, register in SABOTAGES.

    `fix_stations_needed`: rooms with a `sabotage_fix` station for this kind a map must have
    (checked by tip.world.map.validate_map).
    """

    name: ClassVar[str] = ""
    fix_stations_needed: ClassVar[int] = 1
    critical: ClassVar[bool] = False
    needs_room: ClassVar[bool] = False
    redacts_names: ClassVar[bool] = False
    disables_info: ClassVar[bool] = False
    hides_task_bar: ClassVar[bool] = False

    def countdown(self, ctx: ActionContext) -> int | None:
        return None

    def params(self, ctx: ActionContext, args: SabotageArgs) -> dict:
        return {"stations": fix_stations(ctx.map, self.name)}

    def start(self, ctx: ActionContext, args: SabotageArgs, *, free: bool = False) -> list[NewEvent]:
        """`free`: a sabotage the game starts (not an impostor's action): it ignores and leaves
        alone the sabotage wait and names no saboteur; the usual public alarm is still raised."""
        tick, countdown = ctx.state.tick, self.countdown(ctx)
        alarm = {"kind": self.name} | ({"room": args.room} if self.needs_room else {})
        ready = ctx.state.sabotage_ready_tick if free else tick + ctx.rules.sabotage_cooldown
        evs = [ctx.event("sabotage_started", actor=None if free else ctx.agent_id, payload={
            "kind": self.name, "started_tick": tick,
            "deadline_tick": None if countdown is None else tick + countdown,
            "params": self.params(ctx, args), "ready_tick": ready})]
        return evs + [ctx.event("alarm", public=True, payload=alarm)]

    def fix_progress(self, ctx: ActionContext, station: str) -> list[NewEvent]:
        """One `fix` at `station`. Default: a single fix ends the sabotage."""
        return [ctx.event("sabotage_fixed", public=True, payload={"kind": self.name})]

    def on_tick(self, state: GameState, tick: int) -> list[NewEvent]:
        """End-of-tick check from the `sabotage_countdown` hook (`tick` is the current tick)."""
        return []

    # -- helpers --
    def _fix_event(self, ctx: ActionContext, station: str) -> NewEvent:
        return ctx.event("sabotage_fix_progress", actor=ctx.agent_id,
                         payload={"kind": self.name, "station": station, "tick": ctx.state.tick})

    def _countdown_over(self, state: GameState, tick: int) -> bool:
        deadline = state.sabotages[self.name].deadline_tick
        return deadline is not None and tick + 1 >= deadline

    def _meltdown(self, state: GameState) -> list[NewEvent]:
        return end_match_events(state, Outcome(winner="impostors", reason=f"{self.name}_meltdown"))


@SABOTAGES.register("lights")
class Lights(SabotageSpec):
    name = "lights"
    redacts_names = True


@SABOTAGES.register("comms")
class Comms(SabotageSpec):
    name = "comms"
    disables_info = True
    hides_task_bar = True


@SABOTAGES.register("doors")
class Doors(SabotageSpec):
    name = "doors"
    needs_room = True
    fix_stations_needed = 0  # expires on its own

    def params(self, ctx: ActionContext, args: SabotageArgs) -> dict:
        return {"room": args.room, "locks": {args.room: ctx.state.tick + ctx.rules.doors_lock_ticks}}

    def fix_progress(self, ctx: ActionContext, station: str) -> list[NewEvent]:
        return []  # no fix: it expires

    def on_tick(self, state: GameState, tick: int) -> list[NewEvent]:
        locks = state.sabotages[self.name].params.get("locks")
        if locks and tick + 1 >= max(locks.values()):
            return [_event(state, "sabotage_expired", {"kind": self.name}, public=True)]
        return []


@SABOTAGES.register("reactor")
class Reactor(SabotageSpec):
    name = "reactor"
    critical = True
    fix_stations_needed = 2

    def countdown(self, ctx: ActionContext) -> int:
        return ctx.rules.reactor_countdown

    def fix_progress(self, ctx: ActionContext, station: str) -> list[NewEvent]:
        return [self._fix_event(ctx, station)]  # completed by on_tick if all land in one tick

    def on_tick(self, state: GameState, tick: int) -> list[NewEvent]:
        sab = state.sabotages[self.name]
        fix_ticks = sab.params.get("fix_ticks", {})
        needed = sab.params.get("stations", [])
        # a missing/empty station set is unfixable (never "fixed"); start() always fills it
        if needed and all(fix_ticks.get(st) == tick for st in needed):
            return [_event(state, "sabotage_fixed", {"kind": self.name}, public=True)]
        return self._meltdown(state) if self._countdown_over(state, tick) else []


@SABOTAGES.register("oxygen")
class Oxygen(SabotageSpec):
    name = "oxygen"
    critical = True
    fix_stations_needed = 2

    def countdown(self, ctx: ActionContext) -> int:
        return ctx.rules.oxygen_countdown

    def fix_progress(self, ctx: ActionContext, station: str) -> list[NewEvent]:
        sab = ctx.state.sabotages[self.name]
        evs = [self._fix_event(ctx, station)]
        needed = set(fix_stations(ctx.map, self.name))
        if needed and needed <= set(sab.fixed_stations) | {station}:
            evs += super().fix_progress(ctx, station)
        return evs

    def on_tick(self, state: GameState, tick: int) -> list[NewEvent]:
        return self._meltdown(state) if self._countdown_over(state, tick) else []


# -- reducers --

def _end(state: GameState, kind: str) -> None:
    sab = state.sabotages.pop(kind, None)
    if sab is not None:
        for room in sab.params.get("locks", {}):
            state.doors_locked.pop(room, None)


@REDUCERS.register("sabotage_started")
def _sabotage_started(state: GameState, event: Event) -> GameState:
    p = event.payload
    state.sabotages[p["kind"]] = SabotageState(
        name=p["kind"], started_tick=p["started_tick"], deadline_tick=p["deadline_tick"],
        params=p["params"])
    state.sabotage_ready_tick = p["ready_tick"]
    state.doors_locked.update(p["params"].get("locks", {}))
    return state


@REDUCERS.register("sabotage_fix_progress")
def _sabotage_fix_progress(state: GameState, event: Event) -> GameState:
    p = event.payload
    sab = state.sabotages[p["kind"]]
    if p["station"] not in sab.fixed_stations:
        sab.fixed_stations.append(p["station"])
    sab.params.setdefault("fix_ticks", {})[p["station"]] = p["tick"]
    return state


@REDUCERS.register("sabotage_fixed")
def _sabotage_fixed(state: GameState, event: Event) -> GameState:
    _end(state, event.payload["kind"])
    return state


@REDUCERS.register("sabotage_expired")
def _sabotage_expired(state: GameState, event: Event) -> GameState:
    _end(state, event.payload["kind"])
    return state


# -- actions --

def _spec(kind: str) -> SabotageSpec:
    return SABOTAGES.get(kind)()


@ACTIONS.register("sabotage")
class Sabotage(ActionSpec):
    name = "sabotage"
    args_model = SabotageArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SABOTAGE

    def _kinds(self, ctx: ActionContext) -> list[str]:
        if (not is_impostor(ctx.state, ctx.agent_id) or ctx.state.tick < ctx.state.sabotage_ready_tick
                or any_active(ctx.state, "critical")):
            return []
        return [k for k in SABOTAGES.names() if k not in ctx.state.sabotages]

    def option(self, ctx: ActionContext) -> ActionOption | None:
        kinds = self._kinds(ctx)
        if not kinds:
            return None
        choices = {"kind": kinds}
        if any(_spec(k).needs_room for k in kinds):
            choices["room"] = list(ctx.map.rooms)
        return ActionOption(type=self.name, args_schema=self.schema(), choices=choices,
                            hint="start a sabotage; `room` is needed for kinds that lock a room")

    def validate(self, ctx: ActionContext, args: SabotageArgs) -> str | None:
        if args.kind not in self._kinds(ctx):
            return f"cannot sabotage {args.kind!r} now"
        if _spec(args.kind).needs_room and args.room not in ctx.map.rooms:
            return f"{args.kind} needs a valid room"
        return None

    def start(self, ctx: ActionContext, args: SabotageArgs) -> list[NewEvent]:
        return _spec(args.kind).start(ctx, args)


def start_sabotage_events(ctx: ActionContext, name: str, *, free: bool) -> list[NewEvent]:
    """The events that start sabotage `name` now. `free=True`: no wait and no saboteur (see
    `SabotageSpec.start`). [] when that sabotage is already running or is not a known kind. A
    kind that locks a room gets a random room from the acting context's seeded Rng."""
    if name in ctx.state.sabotages or name not in SABOTAGES.names():
        return []
    spec = _spec(name)
    room = ctx.rng.choice(list(ctx.map.rooms)) if spec.needs_room else None
    return spec.start(ctx, SabotageArgs(kind=name, room=room), free=free)


class FixArgs(BaseModel, extra="forbid"):
    station: str


@ACTIONS.register("fix")
class Fix(ActionSpec):
    name = "fix"
    args_model = FixArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = FIX

    def _stations(self, ctx: ActionContext) -> dict[str, str]:
        """station id -> sabotage kind, for fix stations here whose sabotage is active."""
        return {s.id: s.params["sabotage"] for s in ctx.map.stations(ctx.me.room, "sabotage_fix")
                if s.params.get("sabotage") in ctx.state.sabotages}

    def option(self, ctx: ActionContext) -> ActionOption | None:
        stations = self._stations(ctx)
        if not stations:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            choices={"station": list(stations)},
                            hint="repair the sabotage at a station in this room")

    def validate(self, ctx: ActionContext, args: FixArgs) -> str | None:
        if args.station not in self._stations(ctx):
            return f"nothing to fix at {args.station!r} now"
        return None

    def start(self, ctx: ActionContext, args: FixArgs) -> list[NewEvent]:
        return _spec(self._stations(ctx)[args.station]).fix_progress(ctx, args.station)


@tick_hook("sabotage_countdown", order=70)
def _sabotage_countdown(ctx: TickContext) -> list[NewEvent]:
    """Per-sabotage end-of-tick checks: reactor fix, deadlines (meltdown), door expiry."""
    if ctx.state.outcome is not None or ctx.state.phase != Phase.FREE_ROAM:
        return []
    evs: list[NewEvent] = []
    for kind in list(ctx.state.sabotages):
        evs += _spec(kind).on_tick(ctx.state, ctx.state.tick)
    return evs
