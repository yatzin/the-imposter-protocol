# Plan 1 — Headless Game Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A headless, deterministic, plug-in-based game engine that runs a full `classic` match (all §6 rules, all room activities) between scripted/random bot seats, writes a JSONL event log, and replays it exactly.

**Architecture:** Event-sourced. A pure rules engine turns `(state, intents)` into events. `state = fold(events)` via a reducer registry. Every action, station, sabotage, role, mode and reducer is a registry plug-in. Two event layers: **truth events** (world-only) change state; **perception events** carry what specific agents observed, already redacted. The observation builder only ever reads perception/public events addressed to the agent. A match runner drives seats through decision points and a run controller (autopilot / step).

**Tech Stack:** Python 3.12 (via `uv`), Pydantic v2, PyYAML, Typer, pytest, hypothesis.

**Spec:** `docs/superpowers/specs/2026-11-28-impostor-protocol-design.md` (§5 architecture, §6 game design, §7.1 response schema, §11 config, §12 testing).

**Plan series** (each runs on its own): **1 Engine (this)** → 2 AI seats (`openai_compat`, `cli_subprocess`, prompt template, personalities, memory + neutral summarizer, `model_io.jsonl`) → 3 Match server + `tip` CLI (REST/WebSocket, step control, `cli`/`human` external seats) → 4 Web viewer → 5 Metrics, autopsy, batch.

## Global Constraints

- **Do not commit.** The owner commits. The project folder is not a git repo. Leave all changes in the working tree. Tell any subagent the same.
- Python `>=3.12`, managed with `uv` (`uv python install 3.12`, `uv sync`). Package name `tip`, src layout `src/tip/`.
- Every schema is a Pydantic v2 model. Every rule is a registered plug-in; the core never `if`-checks a specific action/station/role name.
- Determinism: all randomness comes from `tip.core.rng.Rng` derived from the match seed. Same config + same seed + same seat outputs = byte-identical `events.jsonl`.
- The match never crashes on seat output: invalid → one retry → fallback (`wait` in free roam, `skip` vote, empty speech in meetings).
- Original content only: no Among Us names, layouts or art. Room names as in Task 3.
- Defaults (overridable; from spec): 8 seats, 6 crew / 2 impostors, `tasks_per_crew: 4`, `kill_cooldown: 8`, `meeting_rounds: 3` (rich) / `2` (lean), `reveal_role_on_eject: false`, `reactor_countdown: 12`, `max_idle_ticks: 5`, `emergency_meetings_per_agent: 1`, `visual_tasks_prove_innocence: true`, `body_drag: true`, `hide_human: true`, each room 3–5 stations, ≤2 visual tasks per map.
- Designer's calls fixed by this plan (spec left them to the builder): `sabotage_cooldown: 10`, `oxygen_countdown: 12`, `doors_lock_ticks: 3`, `message_budget: 3`, `hand_raise_limit: 2`, `reply_cap: 1`, `talk_cap_per_target: 2`, `access_log_window: 10`, `access_log_reliability: 0.8`, `max_intent_ticks: 5`, `max_ticks: 400` (then outcome `timeout`), `max_concurrent_decisions: 1`.
- Test command: `uv run pytest -q` (all tests green at the end of every task).

## Review Focus

1. **Simultaneous events in one tick:** last kill creates impostor parity in the same tick a body is reported → parity win fires; no meeting starts. *(test in Task 7)*
2. **Double trigger:** two agents report, or report + emergency, in the same tick → exactly one meeting; caller = first in that tick's seeded order. *(Task 7)*
3. **Actor dies mid-tick:** an agent killed this tick has its queued action dropped; no event names it as actor after `killed`. *(Task 7)*
4. **Durative intent becomes impossible** (doors lock destination, follow target dies, comms disables the camera being watched) → intent cleared with `intent_failed`, and the agent gets a decision point next tick; never stuck. *(Tasks 5, 9, 10)*
5. **Bad map file** (corridor to unknown room, vent group with one room, room with 2 or 6 stations, missing emergency button) → `MapError` naming the room/station. *(Task 3)*

---

## File Structure

```
pyproject.toml
src/tip/
  core/events.py        Event, NewEvent, Phase, visibility helpers
  core/registry.py      Registry[T] + global registries + entry-point loading
  core/rng.py           Rng (seeded, child streams)
  core/config.py        RulesConfig, SeatConfig, MatchConfig, load_match_config
  core/state.py         GameState & sub-models, REDUCERS, apply(), fold()
  core/log.py           MatchLog (folder, events.jsonl, replay)
  world/map.py          ShipMap model, load_map, validate_map, shortest_path
  rules/context.py      ActionContext, ActionOption, ActionCall, Intent
  rules/base.py         ActionSpec base, resolution buckets
  rules/engine.py       Engine (setup, allowed_actions, validate, resolve_tick, meeting API, check_win)
  rules/actions/        movement.py tasks.py kill.py bodies.py vents.py sabotage.py stations.py social.py hide.py meeting.py
  rules/roles.py        Role base + crew, impostor, wildcard
  rules/modes/classic.py ClassicMode (setup, role/task assignment, win conditions)
  perception/observe.py Observation, build_observation
  agents/decision.py    DecisionRequest, DecisionResponse, parse_and_validate
  agents/schedule.py    should_decide
  agents/seats.py       Seat protocol, ScriptedSeat, RandomSeat
  runner/controller.py  RunController (autopilot / step)
  runner/match.py       MatchRunner
  cli.py                `tip match run`, `tip match replay`
data/maps/meridian.yaml
data/presets/rich.yaml, lean.yaml
data/matches/bots-classic.yaml
tests/ (mirrors src/tip/)
```

---

### Task 1: Project scaffold, events, registry, RNG

**Files:**
- Create: `pyproject.toml`, `src/tip/__init__.py`, `src/tip/core/{__init__,events,registry,rng}.py`
- Test: `tests/core/test_events.py`, `tests/core/test_registry.py`, `tests/core/test_rng.py`

**Interfaces:**
- Produces:
  - `class Phase(StrEnum): SETUP, FREE_ROAM, MEETING, VOTING, ENDED`
  - `class NewEvent(BaseModel, frozen=True)`: `tick: int, phase: Phase, type: str, actor: str | None = None, payload: dict = {}, visible_to: tuple[str, ...] = (), public: bool = False`
  - `class Event(NewEvent)`: adds `seq: int`. `visible_to=()` and `public=False` means world-only (spectator).
  - `def can_see(event: Event, agent_id: str) -> bool` → `event.public or agent_id in event.visible_to`
  - `class Registry(Generic[T])`: `__init__(kind: str)`, `register(name: str) -> Callable[[T], T]` (decorator), `get(name) -> T` (raises `PluginNotFound(kind, name)`), `names() -> list[str]`; duplicate name raises `PluginConflict`.
  - Global registries in `registry.py`: `ACTIONS, STATIONS, SABOTAGES, ROLES, MODES, REDUCERS, SEATS`.
  - `def load_plugins(group: str = "tip.plugins") -> None` imports every entry point in the group, plus the built-in modules.
  - `class Rng`: `__init__(seed: int)`, `child(name: str) -> Rng` (deterministic: seed derived from `sha256(f"{seed}:{name}")`), `random() -> float`, `randint(a, b)`, `choice(seq)`, `shuffle(list) -> list` (returns a new list), `sample(seq, k)`.

- [ ] **Step 1:** `uv init --lib --package tip`, set `requires-python = ">=3.12"`, deps `pydantic>=2.9`, `pyyaml>=6`, `typer>=0.12`; dev deps `pytest>=8`, `hypothesis>=6`; script `tip = "tip.cli:app"`. `uv python install 3.12 && uv sync`.
- [ ] **Step 2: Write the failing tests**

```python
def test_event_json_roundtrip():
    e = Event(seq=1, tick=0, phase=Phase.SETUP, type="x", payload={"a": 1}, visible_to=("Red",))
    assert Event.model_validate_json(e.model_dump_json()) == e

def test_can_see():
    world = Event(seq=1, tick=0, phase=Phase.SETUP, type="x")
    assert not can_see(world, "Red")
    assert can_see(world.model_copy(update={"public": True}), "Red")

def test_registry_register_get_conflict_missing():
    r = Registry[type]("thing"); r.register("a")(int)
    assert r.get("a") is int and r.names() == ["a"]
    with pytest.raises(PluginConflict): r.register("a")(str)
    with pytest.raises(PluginNotFound): r.get("zzz")

def test_rng_children_deterministic_and_independent():
    assert Rng(42).child("t1").random() == Rng(42).child("t1").random()
    assert Rng(42).child("t1").random() != Rng(42).child("t2").random()
```

- [ ] **Step 3:** Run `uv run pytest tests/core -q` → FAIL (import errors).
- [ ] **Step 4:** Implement the interfaces above.
- [ ] **Step 5:** Run `uv run pytest tests/core -q` → PASS.

---

### Task 2: Config, presets, layering

**Files:**
- Create: `src/tip/core/config.py`, `data/presets/rich.yaml`, `data/presets/lean.yaml`
- Test: `tests/core/test_config.py`

**Interfaces:**
- Produces:
  - `class RulesConfig(BaseModel, extra="forbid")`: every rule number in Global Constraints with those defaults, plus `salience: list[str]` (default = all reasons from Task 14).
  - `class SeatConfig(BaseModel)`: `color: str, adapter: str = "random", personality: str | None = None, endpoint: str | None = None, budget_multiplier: float = 1.0, hand_raise_limit: int | None = None, options: dict = {}`
  - `class MatchConfig(BaseModel, extra="forbid")`: `mode: str = "classic"`, `map: str`, `seed: int`, `run_mode: Literal["autopilot","step"] = "autopilot"`, `preset: str = "rich"`, `roles: dict[str, int] = {"crew": 6, "impostor": 2}`, `rules: RulesConfig`, `seats: list[SeatConfig]`, `endpoints: dict[str, dict] = {}`, `schema_version: int = 1`.
  - `def load_match_config(path: Path, overrides: dict[str, Any] | None = None, data_dir: Path = Path("data")) -> MatchConfig`. Layering: model defaults ← `data/presets/<preset>.yaml` ← (mode defaults, empty for classic) ← match file ← overrides (dotted keys, e.g. `{"rules.kill_cooldown": 5}`). Deep-merge dicts. Validation: `len(seats) == sum(roles.values())`, seat colors unique.
- `rich.yaml`: `rules: {meeting_rounds: 3}`. `lean.yaml`: `rules: {meeting_rounds: 2, message_budget: 2, talk_cap_per_target: 1, salience: [no_intent, intent_failed, saw_body, witnessed_kill, alarm, addressed, kill_opportunity, max_idle]}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_defaults_rich(tmp_path):      # minimal match file: map, seed, 8 seats
    c = load_match_config(write_match(tmp_path))
    assert c.preset == "rich" and c.rules.meeting_rounds == 3 and c.rules.kill_cooldown == 8

def test_lean_preset(tmp_path):
    c = load_match_config(write_match(tmp_path, preset="lean"))
    assert c.rules.meeting_rounds == 2 and "room_change_observed" not in c.rules.salience

def test_match_beats_preset_and_override_beats_match(tmp_path):
    p = write_match(tmp_path, preset="lean", rules={"meeting_rounds": 4})
    assert load_match_config(p).rules.meeting_rounds == 4
    assert load_match_config(p, {"rules.meeting_rounds": 1}).rules.meeting_rounds == 1

def test_unknown_rule_key_rejected(tmp_path):
    with pytest.raises(ValidationError): load_match_config(write_match(tmp_path, rules={"nope": 1}))

def test_seat_count_must_match_roles(tmp_path):
    with pytest.raises(ValueError, match="seats"): load_match_config(write_match(tmp_path, n_seats=7))
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/core/test_config.py -q` → PASS.

---

### Task 3: Ship map model, loader, validator, Meridian map

**Files:**
- Create: `src/tip/world/{__init__,map}.py`, `data/maps/meridian.yaml`
- Test: `tests/world/test_map.py`

**Interfaces:**
- Produces:
  - `class StationDef(BaseModel)`: `id: str, kind: str, params: dict = {}`. Kinds used by built-ins: `task`, `camera_monitor`, `ship_map_table`, `life_monitor`, `access_log`, `vent`, `emergency_button`, `sabotage_fix`, `hiding_spot`.
  - `class TaskDef(BaseModel)`: `id, name, kind: Literal["short","long","multistep","shared","visual"], ticks: int, steps: list[str] = []` (station ids, multistep only).
  - `class ShipMap(BaseModel)`: `name, rooms: dict[str, list[StationDef]], corridors: list[tuple[str, str]], tasks: dict[str, TaskDef], cameras: list[tuple[str, str]], spawn_room: str`. Methods: `neighbors(room) -> list[str]`, `shortest_path(a, b, blocked: set[str] = set()) -> list[str] | None` (BFS, excludes `a`, deterministic: neighbors sorted), `stations(room, kind=None) -> list[StationDef]`, `vent_links(room) -> list[str]`, `room_of_station(station_id) -> str`.
  - `class MapError(ValueError)`; `def load_map(path: Path) -> ShipMap` (calls `validate_map`); `def validate_map(m: ShipMap) -> None`.
- Validation rules (each error names the room/station): corridors reference known rooms; graph connected; each room has 3–5 stations; exactly one `emergency_button`; vent groups (`params.group`) have ≥2 rooms; ≤2 `visual` tasks; every task station's `params.task` exists in `tasks`; `sabotage_fix` exists for `lights`, `comms`, `reactor` ×2 rooms, `oxygen` ×2 rooms; camera edges are corridors.

**Meridian layout** (original; builder may rename stations, not change counts below 3 or above 5):

| Room | Corridors to | Stations |
|---|---|---|
| Bridge | Comms Array, Observation Deck, Mess Hall | ship_map_table; task Chart Course (short 1); task Upload Telemetry (multistep step 2); hiding_spot |
| Comms Array | Bridge, Research Lab | task Download Telemetry (multistep step 1, 2); task Align Dish (long 5); sabotage_fix comms; vent A |
| Observation Deck | Bridge, Crew Quarters | camera_monitor; task Calibrate Scope (visual 2); hiding_spot |
| Mess Hall (spawn) | Bridge, Hydroponics, Cargo Bay, Infirmary | emergency_button; task Restock Rations (short 1); task Clean Filters (short 2) |
| Research Lab | Comms Array, Infirmary, Core Chamber | task Analyze Samples (long 5); task Centrifuge (shared 2); vent B; hiding_spot |
| Infirmary | Mess Hall, Research Lab | life_monitor; task Body Scan (visual 2); task Sort Meds (short 1) |
| Hydroponics | Mess Hall, Life Support | task Water Plants (short 1); task Harvest (long 4); vent A; sabotage_fix oxygen |
| Crew Quarters | Observation Deck, Cargo Bay | access_log; task Make Bunks (short 1); hiding_spot; vent C |
| Cargo Bay | Mess Hall, Crew Quarters, Engine Room | task Inventory (long 6); task Move Crates (shared 2); hiding_spot; sabotage_fix lights |
| Engine Room | Cargo Bay, Core Chamber, Life Support | task Tune Engine (short 2); task Check Coolant (short 1); vent C; sabotage_fix reactor |
| Core Chamber | Engine Room, Research Lab | sabotage_fix reactor; task Stabilize Core (long 5); vent B |
| Life Support | Hydroponics, Engine Room | sabotage_fix oxygen; task Replace Scrubber (short 1); task Pressure Check (short 2) |

Cameras watch: Bridge–Mess Hall, Mess Hall–Cargo Bay, Cargo Bay–Engine Room, Research Lab–Core Chamber.

- [ ] **Step 1: Write the failing tests**

```python
def test_meridian_loads_and_is_valid():
    m = load_map(Path("data/maps/meridian.yaml"))
    assert len(m.rooms) == 12 and all(3 <= len(s) <= 5 for s in m.rooms.values())
    assert m.shortest_path("Mess Hall", "Core Chamber") == ["Cargo Bay", "Engine Room", "Core Chamber"]
    assert m.vent_links("Comms Array") == ["Hydroponics"]

def test_shortest_path_respects_blocked():
    m = load_map(MERIDIAN)
    assert "Cargo Bay" not in m.shortest_path("Mess Hall", "Engine Room", blocked={"Cargo Bay"})

@pytest.mark.parametrize("mutation, needle", [
    (corridor_to("Nowhere"), "Nowhere"),
    (vent_group_of_one("Mess Hall"), "vent"),
    (set_station_count("Infirmary", 2), "Infirmary"),
    (set_station_count("Infirmary", 6), "Infirmary"),
    (remove_kind("emergency_button"), "emergency_button"),
])
def test_bad_maps_raise_named_errors(mutation, needle):   # Review Focus 5
    with pytest.raises(MapError, match=needle): validate_map(mutation(load_map(MERIDIAN)))
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement the model, loader, validator; write `meridian.yaml` per the table. **Step 4:** Run `uv run pytest tests/world -q` → PASS.

---

### Task 4: Game state, reducers, fold, classic setup

**Files:**
- Create: `src/tip/core/state.py`, `src/tip/rules/{__init__,context}.py` (only `Intent` for now), `src/tip/rules/roles.py`, `src/tip/rules/modes/{__init__,classic}.py`
- Test: `tests/core/test_state.py`, `tests/rules/test_setup.py`

**Interfaces:**
- Consumes: Task 1–3.
- Produces:
  - `class TaskProgress(BaseModel)`: `task_id, step: int = 0, ticks_done: int = 0, done: bool = False, fake: bool = False`
  - `class Intent(BaseModel)`: `action: str, args: dict, ticks_left: int | None, started_tick: int` (in `rules/context.py`, re-exported).
  - `class AgentState(BaseModel)`: `id, role: str, alive=True, room: str, intent: Intent | None = None, tasks: list[TaskProgress], kill_ready_tick: int = 0, emergency_left: int, hidden: bool = False, last_decision_tick: int = -1, budget_multiplier: float = 1.0, objective: dict | None = None, talk_counts: dict[str, int] = {}`
  - `class Body(BaseModel)`: `victim, room, killer, death_tick, moved: bool = False`
  - `class SabotageState(BaseModel)`: `name, started_tick, deadline_tick: int | None, fixed_stations: list[str] = [], params: dict = {}`
  - `class MeetingState(BaseModel)`: `caller, reason: Literal["report","emergency"], body: str | None, round: int, rotation: list[str], cursor: int, budgets: dict[str, int], hands_left: dict[str, int], hand_queue: list[str], pending_reply: str | None, replies_used: dict[str, int], votes: dict[str, str], transcript: list[dict]`
  - `class Outcome(BaseModel)`: `winner: Literal["crew","impostors","timeout"], reason: str, extra_winners: list[str] = []`
  - `class GameState(BaseModel)`: `tick=0, phase=Phase.SETUP, agents: dict[str, AgentState], bodies: dict[str, Body], sabotages: dict[str, SabotageState], sabotage_ready_tick=0, doors_locked: dict[str, int], meeting: MeetingState | None, buddies: list[tuple[str, str]], pending_buddy: dict[str, str], outcome: Outcome | None, task_total=0, task_done=0`. Helper methods: `alive_in(room, include_hidden=False) -> list[str]`, `alive_ids()`, `impostors_alive()`, `others_alive()`.
  - `REDUCERS` entries: `def reducer(state: GameState, event: Event) -> GameState` keyed by event type. `def apply(state, event) -> GameState`: unknown type → `PluginNotFound`; perception/decision event types register a no-op reducer. `def fold(events: Iterable[Event], initial: GameState | None = None) -> GameState`.
  - `class Role` (registered in `ROLES`): `name`, `team: Literal["crew","impostor","neutral"]`, `briefing(state, agent_id, cfg) -> str`, `extra_win(state, outcome) -> bool` (default False). Built-ins: `crew`, `impostor`, `wildcard` (wildcard body in Task 12).
  - `class ClassicMode` (registered `MODES["classic"]`): `setup(cfg: MatchConfig, game_map: ShipMap, rng: Rng) -> list[NewEvent]`: emits `match_started` (world, resolved config hash), `role_assigned` per agent (visible to that agent; impostors' events also visible to fellow impostors and include `partners`), `tasks_assigned` per agent (visible to agent; impostors get `fake=True` lists), `spawned` (public: all in `spawn_room`). Task draw per agent: 1 long + 1 multistep + 2 from short/shared/visual (seeded). `task_total` counts crew task steps only. `kill_ready_tick = kill_cooldown`, `emergency_left = emergency_meetings_per_agent`.

- [ ] **Step 1: Write the failing tests**

```python
def test_setup_deterministic_and_role_counts():
    ev1, ev2 = setup_events(seed=7), setup_events(seed=7)
    assert ev1 == ev2 and setup_events(seed=8) != ev1
    s = fold(seq(ev1))
    assert sorted(a.role for a in s.agents.values()).count("impostor") == 2
    assert all(a.room == "Mess Hall" and len(a.tasks) == 4 for a in s.agents.values())

def test_impostors_see_each_other_crew_see_only_self():
    evs = seq(setup_events(seed=7)); s = fold(evs)
    imp = [a for a in s.agents if s.agents[a].role == "impostor"]
    crew = next(a for a in s.agents if s.agents[a].role == "crew")
    assigned = [e for e in evs if e.type == "role_assigned"]
    assert sum(can_see(e, crew) for e in assigned) == 1
    assert sum(can_see(e, imp[0]) for e in assigned) == 2

def test_unknown_event_type_raises():
    with pytest.raises(PluginNotFound): apply(GameState(), Event(seq=1, tick=0, phase=Phase.SETUP, type="nope"))
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/core tests/rules -q` → PASS.

---

### Task 5: Action framework, engine tick, movement, wait

**Files:**
- Create: `src/tip/rules/{base,engine}.py`, `src/tip/rules/actions/{__init__,movement}.py`
- Modify: `src/tip/rules/context.py` (add `ActionCall`, `ActionOption`, `ActionContext`)
- Test: `tests/rules/test_engine_tick.py`, `tests/rules/test_movement.py`

**Interfaces:**
- Produces:
  - `class ActionCall(BaseModel)`: `type: str, args: dict = {}`
  - `class ActionOption(BaseModel)`: `type: str, args_schema: dict` (JSON Schema), `hint: str = ""`, `choices: dict[str, list[str]] = {}` (legal values per arg, e.g. `{"to": [...rooms]}`)
  - `@dataclass class ActionContext`: `state: GameState, agent_id: str, map: ShipMap, rules: RulesConfig, rng: Rng, tick_order: list[str]`; helpers `me -> AgentState`, `observers_in(room, exclude=()) -> tuple[str, ...]` (alive agents in room incl. hidden, for perception).
  - `class ActionSpec(ABC)` (instances registered in `ACTIONS`): class vars `name: str`, `args_model: type[BaseModel]`, `phases: frozenset[Phase]`, `bucket: int`, `durative: bool = False`. Methods: `option(ctx) -> ActionOption | None`, `validate(ctx, args) -> str | None` (rejection reason), `start(ctx, args) -> list[NewEvent]` (the first tick; for durative actions emits `intent_set`), `step(ctx, intent) -> list[NewEvent]` (durative per-tick; emits `intent_done` or `intent_failed` with `reason` when finished/impossible).
  - Buckets: `REPORT=10, KILL=20, SABOTAGE=30, FIX=35, STATION=40, SOCIAL=50, MOVE=60, PASSIVE=70`.
  - `class Engine`: `__init__(cfg: MatchConfig, game_map: ShipMap, rng: Rng)`; `setup() -> list[NewEvent]` (delegates to mode); `allowed_actions(state, agent_id) -> list[ActionOption]`; `validate(state, agent_id, call: ActionCall) -> str | None`; `resolve_tick(state, calls: dict[str, ActionCall]) -> tuple[list[NewEvent], GameState]`.
- `resolve_tick` algorithm (not determined by signatures):
  1. `tick_order = rng.child(f"tick{n}").shuffle(alive ids)`.
  2. New calls replace the agent's intent. Agents without a call continue their intent via `step`.
  3. Process by bucket ascending, then `tick_order`. Apply each event to a working state immediately (`apply`), so later buckets see earlier results. Skip any agent dead at the moment it's processed (Review Focus 3).
  4. End-of-tick hooks (registered list `TICK_HOOKS`, each `(ctx_state) -> list[NewEvent]`): sabotage countdowns, door expiry, meeting start if requested, win check. Emit `tick_ended` (world).
  5. Return events (unsequenced) and the final working state. The runner logs them; `fold(log) == returned state` must hold (Task 15 test).
- Movement: `move(to: room)` durative. Each tick: next hop on `shortest_path(room, to, blocked=locked rooms)`. Emits truth `moved` (world) and perception `seen_leave` (to observers in the old room: `{who, toward}`), `seen_enter` (to observers in the new room: `{who, from}`), `passed_in_corridor` (two agents swapping rooms on the same edge in one tick see each other). Path `None` → `intent_failed(reason="blocked")`. Arrival → `intent_done`. `wait(ticks: 1..max_intent_ticks)` durative, PASSIVE. While waiting the agent also gets `seen_corridor` for agents moving along edges touching its room (observe bonus).
- Lights redaction rule (used by every perception emitter; helper `perceived_name(state, observer, who) -> str`): returns `"someone"` if `lights` sabotage is active and the observer's team is not `impostor`.

- [ ] **Step 1: Write the failing tests**

```python
def test_move_multi_hop_emits_perception_and_done():
    eng, s = engine_with(positions={"Red": "Mess Hall", "Blue": "Cargo Bay"})
    evs, s = eng.resolve_tick(s, {"Red": ActionCall(type="move", args={"to": "Engine Room"})})
    assert s.agents["Red"].room == "Cargo Bay"
    assert any(e.type == "seen_enter" and "Blue" in e.visible_to and e.payload["who"] == "Red" for e in evs)
    evs, s = eng.resolve_tick(s, {})
    assert s.agents["Red"].room == "Engine Room" and any(e.type == "intent_done" for e in evs)

def test_move_into_locked_room_fails_intent():           # Review Focus 4
    eng, s = engine_with(positions={"Red": "Mess Hall"}, doors_locked={"Cargo Bay": 99, "Bridge": 99, "Hydroponics": 99, "Infirmary": 99})
    evs, s = eng.resolve_tick(s, {"Red": ActionCall(type="move", args={"to": "Cargo Bay"})})
    assert s.agents["Red"].intent is None and any(e.type == "intent_failed" for e in evs)

def test_illegal_destination_rejected():
    eng, s = engine_with()
    assert eng.validate(s, "Red", ActionCall(type="move", args={"to": "Narnia"})) is not None

def test_resolve_tick_deterministic():
    assert run_ticks(seed=3, n=5) == run_ticks(seed=3, n=5)
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules -q` → PASS.

---

### Task 6: Tasks (short, long, multistep, shared, visual, fake) and task bar

**Files:**
- Create: `src/tip/rules/actions/tasks.py`
- Test: `tests/rules/test_tasks.py`

**Interfaces:**
- Produces actions `do_task(station: str)` (durative, STATION; crew only) and `fake_task(station: str)` (durative; impostor only; not allowed at `visual` task stations). Events: truth `task_progress` / `task_completed` (world; updates `task_done`); perception `seen_working` (observers in the room: `{who, station}`, identical for real and fake work); `seen_visual_task` (observers: `{who, task}`, only for real visual tasks, only when `visual_tasks_prove_innocence`).
- Rules: a station offers `do_task` only if the agent has an unfinished assignment for that task whose current step lives there (multistep follows `steps` order). `shared`: progress only on ticks when ≥2 agents work the same station (either action counts as a partner); credit only for agents assigned. Task bar: `task_done / task_total`, public `task_bar` event at end of tick when it changes, unless `comms` is active.

- [ ] **Step 1: Write the failing tests**

```python
def test_long_task_takes_ticks_and_counts():
    eng, s = engine_with(positions={"Red": "Research Lab"}, tasks={"Red": ["analyze_samples"]})
    for _ in range(5): evs, s = eng.resolve_tick(s, {} if s.agents["Red"].intent else {"Red": call("do_task", station="lab_analyze")})
    assert s.agents["Red"].tasks[0].done and s.task_done == 1

def test_multistep_requires_order():
    eng, s = engine_with(positions={"Red": "Bridge"}, tasks={"Red": ["telemetry"]})
    assert eng.validate(s, "Red", call("do_task", station="bridge_upload")) is not None

def test_shared_task_needs_partner():
    ...  # alone 3 ticks: no progress; with partner: done after 2 ticks

def test_fake_task_looks_identical_but_never_counts():
    ...  # seen_working payload equal for real/fake; task_done unchanged; fake_task at visual station rejected

def test_task_bar_hidden_during_comms():
    ...  # no task_bar event while sabotages has "comms"
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules/test_tasks.py -q` → PASS.

---

### Task 7: Kill, bodies, report, emergency, inspection, drag, vents

**Files:**
- Create: `src/tip/rules/actions/{kill,bodies,vents}.py`
- Test: `tests/rules/test_kill_report.py`, `tests/rules/test_vents_drag.py`

**Interfaces:**
- Produces:
  - `kill(target)` KILL, impostor, target alive non-impostor in the same room, not hidden, `tick >= kill_ready_tick`, phase FREE_ROAM. Truth `killed` (world: victim, killer, room) → victim dead, body created, killer `kill_ready_tick = tick + kill_cooldown`. Perception `witnessed_kill` to observers in the room (`killer` via `perceived_name`). Victim's intent is cleared; no later action by the victim this tick.
  - Body sighting: end-of-tick hook emits `saw_body` to every alive agent in a room with a body they haven't been told about (track in state `seen_bodies: dict[str, set[str]]`, add to GameState).
  - `report()` REPORT, any alive agent in a room with a body. `emergency_meeting()` REPORT, at `emergency_button`, `emergency_left > 0`, no critical sabotage active. Both set `meeting_requested` (truth, world: caller, reason, body). The first request in a tick wins (bucket + `tick_order`); later ones that tick are rejected silently with `intent_failed(reason="meeting_already_called")`. The meeting starts in the end-of-tick hook **after** the win check (Review Focus 1, 2).
  - `inspect_body(victim)` STATION. Private `inspection_result`: `{victim, death_window: [death_tick - d1, death_tick + d2]}` with `d1, d2 = rng.randint(0, 2)` each, `moved: bool`.
  - `drag_body(victim, to)` MOVE, impostor, `body_drag` enabled, `to` adjacent and not locked. Agent and body move. Perception as `move` plus `seen_dragging` (observers in both rooms).
  - `vent(to)` MOVE, impostor at a `vent` station, `to` in `vent_links(room)`. Truth `vented`. Perception `seen_vent_exit` / `seen_vent_enter` (observers in the source / destination room). Not recorded by `access_log`.

- [ ] **Step 1: Write the failing tests**

```python
def test_kill_rules_and_witness():
    ...  # cooldown blocks; crew cannot kill; impostor cannot kill impostor; witness gets witnessed_kill naming killer

def test_witness_in_lights_sees_someone():
    ...  # lights active: crew witness payload killer == "someone"; impostor partner sees real name

def test_killed_agent_action_dropped():                  # Review Focus 3
    # Imp and Blue alone in a room with an older body; Imp kills Blue, Blue tries to report the same tick
    evs, s = eng.resolve_tick(s, {"Imp": call("kill", target="Blue"), "Blue": call("report")})
    assert not any(e.actor == "Blue" for e in evs if e.type != "killed")
    assert s.meeting is None

def test_parity_win_beats_report_same_tick():           # Review Focus 1
    ...  # 2 impostors, 3 crew; kill makes 2v2 while a third agent reports another body → outcome impostors, phase ENDED, no meeting_started

def test_double_report_one_meeting():                   # Review Focus 2
    ...  # Red reports, Blue emergency same tick → exactly one meeting_started, caller = earlier in tick_order

def test_vent_and_drag():
    ...  # vent moves Imp Comms Array→Hydroponics with seen_vent_* to observers; drag moves body, inspection.moved is True
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules -q` → PASS.

---

### Task 8: Sabotages (lights, comms, doors, reactor, oxygen) and fixes

**Files:**
- Create: `src/tip/rules/actions/sabotage.py`
- Test: `tests/rules/test_sabotage.py`

**Interfaces:**
- Produces:
  - `class SabotageSpec` (registered in `SABOTAGES`): `name, critical: bool, start(ctx, args) -> list[NewEvent]`, `fix_progress(ctx, station) -> list[NewEvent]`, `on_tick(state, tick) -> list[NewEvent]`.
  - Action `sabotage(kind, room?)` SABOTAGE, impostor, FREE_ROAM, `tick >= sabotage_ready_tick`, no critical sabotage active, `kind` not already active. Sets `sabotage_ready_tick = tick + sabotage_cooldown`. Public `alarm` event `{kind, room?}`.
  - Action `fix(station)` FIX, any alive agent at a `sabotage_fix` station whose `params.sabotage` is active.
  - `lights`: fixed by one `fix` at the lights station. `comms`: one fix; while active, information stations (Task 9) are unavailable and `task_bar` events are suppressed. `doors(room)`: locks `room` for `doors_lock_ticks` (no entry or exit); auto-expires; no fix. `reactor`: `deadline = tick + reactor_countdown`; fixed only if both reactor stations get `fix` **in the same tick**. `oxygen`: `deadline = tick + oxygen_countdown`; fixed once both oxygen stations have been fixed (any ticks). A deadline reached → `Outcome(winner="impostors", reason="<kind>_meltdown")`.
  - Public `sabotage_fixed {kind}`. `meeting_started` clears all active sabotages and door locks (reducer).

- [ ] **Step 1: Write the failing tests**

```python
def test_reactor_needs_simultaneous_fix():
    ...  # fixes on ticks t and t+1 → still active; same tick → sabotage_fixed

def test_oxygen_two_fixes_any_order():
    ...

def test_reactor_deadline_impostor_win():
    ...  # 12 ticks unfixed → outcome.reason == "reactor_meltdown"

def test_one_critical_at_a_time_and_cooldown():
    ...

def test_doors_block_and_expire():
    ...  # move into locked room fails; after 3 ticks succeeds
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules/test_sabotage.py -q` → PASS.

---

### Task 9: Information stations, hiding

**Files:**
- Create: `src/tip/rules/actions/{stations,hide}.py`
- Test: `tests/rules/test_stations.py`

**Interfaces:**
- Produces (all STATION bucket; unavailable while `comms` is active; results are private events `visible_to=(agent,)`):
  - `watch_cameras(ticks: 1..max_intent_ticks)` durative at `camera_monitor`: each tick a `camera_feed` event listing moves on `map.cameras` edges that tick (`perceived_name`). Others in the room get `seen_working {who, station}`. Comms starting mid-watch → `intent_failed(reason="comms_down")` (Review Focus 4).
  - `read_ship_map()` at `ship_map_table`: `ship_map {room: count}` of alive agents (hidden included).
  - `read_life_monitor()` at `life_monitor`: `life_monitor {alive: [...], dead: [{who, window: [lo, hi]}]}` (same window rule as inspection, seeded per victim so it's stable across reads).
  - `read_access_log(room)` at `access_log`: `access_log {room, entries: [{who, tick}]}` for `seen_enter`-equivalent truth entries into `room` within `access_log_window` ticks. Each entry kept with probability `access_log_reliability` (seeded per entry, stable across reads). Vent exits excluded.
  - `hide(ticks: 1..max_intent_ticks)` durative PASSIVE at `hiding_spot`. While hidden: not listed in `seen_enter`/presence for entrants, cannot be killed, cannot act (the runner sends no decision requests except meetings), still receives perception of its room. Others present when hiding starts get `seen_hide`.

- [ ] **Step 1: Write the failing tests**

```python
def test_camera_sees_corridor_moves_and_fails_on_comms(): ...
def test_ship_map_counts(): ...
def test_life_monitor_window_stable_across_reads(): ...
def test_access_log_drops_some_entries_deterministically(): ...   # reliability 0.0 → empty, 1.0 → all
def test_hidden_agent_unseen_and_unkillable(): ...
def test_info_stations_unavailable_during_comms():
    assert not any(o.type == "read_ship_map" for o in eng.allowed_actions(s_comms, "Red"))
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules/test_stations.py -q` → PASS.

---

### Task 10: Social actions (talk, ask, share, accuse_privately, follow, buddy)

**Files:**
- Create: `src/tip/rules/actions/social.py`
- Test: `tests/rules/test_social.py`

**Interfaces:**
- Produces (SOCIAL bucket, FREE_ROAM, target alive and in the same room, not hidden):
  - Shared base `PrivateMessageAction` with `args: target, text (≤ 400 chars, truncated)`. Registered thin subclasses: `talk`, `ask` (+ `topic: Literal["location","alibi","sightings","other"]`), `share`, `accuse_privately` (+ `suspect`). Each emits `private_message {from, to, kind, text, topic?, suspect?}` visible to `(from, to)` and `seen_talking {a, b}` to other observers in the room. Limit `talk_cap_per_target` per target per free-roam period (counter reset by `meeting_started`).
  - `follow(target, ticks)` durative MOVE: each tick, if the follower started the tick in the target's room and the target moved, the follower moves to the same room. Otherwise `intent_failed(reason="lost")`. Target dies → `intent_failed(reason="target_dead")` (Review Focus 4).
  - `buddy(target)`: sets `pending_buddy[target] = me`, emits `private_message(kind="buddy_proposal")`. Then `buddy_accept(from)` / `buddy_decline(from)` are available to the target (only while pending). Accept → public-to-pair `buddy_formed`, appended to `buddies`. Truth record only; no rule enforcement (metrics use it in Plan 5).

- [ ] **Step 1: Write the failing tests**

```python
def test_private_message_visibility():
    ...  # visible_to == ("Red","Blue"); third agent gets seen_talking without text
def test_talk_cap_resets_after_meeting(): ...
def test_follow_tracks_then_lost_then_target_dead(): ...
def test_buddy_accept_only_when_pending(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules/test_social.py -q` → PASS.

---

### Task 11: Meetings, voting, ejection, win conditions

**Files:**
- Create: `src/tip/rules/actions/meeting.py`; modify `src/tip/rules/engine.py`, `src/tip/rules/modes/classic.py`
- Test: `tests/rules/test_meeting.py`, `tests/rules/test_win.py`

**Interfaces:**
- Produces on `Engine`:
  - `class Turn(BaseModel)`: `agent_id: str, kind: Literal["speak","hand","reply","vote"]`
  - `next_turn(state) -> Turn | None`
  - `apply_meeting_response(state, turn: Turn, speech: str | None, address: str | None, raise_hand: dict | None, vote: str | None) -> tuple[list[NewEvent], GameState]`
  - `check_win(state) -> Outcome | None` (delegates to mode)
- Meeting algorithm (end-of-tick hook starts it):
  1. Public `meeting_started {caller, reason, body, alive}`. All alive agents move to `spawn_room`; bodies cleared. `rotation = rng.child(f"meeting{k}").shuffle(alive)`. `budgets[a] = max(1, round(message_budget * budget_multiplier))`. `hands_left[a] = seat.hand_raise_limit or rules.hand_raise_limit`.
  2. `next_turn` priority: `pending_reply` (kind `reply`) → head of `hand_queue` (kind `hand`) → next rotation agent with budget > 0 (kind `speak`). After `meeting_rounds` full passes of the rotation (or nobody has budget left) → voting.
  3. A `speak`/`hand` response with non-empty `speech` consumes 1 budget and emits public `meeting_speech {who, text, address?}` (≤ 600 chars). Empty speech = pass (no budget used). `address=X` (alive, ≠ self, `replies_used[X] < reply_cap` this meeting) sets `pending_reply = X`. A `reply` turn consumes no budget. `raise_hand` (any meeting turn, `hands_left > 0`, not already queued) appends to `hand_queue` and emits public `hand_raised {who}`.
  4. Voting: one `vote` turn per alive agent in rotation order. Votes are stored hidden; after the last one, public `votes_revealed {votes}`. Plurality single max and ≠ `skip` → public `ejected {who, role?}` (`role` only when `reveal_role_on_eject`), agent dead (no body). Otherwise public `no_ejection {reason: "tie"|"skip"}`.
  5. Then `check_win`. If none: phase FREE_ROAM, all `kill_ready_tick = tick + kill_cooldown`, talk counts reset.
- Classic win (checked after every tick and after ejection): crew if `impostors_alive == 0` or (`task_total > 0` and `task_done == task_total`); impostors if `impostors_alive >= others_alive` or a critical deadline was reached; `tick >= max_ticks` → `timeout`. `extra_winners` = agents whose `Role.extra_win(state, outcome)` is True. Public `match_ended {outcome}`; phase ENDED.

- [ ] **Step 1: Write the failing tests**

```python
def test_rotation_budget_and_rounds(): ...           # 3 rounds, budget 3: each agent speaks ≤ 3 times, then voting
def test_address_grants_one_reply(): ...             # B replies next; second address to B in same meeting gives no reply turn
def test_hand_queue_respects_limit(): ...
def test_everyone_skips_no_ejection(): ...
def test_tie_no_ejection(): ...                      # 2 alive-vs-2 split
def test_ejection_reveal_flag(): ...                 # role in payload only when reveal_role_on_eject
def test_meeting_clears_bodies_and_sabotage(): ...
def test_crew_win_by_tasks_and_by_ejection(): ...
def test_timeout_outcome(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules -q` → PASS.

---

### Task 12: Wildcard role (extendability proof)

**Files:**
- Modify: `src/tip/rules/roles.py`, `src/tip/rules/modes/classic.py`
- Test: `tests/rules/test_wildcard.py`

**Interfaces:**
- `wildcard` role, team `neutral`, counts as "other" for parity. Off unless `roles.wildcard >= 1`. At setup, a private `objective_assigned` event: objective drawn from `WILDCARD_OBJECTIVES` registry (a `Registry` in `roles.py`), built-in `eject_target {target}` (target = random non-wildcard agent). `extra_win`: the target was ejected while the wildcard was alive at that moment (record in `AgentState.objective["achieved"]` via reducer on `ejected`). The wildcard has no tasks (fake list like impostors) and cannot kill or sabotage.

- [ ] **Step 1: Write the failing tests**

```python
def test_wildcard_disabled_by_default(): ...
def test_wildcard_objective_private_and_extra_win():
    ...  # roles {crew:5, impostor:2, wildcard:1}; eject target → outcome.extra_winners == [wildcard]
def test_new_objective_plugin_registers_without_core_change():
    WILDCARD_OBJECTIVES.register("survive")(SurviveObjective)   # defined in test
    ...  # setup with config selecting it works
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/rules/test_wildcard.py -q` → PASS.

---

### Task 13: Observation builder and leak tests

**Files:**
- Create: `src/tip/perception/{__init__,observe}.py`
- Test: `tests/perception/test_observe.py`

**Interfaces:**
- Produces:
  - `class SelfView(BaseModel)`: `id, role, alive, room, intent: Intent | None, tasks: list[TaskProgress], partners: list[str]` (impostors only), `objective: dict | None, kill_ready_in: int | None` (impostors), `emergency_left: int, here: list[str]` (visible agents in the room via `perceived_name`).
  - `class ObservedEvent(BaseModel)`: `seq, tick, phase, type, actor, payload` (no visibility fields).
  - `class Observation(BaseModel)`: `agent_id, tick, phase, briefing: str, self_view: SelfView, events: list[ObservedEvent], meeting: dict | None` (public meeting state: caller, round, speaking order, transcript so far).
  - `def build_observation(state: GameState, events: Sequence[Event], agent_id: str, roles: Registry = ROLES, since_seq: int = 0) -> Observation`. Includes only `can_see(e, agent_id)` events with `seq > since_seq`. `self_view` comes from the agent's own state only. `here` excludes hidden agents.
- Leak-test approach: run full random matches (Task 15 helper `run_random_match(seed)`), and for every decision request recorded, assert: (a) every event in the observation satisfies `can_see`; (b) no world-only event type (`killed`, `moved`, `vented`, `role_assigned` of others, `decision`) appears; (c) other agents' roles never appear in `self_view` unless partners; (d) the observation JSON doesn't contain another agent's `reasoning` text. (This test lives here but runs after Task 15 exists. Mark it `@pytest.mark.integration` and enable it in Task 15.)

- [ ] **Step 1: Write the failing tests**

```python
def test_observation_filters_by_visibility(): ...
def test_crew_selfview_has_no_partners_impostor_has(): ...
def test_hidden_agents_not_in_here(): ...
def test_since_seq_incremental(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/perception -q` → PASS.

---

### Task 14: Decision schema, validation/retry, decision points, bot seats

**Files:**
- Create: `src/tip/agents/{__init__,decision,schedule,seats}.py`
- Test: `tests/agents/test_decision.py`, `tests/agents/test_schedule.py`, `tests/agents/test_seats.py`

**Interfaces:**
- Produces:
  - `class DecisionRequest(BaseModel)`: `match_id, agent_id, kind: Literal["free_roam","speak","hand","reply","vote"], observation: Observation, allowed_actions: list[ActionOption], response_schema: dict, error: str | None = None, reason: str` (why the agent is being asked).
  - `class Belief(BaseModel)`: `suspicion: int | None = Field(None, ge=0, le=100), trust: int | None = Field(None, ge=0, le=100), note: str = ""`
  - `class DecisionResponse(BaseModel)` (spec §7.1): `reasoning: str = "", action: ActionCall | None = None, plan: str | None = None, speech: str | None = None, address: str | None = None, raise_hand: dict | None = None, vote: str | None = None, beliefs: dict[str, Belief] = {}`
  - `def parse_and_validate(raw: str, req: DecisionRequest, engine: Engine, state: GameState) -> tuple[DecisionResponse | None, str | None]`. Returns `(resp, None)` or `(None, error_message)`. Checks: JSON parses; model validates; free_roam → `action` present and `engine.validate` passes; vote → `vote` is an alive agent or `"skip"`; speak/hand/reply → `action` ignored.
  - `def fallback(kind) -> DecisionResponse`: free_roam `wait(1)`, vote `skip`, speech kinds empty speech.
  - `REASONS = ["no_intent","intent_failed","saw_body","witnessed_kill","room_change_observed","alarm","addressed","buddy_proposal","kill_opportunity","max_idle"]`
  - `def should_decide(state: GameState, agent_id: str, new_events: Sequence[Event], rules: RulesConfig) -> str | None`: first matching reason in `REASONS` order, filtered by `rules.salience`. Dead or hidden-and-busy agents → None. `kill_opportunity`: impostor, cooldown ready, exactly one non-impostor alive in its room and no one else. `max_idle`: `tick - last_decision_tick >= max_idle_ticks`.
  - `class Seat(Protocol)`: `async def decide(self, req: DecisionRequest) -> str` (raw text).
  - `ScriptedSeat(responses: list[str | dict] | Callable[[DecisionRequest], str | dict])` (registered `SEATS["scripted"]`); `RandomSeat(rng: Rng, invalid_rate: float = 0.0)` (registered `SEATS["random"]`): picks a random allowed option and random legal args from `choices`; random speech/votes; with `invalid_rate`, emits garbage or illegal actions to exercise retries.
  - Every decision is logged as a world-only `decision` event: `{agent, kind, reason, raw, parsed, retries, fallback: bool, error?}`. It has a no-op reducer, except it sets `last_decision_tick` and merges `beliefs` into `state.beliefs[agent]` (add `beliefs: dict[str, dict[str, Belief]]` to GameState).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("raw", ["not json", '{"action": 5}', '{"action": {"type": "kill", "args": {"target": "Blue"}}}'])
def test_bad_outputs_rejected_with_message(raw):          # crew trying to kill, garbage, wrong type
    resp, err = parse_and_validate(raw, free_roam_req("Red"), eng, s)
    assert resp is None and err

def test_vote_must_be_alive_or_skip(): ...
def test_should_decide_reasons_and_salience_filter():
    ...  # room_change_observed fires under rich, not under lean
def test_kill_opportunity_only_when_alone_with_one(): ...
def test_max_idle(): ...
def test_random_seat_only_picks_allowed_when_invalid_rate_zero(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/agents -q` → PASS.

---

### Task 15: Match runner, log, replay, run modes, CLI, fuzz

**Files:**
- Create: `src/tip/core/log.py`, `src/tip/runner/{__init__,controller,match}.py`, `src/tip/cli.py`, `data/matches/bots-classic.yaml`
- Test: `tests/runner/test_match.py`, `tests/runner/test_fuzz.py`, `tests/test_cli.py`

**Interfaces:**
- Produces:
  - `class MatchLog`: `create(root: Path, cfg: MatchConfig) -> MatchLog` (folder `root/<YYYYMMDD-HHMMSS>-<seed>/`, writes resolved `config.yaml`), `append(ev: NewEvent) -> Event` (assigns `seq`, appends a JSON line, flushes), `events() -> list[Event]`, `load(path) -> MatchLog`, `replay(upto_seq: int | None = None) -> GameState`.
  - `class RunController`: `__init__(mode: Literal["autopilot","step"])`, `async checkpoint(kind: Literal["tick","meeting_turn"]) -> None` (autopilot: returns; step: awaits `release()`), `release(n: int = 1)`, `pause()`, `resume()`. Plan 3 drives it over the API.
  - `class MatchRunner`: `__init__(cfg: MatchConfig, seats: dict[str, Seat], log: MatchLog, controller: RunController | None = None)`, `async run() -> Outcome`. Loop: setup → while no outcome: if FREE_ROAM → for each agent with `should_decide`, request (concurrency capped by `max_concurrent_decisions`, but **results applied in `tick_order`** for determinism) with one retry carrying `error`, then fallback → `resolve_tick` → log → `checkpoint("tick")`. If MEETING/VOTING → `next_turn` → request → `apply_meeting_response` → log → `checkpoint("meeting_turn")`. Hidden agents with an active hide intent are skipped in free roam.
  - `def run_random_match(seed: int, invalid_rate: float = 0.0, tmp: Path | None = None) -> tuple[Outcome, MatchLog]` (test helper in `tests/runner/helpers.py`).
  - CLI (Typer): `tip match run <config.yaml> [--seed N] [--set key=value ...] [--out matches/]` prints outcome, ticks, events, and the log path; `tip match replay <match_dir> [--seq N]` prints a state summary (tick, phase, alive, roles, bodies, outcome).
  - `data/matches/bots-classic.yaml`: map `maps/meridian.yaml`, seed 1, 8 `random` seats Red, Blue, Green, Yellow, Orange, Purple, Cyan, White.

- [ ] **Step 1: Write the failing tests**

```python
def test_full_random_match_completes_and_replays(tmp_path):
    outcome, log = run_random_match(seed=1, tmp=tmp_path)
    assert outcome.winner in {"crew", "impostors", "timeout"}
    assert log.replay() == final_state_of(log)                 # fold(log) equals the runner's final state

def test_same_seed_same_log(tmp_path):
    _, a = run_random_match(seed=5, tmp=tmp_path / "a"); _, b = run_random_match(seed=5, tmp=tmp_path / "b")
    assert (a.path / "events.jsonl").read_bytes() == (b.path / "events.jsonl").read_bytes()

def test_step_mode_waits_for_release(): ...               # runner blocks at first checkpoint until controller.release()

@settings(max_examples=200, deadline=None)
@given(seed=st.integers(0, 10**6), invalid=st.sampled_from([0.0, 0.3]))
def test_fuzz_invariants(seed, invalid):
    outcome, log = run_random_match(seed, invalid_rate=invalid)
    evs = log.events()
    dead_at = first_seq_of_death(evs)
    assert all(e.actor not in dead_at or e.seq < dead_at[e.actor] or e.type in META_TYPES for e in evs)
    assert all(state_role(evs, e.actor) == "impostor" for e in evs if e.type == "killed")
    assert outcome is not None

def test_cli_run_and_replay(tmp_path):
    r = CliRunner().invoke(app, ["match", "run", "data/matches/bots-classic.yaml", "--out", str(tmp_path)])
    assert r.exit_code == 0 and "winner" in r.stdout
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. Enable the Task 13 leak integration test.
- [ ] **Step 4:** Run `uv run pytest -q` → all PASS (fuzz included).
- [ ] **Step 5:** Run `uv run tip match run data/matches/bots-classic.yaml` → prints an outcome and the match folder. Then `uv run tip match replay <that folder>` → prints the same final tick/outcome.
