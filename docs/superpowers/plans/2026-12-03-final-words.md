# Final Words Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After the match outcome is set, every seat (dead first, then living) gets one in-character public message to the crew, shown on the end card and in the replay.

**Architecture:** A new decision kind `final_words` modelled on `introduce` (one speech per seat, bots pass), run by a new `_final_words_round` in the runner after the main loop. A public `final_words` event feeds a reducer and the UI.

**Tech Stack:** Python (pydantic, FastAPI), pytest, Preact/htm no-build web UI, editable prompt texts in `data/prompts/defaults`.

**Spec:** `docs/superpowers/specs/2026-12-03-final-words-design.md`

## Global Constraints

- Setting `final_words` in `RulesConfig`, default True, label "Final words".
- Event `final_words {who, text, dead}`, public; blank text emits no event; speech capped at `SPEECH_CAP`.
- Order: eliminated players first (seat order), then survivors (seat order).
- Never changes the outcome; bots pass; the bots-classic hash (`BOTS_CLASSIC_SHA` in `tests/runner/test_ai_runner.py`) must not change.
- Step mode: controller checkpoint kind `final_words` after each message.
- Prompt text is plain US English; the AI is told the game is over, who won and why, who the impostors were; to stay in character and treat it as real; the dead speak through a one-message neural link.
- Do not commit. Files in this repo mix LF and CRLF: keep each file's existing line endings (check with `git cat-file blob :path | python -c "import sys;d=sys.stdin.buffer.read();print(d.count(b'\r\n'),d.count(b'\n'))"`), write files as UTF-8. Python: `.venv/Scripts/python.exe`.

## Review Focus

- A seat that is dead and a seat that is alive both get asked, dead ones first (test in Task 1).
- Match ended by a stall timeout (no winner): still asked, prompt says nobody won (Task 1).
- A human who passes, or a blank/oversized reply: no event / cut to cap (Task 1).
- `final_words` off: no extra decisions, no events (Task 1).
- Replay of a match with no `final_words` events (older logs): end card and transcript render unchanged (Task 2).

---

### Task 1: Engine, runner, prompt, seats (core)

**Files:**
- Modify: `src/tip/core/config.py` (RulesConfig, next to `introductions`), `src/tip/core/state.py` (`final_words` dict + reducer next to `introduction`), `src/tip/rules/engine.py` (`final_words` method next to `introduce`), `src/tip/runner/match.py` (`run`, new `_final_words_round`), `src/tip/runner/controller.py` (checkpoint Literal), `src/tip/agents/decision.py` (Kind literal, parsing as for `introduce`), `src/tip/agents/seats.py` (bots return `"{}"`), `src/tip/agents/memory.py` (not remembered / no memory line, as `introduce`), `src/tip/agents/prompt/template.py` (response text for the kind, outcome/roles placeholder), `src/tip/cli.py` (step docs line if it lists kinds)
- Create: `data/prompts/defaults/response_final_words.md`
- Modify: `data/prompts/defaults/reasons.yaml` (`final_words`), `data/prompts/defaults/event_text.yaml` (`final_words` line), `data/prompts/defaults/formats.yaml` if a format is needed
- Test: `tests/runner/test_final_words.py` (new), `tests/rules/test_final_words.py` (new)

**Interfaces:**
- Consumes: the `introduce` path (`MatchRunner._introductions_round`, `Engine.introduce`, decision kind `introduce`, parsed field `speech`).
- Produces: `Engine.final_words(state, agent_id: str, text: str | None) -> list[NewEvent]` (one public `final_words` event with `payload {"who", "text", "dead": bool}`, `[]` for None/blank; text cut to `SPEECH_CAP`; `dead` = not `state.agents[agent_id].alive`); `GameState.final_words: dict[str, str]`; `MatchRunner._final_words_round()`; setting `RulesConfig.final_words: bool = True`; decision kind `"final_words"`.

- [ ] **Step 1: Failing tests.** `tests/rules/test_final_words.py`: `Engine.final_words` returns one public event with `dead` true for a dead seat and false for a living one; `[]` for `None` and `"  "`; text longer than `SPEECH_CAP` is cut; the reducer fills `state.final_words`. `tests/runner/test_final_words.py` (use `tests/runner/test_naming_round.py::_scripted_runner` style, scripted seats with `wants_prompt=True` answering kind `final_words` with `{"speech": ...}`): after a finished match every prompted seat is asked once with kind `final_words`, dead seats before living ones, and `events.jsonl` contains one `final_words` event per speaker; a match ended by the stall timeout still asks (and the prompt text contains "nobody won" wording, whatever the exact words, assert on the winner text you render); `final_words=False` asks nobody and logs no `final_words` event; the bots-classic hash test still passes unchanged.
- [ ] **Step 2: Run them, confirm FAIL.** `.venv/Scripts/python.exe -m pytest tests/rules/test_final_words.py tests/runner/test_final_words.py -q -p no:cacheprovider`
- [ ] **Step 3: Implement** the setting, state field + reducer (event type `final_words`), `Engine.final_words`, the decision kind everywhere `introduce` is handled (grep `introduce` in `src/tip`), `_final_words_round` (called in `run` after the `while self.state.outcome is None` loop and before `finally`, only when `rules.final_words` and the seat is prompted/asked the same way introductions ask; order dead then living; `await self.controller.checkpoint("final_words")` after each), the prompt file and reason text, and the event text line ("<who> (neural link): “text”" for dead, plain for living, via two keyed lines or `final_words[dead=true]` style as other event texts do). The prompt for this kind must state the outcome (winner and reason from `state.outcome`), each player's role, whether this player is dead (neural link, one message), and the speech cap; add a placeholder filled by the template from the state (the observation may need a small read-only field for the outcome and roles: add it to the world-truth only available after the match ended; a living seat must not get roles before the end).
- [ ] **Step 4: Run** the two new test files, then `tests/rules tests/runner tests/agents tests/test_cli.py -q -p no:cacheprovider`. Expected: all pass, bots hash unchanged.

---

### Task 2: Web UI, human seat, docs

**Files:**
- Modify: `src/tip/web/components/DecisionPanel.js` and `src/tip/web/decisionHelpers.js` (kind `final_words` uses the speech box: title "Say your last words", buttons "Say it" / "Pass"; no backstory prefill), `src/tip/web/components/EndCard.js` (list each player's message under their role line, "(neural link)" tag when `dead`; takes an `events` prop; no change when there are none), `src/tip/web/components/Transcript.js` (render `final_words` rows like introductions), `src/tip/web/views/Review.js`, `src/tip/web/views/Live.js`, `src/tip/web/views/Play.js` (pass `events` to EndCard where it is used), `src/tip/web/style.css` if needed, `src/tip/server/` only if the human seat or views whitelist decision kinds (grep `introduce` in `src/tip/server` and `tests/server`), `docs/user-guide.html`, `docs/running-ai-matches.md`, `docs/playing-as-a-cli-agent.md`, `data/ui/defaults/help.yaml`, the new-game screen setting list if settings are listed by hand
- Test: `tests/server/test_final_words_ui.py` (new; follow `tests/server/test_room_talk_ui.py` style for static-file assertions), plus any existing static test that must learn the new kind

**Interfaces:**
- Consumes: Task 1's public event `final_words {who, text, dead}` (also in the seat and world event streams), decision kind `final_words` (request has the same shape as `introduce`: answer is `{"speech": str}`), setting `final_words`.
- Produces: UI only.

- [ ] **Step 1: Failing tests** for the static UI: the DecisionPanel source handles `final_words` with "Say your last words"; Transcript handles the `final_words` type; EndCard renders messages from an `events` prop and the "neural link" tag (the repo has no browser: assert on source and, if `tests/server/test_decision_helpers.py` style node-free helpers exist, on `decisionHelpers.js` exports).
- [ ] **Step 2: Run, confirm FAIL.** `.venv/Scripts/python.exe -m pytest tests/server/test_final_words_ui.py -q -p no:cacheprovider`
- [ ] **Step 3: Implement** the UI and docs described above. Keep EndCard unchanged when no `final_words` events exist (old logs).
- [ ] **Step 4: Run** `tests/server tests/test_cli.py -q -p no:cacheprovider`. Expected: all pass.
