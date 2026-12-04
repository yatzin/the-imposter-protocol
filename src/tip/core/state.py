"""Game state models, reducers (one per truth event type) and fold.

Events are the only way state changes. Reducers mutate the given state in place and
return it; `fold` works on a deep copy of `initial`, so callers' states are untouched.
"""
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from tip.core.events import Event, Phase
from tip.core.registry import REDUCERS, ROLES
from tip.rules.context import Intent


class TaskProgress(BaseModel):
    task_id: str
    step: int = 0
    ticks_done: int = 0
    done: bool = False
    fake: bool = False


NOTE_MAX = 200


class Belief(BaseModel):
    """An agent's stated opinion of another agent (0-100 scales; None = no opinion)."""

    suspicion: int | None = Field(None, ge=0, le=100)
    trust: int | None = Field(None, ge=0, le=100)
    note: str = ""

    @field_validator("note")
    @classmethod
    def _cap_note(cls, v: str) -> str:
        return v[:NOTE_MAX]


class AgentState(BaseModel):
    id: str
    role: str = ""
    alive: bool = True
    room: str
    intent: Intent | None = None
    tasks: list[TaskProgress] = []
    kill_ready_tick: int = 0
    emergency_left: int = 0
    hidden: bool = False
    last_decision_tick: int = -1
    budget_multiplier: float = 1.0
    hand_raise_limit: int | None = None  # seat override of rules.hand_raise_limit
    objective: dict | None = None
    talk_counts: dict[str, int] = {}
    chatter_left: int = 0  # free messages left (rules.chatter_pool at the start)
    chatter_clock: int | None = None  # tick the refill countdown started; None = not counting
    powers: list[str] = []  # secret powers held and not yet used
    powers_received: int = 0  # powers granted to this agent so far
    power_history: list[str] = []  # names of every power granted to this agent (never repeated)


class Body(BaseModel):
    victim: str
    room: str
    killer: str
    death_tick: int
    moved: bool = False


class SabotageState(BaseModel):
    name: str
    started_tick: int
    deadline_tick: int | None = None
    fixed_stations: list[str] = []
    params: dict = {}


class MeetingState(BaseModel):
    caller: str
    reason: Literal["report", "emergency", "monitor", "stall", "device"]
    body: str | None = None
    round: int = 0
    rotation: list[str] = []
    cursor: int = 0
    budgets: dict[str, int] = {}
    hands_left: dict[str, int] = {}
    hand_queue: list[str] = []
    pending_reply: str | None = None
    replies_used: dict[str, int] = {}
    votes: dict[str, str] = {}
    transcript: list[dict] = []


class Outcome(BaseModel):
    winner: Literal["crew", "impostors", "timeout"]
    reason: str
    extra_winners: list[str] = []


class GameState(BaseModel):
    tick: int = 0
    phase: Phase = Phase.SETUP
    agents: dict[str, AgentState] = {}
    bodies: dict[str, Body] = {}
    sabotages: dict[str, SabotageState] = {}
    sabotage_ready_tick: int = 0
    doors_locked: dict[str, int] = {}
    meeting: MeetingState | None = None
    buddies: list[tuple[str, str]] = []
    pending_buddy: dict[str, str] = {}
    outcome: Outcome | None = None
    task_total: int = 0
    task_done: int = 0
    seen_bodies: dict[str, list[str]] = {}  # agent -> victims whose body it was told about
    death_ticks: dict[str, int] = {}  # victim -> tick of death (set by `killed`; outlives the body)
    meetings_held: int = 0  # meetings started so far (seeds each meeting's rotation)
    beliefs: dict[str, dict[str, Belief]] = {}  # agent -> target -> latest stated belief (decision events)
    room_entries: list[dict] = []  # {who, room, tick} per `moved` event (access log source); kept whole
    names: dict[str, str] = {}  # agent -> public name (`agent_named` events)
    characters: dict[str, dict] = {}  # agent -> {backstory, secret?} (`character_created`, private)
    character_words: dict[str, dict[str, str]] = {}  # agent -> {category: word} (`character_seeded`, private)
    introductions: dict[str, str] = {}  # agent -> introduction text, in speaking order
    final_words: dict[str, str] = {}  # agent -> final words after the match ended, in speaking order
    powers_granted: int = 0  # secret powers handed out so far (match-wide cap)
    # effect kind -> holder -> params: a power's running effect (nanobots, bug, camera_hack, cloak),
    # and "intent_shown": actor -> {real id: CLOAKED}, how the actor saw a cloaked target when
    # they chose it (so the shown intent stays the same after the cloak ends)
    effects: dict[str, dict[str, dict]] = {}
    last_words: dict[str, str] = {}  # agent -> recorded last words not yet played
    # players known by everyone to be out: not alive when the latest meeting started
    announced_out: list[str] = []
    idle_ticks: int = 0  # free-roam ticks in a row in which nobody did anything (stall check)
    stall_meeting: bool = False  # the latest meeting was a stall meeting and nothing happened since

    def alive_in(self, room: str, include_hidden: bool = False) -> list[str]:
        return [a.id for a in self.agents.values()
                if a.alive and a.room == room and (include_hidden or not a.hidden)]

    def alive_ids(self) -> list[str]:
        return [a.id for a in self.agents.values() if a.alive]

    def _alive_team(self, impostor: bool) -> list[str]:
        import tip.rules.roles  # noqa: F401  (ensure roles are registered)
        return [a.id for a in self.agents.values()
                if a.alive and (ROLES.get(a.role).team == "impostor") == impostor]

    def impostors_alive(self) -> list[str]:
        return self._alive_team(True)

    def others_alive(self) -> list[str]:
        return self._alive_team(False)


def display_name(state: GameState, agent_id: str) -> str:
    """The agent's public name, else its id (the color)."""
    return state.names.get(agent_id, agent_id)


def apply(state: GameState, event: Event) -> GameState:
    """Apply one event via its registered reducer (unknown type -> PluginNotFound)."""
    reducer = REDUCERS.get(event.type)
    state.tick = max(state.tick, event.tick)  # a quick reply is stamped with the tick before
    return reducer(state, event)


def fold(events: Iterable[Event], initial: GameState | None = None) -> GameState:
    state = initial.model_copy(deep=True) if initial is not None else GameState()
    for ev in events:
        state = apply(state, ev)
    return state


def register_noop(*types: str) -> None:
    """Register do-nothing reducers for perception/decision event types."""
    for t in types:
        REDUCERS.register(t)(lambda state, event: state)


# Perception / decision log events carry no truth; later tasks add their own via register_noop.
register_noop("observation", "decision_requested", "decision_made", "decision_failed",
              "memory_summary")
register_noop("seat_handover")  # world-only record of a seat handed to an AI or bot mid-match


@REDUCERS.register("match_started")
def _match_started(state: GameState, event: Event) -> GameState:
    return state


@REDUCERS.register("spawned")
def _spawned(state: GameState, event: Event) -> GameState:
    """Public {room, agents: [{id, emergency_left, kill_ready_tick, chatter_left}]}."""
    room = event.payload["room"]
    for a in event.payload["agents"]:
        state.agents[a["id"]] = AgentState(
            id=a["id"], room=room,
            emergency_left=a.get("emergency_left", 0),
            kill_ready_tick=a.get("kill_ready_tick", 0),
            chatter_left=a.get("chatter_left", 0),
        )
    return state


@REDUCERS.register("seat_knobs")
def _seat_knobs(state: GameState, event: Event) -> GameState:
    """World-only {agents: {id: {budget_multiplier, hand_raise_limit}}}: per-seat personality
    knobs, kept out of public events."""
    for agent_id, knobs in event.payload["agents"].items():
        agent = state.agents[agent_id]
        agent.budget_multiplier = knobs.get("budget_multiplier", 1.0)
        agent.hand_raise_limit = knobs.get("hand_raise_limit")
    return state


@REDUCERS.register("role_assigned")
def _role_assigned(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].role = event.payload["role"]
    return state


@REDUCERS.register("objective_assigned")
def _objective_assigned(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].objective = dict(event.payload)
    return state


@REDUCERS.register("tasks_assigned")
def _tasks_assigned(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.actor]
    agent.tasks = [TaskProgress(task_id=t["task_id"], fake=t["fake"]) for t in event.payload["tasks"]]
    state.task_total += sum(t["steps"] for t in event.payload["tasks"] if not t["fake"])
    return state


@REDUCERS.register("phase_changed")
def _phase_changed(state: GameState, event: Event) -> GameState:
    state.phase = Phase(event.payload["phase"])
    return state


@REDUCERS.register("character_created")
def _character_created(state: GameState, event: Event) -> GameState:
    """Private {agent, backstory, secret?}: the agent's invented character."""
    state.characters[event.payload["agent"]] = {k: v for k, v in event.payload.items()
                                                if k != "agent"}
    return state


@REDUCERS.register("character_seeded")
def _character_seeded(state: GameState, event: Event) -> GameState:
    """Private {agent, words}: the keywords dealt to the agent for its character."""
    state.character_words[event.payload["agent"]] = dict(event.payload["words"])
    return state


@REDUCERS.register("introduction")
def _introduction(state: GameState, event: Event) -> GameState:
    """Public {who, text}: what the player said about their character (not for passes)."""
    state.introductions[event.payload["who"]] = event.payload["text"]
    return state


@REDUCERS.register("final_words")
def _final_words(state: GameState, event: Event) -> GameState:
    """Public {who, text, dead}: the player's message to the crew after the match ended (not for
    passes); `dead` when they spoke from out of the game."""
    state.final_words[event.payload["who"]] = event.payload["text"]
    return state


@REDUCERS.register("agent_named")
def _agent_named(state: GameState, event: Event) -> GameState:
    """Public {agent, name, fallback}: the agent's public name (its color when `fallback`)."""
    state.names[event.payload["agent"]] = event.payload["name"]
    return state
