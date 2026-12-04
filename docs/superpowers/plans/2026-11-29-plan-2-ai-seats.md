# Plan 2 — AI Seats Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Real AI models play full matches. That means the local model through `openai_compat` and Claude Code through `cli_subprocess`, with model-neutral prompts, personalities that change behavior, per-agent memory with a neutral summarizer, timeouts, and full model I/O logs.

**Architecture:** The runner renders one prompt per decision through a `PromptTemplate` plug-in. Its inputs are the agent's own `Observation` and `MemoryStrategy` history plus public rules and map text. The prompt travels to the seat inside `DecisionRequest.prompt`, so every adapter sends identical text. Adapters are thin transport. Provider quirks such as JSON mode and `<think>` stripping live in the adapter. The runner owns timeouts, retries, fallback, prompt logging (`prompts.jsonl`) and memory compaction, and logs compaction as a world-only `memory_summary` event. Seats log wire calls to `model_io.jsonl`. All prompt wording and all personalities are **data**: shipped defaults plus a custom override layer with reset, read through one `TextStore`. Today they are files. Plan 3's server and Plan 4's start-game UI list, view, edit and reset them through the same store.

**Tech Stack:** Python 3.12, uv, Pydantic v2, httpx (new: async HTTP client plus `MockTransport` as the fake OpenAI server in tests), Typer, pytest, hypothesis.

**Spec:** `docs/superpowers/specs/2026-11-28-impostor-protocol-design.md`, specifically §6.3, §6.7 (personality knobs), §7 (seats, fairness, memory) and §11 (endpoints, presets). Plan 1 is `docs/superpowers/plans/2026-11-28-plan-1-game-engine.md`. Its ledger, with Rulings A–Y, is at `.superpowers/sdd/2026-11-28-plan-1-game-engine/progress.md`.

## Global Constraints

- **No commits.** The owner commits. Subagents must not run `git commit`. Staging snapshots (`git add -A`) for review diffs is allowed.
- Never name Claude/AI as author or co-author in code, comments or docs.
- Every new plug-in kind gets a `Registry` in `tip.core.registry` and its modules go in `BUILTIN_MODULES`. New content means a new plug-in, not a core edit.
- Model output can never crash or stall a match. Any exception, timeout or bad text from a seat or summarizer counts as one invalid answer: one retry with the error, then the fallback (`wait` / `skip` / empty speech).
- **No information leaks.** The prompt is built only from `Observation` (already filtered by `can_see`), the agent's own memory (built only from its observations and its own decisions), its personality, and public rules/map text. World state never enters a prompt. The summarizer's input obeys the same rule.
- **Fairness (§7.3):** every adapter gets the same `RenderedPrompt`. Prompt text never names the adapter, model or provider, and never says whether a human or CLI agent is present (`hide_human`).
- Prompts are model-neutral. No provider tricks in the template. Provider flags belong in the adapter.
- Local endpoint: `base_url: http://localhost:8080/v1`, `model: local-model`, `concurrency: 1`. The server is serial, ~5 s per short reply, and context is 51,200.
- Defaults: API seat timeout `120` s. Memory budget `24000` tokens, estimated as `len(text) // 4`. Summarizer `local` (endpoint name).
- Secrets: an API key comes only from `api_key_env` (the name of an env var). Keys never reach events, `prompts.jsonl`, `model_io.jsonl` or the saved config.
- Bot seats (`scripted`, `random`) keep byte-identical `events.jsonl` for the same seed. `uv run pytest -q -W error` stays green, and the suite stays near its current ~60 s. Live tests are opt-in only.
- Windows dev box: open text files with `encoding="utf-8"`, write JSONL with `newline="\n"`, and resolve executables with `shutil.which` (handles `claude.cmd`-style shims).

- **Owner requirement (2026-11-29):** personalities and **every prompt text** (system frame, user frame, per-kind response formats, retry line, vote-threshold line, rules text, event lines, summarizer prompt) are editable data, with shipped defaults and reset-to-default. No prompt wording is hard-coded in Python. Defaults live in `data/prompts/defaults/` and `data/personalities/defaults/`. Edits live in `data/prompts/custom/` and `data/personalities/custom/`. Reset deletes the custom file. Plans 3/4 expose this in the UI, so the store API must be complete now (list, get, get default, is custom, set, reset).
- Prompt templates use `string.Template` `${name}` placeholders (JSON braces in the text stay literal). A placeholder that doesn't exist is left as-is and listed in a preflight warning; it never crashes.

## Review Focus

1. **The model wraps JSON in prose, `<think>…</think>`, or code fences, or adds trailing text.** Expected: the answer still parses (adapter strips think blocks; parser falls back to the first balanced `{…}` object). Test in Task 3 and Task 5.
2. **The endpoint is unreachable (DNS failure, server down).** Expected: `tip match run` fails fast before creating a log folder, with a message naming the endpoint, instead of running hundreds of fallback ticks. Mid-match failures fall back per decision. Tests in Task 9 and Task 5.
3. **The reply is cut off at `max_tokens` (`finish_reason: "length"`).** Expected: an invalid answer whose error says the reply was truncated, then the normal retry/fallback. Test in Task 5.
4. **The prompt is still over budget after free-roam history is summarized** (long meetings), or no summarizer endpoint exists. Expected: oldest meeting entries are summarized, or truncated as a last resort. The prompt ends under budget and the match never crashes. Test in Task 6.
5. **`claude` is missing from PATH, exits non-zero, or prints a JSON envelope with `is_error: true`.** Expected: a clear seat error, handled by retry/fallback, and `tip match run` preflight names the missing command. Tests in Task 7 and Task 9.

## Rulings carried from Plan 1

- **U (per-decision timeout):** implemented in Task 8. The runner wraps `seat.decide` in `asyncio.wait_for(timeout=seat.timeout_s)`. A timeout counts as a seat error.
- **Y (lenient `raise_hand` / `speech`):** implemented in Task 3.
- **W (deferred architecture extras):** the salience registry is done in Task 1, because personalities need per-agent salience. Durative tick-count unification, plug-in allow-lists, config/state `ext` namespaces and an `observation_extras` hook are **re-deferred**: no Plan 2 behavior needs them. Record that in the Plan 2 ledger.
- **V (one direct reply per addressee per meeting):** unchanged. The owner tunes it after watching real matches.

## File Structure

| File | Responsibility |
|---|---|
| `src/tip/agents/schedule.py` (modify) | Salience checks become the `SALIENCE` registry; `should_decide(..., salience=)` |
| `src/tip/core/config.py` (modify) | `EndpointConfig`, `MemoryConfig`, `PromptConfig`; new `SeatConfig` fields; personality resolution in `load_match_config` |
| `src/tip/core/textstore.py` | `TextStore`: defaults/custom layering, list/get/set/reset (prompts and personalities) |
| `src/tip/agents/personality.py` | `Personality` model, `load_personality`, `apply_personality` |
| `data/personalities/defaults/*.yaml` | 8 personalities from `RoughIdea.txt` (custom edits go in `data/personalities/custom/`) |
| `data/prompts/defaults/*` | Every prompt text: `system.md`, `user.md`, `response_<kind>.md`, `retry.md`, `vote_threshold.md`, `rules_classic.md`, `summarizer.md`, `event_text.yaml` |
| `src/tip/agents/decision.py` (modify) | Lenient meeting fields, vote-name normalization, JSON extraction, `DecisionRequest.prompt` |
| `src/tip/agents/prompt/render.py` | `EVENT_TEXT` registry: observed event → one line of text |
| `src/tip/agents/prompt/template.py` | `PROMPTS` registry, `RenderedPrompt`, `PromptInputs`, the `default` template |
| `src/tip/rules/modes/classic.py` (modify) | `rules_text(cfg) -> str` (public rules summary) |
| `src/tip/agents/llm.py` | `ChatClient` (httpx, OpenAI chat completions), `ModelIOLog`, think-stripping |
| `src/tip/agents/seats.py` (modify) | `SeatContext`; `from_config(seat, rng, ctx=None)`; `wants_prompt`, `timeout_s` attributes |
| `src/tip/agents/seat_openai.py` | `openai_compat` seat |
| `src/tip/agents/seat_cli.py` | `cli_subprocess` seat |
| `src/tip/agents/memory.py` | `MEMORIES` registry, `full_then_summarize`, `Summarizer` protocol, neutral/self/truncate |
| `src/tip/runner/match.py` (modify) | Prompt rendering, memory, summary events, timeouts, per-seat salience, `prompts.jsonl` |
| `src/tip/runner/preflight.py` (modify) | Personality/endpoint references; endpoint ping; CLI command present |
| `src/tip/cli.py` (modify) | `--watch` live feed, `--no-ping`, wiring `ModelIOLog` |
| `data/matches/local-classic.yaml`, `data/matches/claude-vs-local.yaml` | Ready-to-run AI matches |
| `docs/running-ai-matches.md` | How to run, config knobs, where logs land |

---

### Task 1: Salience registry and per-agent salience

**Files:**
- Modify: `src/tip/agents/schedule.py`, `src/tip/core/registry.py`
- Test: `tests/agents/test_schedule.py`

**Interfaces:**
- Consumes: `should_decide(state, agent_id, new_events, rules)` and `SALIENCE_REASONS` from Plan 1.
- Produces:
  - `SALIENCE: Registry` in `tip.core.registry`. Each entry is a function `check(ctx: SalienceContext) -> bool`.
  - `SalienceContext` (dataclass in `schedule.py`): `state`, `agent_id`, `me`, `mine: list[Event]` (events the agent can see), `rules`.
  - `should_decide(state, agent_id, new_events, rules, salience: list[str] | None = None) -> str | None`. `salience=None` means `rules.salience`. Reasons are checked in `SALIENCE_REASONS` order first, then any other registered names in the order given.

- [ ] **Step 1: Write failing tests**
  - `test_builtin_reasons_registered`: `set(SALIENCE_REASONS) <= set(SALIENCE.names())`.
  - `test_per_agent_salience_overrides_rules`: an agent with no intent gets `should_decide(..., salience=["max_idle"]) is None` while `last_decision_tick` is current, and `"no_intent"` with the default.
  - `test_plugin_reason`: register `"always_test"` returning `True` (unregister in a fixture finalizer, following the Plan 1 registry-pollution fix). Then `should_decide(..., salience=["always_test"]) == "always_test"`.
  - `test_unknown_reason_ignored_by_should_decide`: `salience=["nope"]` returns `None`, with no exception. Preflight rejects unknown names; see Task 2.
- [ ] **Step 2: Run** `uv run pytest tests/agents/test_schedule.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Move each lambda in `checks` into a registered function. Keep `REASONS` exported for compatibility. Add `"tip.agents.schedule"` to `BUILTIN_MODULES`.
- [ ] **Step 4: Run** `uv run pytest tests/agents tests/runner -q -W error`. Expected: PASS. `uv run tip match run data/matches/bots-classic.yaml --out <tmp>` events sha256 unchanged from Plan 1 (`60de1fe7…`).
- [ ] **Step 5: Stage** `git add -A` (no commit).

### Task 2: Config models and personalities

**Files:**
- Modify: `src/tip/core/config.py`, `src/tip/runner/preflight.py`
- Create: `src/tip/core/textstore.py`, `src/tip/agents/personality.py`, `data/personalities/defaults/{detective,opportunist,social,quiet,aggressive,truth_seeker,manipulator,loyalist}.yaml`, `data/personalities/custom/.gitkeep`
- Test: `tests/core/test_textstore.py`, `tests/core/test_config.py`, `tests/agents/test_personality.py`

**Interfaces:**
- Produces (in `textstore.py`):
  - `TextStore(root: Path, suffixes: tuple[str, ...])` over `root/defaults/` and `root/custom/`. Its methods:
    - `names() -> list[str]`: the union of both layers, sorted, by filename including suffix.
    - `get(name) -> str`: custom if present, else default. Unknown names raise `KeyError`.
    - `default(name) -> str | None`.
    - `is_custom(name) -> bool`.
    - `set(name, text) -> None`: writes custom, utf-8 with `\n`, creating the dir.
    - `reset(name) -> None`: deletes custom; no error if absent.
    - `snapshot() -> dict[str, str]`: the effective text of every name.
  - Names are validated: no path separators or `..`, and the suffix must be in `suffixes`. Otherwise `ValueError`, because Plan 3 will pass names from HTTP.
  - A custom-only name (not in defaults) is allowed: a new personality.
- Produces (in `config.py`):
  - `EndpointConfig(extra="forbid")`: `adapter: str = "openai_compat"`, `base_url: str | None = None`, `model: str | None = None`, `api_key_env: str | None = None`, `temperature: float = 0.7`, `max_tokens: int = 800`, `timeout_s: float | None = 120`, `json_mode: bool = True`, `concurrency: int = 1`, `extra_body: dict = {}`, `command: list[str] | None = None` (cli_subprocess), `output: Literal["claude_json", "text"] = "claude_json"`.
  - `MemoryConfig(extra="forbid")`: `strategy: str = "full_then_summarize"`, `budget_tokens: int = 24000`, `summarizer: str = "local"` (an endpoint name or `"self"`).
  - `PromptConfig(extra="forbid")`: `template: str = "default"`.
  - `MatchConfig`: `endpoints: dict[str, EndpointConfig] = {}`, `memory: MemoryConfig = MemoryConfig()`, `prompt: PromptConfig = PromptConfig()`.
  - `SeatConfig.personality: str | dict | None`: a store name, or an inline personality dict (the start-game UI will send inline edits).
  - `SeatConfig` new fields: `salience: list[str] | None = None`, `temperature_offset: float = 0.0`, `traits: str = ""`, `vote_evidence_threshold: int | None = None`.
  - `load_match_config(...)` calls `apply_personality` on every seat with a `personality`, after validation.
- Produces (in `personality.py`):
  - `Personality(extra="forbid")`: `name: str`, `traits: str`, `message_budget_multiplier: float = 1.0`, `hand_raise_limit: int | None = None`, `vote_evidence_threshold: int | None = None`, `salience_add: list[str] = []`, `salience_remove: list[str] = []`, `temperature_offset: float = 0.0`.
  - `personality_store(data_dir: Path) -> TextStore` over `data_dir/personalities` with `(".yaml",)`.
  - `load_personality(ref: str | dict, data_dir: Path) -> Personality`: a dict is validated inline; a string loads `<ref>.yaml` from the store (custom wins). An unknown name raises `ValueError` naming the known personalities.
  - `apply_personality(seat: SeatConfig, p: Personality, rules: RulesConfig) -> SeatConfig` fills only fields **not** in `seat.model_fields_set`: `budget_multiplier` (from `message_budget_multiplier`), `hand_raise_limit`, `vote_evidence_threshold`, `temperature_offset`, and `traits`. For salience it uses `rules.salience` plus `salience_add` minus `salience_remove`, de-duplicated and in order. An explicit seat value always wins.
- Preflight (`validate_config`) additions:
  - every `seat.endpoint` exists in `endpoints`;
  - every name in seat `salience` / `rules.salience` is in `SALIENCE`;
  - `memory.strategy` is in `MEMORIES` (Task 6). **Add this line in Task 6, not here.**
  - `prompt.template` is in `PROMPTS` (Task 4). **Add this line in Task 4.**

Personality content: write `traits` as 2–3 sentences of behavior, adapted from `RoughIdea.txt` §1, model-neutral, with no examples of lying. Knob values:

| name | budget× | hand_raise_limit | vote_evidence_threshold | salience_add / remove | temp offset |
|---|---|---|---|---|---|
| detective | 1.0 | 2 | 70 | — | -0.1 |
| opportunist | 1.0 | 2 | 50 | — | 0.1 |
| social | 1.3 | 3 | 55 | — | 0.1 |
| quiet | 0.5 | 0 | 65 | remove `room_change_observed` | -0.1 |
| aggressive | 1.3 | 3 | 35 | — | 0.2 |
| truth_seeker | 1.0 | 2 | 75 | — | -0.2 |
| manipulator | 1.2 | 3 | 50 | — | 0.1 |
| loyalist | 1.0 | 1 | 60 | — | 0.0 |

These are starting values. The owner tunes them by watching matches.

- [ ] **Step 1: Write failing tests**
  - `test_textstore_layers_and_reset`: default text is returned; after `set` it's custom and `is_custom`; after `reset` it's the default again.
  - `test_textstore_rejects_bad_names`: `"../x.md"`, `"a/b.md"` and `"x.exe"` raise `ValueError`.
  - `test_textstore_custom_only_name`: a new custom name appears in `names()`.
  - `test_custom_personality_overrides_default`: a custom `quiet.yaml` with `message_budget_multiplier: 0.2` wins.
  - `test_inline_personality`: `personality: {name: x, traits: t, message_budget_multiplier: 2}` applies.
  - `test_all_personalities_load`: each of the 8 names loads, and `traits` is non-empty.
  - `test_apply_fills_unset_only`: a `quiet` seat yields `budget_multiplier == 0.5` and `"room_change_observed" not in salience`. A seat with explicit `budget_multiplier=2.0` keeps `2.0`.
  - `test_unknown_personality_error`: `ValueError` whose message contains `"known:"`.
  - `test_endpoint_config_rejects_unknown_key`: `ValidationError` on `{"base_url": "x", "bogus": 1}`.
  - `test_preflight_missing_endpoint`: a seat with `endpoint: nope` gives `ValueError` mentioning `nope`.
  - `test_preflight_unknown_salience`: a seat with `salience: ["nope"]` gives `ValueError`.
  - `test_api_key_never_in_dump`: `EndpointConfig` has no `api_key` field. `model_dump()` of the config has no key value (only the env var name).
- [ ] **Step 2: Run** `uv run pytest tests/core/test_config.py tests/agents/test_personality.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** per the Interfaces. `seat_knobs` already carries `budget_multiplier` / `hand_raise_limit` from the resolved `SeatConfig`, so no engine change is needed.
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS. The bots-classic sha256 is unchanged.
- [ ] **Step 5: Stage** (no commit).

### Task 3: Lenient parsing for messy model output (Ruling Y)

**Files:**
- Modify: `src/tip/agents/decision.py`
- Test: `tests/agents/test_decision.py`

**Interfaces:**
- Produces:
  - `parse_and_validate` keeps its signature and its never-raise guarantee.
  - New leniency, where each fix appends to `warnings`:
    - **JSON extraction.** If `json.loads` of the fence-stripped text fails, parse the first balanced top-level `{…}` substring, scanning with string/escape awareness. If that also fails, return the original `not valid JSON` error.
    - **`raise_hand`:** `true` → `{}`; `false` / `null` → `None`; a string `s` → `{"reason": s}`; an object is kept, but `target` is dropped unless it is an agent id; anything else is dropped.
    - **`speech`:** non-string → `json.dumps(value)`; `null` stays `None`.
    - **`address`:** a non-string is dropped. A string is matched case-insensitively to an agent id (`"blue"` → `"Blue"`) and dropped if unknown.
    - **`vote`:** a string is matched case-insensitively to an agent id. `"Skip"`, `"none"` and `"no one"` (case-insensitive) → `"skip"`. Legality is then checked as before (alive or skip).
  - `action` stays strict.

- [ ] **Step 1: Write failing tests**
  - `test_json_after_prose`: `'Sure! {"action": {"type": "wait", "args": {"ticks": 1}}} hope that helps'` parses for `free_roam`.
  - `test_json_braces_inside_strings`: `'x {"reasoning": "a } b", "action": {"type":"wait","args":{"ticks":1}}}'` parses.
  - `test_raise_hand_true`: a `speak` answer with `{"speech": "hi", "raise_hand": true}` gives `resp.raise_hand == {}` and a warning.
  - `test_raise_hand_string`: `"raise_hand": "I object"` → `{"reason": "I object"}`.
  - `test_speech_number_coerced`: `"speech": 42` → `"42"`.
  - `test_vote_case_insensitive`: `{"vote": "blue"}` → `"Blue"`. `{"vote": "No One"}` → `"skip"`.
  - `test_address_unknown_dropped`: `"address": "Mauve"` is dropped with a warning, and the response is still valid.
  - `test_never_raises_fuzz`: extend the existing hypothesis test with text that mixes prose and braces.
- [ ] **Step 2: Run** `uv run pytest tests/agents/test_decision.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** inside `_lenient` and `_parse_and_validate`. Keep the module docstring's leniency list current.
- [ ] **Step 4: Run** `uv run pytest tests/agents tests/runner -q -W error`. Expected: PASS. The bots-classic sha256 is unchanged.
- [ ] **Step 5: Stage** (no commit).

### Task 4: Prompt template and event text

**Files:**
- Create: `src/tip/agents/prompt/__init__.py`, `src/tip/agents/prompt/render.py`, `src/tip/agents/prompt/template.py`, `data/prompts/defaults/{system.md,user.md,response_free_roam.md,response_speak.md,response_reply.md,response_hand.md,response_vote.md,retry.md,vote_threshold.md,rules_classic.md,event_text.yaml}`, `data/prompts/custom/.gitkeep`
- Modify: `src/tip/rules/modes/classic.py` (add `rules_text`), `src/tip/core/registry.py` (`EVENT_TEXT`, `PROMPTS`, modules), `src/tip/agents/decision.py` (`DecisionRequest.prompt`), `src/tip/runner/preflight.py`
- Test: `tests/agents/test_prompt.py`

**Interfaces:**
- Consumes: `Observation`, `ObservedEvent`, `ActionOption`, `SeatConfig`, `ShipMap`, `MatchConfig`.
- Produces:
  - `prompt_store(data_dir: Path) -> TextStore` over `data_dir/prompts` with `(".md", ".yaml")`.
  - Event lines come from `event_text.yaml` (in the store, so editable): `{event_type: "template"}`. Placeholders are `${tick}`, `${actor}` and each top-level payload key. An agent id equal to the viewer is substituted as `you`; list values are joined with `, `. A template that renders to an empty string omits the event.
  - `EVENT_TEXT: Registry` is the code escape hatch. `fn(ev: ObservedEvent, viewer: str) -> str | None` for events a template can't express; a registered function wins over the yaml.
  - `EventRenderer(templates: dict[str, str])` with `render(ev, viewer) -> str`: code, then yaml, then the generic fallback `"[tick T] <type>: <compact json payload>"`. Also `render_event(ev, viewer, renderer=None)` with a default renderer loaded from the shipped defaults, for tests and the CLI feed.
  - Provide a template (or code renderer) for **every event type an agent can observe** in a classic match: the perception events, public announcements, meeting events and `message_received`. To find them, run a bots match and collect the types that pass `can_see` for any agent. Lines use the viewer's perspective: `"you"` for the viewer (a viewer that is not an agent id, e.g. `"spectator"`, never gets "you"), and `perceived` names exactly as given in the payload (never re-resolved).
  - `RenderedPrompt(BaseModel)`: `id: int`, `system: str`, `user: str`.
  - `PromptInputs(BaseModel)`: `observation: Observation`, `allowed_actions: list[ActionOption]`, `kind: str`, `reason: str`, `memory_text: str`, `seat: SeatConfig`, `rules_text: str`, `map_text: str`, `beliefs: dict[str, Belief]` (the agent's own `state.beliefs[agent]`, its earlier output), `error: str | None`.
  - `PROMPTS: Registry` of template classes, built as `cls(texts: dict[str, str])` from `prompt_store(...).snapshot()`, with `render(inp: PromptInputs, prompt_id: int) -> RenderedPrompt`. The `default` template is registered as `"default"`. **All wording comes from the texts**: the class only computes placeholder values (lists, sections) and fills `system.md` / `user.md` / `response_<kind>.md` / `retry.md` / `vote_threshold.md` with `string.Template.safe_substitute`. Sections whose value is empty are dropped along with their heading line (mark the heading in the template with the section placeholder on the line after it).
  - `map_text(game_map: ShipMap) -> str`: rooms and their corridors (public), one line per room.
  - `ClassicMode.rules_text(cfg: MatchConfig, texts: dict[str, str]) -> str`: fills `rules_classic.md` with the config's numbers (kill cooldown, meeting rounds, message budget, reply cap, win conditions, `reveal_role_on_eject`). It contains nothing seat-specific.
  - `DecisionRequest.prompt: RenderedPrompt | None = None`.
- Default text layout (shipped in the default files; the owner may rewrite any of it):
  - **system:** game intro and rules (`rules_text`), then the map (`map_text`), then the role briefing (`observation.briefing`), then the personality (`seat.traits`, plus the voting rule `"Only vote to eject a player when your suspicion of them is at least {n}/100; otherwise vote skip."` when `vote_evidence_threshold` is set), then the response format for this `kind`.
  - **user:** `## What you remember` (`memory_text`), then `## Right now` (the self view: tick, phase, room, who is here, tasks, intent, kill readiness when present, emergency calls left), then `## Your notes on players` (from `beliefs`; omitted when empty), then `## Meeting` when `observation.meeting` is set (caller, reason, body, round, rotation, hand queue; **no transcript**, which memory carries verbatim), then `## Why you are being asked` (`reason`), then `## Allowed actions` (free roam only: type, hint, args with choices), then the rejection line `"Your previous answer was rejected: {error}. Answer again."` when `error` is set.
  - **Response format per kind:** always one JSON object with `reasoning` and optional `beliefs` (`{"<id>": {"suspicion": 0-100, "trust": 0-100, "note": "..."}}`).
    - `free_roam`: `action` (required) and `plan`.
    - `speak`: `speech`, plus optional `address` and `raise_hand`.
    - `reply`: `speech` and optional `address`.
    - `hand`: `speech` and optional `address`.
    - `vote`: `vote` (an alive id or `"skip"`).
    - The speech cap is `SPEECH_CAP` characters.

- [ ] **Step 1: Write failing tests**
  - `test_every_observable_event_has_renderer`: run `bots-classic` (seed 1, in-process). For every event with `visible_to` non-empty or `public`, `event.type in EVENT_TEXT.names()`.
  - `test_render_uses_perceived_name_under_lights`: an observed `seen_enter` whose payload `who` is `"someone"` renders with `"someone"`, never a color.
  - `test_prompt_identical_across_adapters`: the same `PromptInputs` with seats differing only in `adapter`/`endpoint`/`options` render byte-identical prompts.
  - `test_prompt_never_mentions_seat_type`: rendered text contains none of `"openai"`, `"claude"`, `"human"`, `"cli"`, `"scripted"`, `"random"`, `"Qwen"` (case-insensitive word match).
  - `test_prompt_has_no_world_truth`: for a crew agent, no other agent's role appears in the prompt. Use a fixture state where impostor `Red` is not in the crew agent's observation; then `"Red" not in prompt` beyond the map/rules sections, and the word `"impostor"` appears only in rules/briefing text.
  - `test_vote_threshold_line`: a seat with `vote_evidence_threshold=70` gives `"at least 70/100"` in the system text.
  - `test_error_line`: `error="free roam needs an \`action\`"` appears in the user text.
  - `test_preflight_unknown_template`.
  - `test_custom_prompt_text_used_and_reset`: `set("system.md", "CUSTOM ${rules}")` makes the rendered system start with `CUSTOM`. After `reset`, the shipped text is back.
  - `test_custom_event_text`: overriding `event_text.yaml`'s `seen_enter` changes the rendered line.
  - `test_unknown_placeholder_kept`: `${nope}` in a custom template is left as-is, and the preflight warning names it.
  - `test_no_wording_in_python`: `template.py` and `render.py` contain no sentence-like string literals longer than 40 characters (regex scan). This guards the "every prompt editable" rule.
- [ ] **Step 2: Run** `uv run pytest tests/agents/test_prompt.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The renderers are short f-strings; the agent's own actions render in second person.
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS.
- [ ] **Step 5: Stage** (no commit).

### Task 5: OpenAI-compatible client and seat

**Files:**
- Create: `src/tip/agents/llm.py`, `src/tip/agents/seat_openai.py`
- Modify: `src/tip/agents/seats.py`, `src/tip/core/registry.py` (modules), `src/tip/runner/match.py` (`build_seats(cfg, ctx)` only), `pyproject.toml` (+`httpx>=0.27`, via `uv add httpx`)
- Test: `tests/agents/test_openai_seat.py`, `tests/agents/fake_openai.py` (MockTransport helper)

**Interfaces:**
- Produces (in `llm.py`):
  - `ModelIOLog(path: Path)`: `write(record: dict) -> None` appends one JSON line. `close()`. A record carries `ts`, `seat`, `purpose` (`"decision"`|`"summary"`), `prompt_id` (decisions), `messages` (summaries only), `params` (model, temperature, max_tokens, json_mode), `response`, `finish_reason`, `usage`, `latency_ms`, `error`. **Never headers or keys.**
  - `ChatReply(BaseModel)`: `content: str`, `finish_reason: str | None`, `usage: dict`, `latency_ms: int`.
  - `ChatClient(endpoint: EndpointConfig, sem: asyncio.Semaphore, transport: httpx.AsyncBaseTransport | None = None)`. Its method is `async chat(system: str, user: str, *, temperature: float, max_tokens: int | None = None) -> ChatReply`. It POSTs `{base_url}/chat/completions` with `model`, two messages, `temperature`, `max_tokens`, `response_format: {"type": "json_object"}` when `json_mode`, merged with `extra_body`. The `Authorization: Bearer` header is sent only when `api_key_env` names a set variable. The semaphore is held per call. Errors raise `LLMError(str)` with short messages: `"HTTP 500"`, `"connect failed: <host>"`, `"timed out"`, `"no choices"`. `async ping() -> None` GETs `{base_url}/models` and raises `LLMError` if unreachable.
  - `strip_think(text: str) -> str` removes `<think>…</think>` blocks, and an unclosed leading `<think>` up to the first `{`.
- Produces (in `seats.py`):
  - `@dataclass SeatContext`: `endpoints: dict[str, EndpointConfig]`, `io_log: ModelIOLog | None = None`, `pools: dict[str, asyncio.Semaphore]` (one per endpoint, `Semaphore(endpoint.concurrency)`, created by `SeatContext.build(cfg, io_log)`), `transport: httpx.AsyncBaseTransport | None = None` (tests only).
  - The seat protocol gains class attributes `wants_prompt: bool` (bots `False`) and `timeout_s: float | None` (bots `None`). `from_config(seat, rng, ctx: SeatContext | None = None)`, where bots ignore `ctx`.
  - `build_seats(cfg: MatchConfig, ctx: SeatContext | None = None)`.
- Produces (in `seat_openai.py`): `@SEATS.register("openai_compat") OpenAICompatSeat`.
  - `wants_prompt = True`.
  - `timeout_s` = the endpoint's.
  - The endpoint is `ctx.endpoints[seat.endpoint]`, updated with `seat.options` keys that are `EndpointConfig` fields.
  - Temperature = `clamp(endpoint.temperature + seat.temperature_offset, 0, 2)`.
  - `decide(req)` raises `ValueError("no prompt")` when `req.prompt is None`. Otherwise it calls `chat(req.prompt.system, req.prompt.user)` and returns `strip_think(content)`. With `finish_reason == "length"` it raises `LLMError("reply truncated at max_tokens")`. It writes one `ModelIOLog` record per call, success or failure.
  - It exposes `client: ChatClient`, which Task 6 uses for `summarizer: self`.

- [ ] **Step 1: Write failing tests** using `fake_openai.py`, an `httpx.MockTransport` factory that queues canned responses and records requests.
  - `test_sends_prompt_and_json_mode`: the request body has `model`, a system and a user message equal to the prompt, `response_format.type == "json_object"`, and temperature `0.7 + offset`.
  - `test_strips_think`: content `"<think>hmm</think>{\"vote\":\"skip\"}"` → `'{"vote":"skip"}'`.
  - `test_length_finish_raises`: `finish_reason: "length"` raises `LLMError` with `"truncated"`.
  - `test_http_500_raises_llmerror` and `test_connect_error_message_names_host`.
  - `test_semaphore_serializes`: two concurrent `decide` calls on one endpoint with `concurrency: 1` never overlap (the transport records the max in flight, which is 1).
  - `test_model_io_record_no_secrets`: with `api_key_env="TIP_TEST_KEY"` and the env var set, the header is sent, and the log line contains neither the key value nor `"Authorization"`.
  - `test_runner_with_fake_openai_seat`: a `MatchRunner` with 8 `openai_compat` seats on a fake server that always answers `wait`/`skip`/empty speech, plus `rules.max_ticks: 30`. It finishes and every decision event has `fallback == False`. The runner must pass prompts; until Task 8 lands, mark this test `xfail(strict=True, reason="Task 8 wires prompts")`. Task 8 removes the mark.
- [ ] **Step 2: Run** `uv run pytest tests/agents/test_openai_seat.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `uv add httpx`. Update `build_seats` to pass `ctx` (default `SeatContext.build(cfg, None)`).
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS, with 1 xfail.
- [ ] **Step 5: Stage** (no commit).

### Task 6: Memory and the neutral summarizer

**Files:**
- Create: `src/tip/agents/memory.py`, `data/prompts/defaults/summarizer.md`
- Modify: `src/tip/core/registry.py` (`MEMORIES`, module), `src/tip/core/state.py` (register `memory_summary` as no-op via `register_noop`), `src/tip/runner/preflight.py`
- Test: `tests/agents/test_memory.py`

**Interfaces:**
- Consumes: `render_event` (Task 4), `ChatClient` (Task 5), `DecisionResponse`.
- Produces:
  - `MemoryEntry(BaseModel)`: `kind: Literal["obs", "self", "meeting", "summary"]`, `tick: int`, `text: str`.
  - `MEMORIES: Registry`. `@MEMORIES.register("full_then_summarize") FullThenSummarize(agent_id: str, budget_tokens: int)` with these methods:
    - `observe(obs: Observation) -> None`: one entry per observed event via `render_event`. The kind is `"meeting"` when the event's phase is meeting or voting, else `"obs"`.
    - `record_decision(kind: str, resp: DecisionResponse, fallback: bool) -> None`: one `"self"` entry, e.g. `"You chose: move to=Lab (plan: …)"`, `"You said: …"`, `"You voted: skip"`, `"(no valid answer; you waited)"`. Beliefs are not stored in memory; the prompt shows the agent's current beliefs separately (Task 4 `beliefs`).
    - `text() -> str`: entries joined by newlines, summaries first.
    - `tokens() -> int`: `len(text()) // 4`.
    - `async compact(summarizer: "Summarizer | None") -> MemorySummary | None`: when `tokens() > budget_tokens`, pick the oldest non-summary `"obs"`/`"self"` entries until the remaining text is ≤ 60% of the budget. If removing all of them is not enough, also take the oldest `"meeting"` entries. Summarize the picked entries into one `"summary"` entry. With `summarizer=None` or a failed call, the method is `"truncate"`: the summary text is `"(N older notes dropped)"`. Returns `None` when under budget.
  - `MemorySummary(BaseModel)`: `agent: str`, `method: Literal["neutral", "self", "truncate"]`, `first_tick: int`, `last_tick: int`, `entries: int`, `input: str` (the exact summarizer input), `text: str`, `error: str | None`.
  - `Summarizer` protocol: `name: Literal["neutral", "self"]` and `async summarize(text: str) -> str`.
  - `ChatSummarizer(client: ChatClient, name, io_log, seat_label)`. Its system prompt is `summarizer.md` from the prompt store (shipped default asks for a factual third-person compression of the notes: who was where and when, what was seen and said, no guesses, no opinions, ≤ 200 words). It runs with `temperature=0.0` and JSON mode off. Add `json_mode: bool | None = None` to `ChatClient.chat`; `None` means use the endpoint setting. It writes a `model_io` record with `purpose: "summary"`.
  - `summary_event(s: MemorySummary, tick: int, phase: Phase) -> NewEvent`: type `memory_summary`, actor = agent, world-only (`visible_to=()`, `public=False`), payload = `s.model_dump()`.

- [ ] **Step 1: Write failing tests**
  - `test_under_budget_no_compact`.
  - `test_compact_neutral_shrinks`: with a 200-token budget and 100 obs entries, the fake summarizer gets the exact concatenated text of the oldest picked entries. Afterwards `tokens() <= budget` and the first entry is a summary.
  - `test_summarizer_input_only_own_observations` (**leak test**): run a scripted bots match for ~20 ticks, feed agent `Blue`'s observations into memory and force a compact. Every line of `MemorySummary.input` must equal `render_event` of an event with `can_see(e, "Blue")`, or be a `"self"` line from `Blue`'s own decisions.
  - `test_meeting_kept_until_forced`: meeting entries survive while obs entries can cover the shortfall, and are summarized only when obs alone cannot.
  - `test_truncate_when_no_summarizer` and `test_truncate_when_summarizer_raises`: method `"truncate"`, `error` set, no exception.
  - `test_summary_event_world_only`: `visible_to == ()`, and `public is False`.
- [ ] **Step 2: Run** `uv run pytest tests/agents/test_memory.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Add preflight: `memory.strategy` is in `MEMORIES`. `memory.summarizer` is `"self"` or a key of `endpoints`, else it falls back to truncate with a printed preflight warning. Unit tests don't print; validate_config returns warnings as `list[str]` (change its return type from `None` and update callers).
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS.
- [ ] **Step 5: Stage** (no commit).

### Task 7: `cli_subprocess` seat (Claude Code and other CLIs)

**Files:**
- Create: `src/tip/agents/seat_cli.py`
- Modify: `src/tip/core/registry.py` (module)
- Test: `tests/agents/test_cli_seat.py`, `tests/agents/fake_cli.py` (a tiny Python script used as the "CLI")

**Interfaces:**
- Produces `@SEATS.register("cli_subprocess") CliSubprocessSeat`: `wants_prompt = True`, `timeout_s` = endpoint/option `timeout_s` (default 120).
  - Config: `seat.endpoint` (with `adapter: cli_subprocess`) or `seat.options` provides `command: list[str]` and `output`.
  - Default command:
    `["claude", "-p", "--output-format", "json", "--tools", "", "--no-session-persistence", "--strict-mcp-config", "--system-prompt-file", "{system_file}"]`
    These flags were checked against the installed Claude Code 2.1.332 `--help`. `--tools ""` means no tools.
  - Per decision:
    - Create a fresh empty temp dir. It is the working directory, so the CLI cannot see match files.
    - Write `system.txt` there and substitute `{system_file}` in the command.
    - Resolve `command[0]` with `shutil.which`. If missing, raise `FileNotFoundError("command not found: <name>")`.
    - Run `asyncio.create_subprocess_exec` with `prompt.user` on stdin (utf-8), and capture stdout/stderr.
    - On timeout, kill the process and re-raise `TimeoutError`. Always delete the temp dir.
  - Output:
    - `"claude_json"`: parse stdout as JSON and return `result`. If `is_error` is true or `result` is missing, raise `RuntimeError("cli error: <subtype or first 200 chars>")`.
    - `"text"`: return stdout.
    - A non-zero exit code raises `RuntimeError("exit <code>: <stderr first 200 chars>")`.
  - Write one `ModelIOLog` record per call (`purpose: "decision"`, `prompt_id`, latency, error, and `usage` from the envelope when present).
  - The environment is inherited. It does not add or log any keys.

- [ ] **Step 1: Write failing tests.** `fake_cli.py` reads stdin and argv, writes what it got to a file named by an env var, then prints a mode-dependent reply.
  - `test_prompt_on_stdin_system_in_file`: the fake saw `user` on stdin and `{system_file}` contents == `system`.
  - `test_cwd_is_empty_temp_and_removed`: the fake records `os.getcwd()` and `os.listdir()`. The listing contains only `system.txt`, and the dir is gone afterwards.
  - `test_claude_json_envelope`: `{"type":"result","is_error":false,"result":"{\"vote\":\"skip\"}"}` → `'{"vote":"skip"}'`.
  - `test_is_error_envelope_raises`.
  - `test_nonzero_exit_raises_with_stderr`.
  - `test_missing_command_message`: `command: ["definitely-not-a-cmd-xyz"]` raises `FileNotFoundError` naming it.
  - `test_timeout_kills`: the fake sleeps 10 s with `timeout_s: 0.5`. `TimeoutError` is raised within 3 s.
  - `test_live_claude` (opt-in): skipped unless `TIP_LIVE_CLAUDE=1`. Send one tiny vote prompt through the default command; the result parses with `parse_and_validate`.
- [ ] **Step 2: Run** `uv run pytest tests/agents/test_cli_seat.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Use `sys.executable` plus the `fake_cli.py` path as the test command.
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS (live test skipped).
- [ ] **Step 5: Stage** (no commit).

### Task 8: Runner integration (prompts, memory, timeouts, per-seat salience)

**Files:**
- Modify: `src/tip/runner/match.py`, `src/tip/agents/decision.py` (`decision_event` gets `prompt_id`)
- Test: `tests/runner/test_ai_runner.py`, and remove the xfail in `tests/agents/test_openai_seat.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `MatchRunner(cfg, seats, log, controller=None, *, data_dir, game_map=None, io_log: ModelIOLog | None = None, summarizers: dict[str, Summarizer] | None = None)`. `summarizers` is a test hook. By default the runner builds a neutral `ChatSummarizer` from `endpoints[memory.summarizer]` (sharing that endpoint's pool from the seats' `SeatContext`, so pass `ctx` too: add `seat_ctx: SeatContext | None = None`). For `"self"` it uses a seat's `client` when the seat has one, else neutral, else none (truncate).
  - Prompts: the runner writes `prompts.jsonl` in `log.path` (`{"id", "agent", "tick", "kind", "attempt", "system", "user"}`, utf-8, `\n`). The id is a counter starting at 1, so it is deterministic.
  - At match start, for AI matches only (any seat with `wants_prompt`), the runner writes `prompt_texts.json` (the prompt store snapshot) and the resolved personalities into `log.path`. A match then records exactly which wording it ran with, even after later edits.
  - The `decision` payload gains `prompt_id: int | None`. `request` keeps the observation and allowed actions, so the inspector can join to `prompts.jsonl` by id.
  - `_decide` flow for an agent whose seat has `wants_prompt`:
    1. Feed the observation to the agent's memory (created lazily from `MEMORIES.get(cfg.memory.strategy)`).
    2. `compact()`. A returned summary becomes a `memory_summary` event, returned alongside the decision event and logged **before** it, in tick order.
    3. Render the prompt from `PROMPTS.get(cfg.prompt.template)` with that seat's resolved `SeatConfig`, `rules_text`, `map_text` and `memory.text()`.
    4. Write it to `prompts.jsonl` and set it on `req.prompt`.
    5. The retry re-renders with `error` and gets a new id.
    6. After the final answer, call `memory.record_decision(kind, parsed, used_fallback)`.
  - Bot seats (`wants_prompt` False) skip memory and prompts entirely, so `events.jsonl` stays byte-identical. `prompt_id` is omitted from the payload when `None`, to keep bots' bytes the same.
  - Timeout (Ruling U): `asyncio.wait_for(seat.decide(req), getattr(seat, "timeout_s", None))`. A timeout gives the error `"seat error: timed out after {t}s"`.
  - Per-seat salience: `should_decide(..., salience=seat_cfg.salience)`.
  - `_decide` now returns `(list[NewEvent], DecisionResponse)`. Update both callers.

- [ ] **Step 1: Write failing tests**
  - `test_fake_openai_full_match`: remove the Task 5 xfail. 8 `openai_compat` seats on the fake transport, `max_ticks: 30`. Assert no fallbacks; `prompts.jsonl` has one line per decision; every decision event's `prompt_id` resolves to a line for the same agent.
  - `test_prompt_matches_observation`: for each prompt line, every rendered observed-event line in its user text traces to an event the agent can see. This repeats the Plan 1 leak test at the prompt level: build the set of `render_event(e, agent)` for visible `e` and check the `## What you remember` lines are a subset (allowing summary and `"self"` lines).
  - `test_timeout_falls_back`: a scripted seat with `wants_prompt=True`, `timeout_s=0.2` and a sleep of 5 s. The decision event shows `retries == 1`, `fallback is True`, and the error contains `"timed out"`. The match continues.
  - `test_summary_logged_before_decision`: budget 50 tokens with the fake summarizer. The `memory_summary` event's seq is below the same agent's next decision seq. The event is world-only.
  - `test_per_seat_salience_used`: a seat with `salience: ["no_intent"]` is never asked for `room_change_observed`.
  - `test_bots_byte_identical`: the bots-classic sha256 is still `60de1fe7…` (compare against a constant in the test).
- [ ] **Step 2: Run** `uv run pytest tests/runner/test_ai_runner.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS, with no xfail left.
- [ ] **Step 5: Stage** (no commit).

### Task 9: CLI, ready-made AI matches, live smoke test, docs

**Files:**
- Modify: `src/tip/cli.py`, `src/tip/runner/preflight.py`, `pyproject.toml` (marker `live`)
- Create: `data/matches/local-classic.yaml`, `data/matches/claude-vs-local.yaml`, `docs/running-ai-matches.md`, `tests/test_live.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Produces:
  - `async ping_endpoints(cfg, ctx) -> list[str]` (errors) in `preflight.py`. It pings each endpoint **used by a seat or the summarizer** with `adapter == "openai_compat"`. For `cli_subprocess` endpoints/seats it checks `shutil.which(command[0])`.
  - `tip match run`:
    - Builds `SeatContext` with a `ModelIOLog` at `<log>/model_io.jsonl`. Create the log folder only after preflight and ping succeed; the `ModelIOLog` opens lazily on first write.
    - Prints preflight warnings.
    - Runs the ping unless `--no-ping`. Any ping error exits 1 with `error: endpoint <name>: <msg>` and leaves no log folder.
    - `--watch` prints a world-view live feed: one line per public event and per meeting speech (`render_event` with viewer `"spectator"`, which renders no "you"), plus each decision's agent and kind with a fallback marker. It's a stopgap until the viewer.
    - At the end it prints `decisions: N, fallbacks: F, retries: R, model calls: C, wall: Ms`.
  - `local-classic.yaml`:
    - Endpoint `local` per the Global Constraints, `preset: lean`, 8 `openai_compat` seats.
    - Personalities, one each in order: detective, opportunist, social, quiet, aggressive, truth_seeker, manipulator, loyalist.
    - A header comment with expected duration ("lean: roughly 10–15+ min on the local server; untuned").
  - `claude-vs-local.yaml`: the same, but Orange is `adapter: cli_subprocess` with personality detective. The header comment says each Claude decision launches a fresh `claude -p` with no tools.
  - `docs/running-ai-matches.md` covers:
    - commands;
    - config layering;
    - endpoints and `api_key_env`;
    - personalities and prompts: defaults vs. `custom/`, how to edit, add and reset (delete the custom file); the web UI will do this from Plan 4;
    - memory knobs;
    - where `events.jsonl` / `prompts.jsonl` / `model_io.jsonl` land;
    - the opt-in live tests;
    - the fairness notes (`cli_subprocess` has no tools, runs in an empty dir, and is stateless).

- [ ] **Step 1: Write failing tests**
  - `test_cli_ping_failure_no_folder`: run `local-classic.yaml` with `--set endpoints.local.base_url=http://127.0.0.1:9/v1` (port 9 refuses connections). Expect exit 1, `error: endpoint local:` in stderr, and the `--out` folder empty.
  - `test_cli_missing_cli_command`: `claude-vs-local.yaml` with `--set endpoints.claude.command=[...]` set to a missing command (use a small override file instead if `--set` can't carry lists). Expect exit 1 naming it.
  - `test_cli_watch_bots`: `bots-classic.yaml --watch` prints at least one `[tick` line and the `decisions:` summary. Bots skip the ping.
  - `test_live_local_one_decision` (in `tests/test_live.py`, skipped unless `TIP_LIVE=1`): one decision against the real local endpoint; it parses.
  - `test_live_local_short_match` (skipped unless `TIP_LIVE=1`): `local-classic.yaml` with `rules.max_ticks=8`. It finishes, and fallbacks are below 25%.
- [ ] **Step 2: Run** `uv run pytest tests/test_cli.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Register the `live` marker in `pyproject.toml`.
- [ ] **Step 4: Run** `uv run pytest -q -W error`. Expected: PASS (live tests skipped). Then the controller runs `TIP_LIVE=1 uv run pytest tests/test_live.py -q` once and records the result in the ledger. A failure here is reported to the owner, not hidden.
- [ ] **Step 5: Stage** (no commit).

---

## Done when

- `uv run pytest -q -W error` is green. The bots-classic `events.jsonl` sha256 is unchanged from Plan 1.
- `uv run tip match run data/matches/local-classic.yaml --watch` plays a full match on the local model with no crash, and writes `events.jsonl`, `prompts.jsonl` and `model_io.jsonl`.
- `claude-vs-local.yaml` runs with one Claude Code seat (verified live once, if the owner allows the CLI calls).
- Plan 3 (match server + `tip seat` for long-running `cli`/`human` seats) can consume `DecisionRequest.prompt` unchanged, and can expose `TextStore` list/get/set/reset for prompts and personalities. Plan 4 builds the start-game UI (pick and edit personalities per seat) and the prompt editor with reset-to-default on top of it.
