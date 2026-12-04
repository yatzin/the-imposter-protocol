# Secret Powers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fake tasks get quicker and noticeable, impostors may do real task work, and finishing real tasks can grant one of five one-use technology powers (surprise, configurable chances and limits).

**Architecture:** Settings on `RulesConfig`; task plug-ins changed for fake timing/noticing and impostor real work; a `POWERS` plug-in registry; each power is one or two action plug-ins shown only to the holder, with effects through tick hooks and the existing name-redaction perception; all wording in prompt texts.

**Tech Stack:** Python 3, Pydantic v2, pytest, uv.

**Spec:** `docs/superpowers/specs/2026-12-01-secret-powers-design.md`

## Global Constraints

- Do not commit. Never mention Claude/AI as author anywhere.
- Event and prompt wording lives in `data/prompts/defaults/*` (event_text.yaml, rules text, powers.yaml); action `hint`s follow the existing pattern (short Python strings, as the other actions do).
- All randomness through the engine's seeded Rng (child streams per tick/agent), never `random`.
- Core code never if-checks plug-in names: powers register through a registry.
- Percent settings are whole numbers 0–100 (`ge=0, le=100`).
- Powers are never named in the rules text; only the hint "Finishing real task work can sometimes bring unexpected benefits." (in the rules text, only when `powers` is on).
- `uv run pytest -q` passes. The bots-classic sha pins (tests/runner/test_ai_runner.py, tests/test_cli.py) will change; re-pin only after checking the change comes from the new mechanics (state what changed in the report).

## Review Focus

1. Caps: with `powers_per_game: 1`, a second real-task completion never grants; with `powers_per_player: 1`, a player who has one never gets another; `power_chance: 0` never grants, `100` always grants (while caps allow).
2. A power is used once: after use its action no longer appears; nanobots `trigger` works only while active and only once.
3. Cloak and lights together: perception shows a redacted name, never the real color, in every perception event type that uses `perceive` (including witnessed kills).
4. Nanobots holder or target dies/is ejected before triggering: the power simply ends, no crash; triggering on a target already dead is impossible.
5. Last words: recorded then the holder dies → played once at the next meeting start; holder never dies → never played; recorded twice impossible (one use).

---

### Task 1: Settings, fake-task changes, impostor real work, rules hint

**Files:** `src/tip/core/config.py`, `src/tip/rules/actions/tasks.py`, `src/tip/core/state.py` (if impostor real progress needs a field), the classic mode rules text (`data/prompts/defaults/rules_classic.md` and the mode's `rules_text` values), `data/prompts/defaults/event_text.yaml`; tests in `tests/rules/test_tasks.py`, config tests.

**Interfaces — Produces:** `RulesConfig` fields: `powers: bool = True` ("Secret powers", "Finishing real task work can sometimes give a player a one-use secret power. Players are not told in advance."), `power_chance: int = 30` ("Power chance (%)", "The chance that finishing a whole real task gives a power."), `powers_per_game: int = 2` ("Powers per match", "The most powers handed out in one match."), `powers_per_player: int = 1` ("Powers per player", "The most powers one player can get."), `power_deck: list[str] = ["tracking_bug", "camera_hack", "cloak", "nanobots", "last_words"]` ("Powers in play", "Which powers can be handed out."), `bug_ticks: int = 5`, `camera_hack_ticks: int = 2`, `cloak_ticks: int = 3`, `nanobot_ticks: int = 6` (labels "<Power> lasts (ticks)", help plain), `fake_task_time: int = 50` ("Fake task time (%)", "How long a fake task takes, as a share of the real task's time."), `fake_notice_chance: int = 10` ("Chance to spot fake work (%)", "Each tick, the chance that each other player in the room notices that someone's work is fake."), `impostor_real_tasks: bool = True` ("Impostors can do real work", "Impostors may do their tasks for real: it takes the full time and helps the crew's task bar, but it can earn a power."). Event `seen_faking {who, station}` (perception, private to the noticing observer). Rules-text placeholder for the power hint.

- [ ] Tests first: fake task finishes in `max(1, ceil(ticks * fake_task_time / 100))` ticks; with `fake_notice_chance: 100` every other observer in the room gets `seen_faking` each faking tick, with `0` none (seeded, deterministic); visual tasks still cannot be faked; impostor `do_task` on their own task is offered when `impostor_real_tasks` (not otherwise), takes the full time, increments `task_done`/task bar on completion; rules text contains the exact hint sentence only when `powers` is on, and the rules text never names any power; event text `seen_faking: "${who}'s work at ${station} looked fake."`.
- [ ] Implement; re-pin bots-classic after checking; full suite passes.

### Task 2: Power registry, granting, nanobots and last words

**Files:** create `src/tip/rules/powers.py` (registry + grant hook) and `src/tip/rules/actions/powers.py` (power actions); modify `src/tip/core/registry.py` (POWERS), `src/tip/core/state.py` (per-agent `powers: list[str]` unused, `powers_received: int`, `state.powers_granted: int`, active effects dict), `src/tip/rules/actions/tasks.py` (call the grant on a whole real task completion), `src/tip/rules/actions/meeting.py` (last words played at meeting start), create `data/prompts/defaults/powers.yaml` (per power: `found` text told on grant, `how` text: how to use it), `event_text.yaml`, the template if needed to show "Your powers" (held powers with their `how` text) in the user prompt; preflight checks powers.yaml keys against the registry.

**Interfaces — Produces:** `POWERS` registry: `@POWERS.register("nanobots")` classes with `actions: tuple[str, ...]`; `grant_power(ctx, agent) -> list[NewEvent]` (checks `powers`, caps, chance, deck minus already-held/received, picks with the tick Rng; emits private `power_granted {power}`); actions `inject_nanobots {target}`, `trigger_nanobots {}`, `record_last_words {text}`; events `nanobots_injected {holder, target, until}` (visible to holder and target), `nanobots_triggered {holder, target}` (world), the target's death as the engine's normal death/body path with `killer` = holder and cause `nanobots`, `collapsed {who}` perception to others in the target's room, `last_words_recorded {text}` (private), `last_words_played {who, text}` (public, at the next meeting start after the holder's death, once).

- [ ] Tests first: Review Focus 1, 2, 4, 5; `power_granted` visible only to the receiver; grant uses the seeded Rng (same seed → same grants); power actions appear in `allowed_actions` only for the holder and only while unused; the receiver's next prompt shows the power's `how` text; preflight warns about a deck name with no registered power.
- [ ] Implement; full suite passes.

### Task 3: Tracking bug, camera hack, cloak, shield pulse

**Files:** `src/tip/rules/actions/powers.py`, `src/tip/rules/base.py` (`perceived_name`: a cloaked `who` shows as the cloak word for every observer), tick hooks for bug and camera reports, `event_text.yaml`, `powers.yaml` entries.

**Interfaces — Produces:** actions `plant_bug {target}`, `camera_hack {}`, `cloak {}`; events `bug_report {target, room, action}` (private to holder, end of each active tick), `camera_feed {rooms: {room: [players]}, bodies: {room: [victims]}, kills: [{killer, victim, room}]}` (private to holder, end of each active tick), `cloaked {until}` (private to holder); cloak redaction word from event_text/formats (e.g. `_cloaked: "a cloaked figure"`).

**Shield pulse (added by the owner):** passive power `shield_pulse` (registered in POWERS, no action; `power_deck` default gains `"shield_pulse"`). In the kill path (`kill` action and `trigger_nanobots`): if the victim holds an unused shield pulse, the kill fails, the shield is used up, the victim gets private `shield_blocked {attacker}` (attacker name redacted as the victim perceives them: lights / cloak), the attacker gets private `kill_failed {victim}`, nobody else gets any event, and the attacker's kill wait starts as if the kill had worked (`kill_ready_tick` set as usual). Tests: block once then a second kill works; witnesses see nothing; attacker's cooldown set; nanobots trigger blocked too and the nanobots end; event texts in event_text.yaml; powers.yaml `found`/`how` entries ("how": it works on its own).

- [ ] Tests first: bug reports for exactly `bug_ticks` ticks, then stop, target never told; camera feed for `camera_hack_ticks` ticks with all rooms; cloak redacts in seen_enter/leave/working/witnessed_kill/talking for its duration, then names return; Review Focus 3.
- [ ] Implement; full suite passes.

### Task 4: UI, docs

**Files:** `docs/user-guide.html`, `docs/running-ai-matches.md`, `docs/playing-as-a-cli-agent.md`, `data/ui/defaults/help.yaml`, front end only if needed (power actions already render as action cards; check the args forms for `text` and `target` render well; Transcript/Review show the new events' text lines).

- [ ] Docs: settings, how powers are found (task completion, chance, limits), each power in plain words, fake tasks and spotting them, impostor real work; the surprise rule (players are not told). Full suite passes.
