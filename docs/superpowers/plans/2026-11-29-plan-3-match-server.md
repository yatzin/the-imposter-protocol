# Match Server + `tip` Seat CLI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local match server (REST + WebSocket) that creates, runs, paces and streams matches. External `cli` and `human` seats play through `tip seat join|wait|act`, so Claude Code (or the owner, from a terminal) can take a seat live. The prompt and personality stores are listed, read, edited and reset over HTTP, ready for the Plan 4 UI.

**Architecture:** A `MatchManager` (plain asyncio, no HTTP) owns every match the server knows: its config, `MatchLog`, `RunController`, seats and the runner task. A thin FastAPI app maps routes onto the manager and onto the two `TextStore`s. External seats are a seat adapter whose `decide()` parks the `DecisionRequest` in a mailbox. `tip seat wait` long-polls that mailbox; `tip seat act` submits raw text and gets the runner's verdict through a new optional seat hook, `on_outcome`. The `tip` CLI gains `server`, match-control and `seat` commands that talk to the server with httpx. `tip match run` (offline) and `tip match replay` stay as they are, now sharing setup code with the manager.

**Tech Stack:** Python 3.12 / uv, FastAPI, uvicorn, Pydantic v2, httpx (client + tests), Typer, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-impostor-protocol-design.md` (§5 diagram, §7.2 `cli`/`human`, §7.3 fairness, §9 `tip` CLI, §11 config). Builds on Plan 1 (`docs/superpowers/plans/2026-11-28-plan-1-game-engine.md`) and Plan 2 (`docs/superpowers/plans/2026-11-29-plan-2-ai-seats.md`).

## Global Constraints

- Do not commit, and do not `git add`. The owner commits. This applies to every subagent.
- Never mention Claude or any AI as an author anywhere: code, comments, docs.
- The bots-classic events sha256 stays **b49eba44ee7cbe7846ff47e38651e557b1bbb4a3a97328d62c88eb76c41a6e87**. Tasks 1–6 may not change it. Task 7 (self-naming adds decisions and events at match start) changes it **once** and records the new value. Run `uv run tip match run data/matches/bots-classic.yaml --out <tmp>` twice and compare.
- `uv run pytest -q -W error` passes after every task. Live tests stay opt-in (`TIP_LIVE=1`). No test calls a real model server or the real `claude` binary.
- Seats get exactly what an API seat gets (spec §7.3). The text `tip seat wait` prints is `RenderedPrompt.system` + `RenderedPrompt.user`, unchanged, plus `allowed_actions` and `response_schema`.
- A seat never learns the log folder name (`<timestamp>-<seed>`): seed plus code reveals every role. Seat-facing responses carry only `DecisionRequest.match_id` (the runner's opaque uuid).
- The server binds `127.0.0.1` by default. Every route needs a bearer token: the **admin token** (owner, spectator, full truth) or a **seat token** (seat routes only, for its own seat). Compare tokens with `secrets.compare_digest`.
- Personalities and every prompt text stay editable data with reset-to-default (owner requirement, 2026-11-29). This plan exposes the full `TextStore` API over HTTP: list, get (effective + default + is_custom), set, reset.
- Prompt and personality edits apply to matches **created** after the edit. A match snapshots its texts at creation (`prompt_texts.json`, `personalities.json`).
- A match must never crash or stall because of seat output. An external seat that never answers stalls only where the spec allows it: no timeout in step/play mode unless configured (spec §7.2).
- Windows 11 is the dev machine. Paths go through `pathlib`; subprocess tests use `sys.executable -m tip`.

## Review Focus

1. **Seat token reaching spectator data.** A seat token on `/api/matches/...`, on the WebSocket stream, on store routes, or on another seat's routes gets 401/403, never data. Test: `test_seat_token_cannot_spectate` (Task 4).
2. **The log folder name leaking to a seat.** `wait`/`act` responses contain no folder id or seed. Test: `test_seat_payload_has_no_folder_id` (Task 4).
3. **A seat that disconnects mid-decision.** `tip seat wait` killed after receiving a request, then rerun: it gets the same pending request again (same `prompt_id`). `act` with no pending decision returns 409 with a plain message, not a 500. Tests: `test_wait_is_repeatable`, `test_act_without_pending_409` (Task 4).
4. **Stopping or timing out a match while an external seat waits.** `stop` cancels the runner, closes the log, and `wait` returns `{"state": "stopped"}`. An autopilot external seat with `options.timeout_s` falls back to `wait` and the next decision proceeds. Tests: `test_stop_while_seat_waits`, `test_external_timeout_falls_back` (Tasks 2, 3).
5. **Hostile store names over HTTP.** `../x.md`, `a%2Fb.md`, `CON.yaml`, `nul.md`, `x.exe` all give 400 and touch no file. Test: `test_store_rejects_bad_names_http` (Task 5).

---

## File Structure

| File | Responsibility |
|---|---|
| `src/tip/core/log.py` | + `MatchLog.subscribe(fn)`: listeners called after each append |
| `src/tip/core/textstore.py` | + reject Windows reserved device names |
| `src/tip/runner/match.py` | + `on_outcome` seat hook; external seats skip the decision semaphore |
| `src/tip/runner/setup.py` | `prepare_match`: the shared create path (config, preflight, seats, log, runner) |
| `src/tip/agents/seat_external.py` | `ExternalSeat` (`cli`, `human`): mailbox, submit, outcome, timeout |
| `src/tip/server/manager.py` | `MatchManager`, `MatchHandle`: lifecycle, pacing, events, seat tokens |
| `src/tip/server/auth.py` | token generation, `server.json` read/write |
| `src/tip/server/app.py` | `create_app(manager, admin_token, data_dir)`: FastAPI routes + WS stream |
| `src/tip/server/stores.py` | store routes: prompts and personalities, with validation on write |
| `src/tip/client.py` | `TipClient`: httpx wrapper used by the CLI |
| `src/tip/cli.py` | + `server start`, match control, `seat join/wait/act`; `run` uses `prepare_match` |
| `docs/playing-as-a-cli-agent.md` | the wait → think → act loop for Claude Code / other CLIs |
| `docs/running-ai-matches.md` | + server section, editing prompts over HTTP |
| `data/matches/claude-seat-classic.yaml` | 7 bots + Orange `adapter: cli`, run_mode step |

---

### Task 1: Seams — log listeners, outcome hook, external slot, reserved names

**Files:**
- Modify: `src/tip/core/log.py`, `src/tip/runner/match.py`, `src/tip/agents/seats.py` (protocol docstring), `src/tip/core/textstore.py`, `src/tip/cli.py` (`_watch`, `_monitor` use `subscribe`)
- Test: `tests/core/test_log.py`, `tests/runner/test_outcome_hook.py`, `tests/core/test_textstore.py`

**Interfaces:**
- Produces:
  - `MatchLog.subscribe(fn: Callable[[Event], None]) -> Callable[[], None]`: `fn` runs after each `append`, after the line is flushed, in subscription order. It returns an unsubscribe function. A listener that raises is logged to stderr once and removed. It never breaks `append`.
  - Seat protocol, optional method `on_outcome(req: DecisionRequest, status: Literal["accepted", "retry", "fallback"], error: str | None) -> None`. `MatchRunner._attempt` calls it (if the seat has it) right after `_ask` returns: `accepted` when parsed; `retry` on a failed first attempt (`error` = the parse/seat error); `fallback` on a failed retry. Exceptions from it are swallowed.
  - Seat class attribute `external: bool` (default absent = False). `_attempt` does not acquire `sem` for a seat whose `external` is True: a human's thinking time must not hold the model slot.
  - `TextStore` name validation also rejects names whose stem (case-insensitive, before the first `.`) is one of `CON PRN AUX NUL COM1`–`COM9` `LPT1`–`LPT9` (`ValueError`). Closes Plan 2's parked minor.

- [ ] **Step 1: Write failing tests**
  - `test_subscribe_called_in_order_and_unsubscribe`: two listeners see the same events in seq order; after unsubscribe, the first sees no more.
  - `test_raising_listener_removed`: a listener that raises is dropped; `append` still writes the line; a second listener still runs.
  - `test_on_outcome_statuses`: a `ScriptedSeat` subclass with `on_outcome` recording calls, responses `["garbage", valid]` → `[("retry", <error>), ("accepted", None)]`; responses `["x", "y"]` → `[("retry", …), ("fallback", …)]`.
  - `test_external_seat_skips_semaphore`: with `max_concurrent_decisions: 1`, an `external = True` seat blocked on an `asyncio.Event` does not stop a bot seat in the same `_decide_many` batch from finishing its attempt (assert the bot's `decide` ran before the event is set).
  - `test_textstore_rejects_device_names`: `CON.yaml`, `nul.md`, `Com1.md`, `lpt9.yaml` raise `ValueError`; `console.md` is allowed.
- [ ] **Step 2:** Run them: FAIL.
- [ ] **Step 3:** Implement. Rewrite `cli._watch` and `cli._monitor` on `subscribe` (they currently wrap `append`). Their output must not change; existing CLI tests stay green.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS. Bots-classic sha unchanged (two runs).
- [ ] **Step 5:** No commit.

---

### Task 2: External seats (`cli`, `human`)

**Files:**
- Create: `src/tip/agents/seat_external.py`
- Modify: `src/tip/core/registry.py` (`BUILTIN_MODULES` += `tip.agents.seat_external`), `src/tip/core/config.py` (`MatchConfig.fairness`), `src/tip/runner/preflight.py`
- Test: `tests/agents/test_external_seat.py`

**Interfaces:**
- Consumes: `on_outcome`, `external` (Task 1); `SeatConfig.options`; `RunController`.
- Produces (`seat_external.py`):
  - `@SEATS.register("cli") class ExternalSeat` with class attributes `wants_prompt = True`, `external = True`, `external_context = True`. `@SEATS.register("human") class HumanSeat(ExternalSeat)` with `external_context = False`.
  - `from_config(seat, rng, ctx=None)`: `options.timeout_s: float | None` (default `None`) becomes `timeout_s`.
  - `pending() -> DecisionRequest | None`: the request awaiting an answer, else None.
  - `async wait_pending(timeout: float) -> DecisionRequest | None`: returns at once if one is pending, else waits up to `timeout` seconds.
  - `async submit(raw: str) -> SubmitResult`. It raises `NoPendingDecision` (a `RuntimeError`) if nothing is pending. Otherwise it resolves the waiting `decide()` with `raw`, then awaits the runner's `on_outcome` for that request (up to 10 s). It returns `SubmitResult(status: Literal["accepted", "retry", "fallback"], error: str | None, next: DecisionRequest | None)`. When status is `retry`, `submit` waits up to 5 s for the runner's retry request and returns it as `next`. The runner re-asks only after every first attempt in the same batch is in, so another slow external seat can delay it; then `next` is None and the client calls `wait` for it. Otherwise `next` is None.
  - `decide(req)`: sets pending, awaits the answer, clears pending in a `finally` (also on cancel or timeout).
  - `closed_reason: str | None`: set by the manager on stop/end. A closed seat's `wait_pending` returns None at once.
- `MatchConfig.fairness: Literal["equal", "external_context"] = "equal"`. `validate_config` returns a warning, and `prepare_match` (Task 3, Ruling P3-A) writes `fairness: external_context` into the resolved config, whenever a seat's adapter class has `external_context = True`. `config.yaml` then records it (spec §7.2).
- `hide_human` already keeps seat types out of prompts. Add `test_prompt_has_no_seat_type` (Ruling P3-E): run the same seed twice, with Orange as `human` and then as a `ScriptedSeat(wants_prompt=True)`, giving identical answers both times. Every other agent's prompts must be byte-identical across the two runs.

- [ ] **Step 1: Write failing tests** (drive a real `MatchRunner` with bots plus one external seat, the runner on an asyncio task):
  - `test_external_seat_gets_rendered_prompt`: `wait_pending` returns a request whose `prompt.system`/`prompt.user` equal the matching line in `prompts.jsonl`.
  - `test_submit_valid_accepted`: submitting a valid answer → `status == "accepted"`, the decision event has `fallback: false`.
  - `test_submit_garbage_then_valid`: first submit `"nope"` → `retry` with an error and `next.error` set; second submit valid → `accepted`; the decision event shows `retries: 1`.
  - `test_submit_garbage_twice_falls_back`: → `fallback`; the decision event has `fallback: true`; the match continues.
  - `test_submit_without_pending_raises`.
  - `test_external_timeout_falls_back`: `options: {timeout_s: 0.2}`, never answer → the runner logs a seat-error retry then fallback, and the match reaches its next decision.
  - `test_fairness_flag_warned`: a config with a `cli` seat → `validate_config` warning mentions `external_context`.
  - `test_prompt_has_no_seat_type`.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement. Use one `asyncio.Future` per pending request for the answer and one for the outcome. Requests are copied per attempt, so `on_outcome` finds the outcome future by `req.prompt.id`.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS; sha unchanged.
- [ ] **Step 5:** No commit.

---

### Task 3: Shared setup + `MatchManager`

**Files:**
- Create: `src/tip/runner/setup.py`, `src/tip/server/__init__.py`, `src/tip/server/manager.py`, `src/tip/server/auth.py`
- Modify: `src/tip/cli.py` (`match run` uses `prepare_match`; behavior and output unchanged)
- Test: `tests/runner/test_setup.py`, `tests/server/test_manager.py`

**Interfaces:**
- Consumes: Task 1–2; `load_match_config`, `validate_config`, `check_commands`, `ping_endpoints`, `build_seats`, `SeatContext`, `ModelIOLog`, `MatchLog`, `MatchRunner`, `RunController`.
- Produces (`setup.py`):
  - `class SetupError(Exception)` carrying `messages: list[str]`.
  - `async prepare_match(cfg: MatchConfig, *, data_dir: Path, out: Path, ping: bool = True, controller: RunController | None = None) -> PreparedMatch`. Same order as today's `match run`: validate (warnings collected), build seats and context, load map, then commands/ping (errors → `SetupError`), and only then `MatchLog.create`. It sets the fairness flag (Task 2) before the log writes `config.yaml`.
  - `PreparedMatch` dataclass: `cfg, log, runner, seats, io_log, warnings: list[str]`.
  - `cli.match run` calls it via `asyncio.run`; its messages and exit codes stay byte-identical (existing tests prove it).
  - Ruling P3-B: `tip match run` (offline) rejects configs with an `external` seat class. It fails with `error: seat <color> (<adapter>) needs the match server: tip server start`, exit 1, before any folder exists. Test: `test_run_rejects_external_seat`.
- Produces (`manager.py`):
  - `MatchState = Literal["created", "running", "paused", "ended", "stopped", "failed", "archived"]`.
  - `MatchHandle`: `id` (log folder name), `cfg`, `log`, `controller`, `runner`, `seats`, `state`, `outcome: Outcome | None`, `error: str | None`, `seat_tokens: dict[str, str]` (token → color), `status() -> dict` (id, state, mode, tick, phase, events, seats: [{color, adapter, joined, waiting}], winner/reason when ended, error when failed). `status()` never includes roles while the match runs.
  - `MatchManager(data_dir: Path, matches_root: Path, *, max_running: int = 1, ping: bool = True)`.
    - `async create(config: Path | dict, overrides: dict | None = None) -> MatchHandle`. A `dict` is a whole match document (validated like a file; relative `map` resolves against `data_dir`). Raises `SetupError`.
    - `class Busy(RuntimeError)`, `class NotRunnable(RuntimeError)` (start on a non-`created` or archived match; pacing on a match that is not running/paused). The API maps both to 409.
    - `start(id)`: launches `runner.run()` as a task. More than `max_running` matches in `running`/`paused` raises `Busy`. When the task ends: `ended` with outcome; on exception `failed` with `error`; on cancel `stopped`. In every case it closes `io_log` and sets each external seat's `closed_reason`.
    - `pause(id)`, `resume(id)`, `set_mode(id, mode)`, `step(id, n: int = 1)` (`n` from 1 to 1000). `step` on an autopilot match switches it to step mode first, then releases `n`.
    - `async stop(id)`: cancels the task and awaits it. Idempotent.
    - `list() -> list[dict]`: in-memory matches (status) plus folders under `matches_root` not in memory, as `{"id", "state": "archived"}`, newest first by name.
    - `get(id) -> MatchHandle`: loads an archived folder via `MatchLog.load` on demand (read-only: no runner). Unknown → `KeyError`. Ids must match `^[0-9]{8}-[0-9]{6}-[0-9]+(\.[0-9]+)?$`, else `KeyError` (no path traversal).
    - `events(id, since: int = 0, agent: str | None = None, type: str | None = None) -> list[Event]`. `agent` keeps events that are public or whose `visible_to` contains the agent.
    - `join(id, color) -> str`: new seat token (`secrets.token_urlsafe(24)`); joining again rotates it (the old token stops working). Only seats whose adapter class has `external = True`; others → `ValueError`.
    - `seat_for(token) -> tuple[MatchHandle, str] | None`.
    - `subscribe(id, fn)` → passes through to `MatchLog.subscribe`.
- Produces (`auth.py`):
  - `new_token() -> str`.
  - `tip_home() -> Path`: `$TIP_HOME` or `~/.tip`.
  - `write_server_info(url: str, token: str) -> Path` writes `server.json` `{url, token, pid}`.
  - `read_server_info() -> dict | None`.

- [ ] **Step 1: Write failing tests** (bots configs, `ping=False`, `tmp_path` roots):
  - `test_prepare_match_no_folder_on_error`: an unknown map → `SetupError`; `out` stays empty.
  - `test_run_cli_unchanged`: the existing `tests/test_cli.py` suite passes untouched (no new test; listed so the reviewer checks it).
  - `test_create_start_runs_to_end`: create bots-classic, start, await → state `ended`, winner set, events equal an offline `tip match run` of the same seed (compare event dumps).
  - `test_step_mode_pacing`: run_mode step. After start, no checkpoint passes until `step(id, 3)`. Then exactly 3 checkpoints pass, then it holds. Count checkpoints passed (wrap `controller.checkpoint`), not ticks (Ruling P3-C).
  - `test_step_switches_autopilot_to_step`.
  - `test_pause_resume`.
  - `test_max_running`: a second `start` while one runs raises `Busy`; after the first ends it succeeds.
  - `test_stop_while_seat_waits`: a `cli` seat waits → `stop` → state `stopped`, log closed (file not locked: it can be renamed on Windows), seat `closed_reason` set, `wait_pending` returns None.
  - `test_failed_match_records_error`: monkeypatch the runner's `engine.resolve_tick` to raise `RuntimeError("boom")` → state `failed`, `error` contains `boom`. (Seat errors never fail a match; this covers engine bugs.)
  - `test_list_includes_archived` and `test_get_rejects_bad_id` (`../x`, `20261129-000000-1/../..` → `KeyError`).
  - `test_join_rotates_token` and `test_join_bot_seat_rejected`.
  - `test_events_filter_agent_and_type`.
  - `test_status_hides_roles_while_running`: no role names (`impostor`, `crew`) in the `status()` JSON of a running match.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS; sha unchanged.
- [ ] **Step 5:** No commit.

---

### Task 4: HTTP API — match control, spectator stream, seat routes

**Files:**
- Create: `src/tip/server/app.py`
- Modify: `pyproject.toml` (`uv add fastapi uvicorn`; plain `uvicorn`, no extras unless the WS test needs `websockets`, then add that only)
- Test: `tests/server/test_api.py`, `tests/server/test_seat_api.py`

**Interfaces:**
- Consumes: `MatchManager` (Task 3), `ExternalSeat` (Task 2).
- Produces: `create_app(manager: MatchManager, admin_token: str, data_dir: Path) -> FastAPI`. All JSON. Auth: `Authorization: Bearer <token>`; the WebSocket also accepts `?token=` (browsers can't set WS headers). Missing or bad token → 401. Seat token on an admin route → 403.

| Route | Who | Behavior |
|---|---|---|
| `GET /api/health` | none | `{"ok": true}` (the only open route; no data) |
| `GET /api/configs` | admin | names of `data_dir/matches/*.yaml` |
| `POST /api/matches` | admin | body `{"config": "<name under data/matches>" \| {...doc}, "overrides": {...}}` → 201 status. `SetupError` → 422 `{"errors": [...], "warnings": [...]}`. Warnings are also returned on success. |
| `GET /api/matches` | admin | `manager.list()` |
| `GET /api/matches/{id}` | admin | status |
| `POST /api/matches/{id}/{start\|pause\|resume\|stop}` | admin | status; `Busy`/`NotRunnable` → 409; unknown id → 404 |
| `POST /api/matches/{id}/step` | admin | body `{"n": 1}` |
| `PUT /api/matches/{id}/mode` | admin | body `{"mode": "autopilot"\|"step"}` |
| `GET /api/matches/{id}/events?since&agent&type` | admin | event dumps |
| `WS /api/matches/{id}/stream?since=0&token=` | admin | sends each event dump with seq > since, then live events, then `{"type": "_status", ...status}` when the match leaves running/paused, then closes |
| `POST /api/matches/{id}/seats/{color}/join` | admin | `{"token", "server", "seat": color}` |
| `GET /api/seat/wait?timeout=25` | seat | `{"state": "decide", "request": <SeatRequest>}`; or `{"state": "waiting"}` after `timeout` (max 60); or `{"state": "ended", "winner", "reason"}` / `{"state": "stopped"}` / `{"state": "failed"}` |
| `POST /api/seat/act` | seat | body `{"response": <object or string>}` (an object is `json.dumps`ed; a string is passed raw) → `{"status", "error", "next": <SeatRequest> \| null}`; nothing pending → 409 |

- `SeatRequest` (the only seat-facing request shape): `{match_id, prompt_id, kind, attempt, system, user, allowed_actions, response_schema, error}`. `match_id` is the runner's opaque uuid. `system` and `user` are the rendered prompt verbatim. `attempt` is 1 or 2.
- uvicorn runs one event loop; manager calls are made on it directly. The stream uses an `asyncio.Queue` fed by `manager.subscribe` and unsubscribes on disconnect.

- [ ] **Step 1: Write failing tests** (`fastapi.testclient.TestClient`; bots plus one `cli` seat; `ping=False`):
  - `test_health_open_everything_else_401`: every route in the table without a token → 401 (iterate a list of method+path).
  - `test_create_by_name_and_inline`; `test_create_bad_config_422_lists_errors`.
  - `test_full_match_over_http`: create, start, poll status until `ended`; `events` length equals the folder's `events.jsonl` line count.
  - `test_stream_replays_then_live_then_status`: connect with `since=0` to a step-mode match; receive the setup events; `step` 1; receive more; stop; final message `type == "_status"`.
  - `test_seat_loop_over_http`: join Orange; `wait` → `decide` with a non-empty `system`; `act` with a valid response for its `kind` → `accepted`; continue until the match ends (answer every request with a valid wait/skip-vote/empty meeting response); final `wait` → `ended`.
  - `test_act_retry_returns_next`: `act` `"garbage"` → `status == "retry"`, `next.attempt == 2`, `next.error` non-empty.
  - `test_wait_is_repeatable`: two `wait` calls with no `act` between return the same `prompt_id`.
  - `test_act_without_pending_409`.
  - `test_seat_token_cannot_spectate`: the seat token on every admin route and on the WS → 403 (WS: closed with code 4403); another seat's routes are unreachable (seat routes have no color parameter); an old token after re-join → 401.
  - `test_seat_payload_has_no_folder_id`: the match folder id and the seed string never appear in any `wait`/`act` response body.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS; sha unchanged.
- [ ] **Step 5:** No commit.

---

### Task 5: Store routes — prompts and personalities

**Files:**
- Create: `src/tip/server/stores.py` (an `APIRouter` included by `create_app`)
- Modify: `src/tip/runner/preflight.py` only if a helper must be made public to check one text (keep one source of placeholder rules)
- Test: `tests/server/test_store_api.py`

**Interfaces:**
- Consumes: `prompt_store(data_dir)`, `personality_store(data_dir)`, `Personality`, the Plan 2 placeholder check in `_prompt_text_checks`.
- Produces (admin token only), for `{store}` in `prompts` and `personalities`:
  - `GET /api/{store}` → `[{"name", "is_custom", "has_default"}]` sorted.
  - `GET /api/{store}/{name}` → `{"name", "text", "default": str | null, "is_custom"}`. Unknown → 404.
  - `PUT /api/{store}/{name}` body `{"text": str}` (max 200,000 chars) → `{"name", "is_custom": true, "warnings": [...]}`.
  - `DELETE /api/{store}/{name}` → reset; `{"name", "text": <default>, "is_custom": false}`. Deleting a custom-only name removes it (then 404 on GET).
- Write validation (400 with a plain `detail`, file untouched):
  - Personalities: YAML that parses to a mapping and validates as `Personality`.
  - Prompt `.yaml` files: YAML that parses to a mapping of string → string.
  - Prompt `.md` files: always accepted. Unknown `${placeholders}` come back as `warnings` (same wording as preflight), never a 400.
  - Bad names (`ValueError` from `TextStore`) → 400.

- [ ] **Step 1: Write failing tests**:
  - `test_list_get_set_reset_prompt`: PUT `system.md` → GET shows `is_custom` and the new text, with `default` still shipped; DELETE → back to default.
  - `test_put_md_unknown_placeholder_warns`: `${nope}` → 200 with a warning naming `nope`.
  - `test_put_bad_yaml_400_untouched` (prompts `event_text.yaml` set to `"- a list"`), and `test_put_bad_personality_400` (`message_budget_multiplier: "lots"`).
  - `test_new_custom_personality`: PUT `pirate.yaml` → listed with `has_default: false`; a match created with `personality: pirate` loads it; DELETE → gone.
  - `test_store_rejects_bad_names_http`: `..%2Fx.md`, `a%2Fb.md`, `CON.yaml`, `nul.md`, `x.exe` → 400 or 404 (route never reaches the file system), and no file appears under `data_dir`.
  - `test_edit_applies_to_new_matches_only`: create match A, PUT a custom `system.md`, create match B → A's `prompt_texts.json` has the shipped text, B's has the custom text.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement. Tests use a copy of `data/` in `tmp_path`, never the real `data/prompts/custom/`.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS.
- [ ] **Step 5:** No commit.

---

### Task 6: `tip` CLI — server, match control, seat commands, docs

**Files:**
- Create: `src/tip/client.py`, `docs/playing-as-a-cli-agent.md`, `data/matches/claude-seat-classic.yaml`
- Modify: `src/tip/cli.py`, `docs/running-ai-matches.md`
- Test: `tests/test_client_cli.py`, `tests/test_server_e2e.py`

**Interfaces:**
- Consumes: `create_app`, `MatchManager`, `auth` (Tasks 3–5).
- Produces:
  - `TipClient(server: str, token: str, transport: httpx.BaseTransport | None = None)` with one method per route in Task 4/5. Raises `TipError(message)` with the server's `detail`/`errors` text on any non-2xx response, and on connection failure (`"cannot reach the match server at <url>; start it with: tip server start"`).
  - Admin commands find the server from `--server`/`--token`, then `$TIP_SERVER`/`$TIP_TOKEN`, then `read_server_info()`.
  - `tip server start [--host 127.0.0.1] [--port 8765] [--data data] [--out matches] [--max-running 1] [--no-ping]`. It writes `server.json`, prints the URL and where the token file is (never the token itself), and runs uvicorn. A non-loopback `--host` prints a warning that anyone on the network who gets the token controls the server.
  - `tip match create <config> [--set k=v ...]` prints the id plus any warnings. `<config>` is a path to a YAML file (sent inline) or a name under `data/matches`.
  - `tip match start|pause|resume|stop|status <id>`, `tip match step <id> [--n N]`, `tip match mode <id> autopilot|step`, `tip match list`.
  - `tip match log <id> [--agent X] [--type T] [--since N]` prints one line per event: `seq tick type actor payload-json`.
  - `tip seat join <match> <seat>` (admin) prints the seat token and a ready-to-paste line: `tip seat wait --server <url> --token <T>`.
  - `tip seat wait --token T [--server URL] [--json]`. It loops `wait?timeout=25` until `decide` or a terminal state. On `decide` it prints `system`, a blank line, `user`, then the allowed actions and the response schema (or the raw `SeatRequest` with `--json`). Exit 0 on decide; on ended/stopped/failed it prints the state (and winner) and exits 3, so a loop can stop.
  - `tip seat act --token T [--server URL] --json '<response>'` (or `--file path`) prints `accepted`, or `rejected: <error>` followed by the retry prompt when `next` is set (else a line saying to run `tip seat wait` for it) (exit 2), or `fallback: <error>` (exit 2).
- `docs/playing-as-a-cli-agent.md` (owner-facing plain English, plus a block to paste into Claude Code):
  - Start Claude Code in a new empty folder, not the repo.
  - The loop: `tip seat wait`, read the prompt, answer with one JSON object, `tip seat act`; repeat until wait exits 3.
  - Don't read match files or the repo, and don't call admin commands. Spec §7.3 says this is instruction-only; state that plainly as a known limitation.
- `docs/running-ai-matches.md` gains: starting the server, step-through from the terminal, joining a seat yourself, editing or resetting prompts and personalities over HTTP (`curl` examples with `$TIP_TOKEN`), and that edits apply to matches created afterwards.
- `data/matches/claude-seat-classic.yaml`: `preset: lean`, `run_mode: step`, 7 `random` seats and Orange `adapter: cli`.

- [ ] **Step 1: Write failing tests**:
  - `tests/test_client_cli.py`, which runs the CLI through `CliRunner` with `TipClient` on `httpx.ASGITransport`-backed sync transport (or the app in a background uvicorn thread on a free port, whichever works with `-W error`):
    - `test_create_start_status_log`.
    - `test_seat_wait_prints_prompt_then_act_accepted`.
    - `test_seat_act_rejected_exit_2_prints_retry_prompt`.
    - `test_seat_wait_exit_3_when_stopped`.
    - `test_admin_command_without_server_friendly_error` (exit 1, message names `tip server start`).
  - `tests/test_server_e2e.py::test_server_subprocess_seat_game`. Start `sys.executable -m tip server start --port <free> --no-ping` with `TIP_HOME=tmp_path` and a temp `--out`. Create `claude-seat-classic` with `--set run_mode=autopilot`, join Orange, start, then drive Orange with `tip seat wait --json` / `tip seat act` subprocesses (answer `wait`, skip vote, empty meeting response) until wait exits 3. Assert `tip match status` says `ended`. Kill the server in a `finally`. Mark it `@pytest.mark.slow` only if it takes over 20 s, and keep it in the default run.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS. Report suite time. Manual smoke, in the report: `tip server start` in one terminal; `tip match create claude-seat-classic`, `join`, `start`, `seat wait` and `seat act` for two decisions by hand in another.
- [ ] **Step 5:** No commit.

---

### Task 7: Agents name themselves (owner addition, 2026-11-29)

Owner: "I want the agents in the game to name themselves. Some consideration should be made in their names since they will be public names. But after they are given their character, they can name themselves."

**Design:** after setup assigns roles and personalities, and before the first free-roam tick, each agent makes one `name` decision. The agents go one at a time in seat order, and each sees the names already taken. The prompt says plainly that the name is public: every player sees it for the whole game, it's how others address and vote for them, so choose with that in mind. The engine validates the name. An invalid name gets the usual one retry with the error, then falls back to the seat color. The color stays the internal id everywhere (events, config, logs). Names are display text: agents see each other as `Name (Color)` in the roster and by name in event lines, and may answer with either name or color.

**Files:**
- Modify: `src/tip/agents/decision.py` (`Kind` += `"name"`; `DecisionResponse.name: str | None`; agent references resolve names), `src/tip/rules/engine.py` (`name_agent`), `src/tip/core/state.py` (`GameState.names`), a reducer for `agent_named`, `src/tip/core/config.py` (`RulesConfig.self_naming: bool = True`, `RulesConfig.reserved_names: list[str]`), `src/tip/runner/match.py` (naming round), `src/tip/agents/seats.py` (`RandomSeat` names itself), `src/tip/agents/prompt/{render,template}.py` (names in roster and event lines), `src/tip/cli.py` (`--watch` feed shows names), `src/tip/server/manager.py` (`status()` seats gain `name`)
- Create: `data/prompts/defaults/response_name.md`; add `agent_named` to `data/prompts/defaults/event_text.yaml`
- Modify: `docs/playing-as-a-cli-agent.md`, `docs/running-ai-matches.md` (the naming step; `rules.self_naming`)
- Test: `tests/rules/test_naming.py`, `tests/runner/test_naming_round.py`, additions to `tests/agents/test_prompt.py`

**Interfaces:**
- `GameState.names: dict[str, str]` (agent id → public name). `display_name(state, agent_id) -> str` returns the name, else the id.
- `Engine.name_agent(state, agent_id, name: str | None) -> tuple[list[NewEvent], str | None]`. It returns `([agent_named event], None)` on success, or `([], error)` on an invalid name. A `None` name (the fallback) emits `agent_named` with `name = agent_id` and `fallback: true`. The `agent_named` event is public: `{agent, name, fallback}`.
- Name rules (`validate_name(name, state, cfg) -> str | None` returns the error text shown to the agent):
  - Strip surrounding whitespace. Length 2–20 characters.
  - The first character is a letter. The rest are letters, digits, space, `'` or `-` (Unicode letters allowed).
  - Unique, case-insensitive, among names taken so far.
  - Not equal to another seat's color (its own color is allowed).
  - Contains no reserved word as a whole word, case-insensitive. Reserved words are every `ROLES` registry name, plus `rules.reserved_names`, default `["skip", "you", "nobody", "everyone", "system", "narrator", "host", "crewmate"]`. No role names are hard-coded.
- Runner: when `rules.self_naming`, after `engine.setup()` it runs `_decide(agent, "name", "naming")` per seat, in `cfg.seats` order, one at a time. The validation error drives the normal retry. The fallback is `None`, which means the color. No tick passes, and a `checkpoint("naming")` follows each naming decision, so step mode can pace it. Add `"naming"` to the `RunController.checkpoint` kind `Literal` (Ruling P3-D). When `self_naming` is false, no naming decisions and no events.
- The `name` kind has no `allowed_actions`. `response_name.md` asks for `{"reasoning": "...", "name": "..."}` and fills `${taken_names}`. Wording is the implementer's draft and stays model-neutral. It must state: the name is public and permanent for this match; others will see it and address and vote by it; it should fit the character; it must not give away secret information; plus the length and character rules.
- Display: the template roster shows `Name (Color)` for every agent, and `you` for the viewer as today. `EventRenderer` substitutes an agent id with its display name (`you` for the viewer, as now). Vote, `address`, `beliefs` keys and agent-valued action args accept a name or a color, case-insensitive, and normalize to the color before validation.
- `RandomSeat` answers `name` with a seeded pick from a fixed list of 16 original, neutral names in `seats.py`. `ScriptedSeat` with no queued answer falls back as usual.
- External seats (Task 2) need no change: the `name` kind reaches `tip seat wait` like any other kind. Update the seat-loop test helpers from Tasks 4 and 6 (`test_seat_loop_over_http`, `test_server_subprocess_seat_game`) so they answer `name` decisions too.

- [ ] **Step 1: Write failing tests**:
  - `test_validate_name_rules`: `"Vex"` ok; `"V"` too short; 21 chars too long; `"9lives"` bad first character; `"Vex!"` bad character; `"vex"` after `"Vex"` taken → duplicate; `"Blue"` for Red → color; `"Captain Impostor"` → reserved (role name from `ROLES`); `"Skip"` → reserved; `"Ré"` ok.
  - `test_name_agent_events`: success → one public `agent_named` event; a `None` name → name = color, `fallback: true`.
  - `test_naming_round_order_and_taken_names`: scripted seats; the second agent's prompt `user` text lists the first agent's name; `prompts.jsonl` ids follow seat order; a duplicate gets a retry carrying the duplicate error, then falls back to color after a second failure.
  - `test_names_in_prompts`: after naming, a later free-roam prompt's roster shows `Vex (Red)` and an event line shows `Vex`, not `Red`, for another agent.
  - `test_vote_by_name`: a vote `"vex"` resolves to Red.
  - `test_self_naming_off`: `rules.self_naming: false` → no `name` decisions, no `agent_named` events.
  - `test_no_name_event_leaks_role`: across 50 random-seat seeds, no prompt text contains another agent's role.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q -W error`: PASS. Bots-classic sha changes once. Record the new value (two identical runs) in the report, and update hard-coded old shas in tests.
- [ ] **Step 5:** No commit.

---

## After this plan

- The owner can run Claude Code as a live `cli` seat. That needs the owner's consent; it uses their account. `cli_subprocess` stays the default for Claude in autopilot.
- Plan 4 (web viewer) consumes `/api/matches/*`, the WS stream, the seat routes (play mode = a `human` seat), and the store routes (start-game personality picker; prompt editor with reset). Plan 4 may add a catalog route (maps, presets, adapters) when its UI needs one.
- Plan 5 (metrics/autopsy/batch) adds `tip match autopsy` and `tip batch`. Batch refuses `fairness: external_context` unless forced (spec §7.2).
