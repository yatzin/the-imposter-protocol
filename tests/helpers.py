from pathlib import Path

from tip.core.config import MatchConfig
from tip.core.events import Event, NewEvent
from tip.core.registry import MODES, load_plugins
from tip.core.rng import Rng
from tip.core.stores import resolve_map_path
from tip.world.map import load_map

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
COLORS = ["Red", "Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"]


def seq(new_events: list[NewEvent]) -> list[Event]:
    return [Event(seq=i, **e.model_dump()) for i, e in enumerate(new_events, start=1)]


def make_config(seed: int = 7, **cfg_overrides) -> MatchConfig:
    doc = {"map": "maps/meridian.yaml", "seed": seed, "seats": [{"color": c} for c in COLORS]}
    doc.update(cfg_overrides)
    return MatchConfig.model_validate(doc)


def setup_events(seed: int, **cfg_overrides) -> list[NewEvent]:
    load_plugins()
    cfg = make_config(seed, **cfg_overrides)
    game_map = load_map(resolve_map_path(cfg.map, DATA_DIR))
    return MODES.get("classic")().setup(cfg, game_map, Rng(cfg.seed))


def call(type: str, **args) -> "ActionCall":
    from tip.rules.context import ActionCall
    return ActionCall(type=type, args=args)


def only_impostors(*impostors: str) -> dict[str, str]:
    """A full `roles` override: the named seats are impostors, every other seat is crew."""
    return {c: "impostor" if c in impostors else "crew" for c in COLORS}


def engine_with(positions: dict[str, str] | None = None, roles: dict[str, str] | None = None,
                doors_locked: dict[str, int] | None = None, tasks: dict[str, list[str]] | None = None,
                sabotages: dict | None = None, bodies: dict[str, str] | None = None, seed: int = 1,
                **rule_overrides):
    """8-seat classic match on meridian after setup, with test-only overrides applied.

    Overrides are direct state edits (allowed in this helper only). Agents not named in
    `positions` stay at spawn. `sabotages` maps name -> dict of SabotageState fields.
    `bodies` maps victim -> room: the victim is dead with a body there (death_tick 0).
    """
    from tip.core.state import Body, SabotageState, TaskProgress, fold
    from tip.rules.engine import Engine

    load_plugins()
    cfg = make_config(seed, rules=rule_overrides) if rule_overrides else make_config(seed)
    game_map = load_map(resolve_map_path(cfg.map, DATA_DIR))
    eng = Engine(cfg, game_map, Rng(cfg.seed))
    s = fold(seq(eng.setup()))
    for agent, room in (positions or {}).items():
        s.agents[agent].room = room
    for agent, role in (roles or {}).items():
        s.agents[agent].role = role
    s.doors_locked.update(doors_locked or {})
    if tasks is not None:
        from tip.core.registry import ROLES
        for agent, ids in tasks.items():
            fake = ROLES.get(s.agents[agent].role).team != "crew"
            s.agents[agent].tasks = [TaskProgress(task_id=t, fake=fake) for t in ids]
        s.task_total = sum(max(1, len(game_map.tasks[t.task_id].steps))
                           for a in s.agents.values() for t in a.tasks if not t.fake)
    for name, fields in (sabotages or {}).items():
        s.sabotages[name] = SabotageState(**{"name": name, "started_tick": s.tick, **fields})
    for victim, room in (bodies or {}).items():
        s.agents[victim].alive = False
        s.agents[victim].room = room
        s.bodies[victim] = Body(victim=victim, room=room, killer="unknown", death_tick=0)
        s.death_ticks[victim] = 0
    return eng, s


ADMIN = "admin-secret"


def api_client(tmp_path, allowed_hosts: set[str] | None = None, **client_kw):
    """(TestClient, manager, data_dir) for the HTTP API. Data is a copy under tmp_path;
    matches go to tmp_path/matches; no endpoint ping. Use the client as a context manager.
    `allowed_hosts` turns on the Host / Origin guard (pass a matching `base_url`)."""
    import shutil

    from fastapi.testclient import TestClient  # its import warning: see tests/conftest.py

    from tip.server.app import create_app
    from tip.server.manager import MatchManager

    data = tmp_path / "data"
    shutil.copytree(DATA_DIR, data, ignore=shutil.ignore_patterns("__pycache__"))
    mgr = MatchManager(data, tmp_path / "matches", ping=False)
    app = create_app(mgr, ADMIN, data, allowed_hosts=allowed_hosts)
    return TestClient(app, **client_kw), mgr, data


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def start_meeting(roles: dict[str, str] | None = None, bodies: dict[str, str] | None = None,
                  before=None, seed: int = 1, **rule_overrides):
    """engine_with(...) then Red (at spawn, by the button) calls an emergency meeting.

    `before(state)` may edit the state (test-only) before the meeting starts.
    Returns (engine, state in the meeting, events of the tick that started it).
    """
    eng, s = engine_with(roles=roles or only_impostors("Yellow", "Orange"), bodies=bodies,
                         seed=seed, **rule_overrides)
    if before is not None:
        before(s)
    evs, s = eng.resolve_tick(s, {"Red": call("emergency_meeting")})
    return eng, s, evs


def drive_meeting(eng, s, respond, max_turns: int = 500):
    """Run turns until next_turn is None. `respond(turn, state)` returns the kwargs for
    apply_meeting_response (speech/address/raise_hand/vote). Returns (turns, events, state)."""
    turns, events = [], []
    for _ in range(max_turns):
        turn = eng.next_turn(s)
        if turn is None:
            return turns, events, s
        turns.append(turn)
        evs, s = eng.apply_meeting_response(s, turn, **respond(turn, s))
        events += evs
    raise AssertionError("meeting did not finish")


def make_request(eng, s, agent_id: str, kind: str = "free_roam", reason: str = "no_intent",
                 events=()):
    """A DecisionRequest for `agent_id` built from the engine's allowed actions and observation."""
    from tip.agents.decision import DecisionRequest, DecisionResponse
    from tip.perception.observe import build_observation
    return DecisionRequest(
        match_id="m", agent_id=agent_id, kind=kind,
        observation=build_observation(s, list(events), agent_id),
        allowed_actions=eng.allowed_actions(s, agent_id),
        response_schema=DecisionResponse.model_json_schema(), reason=reason)


def make_prompt_inputs(eng, s, agent_id: str, kind: str = "free_roam", reason: str = "no_intent",
                       events=(), seat=None, memory_text: str = "", error: str | None = None,
                       data_dir: Path = DATA_DIR):
    """PromptInputs for `agent_id` built from the engine's observation, allowed actions, the
    prompt texts in `data_dir` (rules) and the map."""
    from tip.agents.prompt import PromptInputs, map_text, prompt_store
    from tip.core.config import SeatConfig
    from tip.perception.observe import build_observation
    texts = prompt_store(data_dir).snapshot()
    return PromptInputs(
        observation=build_observation(s, list(events), agent_id,
                                     refill_ticks=eng.cfg.rules.chatter_refill_ticks,
                                     chatter_pool=eng.cfg.rules.chatter_pool),
        allowed_actions=(eng.allowed_actions(s, agent_id)
                         if kind in ("free_roam", "quick_reply") else []),
        kind=kind, reason=reason, memory_text=memory_text,
        seat=seat if seat is not None else SeatConfig(color=agent_id),
        rules_text=MODES.get(eng.cfg.mode)().rules_text(eng.cfg, texts),
        map_text=map_text(eng.map), game_map=eng.map, beliefs=dict(s.beliefs.get(agent_id, {})), error=error)

