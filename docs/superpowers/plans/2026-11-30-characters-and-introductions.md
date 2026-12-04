# Characters and Introductions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AI and human players invent a character with a backstory (impostors also a secret side), introduce themselves in a round before play, stay in character; the Play screen gets a messages panel.

**Architecture:** Backstory/secret ride on the existing `name` decision (validated via `DecisionRequest.needs`); a new `introduce` decision kind runs in a runner round after naming; engine emits `character_created` (private) and `introduction` (public); the template puts character, secret, rules and all introductions into the system text; front end adds forms and a Messages card.

**Tech Stack:** Python 3, Pydantic v2, pytest, uv; Preact+htm front end (no build).

**Spec:** `docs/superpowers/specs/2026-11-30-characters-and-introductions-design.md`

## Global Constraints

- Do not commit. Never mention Claude/AI as author anywhere.
- Every prompt word lives in `data/prompts/defaults/*` texts, never in Python.
- The backstory prompt asks open questions only: no example answers, no suggested jobs, motives or professions.
- Flavor only: backstories, secrets and introductions have no game effect.
- Bots (no prompt) behave as before except they pass on the introduction.
- User-facing UI text: plain US English for a non-technical reader.
- `uv run pytest -q` full suite passes. The bots-classic determinism sha pinned in `tests/runner/test_ai_runner.py` and `tests/test_cli.py` will change (new introduction decisions); update both pins only after checking the rest of that game is unchanged (same events apart from the new `introduce` decision events and seq numbers).

## Review Focus

1. A prompted seat whose `name` answer lacks a backstory is retried with an error naming the missing field; after the second failure it keeps its color and gets no character (game goes on).
2. A crew player's `name` request never needs a secret; an impostor-team player's does. A crew answer that includes a secret anyway: the secret is ignored, not stored.
3. `self_naming: false` with `backstories: true`: no backstory is asked; introductions still run if on.
4. An empty introduction is a pass: no public event, no crash; a player who passed has no line under `## Introductions`.
5. Human Play screen: a private message arriving while no decision is open appears in the Messages card at once (not only in the feed).

---

### Task 1: Engine, decisions and runner

**Files:**
- Modify: `src/tip/core/config.py` (RulesConfig), `src/tip/agents/decision.py`, `src/tip/rules/engine.py`, `src/tip/core/state.py`, `src/tip/runner/match.py`, `src/tip/agents/memory.py`, `src/tip/agents/seats.py` (only if bots need `introduce` handling), `data/prompts/defaults/event_text.yaml`, `data/prompts/defaults/reasons.yaml`
- Test: `tests/agents/test_decision.py`, `tests/runner/test_naming_round.py`, `tests/agents/test_memory.py`, engine tests near naming (`tests/rules/test_naming.py`)

**Interfaces:**
- Produces: `RulesConfig.backstories: bool = True` (label "Players invent characters", help "Before the game, each AI player writes a short backstory for their character and plays it for the whole game. Flavor only: it changes nothing in the rules."), `RulesConfig.introductions: bool = True` (label "Players introduce themselves", help "Before play starts, each player introduces their character to everyone, one at a time."); `DecisionResponse.backstory: str | None = None`, `DecisionResponse.secret: str | None = None`; `Kind` gains `"introduce"`; `DecisionRequest.needs: list[str] = []`; `Engine.create_character(state, agent_id, backstory: str, secret: str | None) -> list[NewEvent]` (one private `character_created` event, `visible_to=(agent_id,)`, payload `{"agent", "backstory"}` plus `"secret"` only when given); `Engine.introduce(state, agent_id, text: str | None) -> list[NewEvent]` (one public `introduction` event `{"who": agent_id, "text": text}`; `[]` for None/blank); `GameState.characters: dict[str, dict] = {}` (reducer for `character_created`), `GameState.introductions: dict[str, str] = {}` (reducer for `introduction`, insertion order = speaking order). Reason code `introductions`; checkpoint name `introduction`.

- [ ] **Step 1: Write failing tests**
  - `test_name_needs_backstory`: request with `kind="name", needs=["backstory"]`, answer `{"name": "Vela"}` → error contains `backstory`; with `"backstory": "  "` → error; with text → ok.
  - `test_name_needs_secret_for_impostor`: `needs=["backstory","secret"]`, missing secret → error contains `secret`.
  - `test_name_without_needs_unchanged`: `needs=[]`, `{"name": "Vela"}` → ok (bots, backstories off).
  - `test_non_text_backstory_coerced`: `"backstory": {"a": 1}` → coerced to JSON text with a warning, like `name`.
  - `test_introduce_kind`: `kind="introduce"`, `{"speech": "Hello"}` ok; `{}` ok (pass); `fallback("introduce").speech == ""`.
  - Engine: `create_character` event shape/visibility; secret omitted when None; `introduce` public event; blank → `[]`; reducers fill `state.characters` / `state.introductions`.
  - Runner (`tests/runner/test_naming_round.py`, scripted prompted seats): with defaults, a prompted crew seat's name request has `needs == ["backstory"]`, an impostor's `["backstory", "secret"]`; `character_created` follows `agent_named`; a crew answer with a secret stores no `secret`; then one `introduce` request per seat in `cfg.seats` order with reason `introductions`, `introduction` events in that order, before the first free-roam tick; `backstories=False` → `needs == []`, no `character_created`; `introductions=False` → no `introduce` requests; `self_naming=False` → no name requests, introductions still asked.
  - Memory: `character_created` and `introduction` events are not stored as memory entries; `record_decision("introduce", ...)` returns None and stores nothing.
- [ ] **Step 2: Run, verify they fail** — `uv run pytest -q tests/agents tests/runner tests/rules -k "backstory or secret or introduce or introduction or character"` → FAIL.
- [ ] **Step 3: Implement**
  - Validation: for each field in `req.needs`, the answer's field must be non-blank text, else error ``"`<field>` is required"``. Fields not needed are set to None before returning (so a crew secret is dropped).
  - Runner naming round: build the name request with `needs` (prompted seat and `rules.backstories`: `["backstory"]`, plus `"secret"` when the agent's role team is impostor — use the ROLES registry team, never a role-name check). After `agent_named`, if `parsed.backstory`: log `engine.create_character(...)` (secret only if `"secret"` was needed). `_prepare`/`_decide` take `needs` (default empty).
  - Runner introductions round, after naming (also when `self_naming` is false): for each seat in `cfg.seats` order: `_decide(color, "introduce", "introductions", Semaphore(1))`, log events, log `engine.introduce(state, color, parsed.speech)`, `checkpoint("introduction")`.
  - `event_text.yaml`: `introduction: "${who} introduced themselves: “${text}”"`; `character_created: ""` (hidden: the character is in the player's system text).
  - `reasons.yaml`: `introductions: "Before play starts, every player introduces their character to everyone, one at a time."`
  - Random bot: no change needed if `{}` passes; make sure bots never get `needs`.
- [ ] **Step 4: Verify** — new tests PASS; check the bots-classic game is unchanged apart from new `introduce` decision events and seq numbers, then update both sha pins; `uv run pytest -q` PASS.

### Task 2: Prompt texts and template

**Files:**
- Create: `data/prompts/defaults/character_backstory.md`, `character_secret.md`, `character_rules.md`, `response_introduce.md`
- Modify: `data/prompts/defaults/response_name.md`, `system.md`, `session_start.md`/`session_turn.md` only if needed (they follow `user.md`), `src/tip/agents/prompt/template.py`, `src/tip/runner/match.py` (`_render` passes new inputs)
- Test: `tests/agents/test_prompt.py`, runner prompt test

**Interfaces:**
- Consumes: Task 1 (`req.needs`, `state.characters`, `state.introductions`, `state.names`).
- Produces: `PromptInputs.needs: list[str] = []`, `PromptInputs.character: str = ""`, `PromptInputs.secret: str = ""`, `PromptInputs.introductions: list[tuple[str, str]] = []` (agent id, text, speaking order); placeholders `backstory_instructions`, `secret_instructions`, `character`, `secret`, `character_rules`, `introductions`.

- [ ] **Step 1: Write failing tests**
  - `test_name_prompt_asks_backstory_only_when_needed`: `needs=["backstory"]` → `character_backstory.md` text in the system text's answer section; `needs=[]` → absent; `needs=["backstory","secret"]` → `character_secret.md` text present too.
  - `test_backstory_prompt_has_no_examples`: the default `character_backstory.md` (comments stripped) contains no example answer: no `e.g.`, `for example`, `such as`, `like a` (case-insensitive) and no JSON example value other than a placeholder like `<your backstory>`.
  - `test_character_in_system_text`: `character="I came aboard…", secret="I want…"` → both in system under `## Your character`, plus `character_rules.md` text; empty character → no `## Your character` heading at all.
  - `test_introductions_in_system_text`: two introductions → `## Introductions` with one line each, showing the player as the roster shows them (public name and color via `formats.yaml` `player`/`player_self`), in order; none → heading absent.
  - `test_introduce_response_format`: kind `introduce` uses `response_introduce.md` (contains `${speech_cap}` filled with 600).
  - Runner: a prompted seat's free-roam prompt after the rounds has its own backstory and every introduction in `system`.
- [ ] **Step 2: Run, verify they fail.**
- [ ] **Step 3: Implement**
  - `character_backstory.md` (wording is yours, plain, second person; must ask open questions only and give no examples): ask for a `"backstory"` field, about 80–150 words, written in the first person as the character: who you are, why you are aboard this ship, what you want from this voyage, what you left behind, what you fear. Say it is private to the player (others learn only what they choose to tell), that they will believe it and live it for the whole game, that it must fit their personality, and that it gives no special abilities. Never mention or hint at the player's game role in it.
  - `character_secret.md`: ask for a `"secret"` field, about 30–80 words, first person: the hidden reason this character is working against the crew, consistent with the backstory, known only to them, never to be revealed. No examples.
  - `response_name.md`: add `${backstory_instructions}` and `${secret_instructions}` lines (each dropped when empty) after the name field; the JSON example adds `"backstory": "<your backstory>"` only via those inserted texts (keep the base example name-only, and put the extended example lines inside the inserted texts).
  - `character_rules.md`: this is who you are and you believe it completely; everything other players hear from you (speeches, introductions, private messages) is said as this character, in their voice; never step out of character in front of others; your private reasoning may think about the game; your story gives you no special abilities.
  - `response_introduce.md`: JSON with `"reasoning"` and `"speech"`: introduce yourself to everyone as your character, two to four short sentences, at most `${speech_cap}` characters; share what your character would share; give away nothing secret (not your role, not your secret). Empty string to pass. Example `{"reasoning": "<short note>", "speech": "<your introduction>"}`.
  - `system.md`, below `## Your personality`: `## Your character` with lines `${character}`, `Your secret, known only to you: ${secret}`, `${character_rules}`; then `## Introductions` with `The other players introduced themselves (you heard all of this):` is NOT allowed as a fixed line (it would survive with no introductions) — put the lead-in inside the `${introductions}` value via a `formats.yaml` entry `introduction: "- ${player}: “${text}”"` and use one line `${introductions}`.
  - Template: values `backstory_instructions` = fill(`character_backstory.md`) if `"backstory" in needs` and kind `name`; `secret_instructions` likewise; `character`, `secret`; `character_rules` = fill(`character_rules.md`) if character; `introductions` = lines from `formats.yaml` `introduction`. Add new files to `FILES`, placeholders to `PLACEHOLDERS`, `introduction` to the formats fields.
  - Runner `_render`: pass `needs=req.needs`, `character=state.characters.get(agent, {}).get("backstory", "")`, `secret=...get("secret", "")`, `introductions=list(state.introductions.items())`.
- [ ] **Step 4: Verify** — tests PASS; `uv run pytest -q` PASS.

### Task 3: Human UI, Messages panel and docs

**Files:**
- Modify: `src/tip/server/app.py` (`seat_request` adds `"needs": req.needs`), `src/tip/web/components/DecisionPanel.js`, `src/tip/web/components/Transcript.js`, `src/tip/web/views/Play.js`, create `src/tip/web/components/Messages.js`, `src/tip/web/style.css`, `data/ui/defaults/help.yaml` (Play screen help), `docs/user-guide.html`, `docs/running-ai-matches.md`, `docs/playing-as-a-cli-agent.md` (new fields and kind)
- Test: `tests/server/test_seat_views.py` (needs passed), web static tests (`tests/web` or `tests/server/test_web_static.py`) per existing pattern

**Interfaces:**
- Consumes: `req.needs`, kind `introduce`, events `introduction`, `private_message`.

- [ ] **Step 1: Write failing tests** — seat request JSON contains `needs` (`["backstory"]` for a crew human's name turn under defaults); static test that `Messages.js` exists, is imported by `Play.js`, and DecisionPanel handles kind `introduce`.
- [ ] **Step 2: Run, verify they fail.**
- [ ] **Step 3: Implement**
  - Name form: when `request.needs` includes `backstory`, a textarea "Your character's backstory" with help "Who are you, why are you aboard, what do you want? Only you see this; tell others what you like." (≈ 150 words suggested, never cut); when it includes `secret`, a textarea "Your secret" with help "Why your character works against the crew. Only you see this." Submit sends `backstory`/`secret`; button disabled until required fields are filled.
  - Introduce form: title "Introduce yourself", one speech box with the speech-length counter (same wording as speeches), button "Introduce myself", and "Pass" (empty speech).
  - Transcript: `introduction` rows rendered like a speech row with the label "introduced themselves".
  - Messages card (`Messages.js`, on Play under the YouCard): from the seat's events, `private_message` (and `message_received` if present) where `from` or `to` is you; grouped by the other player (display name + swatch), oldest→newest within a group, groups ordered by latest message; messages newer than the last time the card was viewed are marked "New"; empty state "No private messages yet." Above the decision panel, when a decision is open and new messages arrived since the previous decision, show "New private message from <name>: “…”" (each, newest last).
  - Help + docs: Play screen help mentions Messages and character/introduction turns; user guide Play section: character backstory, secret (impostors), introductions, Messages card; settings names in the rules list; running-ai-matches: `rules.backstories`, `rules.introductions`, new prompt texts; playing-as-a-cli-agent: `needs`, `backstory`, `secret`, `introduce`.
- [ ] **Step 4: Verify** — `uv run pytest -q` PASS.
