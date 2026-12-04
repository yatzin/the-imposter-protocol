"""Power actions: nanobots (`inject_nanobots`, `trigger_nanobots`), tracking bug (`plant_bug`),
camera hack (`camera_hack`), cloak (`cloak`) and last words (`record_last_words`). Each is
offered only to the holder of its power; see tip.rules.powers. (The shield pulse is passive and
has no action: `shield_blocks`, called by `kill` and `trigger_nanobots`.)

Timed effects live in `state.effects[<kind>][holder]` and last through tick `until`:
  bug          {target, until}  until = use tick + bug_ticks - 1: one report per tick, the tick of
                                use included, at the end of the tick (hook `bug_reports`)
  camera_hack  {until}          until = use tick + camera_hack_ticks - 1 (hook `camera_hack_feed`)
  cloak        {until}          until = use tick + cloak_ticks: hides the wearer for the
                                `cloak_ticks` ticks after the one it was put on; it also ends
                                when a meeting starts (hook `cloak_end`, event `cloak_ended`)
  nanobots     {target, start, until, target_as, holder_as, armed?}  target_as / holder_as: how
                                each saw the other at injection; `armed` is set once the holder
                                was told the wait is over (`nanobots_armed`)

The bug and camera hooks (orders 82, 83) run before the meeting-start hook (85), so the kill
whose report starts a meeting is still seen; the nanobot notices (92) run after it.

Nanobots: `inject_nanobots {target, text}` (target in your room; `text` is the holder's message
to the target, required, cut at TEXT_MAX) uses the power and starts an effect
(`state.effects["nanobots"][holder] = {target, start, until}`). Injected at tick T: a wait of
`nanobot_delay` ticks, then a window: `trigger_nanobots` is offered from tick
start = T + delay + 1 through until = T + delay + window (inclusive), once, while both players are
alive. The target dies where they are by the engine's normal death path (`killed`, killer =
holder, cause `nanobots`: a body appears, no kill cooldown is set); the others in that room see
`collapsed {who}` (no killer). The holder may simply not follow through.

Events:
  nanobots_effect     hidden                    {holder, target, text, delay, window, start, until,
                                                target_as, holder_as}  -> effect set (real ids and
                                                how each saw the other; seen by nobody)
  nanobots_injected   private (holder), and a second copy for the target  same payload; the
                                                holder as the target perceives them
  nanobots_armed      private (holder)          {target, until}  the wait is over (end of tick
                                                start - 1); target as the holder saw them at
                                                injection; -> effect.armed = True
  nanobots_ended      hidden                    {holder}  the window closed -> effect removed
  nanobots_expired    private (holder, target)  {holder, target}  the window closed unused (end of
                                                tick `until`), names as each recipient perceives
                                                them. If the holder died meanwhile only the living
                                                target is told, at the window end; nothing when
                                                the target is dead
  nanobots_triggered  world                     {holder, target}         -> effect removed
  bug_effect          hidden                {holder, target, until}  -> bug effect set
  bug_planted         private (holder)      {holder, target, until}  the notice
  bug_report          private (holder)      {target, room, action}   action: the target's current
                                            action name, none when idle; the target is not told
  camera_hack_started private (holder)      {holder, until}          -> camera_hack effect set
  camera_hack_feed    private (holder)      {rooms: {room: [players]}, bodies: {room: [victims]},
                                            kills: [{killer, victim, room}]}  every room, names as
                                            the holder perceives them
  cloaked             private (holder)      {until}                  -> cloak effect set
  cloak_revealed      public                {who}  a meeting started while `who` was cloaked
  cloak_ended         private (wearer)      {}  a meeting started        -> cloak effect removed
  collapsed           perception                {who}   others in the target's room (lights apply)
  (power_used, last_words_recorded: see tip.rules.powers)

Free powers (actions with `free = True`, used through `Engine.apply_free`; they do not take the
player's action): `overclock`, `dossier {target}`, `omniscient_window`, `proof_of_presence`, and
`show_proof` (the holder of an unshown presence record).
  overclocked              private (holder)  {}  -> effects["overclock"][holder] = {tick}: a
                                             second action this tick (`extra_action`)
  dossier_result           private (holder)  {target, role}  the target's true role
  omniscient_window_opened private (holder)  {}  -> effects["omniscient_window"][holder] = {tick}
  omniscient_view          private (holder)  {rooms: {room: [players]}}  end of that tick (hook
                                             `omniscient_window`, order 81), true names
  location_broadcast       public            {who, room}  same hook: where the holder is (true name)
  proof_requested          private (holder)  {}  -> effects["proof_pending"][holder] = {tick}
  presence_record          private (holder)  {id, tick, room, with}  end of that tick (hook
                                             `proof_of_presence`, order 81), true names ->
                                             effects["proof"][holder] = {..., shown: False}
  proof_shown              everyone in the holder's room  {who, tick, room, with}  -> shown = True
"""
from pydantic import BaseModel

from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.actions.bodies import fake_bodies_in
from tip.rules.actions.kill import dead_switch_after, killed_event
from tip.rules.actions.social import TEXT_MAX
from tip.rules.base import (CLOAKED, KILL, SOCIAL, ActionSpec, cloak_name, in_the_dark, is_cloaked,
                            perceive, perceived_name, playing_dead, tick_hook)
from tip.rules.context import ActionContext, ActionOption, TickContext
from tip.rules.powers import holds, last_words_ready, shield_blocks

register_noop("cloak_revealed", "collapsed", "bug_report", "bug_planted", "nanobots_injected", "nanobots_expired",
              "camera_hack_feed")


def active_nanobots(state: GameState, holder: str) -> dict | None:
    """The holder's nanobots ({target, start, until}) while they can be set off now (inside the
    window, both players alive), else None."""
    effect = state.effects.get("nanobots", {}).get(holder)
    if effect is None or not effect["start"] <= state.tick <= effect["until"]:
        return None
    if not state.agents[holder].alive or not state.agents[effect["target"]].alive:
        return None
    return effect


@REDUCERS.register("nanobots_effect")
def _nanobots_effect(state: GameState, event: Event) -> GameState:
    p = event.payload
    state.effects.setdefault("nanobots", {})[p["holder"]] = {
        "target": p["target"], "start": p["start"], "until": p["until"],
        "target_as": p["target_as"], "holder_as": p["holder_as"]}
    return state


@REDUCERS.register("nanobots_triggered")
def _nanobots_triggered(state: GameState, event: Event) -> GameState:
    state.effects.get("nanobots", {}).pop(event.payload["holder"], None)
    return state


@REDUCERS.register("bug_effect")
def _bug_effect(state: GameState, event: Event) -> GameState:
    p = event.payload
    state.effects.setdefault("bug", {})[p["holder"]] = {
        "target": p["target"], "until": p["until"], "target_as": p["target_as"]}
    return state


@REDUCERS.register("camera_hack_started")
def _camera_hack_started(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("camera_hack", {})[event.payload["holder"]] = {"until": event.payload["until"]}
    return state


@REDUCERS.register("cloak_ended")
def _cloak_ended(state: GameState, event: Event) -> GameState:
    state.effects.get("cloak", {}).pop(event.actor, None)
    return state


@REDUCERS.register("cloaked")
def _cloaked(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("cloak", {})[event.actor] = {"until": event.payload["until"]}
    return state


class NoArgs(BaseModel, extra="forbid"):
    pass


class TargetArgs(BaseModel, extra="forbid"):
    target: str


class InjectNanobotsArgs(BaseModel, extra="forbid"):
    target: str
    text: str


class TextArgs(BaseModel, extra="forbid"):
    text: str


def _power_used(ctx: ActionContext, power: str) -> NewEvent:
    return ctx.event("power_used", actor=ctx.agent_id, payload={"power": power})


def _room_targets(ctx: ActionContext) -> list[str]:
    """The others who can be seen in my room now (none in the dark)."""
    if in_the_dark(ctx.state, ctx.agent_id):
        return []
    return [a for a in ctx.state.alive_in(ctx.me.room) if a != ctx.agent_id]


@ACTIONS.register("inject_nanobots")
class InjectNanobots(ActionSpec):
    name = "inject_nanobots"
    args_model = InjectNanobotsArgs
    room_targets = ("target",)
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL

    def _targets(self, ctx: ActionContext) -> list[str]:
        return _room_targets(ctx)

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "nanobots") or not (targets := self._targets(ctx)):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"target": targets},
                            hint="inject someone in this room with nanobots and send them a message "
                                 "(your demand); after a wait, for a short while you can make "
                                 "them collapse and die, from anywhere")

    def validate(self, ctx: ActionContext, args: InjectNanobotsArgs) -> str | None:
        if args.target not in self._targets(ctx):
            return f"cannot inject {args.target!r} now"
        if not args.text.strip():
            return "the message to the target cannot be empty"
        return None

    def start(self, ctx: ActionContext, args: InjectNanobotsArgs) -> list[NewEvent]:
        me, r = ctx.agent_id, ctx.rules
        start = ctx.state.tick + r.nanobot_delay + 1
        t_as, h_as = (cloak_name(ctx.state, me, args.target),
                      cloak_name(ctx.state, args.target, me))  # how each saw the other, kept
        payload = {"holder": me, "target": args.target, "text": args.text[:TEXT_MAX],
                   "delay": r.nanobot_delay, "window": r.nanobot_window, "start": start,
                   "until": start + r.nanobot_window - 1}
        # two notices: the target sees the holder as they perceive them (a cloak hides the holder)
        return [_power_used(ctx, "nanobots"),
                ctx.event("nanobots_effect", actor=me, payload={**payload, "target_as": t_as,
                                                                "holder_as": h_as}),  # nobody sees
                ctx.event("nanobots_injected", actor=me, visible_to=(me,), payload=payload),
                ctx.event("nanobots_injected", visible_to=(args.target,), payload={
                    **payload, "holder": perceived_name(ctx.state, args.target, me)})]


def _shown(as_seen: str) -> str:
    """A target as the hint names them: by name, or generally when seen only as a cloaked figure."""
    return "the person you injected" if as_seen == CLOAKED else as_seen


@ACTIONS.register("trigger_nanobots")
class TriggerNanobots(ActionSpec):
    name = "trigger_nanobots"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = KILL

    def option(self, ctx: ActionContext) -> ActionOption | None:
        effect = active_nanobots(ctx.state, ctx.agent_id)
        if effect is None:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint=f"set off the nanobots in {_shown(effect['target_as'])}: "
                                 "they collapse and die where they are")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        me = ctx.agent_id
        effect = active_nanobots(ctx.state, me)
        victim = effect["target"]
        room = ctx.state.agents[victim].room
        evs = [ctx.event("nanobots_triggered", payload={"holder": me, "target": victim})]
        if (blocked := shield_blocks(ctx, me, victim, ctx.me.kill_ready_tick,
                                     victim_as=effect["target_as"],
                                     attacker_as=effect["holder_as"])) is not None:
            return evs + blocked  # a shield pulse: no collapse, no death; the nanobots end
        evs += perceive(ctx, "collapsed", ctx.observers_in(room, exclude=(victim,)), victim)
        # the death last (the collapse is seen before it): the kill-ready tick stays: no cooldown
        evs.append(killed_event(ctx, me, victim, room, ctx.me.kill_ready_tick, cause="nanobots"))
        return evs + dead_switch_after(ctx, victim)


@ACTIONS.register("plant_bug")
class PlantBug(ActionSpec):
    name = "plant_bug"
    args_model = TargetArgs
    room_targets = ("target",)
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "tracking_bug") or not (targets := _room_targets(ctx)):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), choices={"target": targets},
                            hint="secretly plant a tracking bug on someone in this room; for a "
                                 "while you learn where they are and what they are doing")

    def validate(self, ctx: ActionContext, args: TargetArgs) -> str | None:
        if args.target not in _room_targets(ctx):
            return f"cannot bug {args.target!r} now"
        return None

    def start(self, ctx: ActionContext, args: TargetArgs) -> list[NewEvent]:
        me = ctx.agent_id
        payload = {"holder": me, "target": args.target,
                   "until": ctx.state.tick + ctx.rules.bug_ticks - 1}
        return [_power_used(ctx, "tracking_bug"),
                ctx.event("bug_effect", actor=me, payload={
                    **payload, "target_as": cloak_name(ctx.state, me, args.target)}),  # nobody sees
                ctx.event("bug_planted", actor=me, visible_to=(me,), payload=payload)]


@ACTIONS.register("camera_hack")
class CameraHackAction(ActionSpec):
    name = "camera_hack"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "camera_hack"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="hack the ship's cameras; for a while you see every room, "
                                 "every body and every kill")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        me = ctx.agent_id
        return [_power_used(ctx, "camera_hack"),
                ctx.event("camera_hack_started", actor=me, visible_to=(me,), payload={
                    "holder": me, "until": ctx.state.tick + ctx.rules.camera_hack_ticks - 1})]


@ACTIONS.register("cloak")
class CloakAction(ActionSpec):
    name = "cloak"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "cloak"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint="put on a cloak; for a while others see only a cloaked figure "
                                 "instead of your name")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        me = ctx.agent_id
        return [_power_used(ctx, "cloak"),
                ctx.event("cloaked", actor=me, visible_to=(me,),
                          payload={"until": ctx.state.tick + ctx.rules.cloak_ticks})]


def _running(ctx: TickContext, kind: str):
    """(holder, effect) for each live holder whose `kind` effect still runs this tick."""
    state = ctx.state
    return [(h, e) for h, e in state.effects.get(kind, {}).items()
            if state.tick <= e["until"] and state.agents[h].alive]


@tick_hook("cloak_end", order=87)
def _cloak_end(ctx: TickContext) -> list[NewEvent]:
    """A meeting just started: everyone gathers and time stops, so a running cloak would be seen
    through by elimination. It ends now, and it is revealed to everyone (public `cloak_revealed
    {who}`: the wearer must explain it); the wearer is also told it ended."""
    if not any(e.type == "meeting_started" for e in ctx.tick_events):
        return []
    evs = []
    for holder in ctx.state.effects.get("cloak", {}):
        if is_cloaked(ctx.state, holder):
            evs.append(ctx.event("cloak_revealed", public=True, payload={"who": holder}))
            evs.append(ctx.event("cloak_ended", actor=holder, visible_to=(holder,), payload={}))
    return evs


@tick_hook("bug_reports", order=82)
def _bug_reports(ctx: TickContext) -> list[NewEvent]:
    """End of tick (before a meeting would start, so the tick whose kill is reported is still
    reported): each running bug reports its living target's room and current action."""
    if ctx.state.phase != Phase.FREE_ROAM:
        return []
    evs = []
    for holder, effect in _running(ctx, "bug"):
        target = ctx.state.agents[effect["target"]]
        if target.alive and not playing_dead(ctx.state, target.id):  # no sign of life
            evs.append(ctx.event("bug_report", actor=holder, visible_to=(holder,), payload={
                "target": effect["target_as"], "room": target.room,
                "action": target.intent.action if target.intent else None}))
    return evs


@tick_hook("camera_hack_feed", order=83)
def _camera_hack_feed(ctx: TickContext) -> list[NewEvent]:
    """End of tick: each running camera hack shows every room's occupants, the bodies and this
    tick's kills (including nanobot deaths). Runs before the meeting-start hook (85), so the kill
    whose report starts a meeting is still in the feed."""
    if ctx.state.phase != Phase.FREE_ROAM:
        return []
    state = ctx.state
    evs = []
    for holder, _ in _running(ctx, "camera_hack"):
        def seen(who: str) -> str:
            return perceived_name(state, holder, who)
        rooms = {room: [seen(a) for a in state.alive_in(room)] for room in ctx.map.rooms}
        bodies: dict[str, list[str]] = {}
        for b in state.bodies.values():
            bodies.setdefault(b.room, []).append(b.victim)
        for room in ctx.map.rooms:  # players playing dead look like bodies on camera
            for v in fake_bodies_in(state, room):
                bodies.setdefault(room, []).append(v)
        kills = [{"killer": seen(e.payload["killer"]), "victim": seen(e.payload["victim"]),
                  "room": e.payload["room"]} for e in ctx.tick_events if e.type == "killed"]
        evs.append(ctx.event("camera_hack_feed", actor=holder, visible_to=(holder,),
                             payload={"rooms": rooms, "bodies": bodies, "kills": kills}))
    return evs


@REDUCERS.register("nanobots_armed")
def _nanobots_armed(state: GameState, event: Event) -> GameState:
    state.effects["nanobots"][event.actor]["armed"] = True
    return state


@tick_hook("nanobot_notices", order=92)
def _nanobot_notices(ctx: TickContext) -> list[NewEvent]:
    """End of a free-roam tick: tell the holder when the wait is over (once, from the end of tick
    start - 1; not at all once the window is over), and both when the window has closed unused (only the
    target when the holder is dead; nobody when the target is dead). Like the bug and camera hooks
    nothing is sent while a meeting runs; unlike them a notice is not lost: it is sent at the
    next free-roam tick (`>=` tests plus the `armed` flag). Names are as each saw the other when
    the nanobots were injected (`target_as`, `holder_as`), so a cloak ending reveals nobody."""
    state, evs = ctx.state, []
    if state.phase != Phase.FREE_ROAM:
        return evs
    for holder, e in state.effects.get("nanobots", {}).items():
        target = e["target"]
        h_alive, t_alive = state.agents[holder].alive, state.agents[target].alive
        if not t_alive:
            continue
        if h_alive and not e.get("armed") and e["start"] - 1 <= state.tick < e["until"]:
            evs.append(ctx.event("nanobots_armed", actor=holder, visible_to=(holder,), payload={
                "target": e["target_as"], "until": e["until"]}))
        if state.tick >= e["until"]:
            evs.append(ctx.event("nanobots_ended", payload={"holder": holder}))  # seen by nobody
            if h_alive:
                evs.append(ctx.event("nanobots_expired", actor=holder, visible_to=(holder,),
                                     payload={"holder": holder, "target": e["target_as"]}))
            evs.append(ctx.event("nanobots_expired", visible_to=(target,), payload={
                "holder": e["holder_as"], "target": target}))
    return evs


@REDUCERS.register("nanobots_ended")
def _nanobots_ended(state: GameState, event: Event) -> GameState:
    state.effects.get("nanobots", {}).pop(event.payload["holder"], None)
    return state


@ACTIONS.register("record_last_words")
class RecordLastWords(ActionSpec):
    name = "record_last_words"
    args_model = TextArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL

    def option(self, ctx: ActionContext) -> ActionOption | None:
        # Like the meeting device: not offered during the wait; the hint tells the wait.
        if not holds(ctx, "last_words") or not last_words_ready(ctx):
            return None
        wait = ctx.rules.last_words_cooldown
        current = ctx.state.last_words.get(ctx.agent_id)
        now = (f"replace your recorded last words (now: \"{current}\")" if current is not None
               else "record your last words")
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint=f"{now}; if you die (killed, not voted out), the game at once "
                                 f"tells everyone you are "
                                 f"confirmed dead and plays the message; after recording you "
                                 f"must wait {wait} ticks before you can change it again")

    def validate(self, ctx: ActionContext, args: TextArgs) -> str | None:
        return None if args.text.strip() else "the message cannot be empty"

    def start(self, ctx: ActionContext, args: TextArgs) -> list[NewEvent]:
        me = ctx.agent_id
        return [ctx.event("last_words_recorded", actor=me, visible_to=(me,),
                          payload={"text": args.text[:TEXT_MAX]})]


# -- free powers: overclock, dossier, omniscient window, proof of presence --
# Free actions (`free = True`): used through `Engine.apply_free`, they do not take the player's
# action for the tick. The effects of the window and the proof come at the end of the tick of
# use (hooks `omniscient_window` and `proof_of_presence`, order 81: after the win check (80),
# before a meeting starts (85), so the rooms are those of free roam).

register_noop("dossier_result", "omniscient_view", "location_broadcast")


@REDUCERS.register("overclocked")
def _overclocked(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("overclock", {})[event.actor] = {"tick": event.tick}
    return state


@REDUCERS.register("omniscient_window_opened")
def _omniscient_window_opened(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("omniscient_window", {})[event.actor] = {"tick": event.tick}
    return state


@REDUCERS.register("proof_requested")
def _proof_requested(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("proof_pending", {})[event.actor] = {"tick": event.tick}
    return state


@REDUCERS.register("presence_record")
def _presence_record(state: GameState, event: Event) -> GameState:
    state.effects.get("proof_pending", {}).pop(event.actor, None)
    state.effects.setdefault("proof", {})[event.actor] = {**event.payload, "shown": False}
    return state


@REDUCERS.register("proof_shown")
def _proof_shown(state: GameState, event: Event) -> GameState:
    state.effects["proof"][event.payload["who"]]["shown"] = True
    return state


class _FreePower(ActionSpec):
    """A one-use free power action with no args: `power_used` plus one private notice."""

    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    free = True
    power: str = ""
    notice: str = ""
    hint: str = ""

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, self.power):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(), hint=self.hint)

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        me = ctx.agent_id
        return [_power_used(ctx, self.power),
                ctx.event(self.notice, actor=me, visible_to=(me,), payload={})]


@ACTIONS.register("overclock")
class OverclockAction(_FreePower):
    name = "overclock"
    power = "overclock"
    notice = "overclocked"  # -> effects["overclock"][holder] = {tick}: a second action this tick
    hint = "take two actions this tick: pick one now, then a second; both happen this tick"


@ACTIONS.register("omniscient_window")
class OmniscientWindowAction(_FreePower):
    name = "omniscient_window"
    power = "omniscient_window"
    notice = "omniscient_window_opened"
    hint = ("at the end of this tick, see which room every player is in; everyone is told "
            "which room you are in")


@ACTIONS.register("proof_of_presence")
class ProofOfPresenceAction(_FreePower):
    name = "proof_of_presence"
    power = "proof_of_presence"
    notice = "proof_requested"
    hint = ("at the end of this tick, the game records your room and who is with you; "
            "you can show the record once later")


@ACTIONS.register("dossier")
class DossierAction(ActionSpec):
    """`dossier {target}`: any other player, anywhere; private `dossier_result {target, role}`."""

    name = "dossier"
    args_model = TargetArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    free = True

    def _targets(self, ctx: ActionContext) -> list[str]:
        return [a for a in ctx.state.agents if a != ctx.agent_id]

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if not holds(ctx, "dossier"):
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            choices={"target": self._targets(ctx)},
                            hint="privately learn any player's true role")

    def validate(self, ctx: ActionContext, args: TargetArgs) -> str | None:
        return None if args.target in self._targets(ctx) else f"no other player {args.target!r}"

    def start(self, ctx: ActionContext, args: TargetArgs) -> list[NewEvent]:
        me = ctx.agent_id
        return [_power_used(ctx, "dossier"),
                ctx.event("dossier_result", actor=me, visible_to=(me,), payload={
                    "target": args.target, "role": ctx.state.agents[args.target].role})]


def _proof(ctx: ActionContext) -> dict | None:
    """The acting player's presence record while it has not been shown, else None."""
    record = ctx.state.effects.get("proof", {}).get(ctx.agent_id)
    return record if record is not None and not record["shown"] else None


@ACTIONS.register("show_proof")
class ShowProof(ActionSpec):
    """`show_proof {}`: show your presence record, once, to everyone in your room
    (`proof_shown {who, tick, room, with}`, true names: a record made by the game)."""

    name = "show_proof"
    args_model = NoArgs
    phases = frozenset({Phase.FREE_ROAM})
    bucket = SOCIAL
    free = True

    def option(self, ctx: ActionContext) -> ActionOption | None:
        if (record := _proof(ctx)) is None:
            return None
        return ActionOption(type=self.name, args_schema=self.schema(),
                            hint=f"show everyone in this room your verified record from tick "
                                 f"{record['tick']} (you can show it once)")

    def start(self, ctx: ActionContext, args: NoArgs) -> list[NewEvent]:
        me, record = ctx.agent_id, _proof(ctx)
        return [ctx.event("proof_shown", actor=me, visible_to=ctx.observers_in(ctx.me.room),
                          payload={"who": me, "tick": record["tick"], "room": record["room"],
                                   "with": list(record["with"])})]


def _used_now(ctx: TickContext, kind: str) -> list[str]:
    """Live holders whose `kind` effect was started this free-roam tick."""
    state = ctx.state
    if state.phase != Phase.FREE_ROAM:
        return []
    return [h for h, e in state.effects.get(kind, {}).items()
            if e["tick"] == state.tick and state.agents[h].alive]


@tick_hook("omniscient_window", order=81)
def _omniscient_window(ctx: TickContext) -> list[NewEvent]:
    """End of the tick of use: the holder privately sees every alive player's room (true names,
    hiding players included); everyone is told publicly where the holder is (true name)."""
    state, evs = ctx.state, []
    for holder in _used_now(ctx, "omniscient_window"):
        rooms = {room: list(state.alive_in(room, include_hidden=True)) for room in ctx.map.rooms}
        evs.append(ctx.event("omniscient_view", actor=holder, visible_to=(holder,),
                             payload={"rooms": rooms}))
        evs.append(ctx.event("location_broadcast", public=True, payload={
            "who": holder, "room": state.agents[holder].room}))
    return evs


@tick_hook("proof_of_presence", order=81)
def _proof_of_presence(ctx: TickContext) -> list[NewEvent]:
    """End of the tick of use: the holder privately gets a verified record of the tick, their
    room and who else is in it (true names, hiding players included)."""
    state, evs = ctx.state, []
    for holder in _used_now(ctx, "proof_pending"):
        room = state.agents[holder].room
        evs.append(ctx.event("presence_record", actor=holder, visible_to=(holder,), payload={
            "id": f"proof-{holder}-{state.tick}", "tick": state.tick, "room": room,
            "with": [a for a in state.alive_in(room, include_hidden=True) if a != holder]}))
    return evs
