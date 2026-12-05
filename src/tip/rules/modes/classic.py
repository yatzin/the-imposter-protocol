"""Classic mode: role and task assignment at match start, and win conditions."""
import hashlib
import json
from string import Template

import yaml

from tip.core.config import MatchConfig, RulesConfig
from tip.core.events import NewEvent, Phase
from tip.core.registry import MODES, ROLES
from tip.rules.roles import WILDCARD_OBJECTIVES
from tip.core.rng import Rng
from tip.core.state import GameState, Outcome
from tip.world.map import ShipMap, TaskDef


def _weighted_pick(items: list[str], weights: dict[str, float], k: int, rng: Rng) -> list[str]:
    """`k` items without repeats, each draw in proportion to its weight (missing: 1)."""
    left, out = list(items), []
    for _ in range(min(k, len(left))):
        w = [max(float(weights.get(x, 1.0)), 0.0) for x in left]
        total = sum(w)
        if total <= 0:
            out.append(left.pop(int(rng.random() * len(left))))
            continue
        x, acc = rng.random() * total, 0.0
        for i, wi in enumerate(w):
            acc += wi
            if x < acc or i == len(w) - 1:
                out.append(left.pop(i))
                break
    return out


def _deal_roles(cfg: MatchConfig, ids: list[str], rng: Rng) -> dict[str, str]:
    """agent -> role. Seats with a set `role` get it first. Then, with `cfg.role_weights` (fair
    rotation), the impostor-team roles go to the other seats drawn by weight, and the rest are
    shuffled. With neither, this is the plain shuffle the game always used (same seed, same deal)."""
    fixed = {s.color: s.role for s in cfg.seats if s.role}
    pool = [name for name, count in cfg.roles.items() for _ in range(count)]
    for role in fixed.values():
        pool.remove(role)
    free = [a for a in ids if a not in fixed]
    if not cfg.role_weights:
        return {**fixed, **dict(zip(rng.shuffle(free), pool, strict=True))}
    team = [r for r in pool if ROLES.get(r).team == "impostor"]
    rest = [r for r in pool if ROLES.get(r).team != "impostor"]
    picked = _weighted_pick(free, cfg.role_weights, len(team), rng)
    others = rng.shuffle([a for a in free if a not in picked])
    return {**fixed, **dict(zip(picked, rng.shuffle(team), strict=True)),
            **dict(zip(others, rng.shuffle(rest), strict=True))}


def _draw_tasks(game_map: ShipMap, n: int, rng: Rng) -> list[TaskDef]:
    """1 long + 1 multistep + rest from short/shared/visual; fills from what exists."""
    by_kind: dict[str, list[TaskDef]] = {}
    for t in game_map.tasks.values():
        by_kind.setdefault(t.kind, []).append(t)
    picked: list[TaskDef] = []
    for kind in ("long", "multistep"):
        if len(picked) < n and by_kind.get(kind):
            picked.append(rng.choice(by_kind[kind]))
    ids = {t.id for t in picked}
    rest = [t for k in ("short", "shared", "visual") for t in by_kind.get(k, []) if t.id not in ids]
    picked += rng.shuffle(rest)[: n - len(picked)]
    if len(picked) < n:
        ids = {t.id for t in picked}
        left = [t for t in game_map.tasks.values() if t.id not in ids]
        picked += rng.shuffle(left)[: n - len(picked)]
    return picked


@MODES.register("classic")
class ClassicMode:
    RULES_FILE = "rules_classic.md"
    RULES_PLACEHOLDERS = frozenset({
        "players", "roles", "tasks_per_crew", "kill_cooldown", "meeting_rounds", "message_budget",
        "hand_raise_limit", "reply_cap", "reveal_role_on_eject", "emergency_meetings",
        "max_ticks", "impostor_tasks", "power_hint", "stall_rule", "chatter_pool",
        "chatter_refill_ticks"})

    @staticmethod
    def _formats(texts: dict[str, str]) -> dict:
        try:
            data = yaml.safe_load(texts.get("formats.yaml", "")) or {}
        except yaml.YAMLError:  # preflight reports bad YAML; rules text never crashes
            return {}
        return data if isinstance(data, dict) else {}

    def rules_text(self, cfg: MatchConfig, texts: dict[str, str]) -> str:
        """The public rules summary: `rules_classic.md` from `texts` filled with the config's
        numbers. Nothing seat-specific (per-seat knobs such as budget multipliers stay out)."""
        from tip.agents.prompt.template import fill  # lazy: avoids an import cycle
        r = cfg.rules
        values = {
            "players": len(cfg.seats),
            "roles": ", ".join(f"{name}: {n}" for name, n in cfg.roles.items() if n > 0),
            "tasks_per_crew": r.tasks_per_crew, "kill_cooldown": r.kill_cooldown,
            "meeting_rounds": r.meeting_rounds, "message_budget": r.message_budget,
            "hand_raise_limit": r.hand_raise_limit, "reply_cap": r.reply_cap,
            # two wordings, both data: formats.yaml reveal_role_on_eject_true / _false
            "reveal_role_on_eject": self._formats(texts).get(
                f"reveal_role_on_eject_{'true' if r.reveal_role_on_eject else 'false'}", ""),
            "emergency_meetings": r.emergency_meetings_per_agent, "max_ticks": r.max_ticks,
            "chatter_pool": r.chatter_pool, "chatter_refill_ticks": r.chatter_refill_ticks,
            "impostor_tasks": self._formats(texts).get(
                f"impostor_tasks_real_{'true' if r.impostor_real_tasks else 'false'}", ""),
        }
        formats = self._formats(texts)
        stall = (fill(formats.get("stall_rule", ""), {"stall_ticks": str(r.stall_ticks)})
                 if r.stall_ticks > 0 else "")
        # the hint and stall lines are dropped (not left blank) when their setting is off
        text = fill(texts.get(self.RULES_FILE, ""),
                    {"power_hint": formats.get("power_hint", "") if r.powers else "",
                     "stall_rule": stall})
        return Template(text).safe_substitute(values).strip()

    def check_win(self, state: GameState, rules: RulesConfig) -> Outcome | None:
        """Classic outcomes, first match wins:
        no impostor-team agent alive -> crew; task bar complete (task_total > 0) -> crew;
        impostor team alive >= everyone else alive -> impostors; tick >= max_ticks -> timeout
        (`state.tick` = ticks completed; the `win_check` hook passes the end-of-tick view, so
        exactly max_ticks ticks are played).
        A critical-sabotage deadline is decided by the sabotage hook (it ends the match itself).
        `extra_winners`: agents whose role's `extra_win(state, outcome, agent_id)` is True.
        """
        outcome = self._outcome(state, rules)
        if outcome is None:
            return None
        extra = [a.id for a in state.agents.values() if ROLES.get(a.role)().extra_win(state, outcome, a.id)]
        return outcome.model_copy(update={"extra_winners": extra})

    def _outcome(self, state: GameState, rules: RulesConfig) -> Outcome | None:
        impostors, others = len(state.impostors_alive()), len(state.others_alive())
        if impostors == 0:
            return Outcome(winner="crew", reason="impostors_eliminated")
        if state.task_total > 0 and state.task_done >= state.task_total:
            return Outcome(winner="crew", reason="tasks_complete")
        if impostors >= others:
            return Outcome(winner="impostors", reason="parity")
        if state.tick >= rules.max_ticks:
            return Outcome(winner="timeout", reason="max_ticks")
        return None

    def setup(self, cfg: MatchConfig, game_map: ShipMap, rng: Rng) -> list[NewEvent]:
        ids = [s.color for s in cfg.seats]
        # `description` is a note for people: it never changes the game or its hash.
        dumped = cfg.model_dump(mode="json", exclude_defaults=True, exclude={"description"})
        config_hash = hashlib.sha256(json.dumps(dumped, sort_keys=True).encode()).hexdigest()

        def ev(type_: str, **kw) -> NewEvent:
            return NewEvent(tick=0, phase=Phase.SETUP, type=type_, **kw)

        out = [
            ev("match_started", payload={"config_hash": config_hash, "agents": ids, "mode": cfg.mode,
                                         "map": game_map.name, "seed": cfg.seed}),
            ev("spawned", public=True, payload={
                "room": game_map.spawn_room,
                "agents": [{"id": s.color,
                            "emergency_left": cfg.rules.emergency_meetings_per_agent,
                            "chatter_left": cfg.rules.chatter_pool,
                            "kill_ready_tick": cfg.rules.kill_cooldown} for s in cfg.seats]}),
            # per-seat personality knobs are world-only: public events must not reveal them
            ev("seat_knobs", payload={"agents": {
                s.color: {"budget_multiplier": s.budget_multiplier,
                          "hand_raise_limit": s.hand_raise_limit} for s in cfg.seats}}),
        ]

        roles = _deal_roles(cfg, ids, rng.child("roles"))
        impostors = [a for a in ids if ROLES.get(roles[a]).team == "impostor"]

        for a in ids:
            payload: dict = {"role": roles[a]}
            visible = (a,)
            if ROLES.get(roles[a]).team == "impostor":
                payload["partners"] = [p for p in impostors if p != a]
                visible = tuple(impostors)
            out.append(ev("role_assigned", actor=a, payload=payload, visible_to=visible))

        task_rng = rng.child("tasks")
        for a in ids:
            fake = ROLES.get(roles[a]).team != "crew"
            drawn = _draw_tasks(game_map, cfg.rules.tasks_per_crew, task_rng.child(a))
            out.append(ev("tasks_assigned", actor=a, visible_to=(a,), payload={"tasks": [
                {"task_id": t.id, "fake": fake, "steps": max(1, len(t.steps))} for t in drawn]}))

        # Neutral-team roles (the wildcard) get a private objective from rules.wildcard_objectives.
        def neutral(agent: str) -> bool:
            return ROLES.get(roles[agent]).team == "neutral"

        obj_rng = rng.child("objectives")
        for a in ids:
            if not neutral(a):
                continue
            r = obj_rng.child(a)
            name = r.choice(cfg.rules.wildcard_objectives)
            candidates = [x for x in ids if not neutral(x)]
            objective = {"type": name, **WILDCARD_OBJECTIVES.get(name)().assign(a, candidates, r)}
            out.append(ev("objective_assigned", actor=a, visible_to=(a,), payload=objective))

        out.append(ev("phase_changed", payload={"phase": Phase.FREE_ROAM.value}))
        return out
