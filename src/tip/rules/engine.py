"""Engine: setup, action options/validation, tick resolution, meeting turns and win check.

Self-naming: `validate_name` checks a public name; `Engine.name_agent` emits the public
`agent_named` event {agent, name, fallback} (a None name falls back to the agent's color).

Tick numbering: events of `resolve_tick` are stamped with the input `state.tick`; the final
`tick_ended` event's reducer advances `state.tick` by one, so `fold(log)` reproduces it.

Free actions (`ActionSpec.free`): `apply_free` resolves one at once, before the tick resolves,
stamped with the current tick, and records a world-only `free_action_used`; at most
`FREE_USES_MAX` per agent per tick (a further one is neither offered nor valid). A free action
does not take the agent's action: the runner then asks the agent again.
A tick is `first_pass` (free messages, every call / intent by bucket) then `finish_tick`
(second actions, hooks, `tick_ended`); `resolve_tick` does both in one call. A second action
(`extra_action`, e.g. after an overclock) is chosen on the intermediate state between the two
(`second_action_asks`) and resolved by `finish_tick(..., extra_calls)` in tick order, with the
same validation; an extra call from an agent without a second action this tick is rejected.
"""
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import ValidationError

from tip.core.config import MatchConfig
from tip.core.events import Event, NewEvent, Phase
from tip.core.registry import ACTIONS, MODES, ROLES, SABOTAGES, load_plugins
from tip.core.rng import Rng
from tip.core.state import GameState, Outcome, apply
from tip.rules import base
from tip.rules.actions import meeting, social
from tip.rules.actions.meeting import Turn
from tip.rules.base import PASSIVE, ActionSpec, free_uses
from tip.rules.context import (SKIP_WORDS, ActionCall, ActionContext, ActionOption, SayCall,
                               TickContext)
from tip.rules.powers import extra_action
from tip.world.map import ShipMap

ABSENT = "~absent"  # marks a cloaked player named by real id: read as "not here"
NAME_MIN, NAME_MAX = 2, 20
FREE_USES_MAX = 3  # free actions one agent may use in one tick
_NAME_EXTRA = frozenset(" '-")


def normalize_name(name: str) -> str:
    """The stored form of a public name: NFKC-normalized, surrounding whitespace removed."""
    return unicodedata.normalize("NFKC", name).strip()


def reserved_words(cfg: MatchConfig) -> list[str]:
    """Words no public name may contain as a whole word: every ROLES name, the vote skip words,
    then `rules.reserved_names` (each once, in that order)."""
    import tip.rules.roles  # noqa: F401  (ensure roles are registered)
    return list(dict.fromkeys(w.casefold() for w in
                              [*ROLES.names(), *SKIP_WORDS, *cfg.rules.reserved_names]))


def _has_word(word: str, folded: str, plural: bool = False) -> bool:
    suffix = "s?" if plural else ""
    return re.search(rf"(?<!\w){re.escape(word.casefold())}{suffix}(?!\w)", folded) is not None


def validate_name(name: str, state: GameState, cfg: MatchConfig, agent_id: str) -> str | None:
    """None when `name` (NFKC-normalized, surrounding whitespace ignored) may be `agent_id`'s
    public name, else the error shown to the agent. Rules: 2-20 characters; a letter first, then
    letters, digits, space, ' or -; unique (any case) among names taken; no other seat's color,
    as the whole name or as a word; no reserved word (`reserved_words`) as a whole word, any
    case, also in the plural (a trailing "s")."""
    import tip.rules.roles  # noqa: F401  (ensure roles are registered)
    name = normalize_name(name)
    if not NAME_MIN <= len(name) <= NAME_MAX:
        return f"the name must be {NAME_MIN} to {NAME_MAX} characters long, got {len(name)}"
    if not name[0].isalpha():
        return "the name must start with a letter"
    bad = sorted({c for c in name[1:] if not (c.isalpha() or c.isdigit() or c in _NAME_EXTRA)})
    if bad:
        return f"the name may only use letters, digits, spaces, ' and -; not {''.join(bad)!r}"
    folded = name.casefold()
    if any(n.casefold() == folded for a, n in state.names.items() if a != agent_id):
        return f"the name {name!r} is already taken"
    for color in state.agents:
        if color != agent_id and _has_word(color, folded):
            return f"the name may not contain another player's color {color!r}"
    for word in reserved_words(cfg):
        if _has_word(word, folded, plural=True):
            return f"the name may not contain the reserved word {word!r}"
    return None


@dataclass
class TickPass:
    """The first part of a tick (`Engine.first_pass`): its events, the intermediate state and
    the tick's seeded agent order (kept: deaths in the pass must not reshuffle it)."""

    events: list[NewEvent]
    state: GameState
    tick_order: list[str]


class Engine:
    def __init__(self, cfg: MatchConfig, game_map: ShipMap, rng: Rng):
        load_plugins()
        self.cfg = cfg
        self.map = game_map
        self.rng = rng
        self.actions: dict[str, ActionSpec] = {n: ACTIONS.get(n)() for n in ACTIONS.names()}
        self._check_dead_switch_sabotage()

    def _check_dead_switch_sabotage(self) -> None:
        """`rules.dead_switch_sabotage` must be a small (not critical) sabotage the map can fix."""
        from tip.rules.actions.sabotage import fix_stations
        kind = self.cfg.rules.dead_switch_sabotage
        spec = SABOTAGES.get(kind) if kind in SABOTAGES.names() else None
        if spec is None or spec.critical or not fix_stations(self.map, kind):
            raise ValueError(f"dead_switch_sabotage {kind!r} must be a small sabotage the map "
                             "has fix stations for")

    def setup(self) -> list[NewEvent]:
        return MODES.get(self.cfg.mode)().setup(self.cfg, self.map, self.rng)

    # -- self-naming --
    def validate_name(self, state: GameState, agent_id: str, name: str) -> str | None:
        return validate_name(name, state, self.cfg, agent_id)

    def reserved_words(self) -> list[str]:
        return reserved_words(self.cfg)

    def name_agent(self, state: GameState, agent_id: str,
                   name: str | None) -> tuple[list[NewEvent], str | None]:
        """([public agent_named event], None) for a valid name, ([], error) for an invalid one.
        A None name is the fallback: the name is the agent's color, with `fallback: true`."""
        if name is None:
            name, used_fallback = agent_id, True
        else:
            if (error := self.validate_name(state, agent_id, name)) is not None:
                return [], error
            name, used_fallback = normalize_name(name), False
        return [NewEvent(tick=state.tick, phase=state.phase, type="agent_named", actor=agent_id,
                         public=True, payload={"agent": agent_id, "name": name,
                                               "fallback": used_fallback})], None

    def create_character(self, state: GameState, agent_id: str, backstory: str,
                         secret: str | None) -> list[NewEvent]:
        """One private `character_created` event (flavor only); `secret` only when given."""
        payload = {"agent": agent_id, "backstory": backstory}
        if secret is not None:
            payload["secret"] = secret
        return [NewEvent(tick=state.tick, phase=state.phase, type="character_created",
                         actor=agent_id, visible_to=(agent_id,), payload=payload)]

    def seed_character(self, state: GameState, agent_id: str,
                       words: dict[str, str]) -> list[NewEvent]:
        """One private `character_seeded` event: the keywords dealt to the agent."""
        return [NewEvent(tick=state.tick, phase=state.phase, type="character_seeded",
                         actor=agent_id, visible_to=(agent_id,),
                         payload={"agent": agent_id, "words": dict(words)})]

    def introduce(self, state: GameState, agent_id: str, text: str | None) -> list[NewEvent]:
        """One public `introduction` event; none for a pass (None or blank text)."""
        if text is None or not text.strip():
            return []
        return [NewEvent(tick=state.tick, phase=state.phase, type="introduction", actor=agent_id,
                         public=True, payload={"who": agent_id, "text": text})]

    def final_words(self, state: GameState, agent_id: str, text: str | None,
                    after: int = 0) -> list[NewEvent]:
        """One public `final_words` event after the match ended (text cut to `SPEECH_CAP`;
        `dead` when the speaker is out of the game; `after`: the round of talk after the last
        words, from 1, when a person asked everyone to reply); none for a pass (None or blank)."""
        if text is None or not text.strip():
            return []
        payload = {"who": agent_id, "text": text[:meeting.SPEECH_CAP],
                   "dead": not state.agents[agent_id].alive}
        if after:
            payload["after"] = after
        return [NewEvent(tick=state.tick, phase=state.phase, type="final_words", actor=agent_id,
                         public=True, payload=payload)]

    # -- context --
    def _tick_rng(self, state: GameState) -> Rng:
        return self.rng.child(f"tick{state.tick}")

    def _ctx(self, state: GameState, agent_id: str, tick_order: list[str] | None = None,
             tick_events: list[NewEvent] | None = None) -> ActionContext:
        return ActionContext(state=state, agent_id=agent_id, map=self.map, rules=self.cfg.rules,
                             rng=self._tick_rng(state).child(agent_id),
                             tick_order=tick_order if tick_order is not None else state.alive_ids(),
                             tick_events=tick_events if tick_events is not None else [],
                             mode=self.cfg.mode, match_rng=self.rng)

    def check_win(self, state: GameState) -> Outcome | None:
        """The match outcome if the mode's win conditions are met now, else None."""
        return MODES.get(self.cfg.mode)().check_win(state, self.cfg.rules)

    # -- meeting API --
    def next_turn(self, state: GameState) -> Turn | None:
        """Whose meeting turn is next and of which kind; None outside a meeting."""
        return meeting.next_turn(state, self.cfg.rules)

    def apply_meeting_response(self, state: GameState, turn: Turn, speech: str | None = None,
                               address: str | None = None, raise_hand: dict | None = None,
                               vote: str | None = None, vote_power: str | None = None,
                               show_proof: int | None = None, skip_meeting: bool = False,
                               announce: str | None = None) -> tuple[list[NewEvent], GameState]:
        """Apply one meeting response to a deep copy of `state` (the caller's state is never
        mutated). Invalid fields are ignored (an invalid vote counts as "skip"; a `vote_power` only
        counts for the holder on a vote turn; `show_proof` (a tick) only on a discussion turn); a `turn` other
        than `next_turn(state)` is ignored. See tip.rules.actions.meeting."""
        work = state.model_copy(deep=True)
        events: list[NewEvent] = []

        def emit(new: list[NewEvent]) -> None:
            for ne in new:
                apply(work, Event(seq=0, **ne.model_dump()))
                events.append(ne)

        meeting.respond(work, turn, speech, address, raise_hand, vote, rules=self.cfg.rules,
                        emit=emit, check_win=self.check_win, vote_power=vote_power,
                        show_proof=show_proof, skip_meeting=skip_meeting, announce=announce)
        return events, work

    # -- seat-facing API --
    def allowed_actions(self, state: GameState, agent_id: str) -> list[ActionOption]:
        agent = state.agents.get(agent_id)
        if agent is None or not agent.alive or (agent.hidden and base.playing_dead(state, agent_id)):
            return []
        # a hiding agent can only use the actions that work while hiding (`while_hidden`)
        ctx = self._ctx(state, agent_id)
        capped = free_uses(state, agent_id) >= FREE_USES_MAX
        out = []
        for spec in self.actions.values():
            if spec.free and capped or agent.hidden and not spec.while_hidden:
                continue
            if state.phase in spec.phases and (opt := spec.option(ctx)) is not None:
                if spec.free:
                    opt = opt.model_copy(update={"free": True})
                out.append(self._alias_choices(state, agent_id, spec, opt))
        return out

    def is_free(self, call: ActionCall) -> bool:
        """Whether `call` names a free action (it does not take the agent's action)."""
        spec = self.actions.get(call.type)
        return spec is not None and spec.free

    @staticmethod
    def _alias_choices(state: GameState, agent_id: str, spec: ActionSpec,
                       opt: ActionOption) -> ActionOption:
        """In the room-mate choices of `spec` (`room_targets`) cloaked players appear only as
        `CLOAKED`, once (see tip.rules.base); other choices are left as they are."""
        def shown(v: str) -> str:
            return base.cloak_name(state, agent_id, v) if v in state.agents else v
        keys = [k for k in spec.room_targets if k in opt.choices]
        if not any(shown(v) != v for k in keys for v in opt.choices[k]):
            return opt
        return opt.model_copy(update={"choices": {
            k: list(dict.fromkeys(shown(v) for v in vals)) if k in keys else vals
            for k, vals in opt.choices.items()}})

    def _unalias(self, ctx: ActionContext, call: ActionCall) -> tuple[ActionCall, dict[str, str]]:
        """`(call, alias)`: each `CLOAKED` arg replaced by the first cloaked player in the actor's
        room who is a valid real choice of that arg (so one cloaked player over the talk cap does
        not make the token fail while another is fine; none: left as it is, so validation rejects
        it); `alias` is {real id: CLOAKED}.
        A cloaked other named by their real id is made to read as a player who is not here
        (`ABSENT` suffix, undone in the reason by `_hide`): probing cannot confirm who it is."""
        state, me = ctx.state, ctx.agent_id
        spec = self.actions.get(call.type)
        if me not in state.agents or spec is None or not spec.room_targets:
            return call, {}
        here = [a for a in state.alive_in(ctx.me.room) if a != me and base.is_cloaked(state, a)]
        opt = spec.option(ctx)
        hidden = {a for a in state.agents if a != me and base.is_cloaked(state, a)}
        args, alias = {}, {}
        for k, v in call.args.items():
            if k not in spec.room_targets:
                args[k] = v
            elif v == base.CLOAKED and (pick := [a for a in here if opt is None
                                                 or k not in opt.choices or a in opt.choices[k]]):
                args[k], alias[pick[0]] = pick[0], base.CLOAKED
            elif isinstance(v, str) and v in hidden:
                args[k] = v + ABSENT
            else:
                args[k] = v
        return call.model_copy(update={"args": args}), alias

    def validate(self, state: GameState, agent_id: str, call: ActionCall) -> str | None:
        ctx = self._ctx(state, agent_id)
        call, alias = self._unalias(ctx, call)
        return self._hide(self._check(ctx, call)[0], alias)

    @staticmethod
    def _hide(text, alias: dict[str, str]):
        """`text` without the real ids behind a cloaked choice (and without the `ABSENT` mark)."""
        if not isinstance(text, str):
            return text
        for real, token in alias.items():
            text = text.replace(real, token)
        return text.replace(ABSENT, "")

    @staticmethod
    def _mark_alias(events: list[NewEvent], actor: str, alias: dict[str, str]) -> list[NewEvent]:
        """Mark the actor's private events so the actor is shown `CLOAKED` for the real id behind
        their choice (see tip.rules.base; applied by build_observation)."""
        mark = {"who": actor, "map": alias}
        return [e if e.public or actor not in e.visible_to
                else e.model_copy(update={"payload": {**e.payload, "_alias": mark}}) for e in events]

    def _check(self, ctx: ActionContext, call: ActionCall):
        """(reason, parsed_args): reason is None when the call is legal now."""
        agent = ctx.state.agents.get(ctx.agent_id)
        if agent is None or not agent.alive:
            return f"agent {ctx.agent_id!r} cannot act", None
        spec = self.actions.get(call.type)
        if agent.hidden and not (spec is not None and spec.while_hidden
                                 and not base.playing_dead(ctx.state, ctx.agent_id)):
            return "hidden: cannot act until hiding ends", None
        if spec is None:
            return f"unknown action {call.type!r}", None
        if ctx.state.phase not in spec.phases:
            return f"{call.type} is not allowed in phase {ctx.state.phase.value}", None
        if spec.free and free_uses(ctx.state, ctx.agent_id) >= FREE_USES_MAX:
            return (f"you already used {FREE_USES_MAX} free actions this tick; "
                    "choose a normal action"), None
        if spec.option(ctx) is None:
            return f"{call.type} is not available now", None
        try:
            args = spec.args_model.model_validate(call.args)
        except ValidationError as e:
            err = e.errors()[0]
            loc = ".".join(str(p) for p in err["loc"]) or "args"
            return f"invalid args for {call.type}: {loc}: {err['msg']}", None
        return spec.validate(ctx, args), args

    # -- tick resolution --
    def tick_order(self, state: GameState) -> list[str]:
        """This tick's seeded agent order (alive agents), as `resolve_tick(state, ...)` uses it."""
        return self._tick_rng(state).shuffle(state.alive_ids())

    def _free_message(self, ctx: ActionContext, say: SayCall,
                      quick: bool = False) -> list[NewEvent]:
        """A free message (see tip.rules.actions.social): it spends one `chatter_left`; a rejected
        one only emits `action_rejected` and never blocks the agent's action. Only in free roam.
        A quick reply (open or private) to a known living player who is no longer in the room still
        reaches them; an open one is also heard by whoever is still here. Anyone else not here
        (or an unknown name) is refused, never downgraded to open speech."""
        call, alias = self._unalias(ctx, ActionCall(type="say", args=say.model_dump()))
        parsed = SayCall.model_validate(call.args)
        reach = (quick and parsed.to is not None and not parsed.to.endswith(ABSENT)
                 and parsed.to in ctx.state.agents and ctx.state.agents[parsed.to].alive
                 and ctx.state.agents[parsed.to].room != ctx.me.room)
        if reach and social.in_the_dark(ctx.state, ctx.agent_id):  # no naming anyone in the dark
            parsed, reach = parsed.model_copy(update={"to": None}), False
        if ctx.state.phase not in self.actions["say"].phases:
            reason = f"say is not allowed in phase {ctx.state.phase.value}"
        else:
            reason = social.check_say(ctx, parsed, reach)
        if reason is None and ctx.me.chatter_left <= 0:
            reason = "no free messages left"
        if reason is not None:
            return [ctx.event("action_rejected", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                              payload={"action": "say", "reason": self._hide(reason, alias)})]
        said = social.say_events(ctx, parsed, quick=quick, reach=reach)
        if alias:
            said = self._mark_alias(said, ctx.agent_id, alias)
        return [ctx.event("chatter_spent", payload={"who": ctx.agent_id}), *said]

    # -- quick replies --
    def quick_reply_asks(self, state: GameState, tick_events: Sequence[NewEvent]) -> list[str]:
        """Who may answer right away after a free-roam tick resolved (`tick_events` are its
        events, `state` the state after it): each player spoken to directly this tick (a said
        event that is not itself a quick reply, `to` them), alive, not hiding, with a free message
        left, once each, in the seeded tick order. A quick reply never earns one. [] when
        `rules.quick_replies` is off or the match left free roam."""
        if (not self.cfg.rules.quick_replies or state.phase != Phase.FREE_ROAM
                or state.outcome is not None):
            return []
        spoken_to = {e.payload["to"] for e in tick_events
                     if e.type == "said" and e.actor is not None and not e.payload.get("quick")
                     and e.payload.get("to") is not None}
        return [a for a in self.tick_order(state) if a in spoken_to
                and not state.agents[a].hidden and state.agents[a].chatter_left > 0]

    def apply_quick_reply(self, state: GameState, agent: str,
                          say: SayCall) -> tuple[list[NewEvent], GameState]:
        """Apply one quick reply to a deep copy of `state` (the state after the tick just
        resolved): the same checks and the same pool as a free message, `quick: true`, events
        stamped with that tick (`state.tick - 1`). A `to` who is in another room still gets the
        reply (an open one is also heard here). A rejected reply emits `action_rejected` only."""
        work = state.model_copy(deep=True)
        if agent not in work.agents or not work.agents[agent].alive:
            return [], work
        tick = work.tick - 1
        events = [e.model_copy(update={"tick": tick})
                  for e in self._free_message(self._ctx(work, agent), say, quick=True)]
        for ne in events:
            apply(work, Event(seq=0, **ne.model_dump()))
        return events, work

    def apply_free(self, state: GameState, agent: str,
                   call: ActionCall) -> tuple[list[NewEvent], GameState]:
        """Resolve one free action now, on a deep copy of `state` (the caller's state is never
        mutated): validated like a tick's call, events stamped with the current tick, plus a
        world-only `free_action_used`. A non-free or invalid call emits `action_rejected` only."""
        work = state.model_copy(deep=True)
        ctx = self._ctx(work, agent)
        if agent not in work.agents:
            return [], work
        if not self.is_free(call):
            events = [ctx.event("action_rejected", actor=agent, visible_to=(agent,),
                                payload={"action": call.type,
                                         "reason": f"{call.type} is not a free action"})]
        else:
            events = self._start(ctx, call)
            if not any(e.type == "action_rejected" and e.actor == agent for e in events):
                events.append(ctx.event("free_action_used", actor=agent,
                                        payload={"action": call.type}))
        for ne in events:
            apply(work, Event(seq=0, **ne.model_dump()))
        return events, work

    def resolve_tick(self, state: GameState, calls: dict[str, ActionCall],
                     says: dict[str, SayCall] | None = None,
                     extra_calls: dict[str, ActionCall] | None = None
                     ) -> tuple[list[NewEvent], GameState]:
        """One whole tick: `first_pass` then `finish_tick` (no state in between is exposed)."""
        first = self.first_pass(state, calls, says)
        rest, work = self.finish_tick(first.state, first, extra_calls)
        return first.events + rest, work

    def first_pass(self, state: GameState, calls: dict[str, ActionCall],
                   says: dict[str, SayCall] | None = None) -> "TickPass":
        """The first part of a tick, on a deep copy of `state`: free messages, then every
        agent's call or running intent by bucket. No hooks, no `tick_ended`: finish the tick with
        `finish_tick` (second actions are chosen on the intermediate state in between)."""
        work = state.model_copy(deep=True)
        tick_order = self.tick_order(work)
        events: list[NewEvent] = []
        emit = self._emitter(work, events)

        # free messages first, in tick order: everyone in the room at tick start hears them
        for agent_id in tick_order:
            if agent_id in (says or {}) and work.agents[agent_id].alive:
                emit(self._free_message(self._ctx(work, agent_id, tick_order, events), says[agent_id]))

        # Each job: (bucket, position in tick_order, agent). New calls replace intents.
        jobs = []
        for i, agent_id in enumerate(tick_order):
            if agent_id in calls:
                spec = self.actions.get(calls[agent_id].type)
            elif work.agents[agent_id].intent is not None:
                spec = self.actions.get(work.agents[agent_id].intent.action)
            else:
                continue
            jobs.append((spec.bucket if spec else PASSIVE, i, agent_id))

        for _, _, agent_id in sorted(jobs):
            if not work.agents[agent_id].alive:
                continue  # died earlier this tick: queued action dropped
            ctx = self._ctx(work, agent_id, tick_order, events)
            if agent_id in calls and ctx.me.hidden:
                # a hidden agent's call is rejected; its hide keeps running
                emit(self._start(ctx, calls[agent_id]))
                emit(self.actions[ctx.me.intent.action].step(ctx, ctx.me.intent))
            elif agent_id in calls:
                self._replace(ctx, calls[agent_id], emit)
            elif (intent := work.agents[agent_id].intent) is not None:
                spec = self.actions[intent.action]
                if work.phase not in spec.phases:
                    emit([spec.failed(ctx, "phase")])
                else:
                    emit(spec.step(ctx, intent))
        return TickPass(events=events, state=work, tick_order=tick_order)

    def second_action_asks(self, state: GameState, first: "TickPass") -> list[str]:
        """Who takes a second action now (after `first`): alive agents with `extra_action`, in
        the tick order."""
        return [a for a in first.tick_order
                if state.agents[a].alive and not state.agents[a].hidden
                and extra_action(state, a)]

    def finish_tick(self, state: GameState, first: "TickPass",
                    extra_calls: dict[str, ActionCall] | None = None
                    ) -> tuple[list[NewEvent], GameState]:
        """The rest of the tick begun by `first`, on a deep copy of `state` (the intermediate
        state, possibly with decisions or free uses applied since): second actions
        (`extra_calls`) in tick order with the usual checks, then the end-of-tick hooks and
        `tick_ended`. Returns only the new events; hooks also see `first.events`."""
        work = state.model_copy(deep=True)
        tick_rng = self._tick_rng(work)
        tick_order = first.tick_order
        events: list[NewEvent] = list(first.events)  # the tick's events so far, for contexts
        new: list[NewEvent] = []
        emit = self._emitter(work, events, new)

        # second actions (an overclock), after every first-pass bucket, in tick order
        for agent_id in tick_order:
            if agent_id not in (extra_calls or {}) or not work.agents[agent_id].alive:
                continue
            ctx = self._ctx(work, agent_id, tick_order, events)
            if not extra_action(work, agent_id):
                emit([ctx.event("action_rejected", actor=agent_id, visible_to=(agent_id,),
                                payload={"action": extra_calls[agent_id].type,
                                         "reason": "no second action this tick"})])
            elif ctx.me.hidden:
                emit(self._start(ctx, extra_calls[agent_id]))  # rejected; the hide keeps running
            else:
                self._replace(ctx, extra_calls[agent_id], emit)

        for hook in sorted(base.TICK_HOOKS, key=lambda h: (h.order, h.name)):
            hctx = TickContext(state=work, map=self.map, rules=self.cfg.rules,
                               rng=tick_rng.child(f"hook:{hook.name}"), tick_order=tick_order,
                               tick_events=events, mode=self.cfg.mode, match_rng=self.rng)
            emit(hook.fn(hctx))
        emit([TickContext(state=work, map=self.map, rules=self.cfg.rules, rng=tick_rng,
                          tick_order=tick_order, mode=self.cfg.mode,
                          match_rng=self.rng).event("tick_ended")])
        return new, work

    @staticmethod
    def _emitter(work: GameState, *sinks: list[NewEvent]):
        """`emit(new)`: apply each event to `work` and append it to every sink."""
        def emit(new: list[NewEvent]) -> None:
            for ne in new:
                apply(work, Event(seq=0, **ne.model_dump()))
                for sink in sinks:
                    sink.append(ne)
        return emit

    def _replace(self, ctx: ActionContext, call: ActionCall, emit) -> None:
        """A new call: any running intent is cleared (`replaced`, emitted first), then the call
        starts."""
        if (old := ctx.me.intent) is not None:
            emit([ctx.event("intent_cleared", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                            payload={"action": old.action, "reason": "replaced"})])
        emit(self._start(ctx, call))

    def _start(self, ctx: ActionContext, call: ActionCall) -> list[NewEvent]:
        call, alias = self._unalias(ctx, call)
        reason, args = self._check(ctx, call)
        if reason is not None:
            return [ctx.event("action_rejected", actor=ctx.agent_id, visible_to=(ctx.agent_id,),
                              payload={"action": call.type, "reason": self._hide(reason, alias)})]
        events = self.actions[call.type].start(ctx, args)
        return self._mark_alias(events, ctx.agent_id, alias) if alias else events
