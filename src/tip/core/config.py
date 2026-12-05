"""Match configuration: models plus layered loading (defaults, preset, mode, match file, overrides)."""
import re
import secrets
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from tip.core.stores import load_endpoint, preset_store, resolve_setup_path

SALIENCE_REASONS = [
    "no_intent", "intent_failed", "saw_body", "witnessed_kill", "room_change_observed",
    "alarm", "addressed", "buddy_proposal", "wants_to_talk", "kill_opportunity", "max_idle",
    "nanobots_injected", "nanobots_armed", "shield_blocked", "kill_failed",
]


def _f(default, title, description, **kw):
    """Field with the plain-language title and description the web UI shows."""
    return Field(default, title=title, description=description, **kw)


class RulesConfig(BaseModel, extra="forbid"):
    tasks_per_crew: int = _f(4, "Tasks per crewmate", "How many tasks each crewmate is given.")
    kill_cooldown: int = _f(8, "Kill wait", "How many ticks an impostor must wait between kills "
                                           "(and after a meeting ends).")
    meeting_rounds: int = _f(3, "Meeting rounds", "How many times each player may speak in one "
                                                  "emergency meeting.")
    reveal_role_on_eject: bool = _f(False, "Reveal role when ejected",
                                    "Whether everyone learns the role of a player who is voted out.")
    fair_rotation: bool = _f(True, "Fair impostor turns", "Gives players who have not been an "
                             "impostor in recent games a better chance to be one in this game. "
                             "You always play as the same player, whatever your color.")
    reactor_countdown: int = _f(12, "Reactor countdown", "How many ticks the crew has to fix a "
                                "reactor meltdown before the impostors win.")
    oxygen_countdown: int = _f(12, "Oxygen countdown", "How many ticks the crew has to fix an "
                               "oxygen failure before the impostors win.")
    sabotage_cooldown: int = _f(10, "Sabotage wait", "How many ticks an impostor must wait "
                                "before starting another sabotage.")
    doors_lock_ticks: int = _f(3, "Door lock time", "How many ticks a sabotaged room's doors stay "
                               "locked.")
    max_idle_ticks: int = _f(5, "Longest quiet spell", "How many ticks a player may go without "
                             "being asked for a decision before they are asked anyway.")
    emergency_meetings_per_agent: int = _f(1, "Emergency meetings each",
                                           "How many emergency meetings each player may call.")
    visual_tasks_prove_innocence: bool = _f(True, "Visual tasks prove innocence",
                                            "Whether doing a visual task in view of others shows "
                                            "that the player is a crewmate.")
    body_drag: bool = _f(True, "Body dragging", "Whether impostors may drag a body to another room.")
    hide_human: bool = _f(True, "Hide who is human", "Whether the game text keeps secret which "
                          "seats are people and which are AI or bots.")
    message_budget: int = _f(3, "Messages per meeting", "How many messages a player may send in "
                             "one meeting, before their own talkativeness setting is applied.")
    hand_raise_limit: int = _f(2, "Hand raises", "How many times a player may raise a hand to "
                               "speak again in one meeting.")
    reply_cap: int = _f(1, "Replies per player", "How many times a player may be called on to "
                        "reply to a message in one meeting.")
    talk_cap_per_target: int = _f(2, "Talks per person", "How many times one player may talk to, "
                                  "or make a proposal to, the same other player.")
    chatter_pool: int = _f(3, "Free messages", "How many free messages a player can save up. A "
                           "free message goes out with the player's action and does not use it.",
                           ge=0)
    chatter_refill_ticks: int = _f(2, "Free message refill", "How many ticks it takes to get one "
                                   "free message back.", ge=1)
    quick_replies: bool = _f(True, "Quick replies", "Whether a player spoken to directly may "
                             "answer right away, before the next tick.")
    access_log_window: int = _f(10, "Access log reach", "How many ticks back the door access "
                                "log looks.")
    access_log_reliability: float = _f(0.8, "Access log accuracy", "The chance that each entry "
                                       "in the door access log is kept (1 means a perfect log).",
                                       ge=0, le=1)
    max_intent_ticks: int = _f(5, "Longest plan", "The most ticks a player may commit to when "
                               "they choose to wait, hide, follow someone or similar.", ge=1)
    max_ticks: int = _f(400, "Match length limit", "How many ticks the match may last before it "
                        "ends without a winner.", ge=1)
    stall_ticks: int = _f(15, "Stall limit", "If nobody does anything for this many ticks in a "
                          "row, the ship's computer calls a meeting; if it happens again with "
                          "nothing done in between, the match ends without a winner. 0 turns it "
                          "off.", ge=0)
    max_concurrent_decisions: int = _f(1, "Decisions at once", "How many players are asked for "
                                       "a decision at the same time.", ge=1)
    salience: list[str] = _f(list(SALIENCE_REASONS), "Wake-up reasons", "The kinds of events "
                             "that make a player stop and decide what to do next.")
    # Objective names (WILDCARD_OBJECTIVES registry) each wildcard draws from, seeded.
    wildcard_objectives: list[str] = _f(["eject_target"], "Wildcard goals", "The secret goals a "
                                        "wildcard player may be given, one chosen at random.")
    # After setup each agent picks a public name (one `name` decision each, in seat order).
    self_naming: bool = _f(True, "Players pick names", "Whether each player chooses their own "
                           "public name before the match starts.")
    # Backstories ride on the naming round (they need `self_naming`); flavor only.
    backstories: bool = _f(True, "Players invent characters", "Before the game, each player "
                           "writes a short backstory for their character and plays it for the "
                           "whole game. Flavor only: it changes nothing in the rules.")
    character_words: bool = _f(True, "Character keywords", "Gives each player random keywords "
                               "(where they come from, how they act, what they want and fear, "
                               "and sometimes something unusual) to build their name and "
                               "character from. Needs \"Players invent characters\". Keywords "
                               "are private and change nothing in the rules.")
    curveball_chance: int = _f(35, "Curveball chance (%)", "The chance that a player also gets "
                               "one unusual, extreme or funny trait among their keywords. 0 "
                               "turns it off.", ge=0, le=100)
    introductions: bool = _f(True, "Players introduce themselves", "Before play starts, each "
                             "player introduces their character to everyone, one at a time.")
    final_words: bool = _f(True, "Final words", "After the match ends, every player, eliminated "
                           "ones included, says one last in-character message to the crew. One "
                           "extra model call per AI player.")
    # Words a public name may not contain (whole word, any case, also with a plural "s"), besides
    # every role name and the vote skip words (checked the same way).
    reserved_names: list[str] = _f(["skip", "you", "nobody", "everyone", "system", "narrator",
                                    "host", "crewmate", "someone", "anyone", "imposter"],
                                   "Banned names", "Words a player may not use in their public "
                                   "name (role names and vote-skip words are banned too).")
    # Secret powers (the powers themselves are plug-ins; these are their settings).
    powers: bool = _f(True, "Secret powers", "Finishing real task work can sometimes give a "
                      "player a one-use secret power. Players are not told in advance.")
    power_chance: int = _f(30, "Power chance (%)", "The chance that finishing a whole real task "
                           "gives a power.", ge=0, le=100)
    powers_per_game: int = _f(2, "Powers per match", "The most powers handed out in one match.",
                              ge=0)
    powers_per_player: int = _f(1, "Powers per player", "The most powers one player can get.",
                                ge=0)
    power_deck: list[str] = _f(["tracking_bug", "camera_hack", "cloak", "nanobots", "last_words",
                                "shield_pulse", "overclock", "dossier", "omniscient_window",
                                "proof_of_presence", "echo_recorder", "play_dead", "dead_switch",
                                "double_vote", "emergency_veto", "meeting_device", "teleporter",
                                "skip_meeting", "anonymous_announcement", "distraction"],
                               "Powers in play", "Which powers can be handed out.")
    bug_ticks: int = _f(5, "Tracking bug lasts (ticks)", "How many ticks a planted tracking bug "
                        "keeps reporting where its target is and what they are doing.", ge=1)
    camera_hack_ticks: int = _f(2, "Camera hack lasts (ticks)", "How many ticks a camera hack "
                                "shows every room and every kill.", ge=1)
    cloak_ticks: int = _f(3, "Cloak lasts (ticks)", "How many ticks the cloak hides you after "
                          "you put it on.", ge=1)
    nanobot_delay: int = _f(3, "Nanobots wait (ticks)", "How many ticks after injecting before "
                            "the nanobots can be set off. The target has this time to react.",
                            ge=0)
    nanobot_window: int = _f(3, "Nanobots window (ticks)", "After the wait, how many ticks the "
                             "holder can set them off. Then the nanobots die.", ge=1)
    echo_ticks: int = _f(5, "Echo recorder lasts (ticks)", "How many ticks a planted echo "
                         "recorder keeps passing on everything said in its room.", ge=1)
    play_dead_ticks: int = _f(5, "Longest play dead (ticks)", "The most ticks a player can lie "
                              "still, looking like a body.", ge=1)
    dead_switch_sabotage: str = _f("lights", "Dead switch sabotage", "The sabotage a dead switch "
                                   "starts at once when its holder is killed.")
    last_words_cooldown: int = _f(5, "Last words update wait (ticks)", "How many ticks a "
                                  "last-words recorder must wait after a message is recorded "
                                  "before the message can be replaced.", ge=0)
    meeting_device_cooldown: int = _f(5, "Meeting device wait (ticks)", "How many ticks a portable "
                                      "meeting device must rest after it called a meeting before "
                                      "it can be used again.", ge=0)
    teleporter_uses: int = _f(2, "Teleporter uses", "How many times a portable teleporter can be "
                              "used before it is spent.", ge=1)
    announce_uses: int = _f(2, "Anonymous announcements", "How many anonymous announcements the "
                            "holder of that power can send before it is spent.", ge=1)
    distraction_uses: int = _f(1, "Distractions", "How many fake emergency alerts the holder of "
                               "the distraction power can play before it is spent.", ge=1)
    fake_task_time: int = _f(50, "Fake task time (%)", "How long a fake task takes, as a share "
                             "of the real task's time.", ge=0, le=100)
    fake_notice_chance: int = _f(10, "Chance to spot fake work (%)", "Each tick, the chance that "
                                 "each other player in the room notices that someone's work is "
                                 "fake.", ge=0, le=100)
    impostor_real_tasks: bool = _f(True, "Impostors can do real work", "Impostors may do their "
                                   "tasks for real: it takes the full time and helps the crew's "
                                   "task bar, but it can earn a power.")


KEY_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")  # the name of a saved key / env var


class EndpointConfig(BaseModel, extra="forbid"):
    adapter: str = _f("openai_compat", "Connection type", "How the game talks to this model: "
                      "through a web server, or by running a program on this computer.")
    base_url: str | None = _f(None, "Server address", "The web address of the model server.")
    model: str | None = _f(None, "Model name", "The name of the model to ask on that server. "
                           "For Claude, for example claude-haiku-5-5 (cheapest) or "
                           "claude-sonnet-5-5; leave empty to use your Claude Code default.")
    # name of an env var; the key itself is never stored
    api_key_env: str | None = _f(None, "API key name", "The name of the saved key to use; the "
                                 "key itself is never stored in the setup.")
    temperature: float = _f(0.7, "Creativity", "How varied the model's answers are; higher "
                            "means more random.")
    max_tokens: int = _f(800, "Longest answer", "The most text (in tokens) the model may write in "
                         "one answer.", ge=1)
    # None = no limit
    timeout_s: float | None = _f(120, "Time limit", "How many seconds to wait for an answer "
                                 "before giving up; empty means wait forever.", gt=0)
    json_mode: bool = _f(True, "Ask for structured answers", "Whether to ask the server to reply "
                         "in a strict machine-readable format.")
    concurrency: int = _f(1, "Requests at once", "How many requests may be sent to this server at "
                          "the same time.", ge=1)
    extra_body: dict = _f({}, "Extra settings", "Extra settings sent with every request, for "
                          "options specific to your server.")
    # cli_subprocess
    command: list[str] | None = _f(None, "Program to run", "The program and its options, for "
                                   "connections that run a program on this computer.")
    output: Literal["claude_json", "text"] = _f("claude_json", "Program output format", "How to "
                                                "read the program's reply: as structured data or "
                                                "as plain text.")
    session: bool = _f(False, "Keep one conversation per player", "For Claude Code: each player "
                       "keeps one ongoing conversation and is sent only what is new, which costs "
                       "much less. Turn off to start fresh every turn.")
    session_max_tokens: int = _f(60000, "Conversation size limit", "When a player's conversation "
                                 "grows past this many tokens, it starts over with a fresh "
                                 "briefing.", ge=1000)

    @field_validator("api_key_env")
    @classmethod
    def _key_name(cls, v: str | None) -> str | None:
        if v is not None and not KEY_NAME_RE.fullmatch(v):
            raise ValueError("This is the key's name, like OPENAI_API_KEY. Paste the key itself "
                             "in Settings → API keys.")
        return v


class MemoryConfig(BaseModel, extra="forbid"):
    strategy: str = _f("full_then_summarize", "Memory style", "How a player remembers the match: "
                       "everything at first, then a short summary once it gets long.")
    budget_tokens: int = _f(24000, "Memory size", "How much text (in tokens) a player remembers "
                            "before older events are summarized.", ge=1)
    # an endpoint name or "self"
    summarizer: str = _f("local", "Summary writer", "Which model writes the summaries: the name "
                         "of a saved server, or \"self\" for the player's own.")


class PromptConfig(BaseModel, extra="forbid"):
    template: str = _f("default", "Prompt style", "Which set of instruction texts is used to "
                       "brief the AI players.")


class SeatConfig(BaseModel):
    color: str = _f(..., "Color", "The seat's color, which is also how the player is named.")
    adapter: str = _f("random", "Player type", "Who plays this seat: a person, an AI, or a bot.")
    # store name, or an inline personality dict
    personality: str | dict | None = _f(None, "Personality", "The name of a personality that "
                                        "shapes how this player acts, or a custom one.")
    endpoint: str | None = _f(None, "Model server", "The saved model server this AI player uses.")
    budget_multiplier: float = _f(1.0, "Talkativeness", "Scales how many messages this player may "
                                  "send in a meeting (2 means twice as many).")
    hand_raise_limit: int | None = _f(None, "Hand raises", "How many times this player may raise "
                                      "a hand in a meeting; empty uses the match rule.")
    salience: list[str] | None = _f(None, "Wake-up reasons", "The events that make this player "
                                    "stop and decide; empty uses the match rule.")
    temperature_offset: float = _f(0.0, "Creativity shift", "Added to the model's creativity "
                                   "setting for this player only.")
    traits: str = _f("", "Traits", "A few words describing how this player thinks and acts.")
    vote_evidence_threshold: int | None = _f(None, "Evidence needed to vote", "How much evidence "
                                             "this player wants before voting someone out.")
    options: dict = _f({}, "Extra options", "Extra settings for this kind of player.")
    role: str | None = _f(None, "Role", "Deal this player a set role, such as impostor or crew. "
                          "Empty deals a random role.")


class MatchConfig(BaseModel, extra="forbid"):
    mode: str = _f("classic", "Game mode", "Which set of game rules is played.")
    map: str = _f(..., "Map", "Which ship map the match is played on.")
    seed: int = _f(..., "Seed", "A number that fixes the random choices, so the same seed "
                   "replays the same match.")
    run_mode: Literal["autopilot", "step"] = _f("autopilot", "Run style", "Whether the match runs "
                                                "by itself or waits for you to step it forward.")
    preset: str = _f("rich", "Length preset", "The set of starting rules to build on, such as "
                     "a longer or a shorter game.")
    roles: dict[str, int] = _f({"crew": 6, "impostor": 2}, "Roles", "How many players have each "
                               "role.")
    rules: RulesConfig = _f(RulesConfig(), "Rules", "The game rules for this match.")
    seats: list[SeatConfig] = _f(..., "Players", "The players, one per seat.")
    endpoints: dict[str, EndpointConfig] = _f({}, "Model servers", "The model servers this match "
                                              "uses, by name.")
    memory: MemoryConfig = _f(MemoryConfig(), "Memory", "How players remember the match.")
    prompt: PromptConfig = _f(PromptConfig(), "Prompts", "Which instruction texts brief the AI "
                              "players.")
    fairness: Literal["equal", "external_context"] = _f("equal", "Fairness", "Whether all players "
                                                        "see only the same game text, or some "
                                                        "bring outside context.")
    # Filled in when the match is created (runner/rotation.py, rules.fair_rotation) and kept in
    # config.yaml, so the same config deals the same roles again.
    role_weights: dict[str, float] = _f({}, "Impostor odds", "Filled in by the game when a "
                                        "match starts: how much more likely each player is to be "
                                        "dealt an impostor role. Leave empty.")
    schema_version: int = _f(1, "Format version", "The version of this setup format.")
    # Shown when picking a setup in the browser; the game itself never reads it.
    description: str = _f("", "Description", "A one-line note about this setup, shown when you "
                          "pick a setup for a new game. It does not change the game.")

    @model_validator(mode="after")
    def _check_seats(self):
        if len(self.seats) != sum(self.roles.values()):
            raise ValueError(
                f"seats ({len(self.seats)}) must equal total roles ({sum(self.roles.values())})")
        colors = [s.color for s in self.seats]
        if len(set(colors)) != len(colors):
            raise ValueError("seat colors must be unique")
        fixed: dict[str, int] = {}
        for s in self.seats:
            if s.role:
                if s.role not in self.roles:
                    raise ValueError(f"seat {s.color}: role {s.role!r} is not one of the roles "
                                     f"in this match ({', '.join(self.roles)})")
                fixed[s.role] = fixed.get(s.role, 0) + 1
        for role, n in fixed.items():
            if n > self.roles[role]:
                raise ValueError(f"{n} seats are set to {role}, but the match has only "
                                 f"{self.roles[role]}")
        return self


def _deep_merge(base: dict, top: dict) -> dict:
    out = dict(base)
    for k, v in top.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _read_preset(preset: str, data_dir: Path) -> dict:
    try:
        text = preset_store(data_dir).get(f"{preset}.yaml")
    except (KeyError, ValueError):
        raise FileNotFoundError(f"unknown preset {preset!r}") from None
    return yaml.safe_load(text) or {}


def _expand_dotted(overrides: dict[str, Any]) -> dict:
    out: dict = {}
    for key, value in overrides.items():
        node = out
        *parents, leaf = key.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[leaf] = value
    return out


# Per-mode defaults layered between preset and match file; classic has none.
MODE_DEFAULTS: dict[str, dict] = {"classic": {}}
RANDOM_SEED = "random"  # `seed: random`: a fresh seed for every load


def load_match_config(path: Path, overrides: dict[str, Any] | None = None,
                      data_dir: Path = Path("data")) -> MatchConfig:
    """Layers, lowest first: preset file, mode defaults, match file, overrides. Overrides are
    applied to the match document first, so `preset=...` / `mode=...` overrides pick the layers."""
    return load_match_config_doc(_read_yaml(resolve_setup_path(Path(path), Path(data_dir))),
                                 overrides, data_dir)


def load_match_config_doc(match: dict, overrides: dict[str, Any] | None = None,
                          data_dir: Path = Path("data")) -> MatchConfig:
    """`load_match_config` for a match document already in memory (the same layering).
    `seed: random` (after all layers) becomes a new random int below 2**31, so the resolved
    config (and config.yaml) always holds the seed actually used."""
    if overrides:
        match = _deep_merge(match, _expand_dotted(overrides))
    preset = match.get("preset", "rich")
    mode = match.get("mode", "classic")
    merged = _read_preset(preset, Path(data_dir))
    merged = _deep_merge(merged, MODE_DEFAULTS.get(mode, {}))
    merged = _deep_merge(merged, match)
    if merged.get("seed") == RANDOM_SEED:
        merged["seed"] = secrets.randbelow(2**31)
    merged = _layer_library_endpoints(merged, Path(data_dir))
    cfg = MatchConfig.model_validate(merged)
    cfg = _fill_endpoints(cfg, Path(data_dir))
    if any(s.personality is not None for s in cfg.seats):
        from tip.agents.personality import apply_personality, load_personality  # circular otherwise
        seats = [apply_personality(s, load_personality(s.personality, Path(data_dir)), cfg.rules)
                 if s.personality is not None else s for s in cfg.seats]
        cfg = cfg.model_copy(update={"seats": seats})
    return cfg


def _layer_library_endpoints(merged: dict, data_dir: Path) -> dict:
    """An `endpoints.<name>` block in the match document that names a library endpoint is laid
    over that library entry, so `--set endpoints.local.base_url=...` changes one field and keeps
    the rest (model, concurrency, ...) from the library."""
    inline = merged.get("endpoints")
    if not isinstance(inline, dict):
        return merged
    layered = {}
    for name, block in inline.items():
        found = load_endpoint(name, data_dir) if isinstance(block, dict) else None
        layered[name] = _deep_merge(found.model_dump(), block) if found is not None else block
    return {**merged, "endpoints": layered}


def _fill_endpoints(cfg: MatchConfig, data_dir: Path) -> MatchConfig:
    """Seat endpoints missing from `cfg.endpoints` come from the endpoint library, so the saved
    config.yaml stays self-contained."""
    endpoints = dict(cfg.endpoints)
    for seat in cfg.seats:
        name = seat.endpoint
        if name is None or name in endpoints:
            continue
        found = load_endpoint(name, data_dir)
        if found is None:
            raise ValueError(f"seat {seat.color}: unknown endpoint {name!r}")
        endpoints[name] = found
    return cfg.model_copy(update={"endpoints": endpoints}) if endpoints != cfg.endpoints else cfg
