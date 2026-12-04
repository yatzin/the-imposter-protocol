"""Task plug-ins: `do_task` (real work, durative) and `fake_task` (looks identical, never counts).

Events:
  task_progress   world truth   {task, step, ticks_done, ticks_needed}  -> TaskProgress.ticks_done
  task_completed  world truth   {task, step, final}                     -> step++ / done, state.task_done += 1
  task_worked     marker        {station, task, real}                   (shared tasks only; no state effect)
  seen_working    perception    {who, station}                          observers in the room, real or fake
  seen_faking     perception    {who, station}                          observers in the room, chance per tick of faking
  seen_visual_task perception   {who, task}                             real visual tasks, if the rule is on
  task_bar        public        {done, total}                           end of tick, unless a `hides_task_bar` sabotage runs

Units: `task_total`/`task_done` count steps (a multistep task is one unit per step). `ticks` in the
map is the work needed per step.

Shared tasks: partnership is order-independent. Every worker at a shared station emits a
`task_worked` marker for the tick; the `shared_tasks` end-of-tick hook then credits progress to
the real workers at each station that had >= 2 markers (fake workers count as partners).

Impostors: their tasks start out as fake entries. With `impostor_real_tasks` they may also `do_task`
any of their tasks for real (full time, counts on the task bar, no visual-task proof); `fake_task` takes
`fake_task_time` % of the real ticks and each tick may be noticed (`fake_notice_chance` %).
"""
import math

from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, TaskProgress, register_noop
from tip.rules.base import STATION, ActionSpec, any_active, perceive, tick_hook
from tip.rules.context import ActionContext, ActionOption, Intent, TickContext
from tip.rules.powers import grant_power
from tip.world.map import StationDef, TaskDef

register_noop("seen_working", "seen_visual_task", "seen_faking", "task_worked", "task_bar")


def _progress(state: GameState, agent_id: str, task_id: str) -> TaskProgress:
    return next(t for t in state.agents[agent_id].tasks if t.task_id == task_id and not t.done)


@REDUCERS.register("task_progress")
def _task_progress(state: GameState, event: Event) -> GameState:
    _progress(state, event.actor, event.payload["task"]).ticks_done = event.payload["ticks_done"]
    return state


@REDUCERS.register("task_completed")
def _task_completed(state: GameState, event: Event) -> GameState:
    tp = _progress(state, event.actor, event.payload["task"])
    tp.ticks_done = 0
    if event.payload["final"]:
        tp.done = True
    else:
        tp.step += 1
    state.task_done += 1
    return state


class TaskArgs(BaseModel, extra="forbid"):
    station: str


def _task_station(ctx: TickContext, room: str, station_id: str) -> tuple[StationDef, TaskDef] | None:
    for st in ctx.map.stations(room, "task"):
        if st.id == station_id:
            return st, ctx.map.tasks[st.params["task"]]
    return None


def _work_entry(ctx: TickContext, agent_id: str, td: TaskDef) -> TaskProgress | None:
    """The agent's unfinished entry they may work on for real: a real one, or (when the rule is on)
    an impostor's fake one."""
    return next((t for t in ctx.state.agents[agent_id].tasks
                 if t.task_id == td.id and not t.done
                 and (not t.fake or ctx.rules.impostor_real_tasks)), None)


def _real_assignment(ctx: TickContext, agent_id: str, st: StationDef, td: TaskDef) -> TaskProgress | None:
    """The agent's unfinished workable entry for this task if its current step lives at `st`."""
    tp = _work_entry(ctx, agent_id, td)
    if tp is None or (td.steps and td.steps[tp.step] != st.id):
        return None
    return tp


def _has_fake(ctx: TickContext, agent_id: str, td: TaskDef) -> bool:
    return any(t.task_id == td.id and t.fake and not t.done for t in ctx.state.agents[agent_id].tasks)


def _fake_ticks(ctx: TickContext, td: TaskDef) -> int:
    """How long faking `td` takes: `fake_task_time` % of the real ticks, at least 1."""
    return max(1, math.ceil(td.ticks * ctx.rules.fake_task_time / 100))


def _look_events(ctx: TickContext, me: str, room: str, st: StationDef, td: TaskDef, real: bool) -> list[NewEvent]:
    """Perception of work; identical for real and fake, except the visual-task proof."""
    evs = perceive(ctx, "seen_working", ctx.observers_in(room, exclude=(me,)), me, station=st.id)
    if real and td.kind == "visual" and ctx.rules.visual_tasks_prove_innocence:
        evs += perceive(ctx, "seen_visual_task", ctx.observers_in(room, exclude=(me,)), me, task=td.id)
    return evs


def _advance(ctx: TickContext, me: str, tp: TaskProgress, td: TaskDef,
             pending: list[NewEvent] = ()) -> tuple[list[NewEvent], bool]:
    """One tick of real work. Returns (events, step_finished). Finishing a whole task may grant a
    power (`pending`: this caller's not yet emitted events, for the grant caps)."""
    ticks = tp.ticks_done + 1
    evs = [ctx.event("task_progress", actor=me, visible_to=(me,),
                     payload={"task": td.id, "step": tp.step, "ticks_done": ticks, "ticks_needed": td.ticks})]
    finished = ticks >= td.ticks
    if finished:
        final = tp.step + 1 >= max(1, len(td.steps))
        evs.append(ctx.event("task_completed", actor=me, visible_to=(me,),
                             payload={"task": td.id, "step": tp.step, "final": final}))
        if final:
            evs += grant_power(ctx, me, pending)
    return evs, finished


def _worked(ctx: TickContext, me: str, st: StationDef, td: TaskDef, real: bool) -> list[NewEvent]:
    return [ctx.event("task_worked", actor=me, visible_to=(me,),
                      payload={"station": st.id, "task": td.id, "real": real})]


@ACTIONS.register("do_task")
class DoTask(ActionSpec):
    name = "do_task"
    args_model = TaskArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = STATION
    durative = True

    def _available(self, ctx: ActionContext) -> list[StationDef]:
        out = []
        for st in ctx.map.stations(ctx.me.room, "task"):
            td = ctx.map.tasks[st.params["task"]]
            if _real_assignment(ctx, ctx.agent_id, st, td) is not None:
                out.append(st)
        return out

    def option(self, ctx: ActionContext) -> ActionOption | None:
        stations = self._available(ctx)
        if not stations:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            choices={"station": [s.id for s in stations]},
                            hint="work on one of your tasks at a station in this room")

    def validate(self, ctx: ActionContext, args: TaskArgs) -> str | None:
        if args.station not in [s.id for s in self._available(ctx)]:
            return f"no task of yours to do at {args.station!r} now"
        return None

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        me, room = ctx.agent_id, ctx.me.room
        found = _task_station(ctx, room, intent.args["station"])
        tp = _real_assignment(ctx, me, *found) if found else None
        if tp is None:
            return [self.failed(ctx, "task unavailable")]
        st, td = found
        # an impostor's real work is not visual proof of innocence
        evs = _look_events(ctx, me, room, st, td, real=not tp.fake)
        if td.kind == "shared":
            return evs + _worked(ctx, me, st, td, real=True)  # the end-of-tick hook credits it
        work, finished = _advance(ctx, me, tp, td)
        return evs + work + ([self.done(ctx)] if finished else [])


@ACTIONS.register("fake_task")
class FakeTask(ActionSpec):
    name = "fake_task"
    args_model = TaskArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = STATION
    durative = True

    def _available(self, ctx: ActionContext) -> list[StationDef]:
        out = []
        for st in ctx.map.stations(ctx.me.room, "task"):
            td = ctx.map.tasks[st.params["task"]]
            if td.kind != "visual" and _has_fake(ctx, ctx.agent_id, td):
                out.append(st)
        return out

    def option(self, ctx: ActionContext) -> ActionOption | None:
        stations = self._available(ctx)
        if not stations:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            choices={"station": [s.id for s in stations]},
                            hint="pretend to work on a task; it looks real but counts for nothing")

    def validate(self, ctx: ActionContext, args: TaskArgs) -> str | None:
        found = _task_station(ctx, ctx.me.room, args.station)
        if found is not None and found[1].kind == "visual":
            return "visual tasks cannot be faked"
        if args.station not in [s.id for s in self._available(ctx)]:
            return f"no fake task to do at {args.station!r} now"
        return None

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        me, room = ctx.agent_id, ctx.me.room
        found = _task_station(ctx, room, intent.args["station"])
        if found is None:
            return [self.failed(ctx, "task unavailable")]
        st, td = found
        evs = _look_events(ctx, me, room, st, td, real=False)
        for o in ctx.observers_in(room, exclude=(me,)):  # one draw per observer, fixed order
            if ctx.rng.random() * 100 < ctx.rules.fake_notice_chance:
                evs += perceive(ctx, "seen_faking", (o,), me, station=st.id)
        if td.kind == "shared":
            evs += _worked(ctx, me, st, td, real=False)
        if ctx.state.tick - intent.started_tick + 1 >= _fake_ticks(ctx, td):
            evs.append(self.done(ctx))
        return evs


@tick_hook("shared_tasks", order=10)
def _shared_tasks(ctx: TickContext) -> list[NewEvent]:
    """Credit shared-task progress to real workers at stations with >= 2 workers this tick."""
    by_station: dict[str, list[tuple[str, bool]]] = {}
    for e in ctx.tick_events:
        if e.type == "task_worked":
            by_station.setdefault(e.payload["station"], []).append((e.actor, e.payload["real"]))
    evs: list[NewEvent] = []
    for workers in by_station.values():
        if len(workers) < 2:
            continue
        for me, real in workers:
            agent = ctx.state.agents[me]
            if not real or not agent.alive or agent.intent is None or agent.intent.action != "do_task":
                continue
            td = ctx.map.tasks[_station_task_id(ctx, agent.room, agent.intent.args["station"])]
            tp = _work_entry(ctx, me, td)
            if tp is None:
                continue
            work, finished = _advance(ctx, me, tp, td, evs)
            evs += work
            if finished:
                evs.append(ctx.event("intent_done", actor=me, visible_to=(me,), payload={"action": "do_task"}))
    return evs


def _station_task_id(ctx: TickContext, room: str, station_id: str) -> str:
    return next(s.params["task"] for s in ctx.map.stations(room, "task") if s.id == station_id)


@tick_hook("task_bar", order=90)
def _task_bar(ctx: TickContext) -> list[NewEvent]:
    """Public progress bar when task_done changed this tick, unless comms is sabotaged."""
    if any_active(ctx.state, "hides_task_bar") or not any(e.type == "task_completed" for e in ctx.tick_events):
        return []
    return [ctx.event("task_bar", public=True,
                      payload={"done": min(ctx.state.task_done, ctx.state.task_total),
                              "total": ctx.state.task_total})]
