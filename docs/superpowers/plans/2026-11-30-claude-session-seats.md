# Claude Session Seats Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude Code seats keep one ongoing `claude` conversation per player, sending only what is new after the first call, to cut token cost.

**Architecture:** The prompt template also renders session texts (stable system, full start, short turn) for seats that want sessions; the runner passes the new events; the `cli_subprocess` seat picks start (`--session-id`) or turn (`--resume`) and starts over on failure or when the context grows too big.

**Tech Stack:** Python 3, Pydantic v2, asyncio subprocess, pytest, uv.

**Spec:** `docs/superpowers/specs/2026-11-30-claude-session-seats-design.md`

## Global Constraints

- Do not commit. Leave changes in the working tree.
- Never mention Claude/AI as author anywhere (comments, docs).
- Every prompt word lives in `data/prompts/defaults/*` texts, never in Python (template module doc).
- Non-session seats and bots: behavior and bytes of `events.jsonl` / `prompts.jsonl` unchanged.
- Run tests with `uv run pytest -q`; full suite must pass.
- Docs/code in normal prose; user-facing wording plain (no jargon) like existing help texts.

## Review Focus

1. Session seat whose call times out or errors: next call must start a new conversation (new uuid, start text), never `--resume` a broken id.
2. Retry after a rejected answer: turn text has the error and no repeated events; same session id.
3. A custom `command` that already contains `--no-session-persistence` or `--model`: session mode removes the former; model rule unchanged.
4. Session off (`session: false`, or a seat with no endpoint): command, cwd and stdin exactly as today.
5. Edited/missing `session_turn.md` in the custom layer: render never crashes (empty text is allowed, preflight reports unknown placeholders as for other texts).

---

### Task 1: Session texts in the template and runner

**Files:**
- Create: `data/prompts/defaults/session_start.md`, `data/prompts/defaults/session_turn.md`
- Modify: `src/tip/agents/prompt/template.py` (RenderedPrompt, PromptInputs, DefaultTemplate), `src/tip/agents/prompt/__init__.py` (export `SessionPrompt`), `src/tip/runner/match.py` (`_render`)
- Test: `tests/agents/test_prompt_template.py` (or the existing template test file), `tests/runner/` (existing runner test file for prompts.jsonl)

**Interfaces:**
- Produces: `class SessionPrompt(BaseModel): system: str; start: str; turn: str`; `RenderedPrompt.session: SessionPrompt | None = None`; `PromptInputs.session: bool = False`; `PromptInputs.new_events: str = ""`; placeholder `new_events`; seat attribute `wants_session: bool` read with `getattr(seat, "wants_session", False)`.

- [ ] **Step 1: Write failing tests**
  - `test_session_texts_rendered_when_asked`: render with `session=True, new_events="[tick 3] X saw Y"`; assert `p.session is not None`; `"## How to answer" not in p.session.system`; `p.session.system` equal for kinds `free_roam` and `vote` of the same seat; response format text (e.g. `"Reply with exactly one JSON object"`) in `p.session.start` and `p.session.turn`; `"## What you remember" in p.session.start` and not in `p.session.turn`; `"[tick 3] X saw Y" in p.session.turn`; `"## Right now" in p.session.turn`.
  - `test_no_session_texts_by_default`: `session` omitted → `p.session is None`, and `p.system`/`p.user` identical to a render before this change (compare against a render with `session=True`: same `system` and `user`).
  - `test_session_turn_on_retry`: `session=True, error="bad json", new_events=""` → retry text (`"Your previous answer was rejected: bad json"`) in `p.session.turn` and no `"## Since your last turn"` heading.
  - `test_missing_session_texts_render_empty`: template built from texts without the two session files → `p.session.start == ""` and no exception.
  - Runner test: a match with one seat class having `wants_session = True` (subclass a test prompted seat) writes `"session"` dict (`system`, `start`, `turn`) in its `prompts.jsonl` lines and the `DecisionRequest.prompt.session` it receives is set and `new_events` lines appear in `turn` (an event it observed); a normal prompted seat's lines have no `"session"` key.
- [ ] **Step 2: Run, verify they fail** — `uv run pytest -q tests/agents tests/runner -k session` → FAIL.
- [ ] **Step 3: Implement**
  - `session_start.md` = `user.md` content with, before `${retry}`, `## How to answer\n${response_format}`. Same editing-notes comment style.
  - `session_turn.md`: `## Since your last turn\n${new_events}` then `user.md`'s sections from `## Right now` through `## Allowed actions` unchanged, then `## How to answer\n${response_format}`, then `${retry}`.
  - Template: add both to `FILES`, `new_events` to `PLACEHOLDERS`, `"new_events": inp.new_events or None` in `values`. In `render`, when `inp.session`: `SessionPrompt(system=fill(system.md, {**v, "response_format": ""}), start=fill(session_start.md, v), turn=fill(session_turn.md, v))`. Update module doc.
  - Runner `_render`: `session = getattr(self.seats[agent], "wants_session", False)`; `new_events = "" if retry else "\n".join(line for ev in req.observation.events if (line := render_event(ev, agent, self._renderer)))` (same rendering memory uses); pass both. Add `"session": prompt.session.model_dump()` to the `prompts.jsonl` record only when `prompt.session` is set.
- [ ] **Step 4: Run tests** — the new tests PASS; `uv run pytest -q tests/agents tests/runner tests/server` PASS.

### Task 2: Session mode in the CLI seat

**Files:**
- Modify: `src/tip/core/config.py` (EndpointConfig), `src/tip/agents/seat_cli.py`, `data/endpoints/defaults/claude.yaml`, `tests/agents/fake_cli.py`
- Test: `tests/agents/test_cli_seat.py`

**Interfaces:**
- Consumes: `RenderedPrompt.session` (Task 1).
- Produces: `EndpointConfig.session: bool = False` (label "Keep one conversation per player", help: "For Claude Code: each player keeps one ongoing conversation and is sent only what is new, which costs much less. Turn off to start fresh every turn."), `EndpointConfig.session_max_tokens: int = 60000, ge=1000` (label "Conversation size limit", help: "When a player's conversation grows past this many tokens, it starts over with a fresh briefing."); `CliSubprocessSeat.wants_session` (instance attribute = `endpoint.session`); module constant `SESSION_DIR = Path.home() / ".tip" / "seat-sessions"`.

- [ ] **Step 1: Write failing tests** (monkeypatch `seat_cli.SESSION_DIR` to `tmp_path / "sess"`; fake CLI appends each call's `seen` to a JSON-lines file when `TIP_FAKE_LOG` is set; request prompts built with `RenderedPrompt(id=..., system="SYS", user="USR", session=SessionPrompt(system="SSYS", start="START", turn="TURN"))`)
  - `test_session_first_call_starts_then_resumes`: two decides → call 1 argv has `--session-id <u>` and stdin `START`, system file text `SSYS`; call 2 argv has `--resume <u>` (same `u`, valid uuid) and stdin `TURN`, system `SSYS`; both cwd == SESSION_DIR; `--no-session-persistence` in neither.
  - `test_session_error_starts_over`: call 1 ok, call 2 fake mode `fail` (raises), call 3 ok → call 3 uses `--session-id` with a new uuid and stdin `START`. Same for timeout (mode `sleep`, `timeout_s: 0.5`).
  - `test_session_restarts_past_size_limit`: fake mode `big` returns usage `{"input_tokens": 10, "cache_read_input_tokens": 70000, "cache_creation_input_tokens": 0, "output_tokens": 5}` → next call starts a new conversation; with usage under 60000 it resumes.
  - `test_session_off_unchanged`: `session` false → argv equals today's (`--no-session-persistence` kept, no `--session-id`), stdin `USR`, cwd temp removed.
  - `test_session_without_session_texts_uses_full_prompt`: `session: true` but `prompt.session is None` → behaves as session off for that call.
  - `test_session_io_log_marks_mode`: io log records have `"session": "start"` then `"resume"`; absent when off.
  - `test_claude_endpoint_default_has_session`: loading `data/endpoints/defaults/claude.yaml` gives `session is True`.
- [ ] **Step 2: Run, verify they fail** — `uv run pytest -q tests/agents/test_cli_seat.py` → FAIL.
- [ ] **Step 3: Implement**
  - Seat keeps `self._session_id: str | None` and `self._resume_ok: bool`. In `decide`, session mode when `self.endpoint.session and req.prompt.session is not None`. Resume when `_session_id` set; else new `uuid4`. Args: command minus `--no-session-persistence`, plus `["--resume", id]` or `["--session-id", id]`; system file text `session.system`; stdin `turn` or `start`; cwd `SESSION_DIR` (create with `mkdir(parents=True, exist_ok=True)`); system file in a per-call temp dir (removed after).
  - Any exception in the call (process error, timeout, parse error) sets `_session_id = None` before re-raising. After success, if `usage` input + cache_read + cache_creation tokens > `session_max_tokens`, set `_session_id = None`.
  - `_run` takes the cwd and argv extras as parameters; non-session path keeps today's temp cwd behavior.
  - io log record `"session": "start" | "resume"` only in session mode.
  - `claude.yaml`: add `session: true`.
- [ ] **Step 4: Run tests** — `uv run pytest -q tests/agents tests/server tests/core` PASS.

### Task 3: Documentation

**Files:**
- Modify: `docs/user-guide.html`, `docs/running-ai-matches.md`, `data/ui/defaults/help.yaml` (only if it has model-server field entries)

- [ ] **Step 1:** User guide (Library → Model servers part and the Claude Code seats note): describe **Model name** (e.g. `claude-haiku-5-5` cheapest; empty = Claude Code default), **Keep one conversation per player** (on for `claude`; much cheaper; turn off to start fresh every turn), **Conversation size limit**; note session files are kept by Claude Code under its own folder and cleaned up by it. Same facts briefly in `running-ai-matches.md`. Plain wording, no AI author lines.
- [ ] **Step 2:** `uv run pytest -q tests` full suite PASS (docs tests, if any, included).
