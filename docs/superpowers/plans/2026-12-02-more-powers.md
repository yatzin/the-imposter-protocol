# More Powers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Nine new one-use secret powers (Overclock, Double Vote, Dossier, Echo Recorder, Dead Switch, Play Dead, Omniscient Window, Proof of Presence, Emergency Veto), with a shared "free use" mechanism.

**Architecture:** Each power registers in `POWERS` (`src/tip/rules/powers.py`) with its actions in `src/tip/rules/actions/powers.py` (split into `powers_more.py` if that file passes ~600 lines). Free powers set `ActionSpec.free = True`: the runner resolves them at once through `Engine.apply_free` and asks the player again in the same tick. Vote-time powers extend the vote answer; passive ones hook the kill path (like shield pulse).

**Tech Stack:** Python 3, Pydantic v2, pytest, uv; Preact + htm.

**Spec:** `docs/superpowers/specs/2026-12-02-more-powers-design.md` (builds on `2026-12-01-secret-powers-design.md`; requires the room-talk plan `docs/superpowers/plans/2026-12-02-room-talk.md` to be done first).

## Global Constraints

- Do not commit. Never mention Claude/AI as author anywhere.
- Owner's rule: each power creates exactly one of information, uncertainty, opportunity, leverage.
- Each power used once; granted as today (real task completion, `power_chance`, caps); all nine added to the default `power_deck` (fifteen powers). Powers never named in the rules text.
- Settings: `echo_ticks` 5 ("Echo recorder lasts (ticks)"), `play_dead_ticks` 5 ("Longest play dead (ticks)"), `dead_switch_sabotage` "lights" ("Dead switch sabotage").
- Free (no action): Overclock, Dossier, Echo Recorder, Omniscient Window, Proof of Presence. Vote-time: Double Vote, Emergency Veto. Passive: Dead Switch. Action: Play Dead.
- Wording in `data/prompts/defaults/powers.yaml` (`<power>_found`, `<power>_how`) and `event_text.yaml`. Core code never if-checks power names.
- All randomness through the seeded `Rng`; state only through events/reducers.
- `uv run pytest -q` passes; bots-classic hash re-pinned only after checking.

## Review Focus

1. Overclock with a kill first and a second kill attempt: second rejected (kill wait); kill then move works in one tick.
2. Play Dead player is killed-target-proof and not listed among "here" for observers, but the life monitor lists them alive; reporting them starts a meeting with the public reveal and no `killed` record.
3. Emergency Veto when the vote ends in skip or tie: veto kept, not spent, no announcement.
4. Dead Switch holder ejected: no sabotage; killed while the same sabotage already runs: nothing happens, power still spent.
5. Echo Recorder planted then the holder dies: reports stop; whispers in that room are delivered to the holder with redaction as a person in that room would perceive.

---

### Task 1: Free-use mechanism, Overclock, Dossier, Omniscient Window, Proof of Presence

**Files:**
- Modify: `src/tip/rules/base.py` (`ActionSpec.free: ClassVar[bool] = False`), `src/tip/rules/engine.py` (`apply_free`, second pass for overclock), `src/tip/runner/match.py` (free loop), `src/tip/rules/powers.py` (register 4 powers), `src/tip/rules/actions/powers.py`, `src/tip/core/config.py` (deck default), `data/prompts/defaults/powers.yaml`, `data/prompts/defaults/event_text.yaml`
- Test: `tests/rules/test_powers_more.py` (new), `tests/runner/test_free_powers.py` (new)

**Interfaces — Produces:**
- `Engine.apply_free(state, agent, call: ActionCall) -> tuple[list[NewEvent], GameState]`: validates like `_start`, resolves the free action now, stamped with the current tick; rejects a non-free action.
- Runner: when a free-roam answer's action is free, apply it, then ask the same agent again (reason `"free_power_used"`) in the same tick; at most 3 free uses per agent per tick (guard).
- Overclock: action `overclock` (free) → effect `effects["overclock"][agent] = {"tick": t}`; the runner then asks for two actions; `Engine.resolve_tick(state, calls, says, extra_calls: dict[str, ActionCall] | None = None)` resolves `extra_calls` in a second pass after all first-pass buckets, in tick order, same validation.
- Dossier: `dossier {target}` (any other player, anywhere) → private `dossier_result {target, role}`.
- Omniscient Window: `omniscient_window {}` → end-of-tick hook (order 84 or next free slot before win_check-independent hooks; builder picks, documents) gives private `omniscient_view {rooms: {room: [players]}}` (true names) and public `location_broadcast {who, room}` (true name).
- Proof of Presence: `proof_of_presence {}` → end-of-tick private `presence_record {id, tick, room, with: [...]}` (true names), stored in `state.effects["proof"][agent]`; action `show_proof {}` (free, holder with an unshown record) → `proof_shown {who, tick, room, with}` to everyone in the room, marked verified in its text. (Meeting showing: Task 3.)

- [ ] **Step 1: Write failing tests:** free use leaves the agent's action available in the same tick (runner test with ScriptedSeat: dossier then move, both in one tick); `test_overclock_two_actions` (move twice in one tick); `test_overclock_kill_then_move` and `test_overclock_no_double_kill` (Review Focus 1); `test_dossier_private_true_role` (only holder sees); `test_omniscient_window_sees_all_and_broadcasts` (cloaked holder broadcast with true name); `test_proof_record_and_show` (shown once; second show not offered); each power's action gone after use; `test_free_guard` (fourth free use in a tick rejected).
- [ ] **Step 2: Run** `uv run pytest tests/rules/test_powers_more.py tests/runner/test_free_powers.py -q` — expect failures.
- [ ] **Step 3: Implement** the interfaces above with `powers.yaml` found/how texts and event texts.
- [ ] **Step 4: Run** `uv run pytest -q` — all pass except the bots hash (Task 4).

### Task 2: Echo Recorder, Play Dead

**Files:**
- Modify: `src/tip/rules/actions/powers.py`, `src/tip/rules/powers.py`, `src/tip/rules/actions/social.py` (say path notifies echo holders), `src/tip/rules/actions/bodies.py` (fake body: sighting, report, inspection), `src/tip/rules/base.py` / `src/tip/core/state.py` (`state.alive_in` / perception exclude players playing dead from observers' "here" and targets), `src/tip/rules/actions/stations.py` (life monitor unchanged: truthful), `src/tip/core/config.py` (`echo_ticks`, `play_dead_ticks`)
- Test: `tests/rules/test_powers_more.py`

**Interfaces — Consumes:** room-talk `say_events` (`said` events), Task 1 free mechanism.
**Interfaces — Produces:**
- `echo_recorder {}` (free) → `effects["echo"][holder] = {"room", "until"}`; every `said` (open or private) and `seen_talking` in that room while `tick <= until` also produces private `echo_heard {room, from, to, private, text}` to the holder, names as an observer in that room perceives (lights/cloak). Holder dead → stops.
- `play_dead {ticks}` (1..`play_dead_ticks`) → `effects["play_dead"][agent] = {"until", "room"}`; while active: the agent takes no actions (calls rejected, like hiding), cannot be targeted, is absent from others' "here" and room targets, observers get `saw_body {victim: agent}`; `report` on them starts a meeting with reason `report`, body = agent, and the meeting start adds public `play_dead_revealed {who}`; `inspect_body` on them gives private `inspection_result {victim, alive: true}`; ends at `until` with private `play_dead_ended` and observers in the room get `seen_getting_up {who}`.

- [ ] **Step 1: Write failing tests:** `test_echo_hears_room_and_whispers`; `test_echo_dark_redaction`; `test_echo_stops_after_ticks_and_on_death` (Review Focus 5); `test_play_dead_looks_dead` (observer gets saw_body; not in "here"; kill on them rejected); `test_play_dead_life_monitor_truthful`; `test_report_fake_body_reveals` (Review Focus 2); `test_inspect_fake_body_alive`; `test_play_dead_ends_and_gets_up`.
- [ ] **Step 2: Run** — expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`.

### Task 3: Dead Switch, Double Vote, Emergency Veto, showing proof in a meeting

**Files:**
- Modify: `src/tip/rules/actions/kill.py` + nanobots trigger in `src/tip/rules/actions/powers.py` (dead switch hook next to `shield_blocks`), `src/tip/rules/actions/sabotage.py` (start a sabotage without the wait: `start_sabotage_events(ctx, name, *, free: bool)`), `src/tip/rules/actions/meeting.py` (tally with double vote and veto; speak with proof), `src/tip/agents/decision.py` (`DecisionResponse.vote_power: Literal["double_vote", "emergency_veto"] | None`, `show_proof: bool = False`), `src/tip/rules/engine.py` (`apply_meeting_response` passes them), `src/tip/core/config.py` (`dead_switch_sabotage`)
- Test: `tests/rules/test_powers_more.py`, `tests/rules/test_meeting.py`

**Interfaces — Produces:**
- Dead Switch (passive): on a successful kill or nanobots death of a holder: power spent; if `dead_switch_sabotage` is not running, it starts at once ignoring the sabotage wait; public `system_fault {sabotage}` (no name). Ejection does nothing.
- Double Vote: holder's vote with `vote_power: "double_vote"` counts 2; `votes_revealed` gets `doubled: true` (no name); power spent.
- Emergency Veto: holder's vote with `vote_power: "emergency_veto"` arms it; if the tally would eject someone: no ejection, public `vote_vetoed {who}`, power spent; else not spent (Review Focus 3).
- Speak with `show_proof: true` and an unshown record: public `proof_shown` in the meeting transcript.

- [ ] **Step 1: Write failing tests:** `test_dead_switch_on_kill` (lights start, `system_fault` public without the holder); `test_dead_switch_not_on_eject`; `test_dead_switch_sabotage_already_running` (Review Focus 4); `test_double_vote_counts_twice_unnamed`; `test_veto_cancels_ejection_public`; `test_veto_kept_on_skip_or_tie`; `test_proof_shown_in_meeting`; vote powers offered only to holders (an invalid `vote_power` is ignored with a warning).
- [ ] **Step 2: Run** — expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q`.

### Task 4: Prompts, UI, docs, re-pin

**Files:**
- Modify: `data/prompts/defaults/response_vote.md` (optional `vote_power` when the player holds one), `data/prompts/defaults/response_speak.md` (`show_proof`), `data/prompts/defaults/response_free_roam.md` (free actions marked "(free: does not use your turn)"), `src/tip/agents/prompt/template.py` (`_action_line` marks free actions), `src/tip/web/components/DecisionPanel.js` (free badge on cards; vote panel power checkbox; speak "show my record"), `src/tip/web/components/Transcript.js` + `src/tip/web/views/Review.js` (new events), `src/tip/web/views/NewGame.js` (new settings in the "Secret powers" group), `docs/user-guide.html`, `docs/running-ai-matches.md`, `data/ui/defaults/help.yaml`, `src/tip/agents/seats.py` (RandomSeat may use vote powers, seeded), hash pins
- Test: `tests/agents/test_prompt.py`, server view tests

- [ ] **Step 1: Write failing tests:** free action lines carry the free marker; vote prompt mentions the held vote power only for its holder; preflight: `powers.yaml` has found/how for all fifteen; shipped texts have no unknown placeholders.
- [ ] **Step 2: Run** — expect failures.
- [ ] **Step 3: Implement**; check the bots diff, re-pin hashes.
- [ ] **Step 4: Run** `uv run pytest -q`; start the app and play a few ticks with powers at 100% to see each new card render. Report what was checked.
