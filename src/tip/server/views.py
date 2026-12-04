"""Read-only view models for the browser: one picture of a match at any point in time, and the
history list summary. Built from the existing folds and `build_observation`; no reducers here."""
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from tip.agents.prompt.render import EventRenderer, default_renderer
from tip.agents.prompt.template import load_yaml_text, nanobots_lines, prompt_store
from tip.core.config import MatchConfig
from tip.core.events import Event
from tip.core.state import GameState, display_name
from tip.rules.actions.bodies import fake_bodies_in
from tip.rules.base import CLOAKED, in_the_dark
from tip.perception.observe import ObservedEvent, build_observation, shown_payload
from tip.world.map import ShipMap


def _vent_pairs(game_map: ShipMap) -> list[list[str]]:
    pairs = {tuple(sorted((a, b))) for a in game_map.rooms for b in game_map.vent_links(a)}
    return [list(p) for p in sorted(pairs)]


def _meeting(state: GameState, rounds: int | None = None) -> dict | None:
    """The meeting for the live view: the 0-based `round` counter, the `rounds` of discussion the
    match has and the `phase` (meeting or voting); the page turns them into "Round 2 of 3"."""
    m = state.meeting
    if m is None:
        return None
    speaking = m.pending_reply or (m.rotation[m.cursor] if m.cursor < len(m.rotation) else None)
    return {"caller": m.caller, "round": m.round, "rounds": rounds, "phase": state.phase.value,
            "speaking": speaking}


def _character(state: GameState, agent: str) -> dict | None:
    """The agent's backstory/secret with its keywords (`words`), None when it has neither."""
    character, words = state.characters.get(agent), state.character_words.get(agent)
    if not words:
        return character
    return {**(character or {}), "words": dict(words)}


def _world_players(state: GameState) -> list[dict]:
    return [{"color": a.id, "name": display_name(state, a.id), "room": a.room, "alive": a.alive,
             "role": a.role, "character": _character(state, a.id)}
            for a in state.agents.values()]


def _seat_view(state: GameState, events: Sequence[Event], agent: str,
               rules=None) -> tuple[list, list, dict | None, bool, dict]:
    """(players, bodies, task_bar, knows_vents, talk) as `agent` knows them. `talk`: the chat
    box fields: the free messages left and the pool, the ticks to the next one, who can be
    spoken to here (`say_targets`, none in the dark) and whether it is `dark`."""
    me = state.agents[agent]
    if not me.role:  # mid-setup (roles not dealt yet): the seat knows only itself
        return [{"color": a.id, "name": display_name(state, a.id),
                 "room": a.room if a.id == agent else None,
                 "alive": a.alive if a.id == agent else None, "role": None}
                for a in state.agents.values()], [], None, False, {}
    obs = build_observation(
        state, events, agent, refill_ticks=rules.chatter_refill_ticks if rules else None,
        chatter_pool=rules.chatter_pool if rules else None,
        meeting_rounds=rules.meeting_rounds if rules else None)
    partners = set(obs.self_view.partners)
    here = set(obs.self_view.here)  # colors; "someone" (lights out) matches nobody
    known_dead = set(state.seen_bodies.get(agent, []))
    known_dead |= {e.payload["who"] for e in events
                   if e.type == "ejected" and (e.public or agent in e.visible_to)}
    # a death the game confirmed to everyone (last words broadcast): dead on the map, as in the
    # AI prompt's roster (`known_out`), but the body's room is not told
    confirmed = {e.payload["who"] for e in events
                 if e.type == "last_words_played" and e.payload.get("confirmed")
                 and (e.public or agent in e.visible_to)}
    players = []
    for a in state.agents.values():
        if a.id == agent:
            players.append({"color": a.id, "name": display_name(state, a.id), "room": me.room,
                            "alive": me.alive, "role": me.role})
            continue
        dead = a.id in known_dead or a.id in confirmed
        players.append({
            "color": a.id, "name": display_name(state, a.id),
            "room": me.room if a.id in here else None,
            "alive": False if dead else (True if a.id in here else None),
            "role": a.role if a.id in partners else None})
    # a fake body (Play Dead) is drawn like a real one, in the same order and format
    lying = [{"color": v, "room": r} for r in sorted({a.room for a in state.agents.values()})
             for v in fake_bodies_in(state, r)]
    bodies = sorted(([{"color": b.victim, "room": b.room} for b in state.bodies.values()] + lying),
                    key=lambda b: (b["color"], b["room"]))
    bodies = [b for b in bodies if b["color"] in known_dead or (me.alive and b["room"] == me.room)]
    bar = None
    for e in events:
        if e.type == "task_bar" and e.public:
            bar = {"done": min(e.payload["done"], e.payload["total"]), "total": e.payload["total"]}
    dark = in_the_dark(state, agent)
    talk = {"chatter_left": obs.self_view.chatter_left, "chatter_pool": obs.self_view.chatter_pool,
            "chatter_next": obs.self_view.chatter_next, "dark": dark,
            "doing": obs.self_view.intent.action if obs.self_view.intent else None,
            "say_targets": [] if dark else list(obs.self_view.here)}
    return players, bodies, bar, obs.self_view.kill_ready_in is not None, talk


def state_view(state: GameState, cfg: MatchConfig, game_map: ShipMap, *, agent: str | None,
               events: Sequence[Event], seq: int, spectator: bool = False) -> dict:
    """The match as of `seq`. `state` is the fold of events up to `seq` and `events` the log up
    to `seq`. With `agent`, only what that seat knows; without, the whole truth. `spectator`
    (no `agent`): the whole truth except the roles, which show only once the match is over
    (the game reveals them then), and never the characters (backstory, secret). A seat sees
    only its own character."""
    events = [e for e in events if e.seq <= seq]
    talk: dict = {}
    if agent is None:
        players, vents_known = _world_players(state), True
        if spectator:  # never a character; roles only once the match is over
            hide = state.outcome is None
            players = [{k: v for k, v in p.items() if k != "character"}
                       | ({"role": None} if hide else {}) for p in players]
        bodies = [{"color": b.victim, "room": b.room} for b in state.bodies.values()]
        bar = {"done": min(state.task_done, state.task_total), "total": state.task_total}
        sabotage = [_sabotage(s) for s in state.sabotages.values()]
    else:
        if agent not in state.agents:
            raise ValueError(f"no such seat {agent!r} at seq {seq}")
        players, bodies, bar, vents_known, talk = _seat_view(state, events, agent, cfg.rules)
        sabotage = ([_sabotage(s) for s in state.sabotages.values()] if vents_known
                    else _heard_sabotage(events, agent))
        me = state.agents[agent]
        if me.role and not me.alive and state.outcome is None:
            # Out of the game (killed or ejected; not playing dead, who is alive): a dead seat is
            # never asked to act again (schedule.should_decide), so it can watch the whole map:
            # every room, body and sabotage. Roles stay hidden until the match is over, as for a
            # spectator, except the ones the seat already knew (its own, an impostor's partners).
            known_roles = {p["color"]: p["role"] for p in players}
            players = [{k: v for k, v in p.items() if k != "character"}
                       | {"role": known_roles.get(p["color"])} for p in _world_players(state)]
            bodies = [{"color": b.victim, "room": b.room} for b in state.bodies.values()]
            sabotage = [_sabotage(s) for s in state.sabotages.values()]
            talk = {**talk, "ghost": True}
        players = [{**p, "character": _character(state, agent) if p["color"] == agent else None}
                   for p in players]
    layout = game_map.layout or {}
    outcome = state.outcome
    return {
        "seq": seq, "tick": state.tick, "phase": state.phase.value,
        "rooms": [{"name": r, "x": layout[r].x if r in layout else None,
                   "y": layout[r].y if r in layout else None} for r in game_map.rooms],
        "corridors": [list(c) for c in game_map.corridors],
        "vents": _vent_pairs(game_map) if vents_known else [],
        "cameras": [list(c) for c in game_map.cameras],
        "players": players, "bodies": bodies, "sabotage": sabotage, "task_bar": bar,
        "meeting": _meeting(state, cfg.rules.meeting_rounds),
        "winner": outcome.winner if outcome else None,
        "reason": outcome.reason if outcome else None,
        **talk,
    }


def power_cards(state: GameState, agent: str, data_dir: Path) -> dict:
    """What a seat's own screen shows of its powers: `powers` (each held, unused power with the
    `how` text of powers.yaml) and `nanobots_in_you` (one line, from the `nanobots_inside` text,
    for each running injection in this seat, naming the holder as the seat saw them)."""
    try:
        texts = load_yaml_text("powers.yaml", prompt_store(data_dir).snapshot().get("powers.yaml", ""))
    except ValueError:
        texts = {}
    obs = build_observation(state, [], agent)
    cloaked = default_renderer(data_dir).templates.get("_cloaked", CLOAKED)

    def who(a: str) -> str:
        return cloaked if a == CLOAKED else display_name(state, a)

    return {"powers": [{"power": p, "how": str(texts.get(f"{p}_how", "")).strip()}
                       for p in obs.self_view.powers],
            "nanobots_in_you": nanobots_lines(texts, obs.self_view.nanobots_in_you, who)}


def _heard_sabotage(events: Sequence[Event], agent: str) -> list[dict]:
    """The sabotages a seat without the inside view knows are on: each alarm it heard, until
    it heard the fix or the end (a meeting ends them all). It knows no deadline or fixes."""
    active: dict[str, dict] = {}
    for e in events:
        if not (e.public or agent in e.visible_to):
            continue
        if e.type == "alarm":
            kind = e.payload.get("kind")
            active[kind] = {"name": kind, "deadline_tick": None, "fixed_stations": []}
        elif e.type in ("sabotage_fixed", "sabotage_expired"):
            active.pop(e.payload.get("kind"), None)
        elif e.type == "meeting_started":
            active.clear()
    return list(active.values())


def _sabotage(s) -> dict:
    return {"name": s.name, "deadline_tick": s.deadline_tick,
            "fixed_stations": list(s.fixed_stations)}


def created_from_id(match_id: str) -> str | None:
    try:
        return datetime.strptime(match_id[:15], "%Y%m%d-%H%M%S").isoformat()
    except ValueError:
        return None


SETUP_FILE = "setup_name.txt"  # in the match folder; kept out of the config (and its hash)


def read_setup_name(folder: Path) -> str | None:
    """The name of the setup the match was started from, or None (not recorded)."""
    try:
        name = (Path(folder) / SETUP_FILE).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return name or None


def history_extras(match_id: str, cfg: MatchConfig, state: GameState,
                   setup: str | None = None) -> dict:
    """The history-list fields for a match (`setup`: None when not recorded)."""
    outcome = state.outcome
    return {"created": created_from_id(match_id), "setup": setup, "seed": cfg.seed,
            "ticks": state.tick, "winner": outcome.winner if outcome else None}


def spectator_events(events: Sequence[Event]) -> list[Event]:
    """What a spectator watching the replay as a mystery may see: the public events, plus each
    `killed` event cut down to {victim, room} (no killer), so a replay can mark the kills."""
    out = []
    for e in events:
        if e.public:
            out.append(e)
        elif e.type == "killed":
            out.append(e.model_copy(update={
                "actor": None, "visible_to": (),
                "payload": {"victim": e.payload.get("victim"), "room": e.payload.get("room")}}))
    return out


def character_log(events: Sequence[Event], agent: str, texter: "EventTexts",
                  upto: int | None = None) -> list[dict]:
    """One character's own log for the replay: every event that character could see, each with
    the line as they read it, plus a line for a kill they made or suffered (the `killed` event is
    world-only, so no seat is shown it while playing). `events` is the whole log in order."""
    out = []
    for e in events:
        if upto is not None and e.seq > upto:
            break
        texter.learn(e)
        text = None
        if e.type == "killed" and agent in (e.payload.get("victim"), e.payload.get("killer")):
            p = e.payload
            how = " with nanobots" if p.get("cause") == "nanobots" else ""
            text = (f"You were killed{how} by {texter.name(p['killer'])} in {p['room']}."
                    if p["victim"] == agent else
                    f"You killed {texter.name(p['victim'])}{how} in {p['room']}.")
            text = f"[tick {e.tick}] {text}"
        elif e.public or agent in e.visible_to:
            text = texter.seat_text(e, agent)
        else:
            continue
        out.append({**e.model_dump(mode="json"), "text": text})
    return out


def handovers(events: Sequence[Event]) -> dict[str, dict]:
    """color -> the last `seat_handover` of that seat: {adapter, endpoint, personality}."""
    return {e.payload["color"]: {k: e.payload.get(k) for k in ("adapter", "endpoint", "personality")}
            for e in events if e.type == "seat_handover"}


def seat_handover_fields(color: str, started: MatchConfig, handed: dict[str, dict]) -> dict:
    """`handed_to` (None, or who took the seat over mid-match) and, when handed, `started_as`
    (the seat's player type in the match's original config)."""
    to = handed.get(color)
    if to is None:
        return {"handed_to": None}
    first = next((s.adapter for s in started.seats if s.color == color), None)
    return {"handed_to": to, "started_as": first}


def history_seats(cfg: MatchConfig, state: GameState, events: Sequence[Event] = ()) -> list[dict]:
    handed = handovers(events)
    return [{"color": s.color, "name": state.names.get(s.color), "adapter": s.adapter,
             **seat_handover_fields(s.color, cfg, handed)} for s in cfg.seats]


# Private power events the full (world) view shows too, each from its recipient's side
POWER_NOTICES = frozenset({
    "power_granted", "nanobots_injected", "nanobots_armed", "nanobots_expired", "bug_planted",
    "bug_report", "camera_hack_started", "camera_hack_feed", "cloaked", "cloak_ended",
    "last_words_recorded", "shield_blocked", "kill_failed", "overclocked", "dossier_result",
    "omniscient_window_opened", "omniscient_view", "proof_requested", "presence_record",
    "echo_planted", "echo_heard", "proof_shown", "play_dead_started", "play_dead_ended", "seen_getting_up",
    "teleported"})
_TICK_LEAD = re.compile(r"^(\[tick \d+\]\s*)(.*)$", re.DOTALL)


class EventTexts:
    """The line of each event. `text`: the spectator line as the CLI's watch feed prints it
    (public events only), and with `world=True` also the private power events of `POWER_NOTICES`,
    each from its recipient's side and prefixed with them ("To Blaze: You found ..."); `seat_text`:
    the line for any event a seat can see, as that seat reads it (`you`). Feed every event in log
    order (it learns the public names as players choose them). None for an event with no line
    (hidden, or it renders empty). Reads events only."""

    def __init__(self, templates: dict[str, str]):
        self._renderer = EventRenderer(templates)

    def _render(self, event: Event, viewer: str, payload: dict) -> str | None:
        try:
            line = self._renderer.render(ObservedEvent(
                seq=event.seq, tick=event.tick, phase=event.phase, type=event.type,
                actor=event.actor, payload=payload), viewer)
        except Exception:  # noqa: BLE001  (a bad template must not break the feed)
            return None
        return line or None

    def learn(self, event: Event) -> None:
        if event.type == "agent_named":
            self._renderer.names[event.payload["agent"]] = event.payload["name"]

    def text(self, event: Event, world: bool = False) -> str | None:
        self.learn(event)
        if event.public:
            return self._render(event, "spectator", dict(event.payload))
        if not (world and event.type in POWER_NOTICES and event.visible_to):
            return None
        who = event.visible_to[0]
        line = self._render(event, who, shown_payload(event.payload, who))
        if line is None:
            return None
        lead, rest = (m.groups() if (m := _TICK_LEAD.match(line)) else ("", line))
        return f"{lead}To {self._renderer.names.get(who, who)}: {rest}"

    def name(self, who: str) -> str:
        return self._renderer.names.get(who, who)

    def seat_text(self, event: Event, viewer: str) -> str | None:
        self.learn(event)
        return self._render(event, viewer, shown_payload(event.payload, viewer))

    def with_text(self, event: Event, world: bool = False) -> dict:
        return {**event.model_dump(mode="json"), "text": self.text(event, world)}
