"""When does a free-roam agent get a decision point?"""
from collections.abc import Sequence
from dataclasses import dataclass

import tip.rules.roles  # noqa: F401  (ensure roles are registered)
from tip.core.config import SALIENCE_REASONS as REASONS
from tip.core.config import RulesConfig
from tip.core.events import Event, can_see
from tip.core.registry import ROLES, SALIENCE
from tip.core.state import AgentState, GameState

__all__ = ["REASONS", "SalienceContext", "should_decide"]

_ROOM_CHANGE = {"seen_enter", "seen_leave", "passed_in_corridor", "seen_vent_enter", "seen_vent_exit",
                "vanished", "appeared"}


def _is_impostor(state: GameState, agent_id: str) -> bool:
    return ROLES.get(state.agents[agent_id].role)().team == "impostor"


def _kill_opportunity(state: GameState, agent_id: str) -> bool:
    me = state.agents[agent_id]
    if not _is_impostor(state, agent_id) or state.tick < me.kill_ready_tick:
        return False
    others = [a for a in state.alive_in(me.room) if a != agent_id]
    return len(others) == 1 and not _is_impostor(state, others[0])


@dataclass
class SalienceContext:
    state: GameState
    agent_id: str
    me: AgentState
    mine: list[Event]
    rules: RulesConfig
    talk_now: bool = False  # a human seat pressed "talk now"

    def seen(self, *types: str) -> bool:
        return any(e.type in types for e in self.mine)

    def message(self, buddy: bool) -> bool:
        return any(e.type in ("private_message", "message_received", "said")
                   and e.payload.get("to") == self.agent_id
                   and not e.payload.get("quick")  # a quick reply never wakes anyone
                   and (e.payload.get("kind") == "buddy_proposal") == buddy for e in self.mine)


@SALIENCE.register("no_intent")
def _no_intent(ctx: SalienceContext) -> bool:
    return ctx.me.intent is None


@SALIENCE.register("intent_failed")
def _intent_failed(ctx: SalienceContext) -> bool:
    return any(e.type == "intent_failed" and e.actor == ctx.agent_id for e in ctx.mine)


@SALIENCE.register("saw_body")
def _saw_body(ctx: SalienceContext) -> bool:
    return ctx.seen("saw_body")


@SALIENCE.register("witnessed_kill")
def _witnessed_kill(ctx: SalienceContext) -> bool:
    return ctx.seen("witnessed_kill")


@SALIENCE.register("room_change_observed")
def _room_change_observed(ctx: SalienceContext) -> bool:
    return ctx.seen(*_ROOM_CHANGE)


@SALIENCE.register("alarm")
def _alarm(ctx: SalienceContext) -> bool:
    return ctx.seen("alarm")


@SALIENCE.register("addressed")
def _addressed(ctx: SalienceContext) -> bool:
    return ctx.message(False)


@SALIENCE.register("buddy_proposal")
def _buddy_proposal(ctx: SalienceContext) -> bool:
    return ctx.message(True)


@SALIENCE.register("wants_to_talk")
def _wants_to_talk(ctx: SalienceContext) -> bool:
    return ctx.talk_now


@SALIENCE.register("kill_opportunity")
def _kill_opportunity_check(ctx: SalienceContext) -> bool:
    return _kill_opportunity(ctx.state, ctx.agent_id)


@SALIENCE.register("nanobots_injected")
def _nanobots_injected(ctx: SalienceContext) -> bool:
    """The target is told (the holder's own copy does not count)."""
    return any(e.type == "nanobots_injected" and e.actor != ctx.agent_id for e in ctx.mine)


@SALIENCE.register("nanobots_armed")
def _nanobots_armed(ctx: SalienceContext) -> bool:
    return ctx.seen("nanobots_armed")


@SALIENCE.register("shield_blocked")
def _shield_blocked(ctx: SalienceContext) -> bool:
    return ctx.seen("shield_blocked")


@SALIENCE.register("kill_failed")
def _kill_failed(ctx: SalienceContext) -> bool:
    return ctx.seen("kill_failed")


@SALIENCE.register("max_idle")
def _max_idle(ctx: SalienceContext) -> bool:
    return ctx.state.tick - ctx.me.last_decision_tick >= ctx.rules.max_idle_ticks


def should_decide(state: GameState, agent_id: str, new_events: Sequence[Event],
                  rules: RulesConfig, salience: list[str] | None = None,
                  talk_now: bool = False) -> str | None:
    """First matching reason: REASONS order, then other registered names in the order given.

    `salience=None` means `rules.salience`. `talk_now`: the seat asked to talk (human seats).
    Unknown names are ignored (preflight rejects them).
    """
    me = state.agents.get(agent_id)
    if me is None or not me.alive or (me.hidden and me.intent is not None):
        return None
    wanted = rules.salience if salience is None else salience
    if talk_now and "wants_to_talk" not in wanted:
        wanted = [*wanted, "wants_to_talk"]  # a player who asks to talk is always asked
    ctx = SalienceContext(state, agent_id, me, [e for e in new_events if can_see(e, agent_id)], rules,
                         talk_now)
    known = set(SALIENCE.names())
    order = [r for r in REASONS if r in wanted] + [r for r in wanted if r not in REASONS]
    for reason in order:
        if reason in known and SALIENCE.get(reason)(ctx):
            return reason
    return None
