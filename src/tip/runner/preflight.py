"""Config preflight: every plug-in name a match config uses must be registered.

Run before a match log folder is created (the CLI) and again when a MatchRunner is built, so an
unknown name fails with a clear ValueError instead of crashing mid-setup, as does bad YAML in a
prompt text. Problems that cannot crash a match (an unknown `${name}` placeholder in a prompt
text, a malformed event_text key) come back as warnings.
"""
import asyncio
import shutil
from pathlib import Path

from tip.agents.llm import ChatClient, LLMError
from tip.agents.prompt import (event_text_warnings, load_event_templates, load_yaml_text,
                              placeholders, prompt_store)
from tip.agents.seats import SeatContext
from tip.core.config import MatchConfig, SeatConfig
from tip.core.registry import (MEMORIES, MODES, POWERS, PROMPTS, ROLES, SALIENCE, SEATS, Registry,
                               load_plugins)
from tip.rules.roles import WILDCARD_OBJECTIVES


def _check(registry: Registry, label: str, name: str) -> None:
    if name not in registry.names():
        raise ValueError(f"unknown {label} {name!r} (known: {', '.join(registry.names())})")


def _unknown(name: str, text: str, known) -> list[str]:
    return [f"prompt text {name}: unknown placeholder ${{{n}}} (kept as written)"
            for n in dict.fromkeys(placeholders(text)) if n not in known]


def text_warnings(name: str, text: str, template, mode, store) -> list[str]:
    """Warnings for one prompt text (unknown placeholders, malformed event_text keys). Bad YAML
    raises ValueError. `template` and `mode` are the plug-in classes; a template may omit
    `checks`, `PLACEHOLDERS` and `YAML_FILES`, and its texts are then not checked."""
    checks = getattr(template, "checks", lambda name: False)
    known = getattr(template, "PLACEHOLDERS", frozenset())
    yaml_files = getattr(template, "YAML_FILES", {})
    rules_file = getattr(mode, "RULES_FILE", None)
    out = []
    if name == "event_text.yaml":
        templates = load_event_templates(text)  # bad YAML: ValueError
        defaults = load_event_templates(store.default(name) or "")
        out += event_text_warnings(templates, defaults)
    elif name in yaml_files:
        allowed = yaml_files[name] if yaml_files[name] is not None else known
        for key, value in load_yaml_text(name, text).items():  # bad YAML: ValueError
            out += _unknown(f"{name} ({key})", value, allowed)
    elif name == rules_file:
        out += _unknown(name, text, getattr(mode, "RULES_PLACEHOLDERS", frozenset()))
    elif checks(name):
        out += _unknown(name, text, known)
    return out


def _prompt_text_checks(cfg: MatchConfig, data_dir: Path) -> list[str]:
    """Bad YAML in a prompt text raises ValueError; unknown placeholders (kept as written) and
    malformed event_text keys come back as warnings."""
    template = PROMPTS.get(cfg.prompt.template)
    mode = MODES.get(cfg.mode)
    store = prompt_store(data_dir)
    out = []
    for name, text in store.snapshot().items():
        out += text_warnings(name, text, template, mode, store)
    return out


def validate_config(cfg: MatchConfig, data_dir: Path = Path("data")) -> list[str]:
    """Raise ValueError naming the first unknown mode, role, wildcard objective, seat adapter,
    salience reason, prompt template or memory strategy in `cfg`. Returns warnings (empty when none)."""
    load_plugins()
    _check(MODES, "mode", cfg.mode)
    for role in cfg.roles:
        _check(ROLES, "role", role)
    for objective in cfg.rules.wildcard_objectives:
        _check(WILDCARD_OBJECTIVES, "wildcard objective", objective)
    neutral = sum(n for role, n in cfg.roles.items() if ROLES.get(role).team == "neutral")
    if neutral > 0 and not cfg.rules.wildcard_objectives:
        raise ValueError("rules.wildcard_objectives must not be empty when the match has wildcards")
    for reason in cfg.rules.salience:
        if reason not in SALIENCE.names():
            raise ValueError(f"unknown salience {reason!r} (known: {', '.join(SALIENCE.names())})")
    for seat in cfg.seats:
        if seat.endpoint is not None and seat.endpoint not in cfg.endpoints:
            raise ValueError(f"seat {seat.color}: unknown endpoint {seat.endpoint!r} "
                             f"(known: {', '.join(cfg.endpoints) or 'none'})")
        for reason in seat.salience or []:
            if reason not in SALIENCE.names():
                raise ValueError(f"seat {seat.color}: unknown salience {reason!r} "
                                 f"(known: {', '.join(SALIENCE.names())})")
        if seat.adapter not in SEATS.names():
            raise ValueError(f"seat {seat.color}: unknown adapter {seat.adapter!r} "
                             f"(known: {', '.join(SEATS.names())})")
        cls = SEATS.get(seat.adapter)
        if seat.endpoint is not None and getattr(cls, "wants_prompt", False)                 and getattr(cls, "has_chat_client", False):
            ep = cfg.endpoints[seat.endpoint]
            if not ep.base_url or not (ep.model or seat.options.get("model")):
                raise ValueError(f"seat {seat.color}: endpoint {seat.endpoint!r} needs "
                                 "base_url and model")
    _check(PROMPTS, "prompt template", cfg.prompt.template)
    _check(MEMORIES, "memory strategy", cfg.memory.strategy)
    warnings = _prompt_text_checks(cfg, Path(data_dir)) + _power_warnings(cfg, Path(data_dir))
    ext = [seat.color for seat in cfg.seats
           if getattr(SEATS.get(seat.adapter), "external_context", False)]
    if ext:
        warnings.append(f"seats {', '.join(ext)} bring their own context (external_context): "
                        "the match is recorded as fairness: external_context, not equal")
    prompted = [seat for seat in cfg.seats  # seats that take no prompt keep no memory
                if getattr(SEATS.get(seat.adapter), "wants_prompt", True)]
    return warnings + _summarizer_warnings(cfg, prompted)


def _power_warnings(cfg: MatchConfig, data_dir: Path) -> list[str]:
    """A `power_deck` name with no registered power (it is never handed out), and registered
    powers whose `<power>_found` / `<power>_how` text is missing from powers.yaml."""
    out = [f"rules.power_deck: no power named {name!r} (known: {', '.join(POWERS.names())}); "
           "it will never be handed out" for name in dict.fromkeys(cfg.rules.power_deck)
           if name not in POWERS.names()]
    try:
        texts = load_yaml_text("powers.yaml", prompt_store(data_dir).snapshot().get("powers.yaml", ""))
    except ValueError:
        return out  # reported with the other prompt texts
    for name in POWERS.names():
        out += [f"powers.yaml: no text for {key!r} (power {name!r})"
                for key in (f"{name}_found", f"{name}_how") if not texts.get(key, "").strip()]
    return out


def _summarizer_warnings(cfg: MatchConfig, prompted: list[SeatConfig]) -> list[str]:
    """`memory.summarizer` problems that make prompted seats truncate old notes instead of
    summarizing them. An endpoint can summarize when it has `base_url` and `model`; under
    `self`, a seat can when its seat class declares `has_chat_client`."""
    name = cfg.memory.summarizer
    if not prompted:
        return []
    if name == "self":
        no_client = [s.color for s in prompted
                     if not getattr(SEATS.get(s.adapter), "has_chat_client", False)]
        return [f"memory.summarizer 'self': seats {', '.join(no_client)} have no chat client; "
                "their old notes will be truncated instead of summarized"] if no_client else []
    if name not in cfg.endpoints:
        return [f"memory.summarizer {name!r} is not 'self' or an endpoint "
                f"(known: {', '.join(cfg.endpoints) or 'none'}); old notes will be "
                "truncated instead of summarized"]
    ep = cfg.endpoints[name]
    if not (ep.base_url and ep.model):
        return [f"memory.summarizer {name!r}: endpoint has no base_url/model; old notes will be "
                "truncated instead of summarized"]
    return []


def _used_endpoints(cfg: MatchConfig) -> dict[str, list[SeatConfig]]:
    """Endpoint name -> the prompted seats using it; the summarizer's endpoint (used when any
    seat is prompted) is included, with no seats."""
    prompted = [s for s in cfg.seats if getattr(SEATS.get(s.adapter), "wants_prompt", True)]
    used: dict[str, list[SeatConfig]] = {}
    for seat in prompted:
        if seat.endpoint in cfg.endpoints:
            used.setdefault(seat.endpoint, []).append(seat)
    if prompted and cfg.memory.summarizer in cfg.endpoints:
        used.setdefault(cfg.memory.summarizer, [])
    return used


def check_commands(cfg: MatchConfig, ctx: SeatContext) -> list[str]:
    """Errors for commands a match will run that `shutil.which` cannot find: an endpoint's
    `command`, a seat's `options.command`, else the seat class's `default_command`. No network.
    Endpoints with a `base_url` and bots are skipped."""
    errors: list[str] = []
    for name, seats in _used_endpoints(cfg).items():
        ep = ctx.endpoints.get(name) or cfg.endpoints[name]
        if ep.base_url:
            continue
        commands = {tuple(c) for c in [ep.command] if c}
        for seat in seats:
            cmd = (seat.options.get("command") or ep.command
                   or getattr(SEATS.get(seat.adapter), "default_command", None))
            if cmd:
                commands.add(tuple(cmd))
        for cmd in sorted(commands):
            if shutil.which(cmd[0]) is None:
                errors.append(f"endpoint {name}: command not found: {cmd[0]}")
    for seat in cfg.seats:  # seats with no endpoint of their own
        if seat.endpoint in cfg.endpoints or not getattr(SEATS.get(seat.adapter),
                                                        "wants_prompt", True):
            continue
        cmd = seat.options.get("command") or getattr(SEATS.get(seat.adapter), "default_command",
                                                     None)
        if cmd and shutil.which(cmd[0]) is None:
            errors.append(f"seat {seat.color}: command not found: {cmd[0]}")
    return errors


async def ping_endpoints(cfg: MatchConfig, ctx: SeatContext) -> list[str]:
    """Errors (empty when fine) for the endpoints a match will really use: those of prompted
    seats and the summarizer. By capability, not adapter name: an endpoint with `base_url` is
    pinged (`GET /models`); commands are checked by `check_commands`. Bots use neither."""
    errors: list[str] = []
    for name in _used_endpoints(cfg):
        ep = ctx.endpoints.get(name) or cfg.endpoints[name]
        if ep.base_url:
            pool = ctx.pools.get(name) or asyncio.Semaphore(max(1, ep.concurrency))
            try:
                await ChatClient(ep, pool, ctx.transport).ping()
            except LLMError as e:
                errors.append(f"endpoint {name}: {e}")
    return errors + check_commands(cfg, ctx)
