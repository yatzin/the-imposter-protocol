"""Meeting plug-in: discussion turns, voting, ejection, and the post-vote win check.

A meeting is started by the `meeting_start` hook in bodies.py; `meeting_setup` fills its
`meeting_started` payload and `meeting_allowances` its world-only companion event. The Engine drives it with `next_turn` / `apply_meeting_response`
(both delegate here).

Turns (`Turn.kind`): "speak" | "hand" | "reply" | "vote". `next_turn` priority:
  pending_reply (reply) -> head of hand_queue (hand) -> next rotation agent with budget > 0
  (speak), for `meeting_rounds` passes of the rotation -> then one vote per alive agent in
  rotation order. Once the first vote is cast no discussion turn comes back (vote turns ignore
  speech/address/raise_hand, so nothing can queue one). Phases: MEETING during discussion,
  VOTING from the response that ends it (public `phase_changed {phase: voting}`; the meeting
  start hook emits it right away when there is no discussion, i.e. meeting_rounds <= 0).

Response handling (invalid fields are ignored, never raised; the runner validates earlier):
  speech   non-str / stripped-empty / None = pass. Non-empty on a speak/hand turn costs 1 budget (on a
           hand turn with no budget left it is ignored = pass); a reply turn costs nothing.
           Kept whole: SPEECH_CAP is the length the prompt asks for, never enforced here.
  address  kept only with speech, and only if a str naming an alive agent, != speaker, replies_used < reply_cap;
           otherwise dropped from the speech. Grants the addressee the next (reply) turn.
  raise_hand  any non-None value raises a hand on a discussion turn if hands_left > 0, the
           agent still has message budget (after this turn's speech) and is not already queued;
           otherwise ignored. So a hand turn never goes to an agent with no budget: budget is
           spent only on the agent's own speak/hand turns, and a queued hand comes first.
  vote     an alive agent id or "skip"; anything else (dead, unknown, None, non-str) is "skip".
  vote_power  on a vote turn only, and only for the holder of that power (anything else is
           ignored): "double_vote" (the vote counts 2: `power_used` + world `vote_power`) or
           "emergency_veto" (armed: world `vote_power`; spent only when it cancels an ejection).
  show_proof  a tick, on a discussion turn, from a holder of proof_of_presence: the game's record
           of where the speaker was at the end of that tick and who was with them is shown
           to all (public `proof_shown`, after the speech), and the power is spent. A tick
           with no record (not a free-roam tick so far): ignored.
  announce    on any turn, for the holder of `anonymous_announcement` with a charge left: a public
           `anonymous_announcement {text}` (no actor) before anything else; one charge spent.
  skip_meeting  true on any turn, for the holder of `skip_meeting`: the power is spent and the
           holder sits the meeting out (`meeting_skipped {who}`, private to the holder: nobody else
           is told anything -> effects["sit_out"]): the rest of the answer is ignored, they get no
           more turns and no vote, an address to them is silently dropped, and votes for them
           count as skip. Cleared at `meeting_ended`.
  A `turn` that is not `next_turn(state)` is ignored entirely (no events).

Events:
  meeting_started  public  (bodies.py) {caller, reason, body, alive, room, rotation}
                   (rotation: the caller first, then the others in a seeded shuffle; a stall
                   meeting has no caller and the plain shuffle)
                   -> MeetingState(...); alive agents moved to `room`; bodies and
                   pending_buddy cleared; meetings_held += 1
  meeting_allowances  world  {budgets, hands_left} -> meeting.budgets / hands_left (per-seat
                   knobs: budget_multiplier and hand_raise_limit, so never public)
  turn_taken       world   {who, kind, spent, round?, pos?}
                   -> spent: budgets[who] -= 1; speak: round = round, cursor = pos + 1 (past the
                      end: round + 1, cursor 0); hand: hand_queue pops its head; reply:
                      pending_reply = None
  meeting_speech   public  {who, text, address?} -> transcript += payload;
                   address: pending_reply = address, replies_used[address] += 1
  hand_raised      public  {who} -> hand_queue += who, hands_left[who] -= 1
  vote_cast        world   {who, vote} -> votes[who] = vote   (hidden until votes_revealed)
  votes_revealed   public  {votes, doubled?}  doubled: true when a double vote counted (not whose)
  vote_power       world   {who, power} -> effects["vote_power"][who] = power (cleared at meeting end)
  vote_vetoed      public  {who}   the vote would have ejected someone: nobody is ejected, the
                   armed veto of `who` (first in rotation order) is spent (`power_used`)
  proof_shown      public  (powers.py) {who, tick, room, with}  a record shown by `show_proof`
                                       (true names, hiding players included)
  ejected          public  {who, role?} (role only if reveal_role_on_eject)
                   -> agent dead, intent cleared, death_ticks[who] = tick; no body;
                      alive objective holders get `Objective.on_ejected` first (wildcard achievement)
  no_ejection      public  {reason: "tie" | "skip"}
  meeting_ended    public  {kill_ready_tick} -> meeting = None; every alive agent's
                   kill_ready_tick set; talk counts reset   (then phase_changed to free_roam)
After the vote: the mode's win check; an outcome ends the match (`end_match_events`) instead
of `meeting_ended`.
"""
from collections import Counter
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from tip.core.config import RulesConfig
from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import REDUCERS
from tip.core.rng import Rng
from tip.core.state import GameState, Outcome, register_noop
from tip.rules.base import end_match_events
from tip.rules.powers import presence_at
from tip.rules.roles import WILDCARD_OBJECTIVES

SPEECH_CAP = 600  # the speech length the prompts ask for (characters); not enforced
SKIP = "skip"
VOTE_POWERS = ("double_vote", "emergency_veto")
MEETING_PHASES = (Phase.MEETING, Phase.VOTING)

register_noop("votes_revealed", "no_ejection", "vote_vetoed")


class Turn(BaseModel):
    agent_id: str
    kind: Literal["speak", "hand", "reply", "vote"]


def meeting_setup(state: GameState, match_rng: Rng, room: str, caller: str = "") -> dict:
    """Extra public `meeting_started` payload: spawn room and seeded rotation. The player who
    called the meeting (`caller`, alive) speaks first and the others follow in the seeded
    shuffle of the rest; a meeting nobody called (a stall, caller "") is the plain shuffle of
    everyone alive."""
    alive = state.alive_ids()
    if caller in alive:
        alive = [a for a in alive if a != caller]
    else:
        caller = ""
    rotation = match_rng.child(f"meeting{state.meetings_held}").shuffle(alive)
    return {"room": room, "rotation": [caller, *rotation] if caller else rotation}


def meeting_allowances(state: GameState, rules: RulesConfig) -> dict:
    """World-only `meeting_allowances` payload: message budgets and hands per alive agent."""
    alive = state.alive_ids()
    agents = state.agents
    return {
        "budgets": {a: max(1, round(rules.message_budget * agents[a].budget_multiplier)) for a in alive},
        "hands_left": {a: rules.hand_raise_limit if agents[a].hand_raise_limit is None
                       else agents[a].hand_raise_limit for a in alive},
    }


def _next_speaker(state: GameState, rules: RulesConfig) -> tuple[int, int, str] | None:
    """(round, position, agent) of the next rotation agent with budget left, or None."""
    m = state.meeting
    rnd, pos = m.round, m.cursor
    while rnd < rules.meeting_rounds:
        for i in range(pos, len(m.rotation)):
            if m.budgets.get(m.rotation[i], 0) > 0:
                return rnd, i, m.rotation[i]
        rnd, pos = rnd + 1, 0
    return None


def sitting_out(state: GameState) -> set[str]:
    """Players sitting this meeting out (power `skip_meeting`): no turns, no vote, not votable."""
    return set(state.effects.get("sit_out", {}))


def next_turn(state: GameState, rules: RulesConfig) -> Turn | None:
    m = state.meeting
    if state.phase not in MEETING_PHASES or m is None:
        return None
    out = sitting_out(state)
    if not m.votes:
        if m.pending_reply is not None:
            return Turn(agent_id=m.pending_reply, kind="reply")
        if m.hand_queue:
            return Turn(agent_id=m.hand_queue[0], kind="hand")
        if (nxt := _next_speaker(state, rules)) is not None:
            return Turn(agent_id=nxt[2], kind="speak")
    for a in m.rotation:
        if a not in m.votes and a not in out:
            return Turn(agent_id=a, kind="vote")
    return None


def _meeting_powers(state: GameState, rules: RulesConfig, who: str, skip_meeting: bool,
                    announce: str | None, emit, ev) -> bool:
    """The powers that ride on any meeting answer: an anonymous announcement (sent first), then
    sitting the meeting out. True when `who` now sits out (the rest of the answer is ignored)."""
    from tip.rules.actions.powers_more import announcement_event
    from tip.rules.powers import power_charges_left, power_used_payload
    if isinstance(announce, str) and announce.strip() and power_charges_left(
            state, rules, who, "anonymous_announcement"):
        emit([ev("power_used", power_used_payload(state, rules, who, "anonymous_announcement"),
                 public=False, actor=who),
              announcement_event(state.tick, state.phase, announce)])
    if skip_meeting is True and power_charges_left(state, rules, who, "skip_meeting"):
        # private to the holder: the others are told nothing; the player is simply not heard from
        emit([ev("power_used", {"power": "skip_meeting"}, public=False, actor=who),
              NewEvent(tick=state.tick, phase=state.phase, type="meeting_skipped", actor=who,
                       visible_to=(who,), payload={"who": who})])
        return True
    return False


def respond(state: GameState, turn: Turn, speech: str | None, address: str | None,
            raise_hand: dict | None, vote: str | None, *, rules: RulesConfig,
            emit: Callable[[list[NewEvent]], None],
            check_win: Callable[[GameState], Outcome | None],
            vote_power: str | None = None, show_proof: int | None = None,
            skip_meeting: bool = False, announce: str | None = None) -> None:
    """Emit (and, through `emit`, apply to `state`) the events of one meeting response."""
    if turn != next_turn(state, rules):
        return

    def ev(type_: str, payload: dict, public: bool = True, actor: str | None = None) -> NewEvent:
        return NewEvent(tick=state.tick, phase=state.phase, type=type_, payload=payload,
                        public=public, actor=actor)

    who = turn.agent_id
    spot = _next_speaker(state, rules) if turn.kind == "speak" else None  # before any sit-out
    if _meeting_powers(state, rules, who, skip_meeting, announce, emit, ev):
        if spot is not None:  # the speaking turn is used up: the rotation moves on
            emit([ev("turn_taken", {"who": who, "kind": "speak", "spent": False,
                                    "round": spot[0], "pos": spot[1]}, public=False)])
        nxt = next_turn(state, rules)
        if (nxt is None or nxt.kind == "vote") and state.phase == Phase.MEETING:
            emit([ev("phase_changed", {"phase": Phase.VOTING.value})])  # discussion is over
        if nxt is None:
            _close(state, rules, emit, ev, check_win)
        return
    if turn.kind == "vote":
        target = state.agents.get(vote) if isinstance(vote, str) else None
        choice = vote if target is not None and target.alive and vote not in sitting_out(state) else SKIP
        emit([ev("vote_cast", {"who": who, "vote": choice}, public=False)])
        if vote_power in VOTE_POWERS and vote_power in state.agents[who].powers:
            if vote_power == "double_vote":  # spent now: it counts whatever the result
                emit([ev("power_used", {"power": vote_power}, public=False, actor=who)])
            emit([ev("vote_power", {"who": who, "power": vote_power}, public=False)])
        if next_turn(state, rules) is None:
            _close(state, rules, emit, ev, check_win)
        return

    m = state.meeting
    text = speech if isinstance(speech, str) and speech.strip() else ""
    spent = bool(text) and turn.kind != "reply"
    if spent and m.budgets.get(who, 0) <= 0:
        text, spent = "", False
    taken: dict = {"who": who, "kind": turn.kind, "spent": spent}
    if turn.kind == "speak":
        rnd, pos, _ = _next_speaker(state, rules)
        taken |= {"round": rnd, "pos": pos}
    emit([ev("turn_taken", taken, public=False)])

    m = state.meeting
    if text:
        said: dict = {"who": who, "text": text}
        target = state.agents.get(address) if isinstance(address, str) else None
        if (target is not None and target.alive and address != who
                and address not in sitting_out(state)
                and m.replies_used.get(address, 0) < rules.reply_cap):
            said["address"] = address
        emit([ev("meeting_speech", said)])
    proof = presence_at(state, who, show_proof) if "proof_of_presence" in state.agents[who].powers else None
    if proof is not None:  # the power is spent; everyone in the meeting sees the game's record
        emit([ev("power_used", {"power": "proof_of_presence"}, public=False, actor=who),
              ev("proof_shown", {"who": who, **proof}, actor=who)])
    m = state.meeting
    if (raise_hand is not None and m.hands_left.get(who, 0) > 0 and m.budgets.get(who, 0) > 0
            and who not in m.hand_queue):
        emit([ev("hand_raised", {"who": who})])
    if (nxt := next_turn(state, rules)) is not None and nxt.kind == "vote":
        emit([ev("phase_changed", {"phase": Phase.VOTING.value})])  # discussion is over


def _close(state: GameState, rules: RulesConfig, emit, ev, check_win) -> None:
    """Reveal votes, eject or not, then end the match or return to free roam. A vote for a
    player who sat the meeting out counts as skip."""
    out = sitting_out(state)
    votes = {who: (SKIP if choice in out else choice) for who, choice in state.meeting.votes.items()}
    powers = state.effects.get("vote_power", {})
    doubled = [who for who in votes if powers.get(who) == "double_vote"]
    revealed: dict = {"votes": votes}
    if doubled:
        revealed["doubled"] = True  # not whose
    emit([ev("votes_revealed", revealed)])
    counts: Counter = Counter({SKIP: 0})
    for who, choice in votes.items():
        counts[choice] += 2 if who in doubled else 1
    top = max(counts.values())
    leaders = [k for k, n in counts.items() if n == top]
    if len(leaders) == 1 and leaders[0] != SKIP:
        vetoer = next((w for w in state.meeting.rotation if powers.get(w) == "emergency_veto"), None)
        if vetoer is not None:
            emit([ev("vote_vetoed", {"who": vetoer}),
                  ev("power_used", {"power": "emergency_veto"}, public=False, actor=vetoer)])
            leaders = []  # cancelled: nobody is ejected, and no "no ejection" is announced
    if len(leaders) == 1 and leaders[0] != SKIP:
        out = {"who": leaders[0]}
        if rules.reveal_role_on_eject:
            out["role"] = state.agents[leaders[0]].role
        emit([ev("ejected", out)])
    elif leaders:
        emit([ev("no_ejection", {"reason": SKIP if len(leaders) == 1 else "tie"})])
    outcome = check_win(state)
    if outcome is not None:
        emit(end_match_events(state, outcome))
        return
    emit([ev("meeting_ended", {"kill_ready_tick": state.tick + rules.kill_cooldown}),
          ev("phase_changed", {"phase": Phase.FREE_ROAM.value})])


# -- reducers --

@REDUCERS.register("meeting_allowances")
def _meeting_allowances(state: GameState, event: Event) -> GameState:
    state.meeting.budgets = dict(event.payload["budgets"])
    state.meeting.hands_left = dict(event.payload["hands_left"])
    return state


@REDUCERS.register("turn_taken")
def _turn_taken(state: GameState, event: Event) -> GameState:
    m, p = state.meeting, event.payload
    if p["spent"]:
        m.budgets[p["who"]] -= 1
    if p["kind"] == "speak":
        m.round, m.cursor = p["round"], p["pos"] + 1
        if m.cursor >= len(m.rotation):
            m.round, m.cursor = m.round + 1, 0
    elif p["kind"] == "hand":
        m.hand_queue.pop(0)
    elif p["kind"] == "reply":
        m.pending_reply = None
    return state


@REDUCERS.register("meeting_speech")
def _meeting_speech(state: GameState, event: Event) -> GameState:
    m, p = state.meeting, event.payload
    m.transcript.append(dict(p))
    if (to := p.get("address")) is not None:
        m.pending_reply = to
        m.replies_used[to] = m.replies_used.get(to, 0) + 1
    return state


@REDUCERS.register("hand_raised")
def _hand_raised(state: GameState, event: Event) -> GameState:
    m, who = state.meeting, event.payload["who"]
    m.hand_queue.append(who)
    m.hands_left[who] -= 1
    return state


@REDUCERS.register("vote_cast")
def _vote_cast(state: GameState, event: Event) -> GameState:
    state.meeting.votes[event.payload["who"]] = event.payload["vote"]
    return state


@REDUCERS.register("vote_power")
def _vote_power(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("vote_power", {})[event.payload["who"]] = event.payload["power"]
    return state


@REDUCERS.register("ejected")
def _ejected(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.payload["who"]]
    for holder in state.agents.values():  # objective plug-ins see the ejection while holders are alive
        if holder.alive and holder.objective:
            WILDCARD_OBJECTIVES.get(holder.objective["type"])().on_ejected(state, holder, agent.id)
    agent.alive = False
    agent.intent = None
    state.death_ticks[agent.id] = event.tick
    return state


@REDUCERS.register("meeting_skipped")
def _meeting_skipped(state: GameState, event: Event) -> GameState:
    """`who` sits the meeting out: no more turns (budget 0, out of the hand queue, no pending
    reply), no vote; votes for them count as skip (see _close)."""
    m, who = state.meeting, event.payload["who"]
    state.effects.setdefault("sit_out", {})[who] = True
    m.budgets[who] = 0
    m.hand_queue = [a for a in m.hand_queue if a != who]
    if m.pending_reply == who:
        m.pending_reply = None
    return state


@REDUCERS.register("meeting_ended")
def _meeting_ended(state: GameState, event: Event) -> GameState:
    state.meeting = None
    state.effects.pop("vote_power", None)
    state.effects.pop("sit_out", None)
    for agent in state.agents.values():
        agent.talk_counts = {}
        if agent.alive:
            agent.kill_ready_tick = event.payload["kill_ready_tick"]
    return state
