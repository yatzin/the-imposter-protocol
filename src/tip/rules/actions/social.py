"""Social plug-ins: `say` (open speech and whispers), `follow`, `buddy`.

Events:
  said             {from, to, private, text, quick}: one truth copy (actor = speaker, visible to the
                   speaker) plus a perception copy per distinct perceived (from, to) for the
                   audience: an open message goes to everyone in the room (hidden included), a
                   private one to the target only (the rest of the room gets `seen_talking`).
                   `to` null = everyone; a target always sees their own id. No state effect. Sent
                   by the `say` action or as a free message (the Engine, `chatter_*` events).
  private_message  world truth (from, to only)  {from, to, kind, text, topic?, suspect?}
                   kinds: buddy_proposal (old logs: talk | ask | share | accuse_privately).
                   Reducer: counts the four message kinds in from.talk_counts[to]; a
                   buddy_proposal sets pending_buddy[to] = from. Consumers (Task 14) treat it
                   as `to` being addressed. Text is truncated to 400 chars.
                   When `to` is in the dark (lights policy, tip.rules.base) it is visible to
                   `from` only and `to` gets `message_received` instead.
  message_received perception (to only)  the private_message payload with `from` via
                   perceived_name; no actor; no state effect. Also counts as `to` being addressed.
  echo_heard       private (an echo recorder's holder elsewhere) {room, from, to, private, text}:
                   a copy of each `said` (and, with text null, of each buddy proposal seen as
                   talking) in the room where the recorder was planted (see powers_more.py)
  seen_talking     perception {a, b}            other observers in the room (hidden included);
                                                names via perceived_name (lights); no text
  buddy_formed     truth (the pair only)  {a, b}   -> buddies += (a, b); pending cleared
  buddy_declined   truth (the pair only)  {a, b}   -> pending cleared

Per-target talk cap (`talk_cap_per_target`, buddy proposals; old logs counted messages too): the counters
reset when `meeting_started` applies (see bodies.py). A buddy proposal is not offered while one
of mine is pending for that target or the pair are already buddies. Buddies are a truth record
only: no other rule is enforced on them.

Lights (policy in tip.rules.base): an agent in the dark gets no named targets (every social
option is None; validate returns DARK); nobody proposes buddies while names are redacted.
Cloak: a cloaked player cannot propose a buddy pair, and a pending proposal from a player who
has since put on a cloak cannot be answered until the cloak ends (both would name them).

`follow(target, ticks)` (a durative move; bucket SOCIAL so that its start-time checks run
before any MOVE-bucket action): MOVE resolves in tick order, so "the target moved this tick" would
depend on the shuffle. Instead the follow action only sets the intent; the `follow_resolve`
tick hook (order 5, before body sighting at 20) resolves every follower after all moves.
The target's tick-start room is read from its `moved`/`vented` event this tick (else its
current room). Same room at tick start as the follower and a
`moved` corridor hop -> the follower hops to the target's new room via movement.hop() (a
locked door -> intent_failed "blocked"); target in the same room and not moving -> the
follower stays put and keeps following. "lost" only when the follower was not in the target's
room at tick start (target vented or teleported, or they got separated); target dead -> "target_dead".
Every tick counts toward `ticks`; the intent is done when they run out. The hook computes from the
events so far, so two followers hopping in one tick do not see each other's arrival.
"""
from typing import ClassVar

from pydantic import BaseModel, Field

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.actions.movement import hop
from tip.rules.base import (SOCIAL, ActionSpec, any_active, in_the_dark, is_cloaked, locked_rooms,
                            perceive, perceived_name, playing_dead, tick_hook)
from tip.rules.context import ActionContext, ActionOption, Intent, SayCall, TickContext

TEXT_MAX = 400
JUMPS = ("vented", "teleported")  # a move that is not a corridor hop: a follower cannot tail it
DARK = "too dark to see who is here"  # same reason whoever is named: no presence oracle

register_noop("seen_talking", "message_received", "said")


@REDUCERS.register("private_message")
def _private_message(state: GameState, event: Event) -> GameState:
    p = event.payload
    if p["kind"] == "buddy_proposal":
        state.pending_buddy[p["to"]] = p["from"]
    counts = state.agents[p["from"]].talk_counts
    counts[p["to"]] = counts.get(p["to"], 0) + 1
    return state


@REDUCERS.register("buddy_formed")
def _buddy_formed(state: GameState, event: Event) -> GameState:
    a, b = event.payload["a"], event.payload["b"]
    state.buddies.append((a, b))
    state.pending_buddy.pop(b, None)
    return state


@REDUCERS.register("buddy_declined")
def _buddy_declined(state: GameState, event: Event) -> GameState:
    state.pending_buddy.pop(event.payload["b"], None)
    return state


def _room_mates(ctx: ActionContext) -> list[str]:
    """Alive, visible agents in my room other than me; none while I am in the dark."""
    if in_the_dark(ctx.state, ctx.agent_id):
        return []
    return [a for a in ctx.state.alive_in(ctx.me.room) if a != ctx.agent_id]


def echo_events(ctx: ActionContext, to: str | None, private: bool, text: str | None) -> list[NewEvent]:
    """Private `echo_heard {room, from, to, private, text}` for each live echo recorder planted in
    the speaker's room (`state.effects["echo"]`, running through `until`) whose holder is not in
    that room (they hear it themselves there). Names as the holder would perceive them standing
    there (lights, cloak). `text` is None for a conversation that was only seen (a buddy proposal)."""
    state, me, room = ctx.state, ctx.agent_id, ctx.me.room
    evs = []
    for holder, e in state.effects.get("echo", {}).items():
        h = state.agents[holder]
        if (e["room"] != room or state.tick > e["until"] or not h.alive or holder == me
                or h.room == room):
            continue
        evs.append(ctx.event("echo_heard", visible_to=(holder,), payload={
            "room": room, "from": perceived_name(state, holder, me),
            "to": None if to is None else perceived_name(state, holder, to),
            "private": private, "text": text}))
    return evs


def send_private(ctx: ActionContext, to: str, kind: str, **fields) -> list[NewEvent]:
    """A private_message from the acting agent (plus a `message_received` copy with the
    perceived sender for a recipient in the dark) and `seen_talking` perception for onlookers."""
    me = ctx.agent_id
    payload = {"from": me, "to": to, "kind": kind, **fields}
    sender = perceived_name(ctx.state, to, me)
    if sender == me:
        evs = [ctx.event("private_message", actor=me, visible_to=(me, to), payload=payload)]
    else:
        evs = [ctx.event("private_message", actor=me, visible_to=(me,), payload=payload),
               ctx.event("message_received", visible_to=(to,), payload={**payload, "from": sender})]
    evs += perceive(ctx, "seen_talking", ctx.observers_in(ctx.me.room, exclude=(me, to)), me,
                    name_field="a", names={"b": to})
    return evs + echo_events(ctx, to, True, None)


# -- the chatter pool --
# chatter_spent    world {who}          -> chatter_left -= 1; the refill countdown starts next
#                                          tick if it was not running
# chatter_refilled world {agents, full} -> chatter_left += 1 for each agent; the countdown
#                                          restarts next tick, or stops for those in `full`

@REDUCERS.register("chatter_spent")
def _chatter_spent(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.payload["who"]]
    agent.chatter_left = max(0, agent.chatter_left - 1)
    if agent.chatter_clock is None:
        agent.chatter_clock = event.tick + 1
    return state


@REDUCERS.register("chatter_refilled")
def _chatter_refilled(state: GameState, event: Event) -> GameState:
    for who in event.payload["agents"]:
        agent = state.agents[who]
        agent.chatter_left += 1
        agent.chatter_clock = None if who in event.payload["full"] else event.tick + 1
    return state


@tick_hook("chatter_refill", order=95)
def _chatter_refill(ctx: TickContext) -> list[NewEvent]:
    """One free message back for each player whose countdown ran `chatter_refill_ticks` ticks
    (this tick counts) while below `chatter_pool`."""
    pool, every, tick = ctx.rules.chatter_pool, ctx.rules.chatter_refill_ticks, ctx.state.tick
    due = [a.id for a in ctx.state.agents.values()
           if a.alive and a.chatter_left < pool and a.chatter_clock is not None
           and tick - a.chatter_clock + 1 >= every]
    if not due:
        return []
    full = [a for a in due if ctx.state.agents[a].chatter_left + 1 >= pool]
    return [ctx.event("chatter_refilled", payload={"agents": due, "full": full})]


# -- say: open speech, whispers, free messages --

def hearers(ctx: ActionContext) -> list[str]:
    """Alive, visible players in the speaker's room other than the speaker."""
    return [a for a in ctx.state.alive_in(ctx.me.room) if a != ctx.agent_id]


def check_say(ctx: ActionContext, say: SayCall, reach: bool = False) -> str | None:
    """None when the speaker may say this now, else the reason (shared by the `say` action and
    the free message). Names in `say.to` are real ids (the Engine reads `CLOAKED` back first).
    `reach`: `say.to` may be anywhere (a quick reply to someone who has left the room)."""
    if ctx.me.hidden:
        return "you are playing dead" if playing_dead(ctx.state, ctx.agent_id) else "you are hiding"
    if say.to is not None and in_the_dark(ctx.state, ctx.agent_id):
        return DARK
    if say.to is not None and not reach and say.to not in hearers(ctx):
        return f"cannot speak to {say.to!r} here"
    if say.private and say.to is None:
        return "a private message needs a person"
    if not say.text.strip():
        return "empty message"
    return None


def say_events(ctx: ActionContext, say: SayCall, *, quick: bool = False,
               reach: bool = False) -> list[NewEvent]:
    """The `said` events of a message, assuming `check_say` passed: the speaker's own copy
    (the truth: actor set) and one perception copy per distinct perceived (from, to) among the
    audience (the room, hidden included; for a whisper only the target). A whisper also tells the
    rest of the room `seen_talking`. `reach`: `say.to` is not in the room but still gets it."""
    me, state = ctx.agent_id, ctx.state
    payload = {"from": me, "to": say.to, "private": say.private,
               "text": say.text[:TEXT_MAX], "quick": quick}
    evs = [ctx.event("said", actor=me, visible_to=(me,), payload=payload)]
    room = ctx.me.room
    audience = (say.to,) if say.private else ctx.observers_in(room, exclude=(me,))
    if reach and say.to not in audience:
        audience = (*audience, say.to)
    groups: dict[tuple, list[str]] = {}
    for o in audience:
        to = say.to if say.to is None or o == say.to else perceived_name(state, o, say.to)
        groups.setdefault((perceived_name(state, o, me), to), []).append(o)
    for (sender, to), obs in groups.items():
        evs.append(ctx.event("said", visible_to=obs, payload={**payload, "from": sender, "to": to}))
    if say.private:
        evs += perceive(ctx, "seen_talking", ctx.observers_in(room, exclude=(me, say.to)), me,
                        name_field="a", names={"b": say.to})
    return evs + echo_events(ctx, say.to, say.private, payload["text"])


@ACTIONS.register("say")
class Say(ActionSpec):
    name = "say"
    args_model = SayCall
    room_targets = ("to",)
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    hint = "say something to the room or to someone here"

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if ctx.me.hidden:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), hint=self.hint,
                            choices={"to": [] if in_the_dark(ctx.state, ctx.agent_id)
                                     else hearers(ctx)})

    def validate(self, ctx: ActionContext, args: SayCall) -> str | None:
        return check_say(ctx, args)

    def start(self, ctx: ActionContext, args: SayCall) -> list[NewEvent]:
        return say_events(ctx, args)


# -- buddy --

class BuddyArgs(BaseModel, extra="forbid"):
    target: str


@ACTIONS.register("buddy")
class Buddy(ActionSpec):
    name = "buddy"
    args_model = BuddyArgs
    room_targets = ("target",)
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL

    def _targets(self, ctx: ActionContext) -> list[str]:
        """Room mates under the talk cap, with no proposal of mine pending and not already my
        buddy. Nobody proposes while names are redacted (the recipient could not tell who asked),
        and a cloaked player does not either (the proposal would name them to the recipient)."""
        if any_active(ctx.state, "redacts_names") or is_cloaked(ctx.state, ctx.agent_id):
            return []
        me, cap = ctx.agent_id, ctx.rules.talk_cap_per_target
        paired = {b for pair in ctx.state.buddies if me in pair for b in pair if b != me}
        return [a for a in _room_mates(ctx) if ctx.me.talk_counts.get(a, 0) < cap
                and ctx.state.pending_buddy.get(a) != me and a not in paired]

    def option(self, ctx: ActionContext) -> ActionOption | None:
        targets = self._targets(ctx)
        if not targets:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"target": targets},
                            hint="propose to buddy up with someone in this room")

    def validate(self, ctx: ActionContext, args: BuddyArgs) -> str | None:
        if in_the_dark(ctx.state, ctx.agent_id):
            return DARK
        return None if args.target in self._targets(ctx) else f"cannot buddy {args.target!r} now"

    def start(self, ctx: ActionContext, args: BuddyArgs) -> list[NewEvent]:
        return send_private(ctx, args.target, "buddy_proposal")


class BuddyReplyArgs(BaseModel, extra="forbid"):
    from_: str = Field(alias="from")


class BuddyReply(ActionSpec):
    """Shared accept/decline logic; available only while a proposal to me is pending."""

    args_model = BuddyReplyArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    hint: ClassVar[str] = ""
    event: ClassVar[str]

    def option(self, ctx: ActionContext) -> ActionOption | None:
        proposer = ctx.state.pending_buddy.get(ctx.agent_id)
        if (proposer is None or not ctx.state.agents[proposer].alive
                or in_the_dark(ctx.state, ctx.agent_id)
                or is_cloaked(ctx.state, proposer)):  # the choice would name the figure
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"from": [proposer]},
                            hint=self.hint)

    def validate(self, ctx: ActionContext, args: BuddyReplyArgs) -> str | None:
        if in_the_dark(ctx.state, ctx.agent_id):
            return DARK
        if ctx.state.pending_buddy.get(ctx.agent_id) != args.from_:
            return f"no buddy proposal from {args.from_!r}"
        return None

    def start(self, ctx: ActionContext, args: BuddyReplyArgs) -> list[NewEvent]:
        me, other = ctx.agent_id, args.from_
        return [ctx.event(self.event, actor=me, visible_to=(other, me), payload={"a": other, "b": me})]


@ACTIONS.register("buddy_accept")
class BuddyAccept(BuddyReply):
    name = "buddy_accept"
    event = "buddy_formed"
    hint = "accept the pending buddy proposal"


@ACTIONS.register("buddy_decline")
class BuddyDecline(BuddyReply):
    name = "buddy_decline"
    event = "buddy_declined"
    hint = "decline the pending buddy proposal"


# -- follow --

class FollowArgs(BaseModel, extra="forbid"):
    target: str
    ticks: int = Field(default=1, ge=1)


@ACTIONS.register("follow")
class Follow(ActionSpec):
    name = "follow"
    args_model = FollowArgs
    room_targets = ("target",)
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL  # resolves before every MOVE-bucket action, so start-time checks see tick-start rooms
    durative = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        targets = _room_mates(ctx)
        if not targets:
            return None
        top = ctx.rules.max_intent_ticks
        schema = self.schema()
        schema["properties"]["ticks"]["maximum"] = top
        return ActionOption(type=self.name, args_schema=schema,
                            choices={"target": targets, "ticks": [str(n) for n in range(1, top + 1)]},
                            hint="walk after someone in this room each time they leave")

    def validate(self, ctx: ActionContext, args: FollowArgs) -> str | None:
        if in_the_dark(ctx.state, ctx.agent_id):
            return DARK
        if args.target not in _room_mates(ctx):
            return f"cannot follow {args.target!r} now"
        if args.ticks > ctx.rules.max_intent_ticks:
            return f"ticks must be at most {ctx.rules.max_intent_ticks}"
        return None

    def step(self, ctx: ActionContext, intent: Intent) -> list[NewEvent]:
        return []  # resolved by the `follow_resolve` tick hook, after every move


@tick_hook("follow_resolve", order=5)
def _follow_resolve(ctx: TickContext) -> list[NewEvent]:
    state, evs = ctx.state, []
    locked = locked_rooms(state)

    def end(me: str, type_: str, **payload) -> NewEvent:
        return ctx.event(type_, actor=me, visible_to=(me,), payload={"action": "follow", **payload})

    for me in ctx.tick_order:
        agent = state.agents[me]
        intent = agent.intent
        if not agent.alive or intent is None or intent.action != "follow":
            continue
        target = state.agents[intent.args["target"]]
        if not target.alive:
            evs.append(end(me, "intent_failed", reason="target_dead"))
            continue
        # the target's one move this tick (if any) tells where it started the tick
        step = next((e for e in ctx.tick_events
                     if e.actor == target.id and e.type in ("moved", *JUMPS)), None)
        start = step.payload["from"] if step else target.room
        if start != agent.room or (step is not None and step.type in JUMPS):
            evs.append(end(me, "intent_failed", reason="lost"))
            continue
        if step is not None:  # target hopped a corridor: tail it
            nxt = step.payload["to"]
            if agent.room in locked or nxt in locked:
                evs.append(end(me, "intent_failed", reason="blocked"))
                continue
            evs += hop(ctx, me, agent.room, nxt)
        if state.tick - intent.started_tick + 1 >= intent.args["ticks"]:
            evs.append(end(me, "intent_done"))
    return evs
