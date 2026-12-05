"""Observation builder: the ONLY path from world state to an agent.

Everything an agent sees is derived here from (a) its own AgentState, (b) public meeting
state, and (c) events passing `can_see`. Never read other agents' roles beyond the
impostor-team partner list.
"""
from collections.abc import Sequence

from pydantic import BaseModel, Field

import tip.rules.roles  # noqa: F401  (ensure roles are registered)
from tip.core.events import Event, Phase, can_see
from tip.core.registry import ROLES, Registry
from tip.core.state import GameState, TaskProgress
from tip.rules.base import perceived_name
from tip.rules.context import Intent


def _proof_ticks(state, me) -> list[list]:
    """[tick, room] pairs a holder of proof_of_presence can prove (their own room only)."""
    if "proof_of_presence" not in me.powers:
        return []
    from tip.rules.powers import presence_ticks
    return [[t, room] for t, room in presence_ticks(state, me.id)]


class SelfView(BaseModel):
    id: str
    role: str
    alive: bool
    room: str
    intent: Intent | None = None
    tasks: list[TaskProgress] = []
    partners: list[str] = []  # impostor team only
    objective: dict | None = None
    kill_ready_in: int | None = None  # roles on the impostor team only
    emergency_left: int = 0
    chatter_left: int = 0  # free messages left
    chatter_next: int | None = None  # ticks until one comes back (1 = end of this tick); None: none due
    # the most it can hold; None: the caller did not say. Not dumped: it only decides the prompt's
    # "most you can hold" line, and logged observations keep their bytes
    chatter_pool: int | None = Field(default=None, exclude=True)
    here: list[str] = []  # visible agents in the room (perceived names)
    powers: list[str] = []  # secret powers held and not used yet
    # proof of presence held: [tick, own room] for each tick the game can prove (decides the speech
    # prompt's `show_proof` field and the browser's tick picker; not dumped, so logged
    # observations keep their bytes)
    proof_ticks: list[list] = Field(default=[], exclude=True)

    @property
    def proof_ready(self) -> bool:
        return bool(self.proof_ticks)
    # nanobots in you that can still be set off: {holder (as you saw them), start, until}
    nanobots_in_you: list[dict] = []
    # players this agent knows are out of the game: agent id -> "dead" | "ejected"
    known_out: dict[str, str] = {}


class ObservedEvent(BaseModel):
    seq: int
    tick: int
    phase: Phase
    type: str
    actor: str | None = None
    payload: dict = {}


class Observation(BaseModel):
    agent_id: str
    tick: int
    phase: Phase
    briefing: str
    self_view: SelfView
    events: list[ObservedEvent] = []
    meeting: dict | None = None


def _meeting_view(state: GameState, rounds: int | None = None) -> dict | None:
    """The meeting as a player may see it; `rounds` is the match's number of discussion rounds."""
    m = state.meeting
    if m is None:
        return None
    # No votes before reveal: votes are never included here.
    return {
        "caller": m.caller,
        "reason": m.reason,
        "body": m.body,
        "round": m.round,
        "rounds": rounds,
        "rotation": list(m.rotation),
        "transcript": [dict(t) for t in m.transcript],
        "hand_queue": list(m.hand_queue),
        "phase": state.phase.value,
    }


def _swap(value, alias: dict[str, str]):
    if isinstance(value, str):
        return alias.get(value, value)
    if isinstance(value, list):
        return [_swap(v, alias) for v in value]
    if isinstance(value, dict):
        return {k: _swap(v, alias) for k, v in value.items()}
    return value


def shown_payload(payload: dict, agent_id: str) -> dict:
    """An event payload as `agent_id` sees it: the `_alias` marker (the actor chose a cloaked
    player by the `CLOAKED` token) is removed, and for the actor the real id becomes the token."""
    mark = payload.get("_alias")
    if mark is None:
        return dict(payload)
    rest = {k: v for k, v in payload.items() if k != "_alias"}
    return _swap(rest, mark["map"]) if mark["who"] == agent_id else rest


def _shown_intent(state: GameState, me) -> Intent | None:
    """The agent's intent, naming a cloaked target as the agent saw them when choosing (so a cloak
    ending later reveals nothing)."""
    if me.intent is None:
        return None
    shown = me.intent.model_copy(deep=True)
    seen = state.effects.get("intent_shown", {}).get(me.id, {})
    shown.args = {k: seen.get(v, v) if isinstance(v, str) else v for k, v in shown.args.items()}
    return shown


def _nanobots_in(state: GameState, me) -> list[dict]:
    """The nanobots injected into `me` whose window has not closed (the holder, as `me` saw them
    when injected). Not told: whether the holder is still alive (the window end tells)."""
    return [{"holder": e["holder_as"], "start": e["start"], "until": e["until"]}
            for e in state.effects.get("nanobots", {}).values()
            if e["target"] == me.id and me.alive and state.tick <= e["until"]]


# event type -> how to read who died from its payload (as the viewer sees it)
_DEATHS = {
    "saw_body": lambda p: [p.get("victim")],
    "witnessed_kill": lambda p: [p.get("victim")],
    "inspection_result": lambda p: [] if p.get("alive") else [p.get("victim")],
    "collapsed": lambda p: [p.get("who")],
    "last_words_played": lambda p: [p.get("who")],
    "life_monitor": lambda p: [d.get("who") for d in p.get("dead", []) if isinstance(d, dict)],
    "camera_hack_feed": lambda p: [k.get("victim") for k in p.get("kills", []) if isinstance(k, dict)],
}


# event type -> the players it shows alive (a dead player produces none of these). Later evidence
# clears an earlier "dead" mark (a fake body: power play_dead), never an "ejected" one.
_ALIVE = {
    "seen_enter": lambda p: [p.get("who")], "seen_leave": lambda p: [p.get("who")],
    "seen_working": lambda p: [p.get("who")], "seen_visual_task": lambda p: [p.get("who")],
    "seen_faking": lambda p: [p.get("who")], "seen_hide": lambda p: [p.get("who")],
    "seen_vent_enter": lambda p: [p.get("who")], "seen_vent_exit": lambda p: [p.get("who")],
    "vanished": lambda p: [p.get("who")], "appeared": lambda p: [p.get("who")],
    "seen_dragging": lambda p: [p.get("who")], "seen_getting_up": lambda p: [p.get("who")],
    "play_dead_revealed": lambda p: [p.get("who")],
    "seen_talking": lambda p: [p.get("a"), p.get("b")],
    "said": lambda p: [p.get("from")], "echo_heard": lambda p: [p.get("from")],
    "meeting_started": lambda p: list(p.get("alive", [])),
    "inspection_result": lambda p: [p.get("victim")] if p.get("alive") else [],
}


def known_out(state: GameState, events: Sequence[Event], agent_id: str) -> dict[str, str]:
    """Who `agent_id` knows is out, from the events it saw: voted out (`ejected`), or dead (not
    alive when a meeting started, a body found or inspected, a kill seen, a life monitor or camera
    hack reading, a collapse, last words played, or a kill it made). Redacted names never count.
    A death the game confirmed (`last_words_played` with `confirmed`) is never cleared by later
    evidence, as an ejection is not."""
    out: dict[str, str] = {}
    confirmed: set[str] = set()

    def mark(who, status: str) -> None:
        if isinstance(who, str) and who in state.agents and who != agent_id and out.get(who) != "ejected":
            out[who] = status

    for e in events:
        mine = e.type == "killed" and e.actor == agent_id
        if not mine and not can_see(e, agent_id):
            continue
        p = e.payload
        for who in _ALIVE.get(e.type, lambda _: [])(p):
            if isinstance(who, str) and out.get(who) == "dead" and who not in confirmed:
                del out[who]
        if e.type == "last_words_played" and p.get("confirmed") and isinstance(p.get("who"), str):
            confirmed.add(p["who"])
        if e.type == "ejected":
            mark(p.get("who"), "ejected")
        elif e.type == "meeting_started":
            alive = set(p.get("alive", []))
            for a in state.agents:
                if a not in alive:
                    mark(a, "dead")
        elif mine:
            mark(p.get("victim"), "dead")
        elif e.type in _DEATHS:
            for who in _DEATHS[e.type](p):
                mark(who, "dead")
    return out


def _chatter_next(state: GameState, me, refill_ticks: int | None) -> int | None:
    """Ticks until the next free message comes back (the `chatter_refill` tick hook), or None
    when no countdown runs (full pool) or `refill_ticks` is not known."""
    if me.chatter_clock is None or refill_ticks is None:
        return None
    return max(1, me.chatter_clock + refill_ticks - state.tick)


def build_observation(state: GameState, events: Sequence[Event], agent_id: str,
                      roles: Registry = ROLES, since_seq: int = 0,
                      refill_ticks: int | None = None,
                      chatter_pool: int | None = None,
                      meeting_rounds: int | None = None,
                      history: Sequence[Event] | None = None) -> Observation:
    """`events` are the ones to show; `history` (default: `events`) is the whole log so far, which
    `known_out` reads: who is out must not be forgotten once the event was shown."""
    me = state.agents[agent_id]
    role = roles.get(me.role)()
    on_impostor_team = role.team == "impostor"
    partners = ([a.id for a in state.agents.values()
                 if a.id != agent_id and roles.get(a.role).team == "impostor"]
                if on_impostor_team else [])
    here = [perceived_name(state, agent_id, other)
            for other in state.alive_in(me.room) if other != agent_id]
    view = SelfView(
        id=me.id, role=me.role, alive=me.alive, room=me.room,
        intent=_shown_intent(state, me),
        tasks=[t.model_copy() for t in me.tasks],
        partners=partners,
        objective=dict(me.objective) if me.objective else None,
        kill_ready_in=max(0, me.kill_ready_tick - state.tick) if on_impostor_team else None,
        emergency_left=me.emergency_left,
        chatter_left=me.chatter_left, chatter_next=_chatter_next(state, me, refill_ticks),
        chatter_pool=chatter_pool,
        here=here,
        powers=list(me.powers),
        proof_ticks=_proof_ticks(state, me),
        nanobots_in_you=_nanobots_in(state, me),
        known_out=known_out(state, events if history is None else history, agent_id),
    )
    seen = [ObservedEvent(seq=e.seq, tick=e.tick, phase=e.phase, type=e.type, actor=e.actor,
                          payload=shown_payload(e.payload, agent_id))
            for e in events if e.seq > since_seq and can_see(e, agent_id)]
    return Observation(
        agent_id=agent_id, tick=state.tick, phase=state.phase,
        briefing=role.briefing(state, agent_id, None),
        self_view=view, events=seen, meeting=_meeting_view(state, meeting_rounds),
    )
