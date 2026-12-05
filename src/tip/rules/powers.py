"""Secret powers: the POWERS registry, granting, and the shared power events.

A power is a registered class naming the actions it adds (`actions`); each action offers itself
only to a holder who has not used the power yet (`holds`). Core code never checks power names.

Granting: finishing a whole real task (its final step) may grant a power to the worker
(`grant_power`): rules `powers` on, `power_chance` %, `powers_per_game` / `powers_per_player`
caps, drawn from `power_deck` (registered names only) minus every power the player ever got.
All randomness is the acting context's seeded Rng.

Events:
  power_granted        private (receiver)  {power}  -> agent.powers += power; counters up
  power_used           world               {power, left?}  -> agent.powers -= power (a power is used
                       once). A power that declares reuse (`Power.charges`) is spent through
                       `spend_power`: with `left` (charges still unused) it stays held until
                       `left` is 0 and the remaining charges and last-use tick are kept in
                       `state.effects["power_use"][holder][power] = {left, tick}`; a power that is
                       never spent (`charges` None) emits no `power_used` at all
  shield_blocked       private (victim)    {attacker}  a kill on the shield holder failed (the
                       attacker as the victim perceives them); no reducer
  kill_failed          private (attacker)  {victim, kill_ready_tick}  -> attacker.kill_ready_tick
  last_words_recorded  private (holder)    {text}   -> state.last_words[holder] = text (a new
                       recording replaces the old one) and
                       state.effects["last_words"][holder] = {last: tick}: the power is never
                       spent; it can be used again from tick last + `last_words_cooldown`
  last_words_played    public              {who, text, confirmed}  -> state.last_words.pop(who)
                       emitted by the `last_words` hook (order 60) at the end of the tick in
                       which the holder was killed (`killed`: a kill or nanobots), once, only
                       when a message is recorded; a vote-out (`ejected`, already public) and a
                       fake body (play dead: no `killed`) never play it. `confirmed: true` marks
                       the system-confirmed death notice; logs from before it lack the flag (the
                       words were then played when the next meeting started).
"""
from collections.abc import Sequence

from tip.core.events import Event, NewEvent
from tip.core.registry import POWERS, REDUCERS
from tip.core.state import GameState, register_noop
from tip.rules.base import in_the_dark, perceived_name, tick_hook
from tip.rules.context import ActionContext, TickContext


class Power:
    """A secret power. Subclasses name the actions they add; the actions do the work."""

    name: str = ""
    actions: tuple[str, ...] = ()

    @classmethod
    def charges(cls, rules) -> int | None:
        """How many uses the power has before it is spent: 1 (the default: used once), a count,
        or None (never spent; it can only be rate-limited by its own rules)."""
        return 1


@POWERS.register("nanobots")
class Nanobots(Power):
    name = "nanobots"
    actions = ("inject_nanobots", "trigger_nanobots")


@POWERS.register("last_words")
class LastWords(Power):
    """Never spent: the message can be replaced `last_words_cooldown` ticks after the last
    recording (see `record_last_words`); it is broadcast the tick the holder dies."""

    name = "last_words"
    actions = ("record_last_words",)

    @classmethod
    def charges(cls, rules) -> int | None:
        return None


@POWERS.register("tracking_bug")
class TrackingBug(Power):
    name = "tracking_bug"
    actions = ("plant_bug",)


@POWERS.register("camera_hack")
class CameraHack(Power):
    name = "camera_hack"
    actions = ("camera_hack",)


@POWERS.register("cloak")
class Cloak(Power):
    name = "cloak"
    actions = ("cloak",)


@POWERS.register("shield_pulse")
class ShieldPulse(Power):
    """Passive: no action. See `shield_blocks`."""

    name = "shield_pulse"


register_noop("shield_blocked")


@POWERS.register("overclock")
class Overclock(Power):
    """Free: a second action this tick (`extra_action`)."""

    name = "overclock"
    actions = ("overclock",)


@POWERS.register("dossier")
class Dossier(Power):
    name = "dossier"
    actions = ("dossier",)


@POWERS.register("omniscient_window")
class OmniscientWindow(Power):
    name = "omniscient_window"
    actions = ("omniscient_window",)


@POWERS.register("proof_of_presence")
class ProofOfPresence(Power):
    """Used in a meeting (the `show_proof` answer field, a tick): see `presence_at`."""
    name = "proof_of_presence"
    actions = ()


def presence_at(state: GameState, agent: str, tick) -> dict | None:
    """{tick, room, with} from the game's own log (`presence_logged`, every free-roam tick while
    powers are on): where `agent` was at the end of `tick` and who else alive was in that room
    (true names, hiding players included). None for no record or a tick that is not a number."""
    if isinstance(tick, bool) or not isinstance(tick, int):
        return None
    rooms = state.effects.get("presence_log", {}).get(str(tick))
    if not rooms or agent not in rooms:
        return None
    room = rooms[agent]
    return {"tick": tick, "room": room, "with": [a for a, r in rooms.items() if r == room and a != agent]}


def presence_ticks(state: GameState, agent: str) -> list[tuple[int, str]]:
    """(tick, room) for every logged tick `agent` can prove, oldest first."""
    log = state.effects.get("presence_log", {})
    return sorted((int(t), rooms[agent]) for t, rooms in log.items() if agent in rooms)


@REDUCERS.register("presence_logged")
def _presence_logged(state: GameState, event: Event) -> GameState:
    state.effects.setdefault("presence_log", {})[str(event.tick)] = dict(event.payload["rooms"])
    return state


@tick_hook("presence_log", order=82)
def _presence_log(ctx: TickContext) -> list[NewEvent]:
    """End of every free-roam tick while proof_of_presence can be dealt: a world-only record of
    every alive player's room (hiding players included), which a proof of presence shows later."""
    state, rules = ctx.state, ctx.rules
    if (state.phase.value != "free_roam" or not rules.powers
            or "proof_of_presence" not in rules.power_deck):
        return []
    return [ctx.event("presence_logged", payload={
        "rooms": {a.id: a.room for a in state.agents.values() if a.alive}})]


@POWERS.register("echo_recorder")
class EchoRecorder(Power):
    name = "echo_recorder"
    actions = ("echo_recorder",)


@POWERS.register("play_dead")
class PlayDead(Power):
    """Never spent: play dead as often as you like, 1..play_dead_ticks ticks each time."""

    name = "play_dead"
    actions = ("play_dead",)

    @classmethod
    def charges(cls, rules) -> int | None:
        return None


@POWERS.register("dead_switch")
class DeadSwitch(Power):
    """Passive: no action. A kill on the holder starts a sabotage (`dead_switch_events`)."""

    name = "dead_switch"


@POWERS.register("double_vote")
class DoubleVote(Power):
    """Vote-time: no action; it rides on the holder's vote (`vote_power` in a meeting)."""

    name = "double_vote"


@POWERS.register("emergency_veto")
class EmergencyVeto(Power):
    """Vote-time: no action; armed with the holder's vote (`vote_power` in a meeting)."""

    name = "emergency_veto"


@POWERS.register("meeting_device")
class MeetingDevice(Power):
    """Free: calls a meeting from anywhere. Never spent; a wait between uses (see powers_portable)."""

    name = "meeting_device"
    actions = ("meeting_device",)

    @classmethod
    def charges(cls, rules) -> int | None:
        return None


@POWERS.register("teleporter")
class Teleporter(Power):
    """Action: move to any room at once, `teleporter_uses` times."""

    name = "teleporter"
    actions = ("teleport",)

    @classmethod
    def charges(cls, rules) -> int | None:
        return rules.teleporter_uses


@POWERS.register("skip_meeting")
class SkipMeeting(Power):
    """Meeting-time, once: on one of the holder's meeting turns they sit the meeting out (no
    speaking, no vote, cannot be voted out). Rides on the meeting answer (`skip_meeting`)."""

    name = "skip_meeting"


@POWERS.register("anonymous_announcement")
class AnonymousAnnouncement(Power):
    """A message to everyone from nobody, `announce_uses` times: the free action `announce` in
    free roam, or the `announce` field of any meeting answer."""

    name = "anonymous_announcement"
    actions = ("announce",)

    @classmethod
    def charges(cls, rules) -> int | None:
        return rules.announce_uses


@POWERS.register("distraction")
class Distraction(Power):
    """A fake station alert calling all hands to a room, `distraction_uses` times (free action)."""

    name = "distraction"
    actions = ("distraction",)

    @classmethod
    def charges(cls, rules) -> int | None:
        return rules.distraction_uses


def power_charges_left(state: GameState, rules, agent: str, power: str) -> int | None:
    """Uses `agent` still has of `power` (None: never spent; 0: not held)."""
    if power not in state.agents[agent].powers:
        return 0
    total = POWERS.get(power).charges(rules)
    if total is None:
        return None
    kept = state.effects.get("power_use", {}).get(agent, {}).get(power)
    return total if kept is None else kept["left"]


def power_used_payload(state: GameState, rules, agent: str, power: str) -> dict | None:
    """The `power_used` payload that spends one charge (as `spend_power`), None when never spent."""
    left = power_charges_left(state, rules, agent, power)
    if left is None:
        return None
    return {"power": power} if POWERS.get(power).charges(rules) == 1 else {"power": power, "left": left - 1}


def extra_action(state: GameState, agent: str) -> bool:
    """Whether `agent` takes a second action in the current tick (an overclock used this tick,
    `state.effects["overclock"][agent] = {tick}`)."""
    effect = state.effects.get("overclock", {}).get(agent)
    return effect is not None and effect["tick"] == state.tick


@REDUCERS.register("kill_failed")
def _kill_failed(state: GameState, event: Event) -> GameState:
    state.agents[event.actor].kill_ready_tick = event.payload["kill_ready_tick"]
    return state


def _seen_as(state: GameState, observer: str, who: str, as_seen: str | None) -> str:
    """`who` as `observer` sees them: by the lights policy and any cloak now, or, when `as_seen`
    is given (how they were seen earlier), that, unless the observer is in the dark."""
    if as_seen is None:
        return perceived_name(state, observer, who)
    return "someone" if in_the_dark(state, observer) else as_seen


def shield_blocks(ctx: ActionContext, killer: str, victim: str, kill_ready_tick: int, *,
                  victim_as: str | None = None,
                  attacker_as: str | None = None) -> list[NewEvent] | None:
    """None when `victim` holds no shield pulse. Otherwise the kill fails: the events to emit
    instead of any kill (no perception for others, so call this before building any): the shield
    is used up, the victim privately learns the attacker (as they perceive them), the attacker
    privately learns the kill failed and their kill wait becomes `kill_ready_tick` as for a kill.
    `victim_as` / `attacker_as`: how the other side saw each when the nanobots went in (a cloak
    then, not now), so that no real id leaks if the cloak has ended since."""
    state = ctx.state
    if "shield_pulse" not in state.agents[victim].powers:
        return None
    return [ctx.event("power_used", actor=victim, payload={"power": "shield_pulse"}),
            ctx.event("shield_blocked", visible_to=(victim,), payload={
                "attacker": _seen_as(state, victim, killer, attacker_as)}),
            ctx.event("kill_failed", actor=killer, visible_to=(killer,), payload={
                "victim": _seen_as(state, killer, victim, victim_as),
                "kill_ready_tick": kill_ready_tick})]


def holds(ctx: ActionContext, power: str) -> bool:
    """Whether the acting agent holds `power` and has not used it."""
    return power in ctx.me.powers


def _pending(pending: Sequence[NewEvent], agent: str | None = None) -> int:
    return sum(1 for e in pending if e.type == "power_granted" and (agent is None or e.actor == agent))


def grant_power(ctx: TickContext, agent: str, pending: Sequence[NewEvent] = ()) -> list[NewEvent]:
    """Maybe grant `agent` a power (they just finished a whole real task). `pending` holds events
    this caller has built but not emitted yet, so caps count grants made earlier in the same call.
    Returns [] or one private `power_granted {power}`."""
    rules, state = ctx.rules, ctx.state
    me = state.agents[agent]
    if (not rules.powers
            or state.powers_granted + _pending(pending) >= rules.powers_per_game
            or me.powers_received + _pending(pending, agent) >= rules.powers_per_player):
        return []
    rng = ctx.rng.child(f"power:{agent}")
    if rng.random() * 100 >= rules.power_chance:
        return []
    had = set(me.power_history) | {e.payload["power"] for e in pending
                                    if e.type == "power_granted" and e.actor == agent}
    deck = [p for p in dict.fromkeys(rules.power_deck) if p in POWERS.names() and p not in had]
    if not deck:
        return []
    return [ctx.event("power_granted", actor=agent, visible_to=(agent,),
                      payload={"power": rng.choice(deck)})]


@REDUCERS.register("power_granted")
def _power_granted(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.actor]
    power = event.payload["power"]
    agent.powers.append(power)
    agent.power_history.append(power)
    agent.powers_received += 1
    state.powers_granted += 1
    return state


@REDUCERS.register("power_used")
def _power_used(state: GameState, event: Event) -> GameState:
    agent = state.agents[event.actor]
    power, left = event.payload["power"], event.payload.get("left")
    if left is not None:  # a power with several charges: count them down
        uses = state.effects.setdefault("power_use", {}).setdefault(event.actor, {})
        if left > 0:
            uses[power] = {"left": left, "tick": event.tick}
            return state
        uses.pop(power, None)
    if power in agent.powers:
        agent.powers.remove(power)
    return state


def charges_left(ctx: ActionContext, power: str) -> int | None:
    """Uses the acting agent still has of `power` (None: never spent)."""
    total = POWERS.get(power).charges(ctx.rules)
    if total is None:
        return None
    kept = ctx.state.effects.get("power_use", {}).get(ctx.agent_id, {}).get(power)
    return total if kept is None else kept["left"]


def spend_power(ctx: ActionContext, power: str) -> list[NewEvent]:
    """The events that use one charge of `power` for the acting agent: a single `power_used`
    (plain `{power}` for a one-use power, as always; with `left` for a power with several
    charges), none for a power that is never spent."""
    left = charges_left(ctx, power)
    if left is None:
        return []
    payload = {"power": power} if POWERS.get(power).charges(ctx.rules) == 1 else {
        "power": power, "left": left - 1}
    return [ctx.event("power_used", actor=ctx.agent_id, payload=payload)]


@REDUCERS.register("last_words_recorded")
def _last_words_recorded(state: GameState, event: Event) -> GameState:
    state.last_words[event.actor] = event.payload["text"]
    state.effects.setdefault("last_words", {})[event.actor] = {"last": event.tick}
    return state


def last_words_ready(ctx: ActionContext) -> bool:
    """Whether the acting agent may record (or replace) their last words now: never recorded, or
    `last_words_cooldown` ticks have passed since the last recording."""
    last = ctx.state.effects.get("last_words", {}).get(ctx.agent_id, {}).get("last")
    return last is None or ctx.state.tick >= last + ctx.rules.last_words_cooldown


@REDUCERS.register("last_words_played")
def _last_words_played(state: GameState, event: Event) -> GameState:
    state.last_words.pop(event.payload["who"], None)
    return state


# Order 60: after every action of the tick (kills and nanobots resolve as actions), before the
# sabotage countdown (70) and the win check (80), so the death is confirmed before the match can
# end, and before a meeting this tick starts (85).
@tick_hook("last_words", order=60)
def _play_last_words(ctx: TickContext) -> list[NewEvent]:
    """At the end of the tick: broadcast (once) the recorded words of each holder killed this
    tick, in death order, as a system-confirmed death notice."""
    out, played = [], set()
    for e in ctx.tick_events:
        if e.type != "killed":
            continue
        who = e.payload["victim"]
        text = ctx.state.last_words.get(who)
        if text is None or who in played or ctx.state.agents[who].alive:
            continue
        played.add(who)
        out.append(ctx.event("last_words_played", public=True,
                             payload={"who": who, "text": text, "confirmed": True}))
    return out
