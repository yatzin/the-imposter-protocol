# Impostor Protocol Web UI — Design (Plan 4)

Date: 2026-11-29. Status: approved by owner 2026-11-29.
Parent spec: `docs/superpowers/specs/2026-11-28-impostor-protocol-design.md` (section 10, Viewer; section 11, Configuration). This document refines and, where stated, overrides that section.

## 1. Intent

The owner wants to run, watch, play and review Impostor Protocol matches without touching a terminal or a YAML file. Today everything works through the `tip` CLI, hand-edited YAML and environment variables. The UI must:

- feel professional;
- need no technical experience to start or use;
- give access to all configuration and allow editing it;
- hold the user's hand with plain explanations at every step;
- offer a good-looking review of a finished match, turn by turn.

Success looks like this: the owner double-clicks one file, a browser tab opens, a first-run screen helps them connect a model server, they set up a game with a wizard, watch it live (or take a seat), and afterwards scrub through the match seeing who did what, and why.

## 2. Goals, non-goals, anti-goals

**Goals**
- One-click start on Windows (double-click launcher).
- Browser UI served by the existing match server (`tip server`), local machine only.
- Every setting that exists in YAML today is reachable and editable in the UI: match setups, seats, endpoints (model servers), API keys, presets, rules, memory, prompt texts, personalities, maps.
- Built-in help: every field has a one-line plain-language explanation; every screen has a short "what this is for" intro.
- Live match view with controls; human play from the browser; full review (replay) of past matches including private reasoning.

**Non-goals (this plan)**
- Remote or multi-user access; anything other than 127.0.0.1.
- A packaged `.exe` (possible later step).
- Animation polish beyond simple token movement; PixiJS.
- Metrics, autopsy, batch comparison, trust graph (Plan 5).
- Mobile layout beyond "does not break".
- Visual map editor (maps are edited as YAML text with validation, plus room layout positions; see 6.6).

**Anti-goals (failure even if it works)**
- Any normal task requiring the terminal, a text editor, or knowing YAML.
- An API key shown back on screen, written to a match folder, a log, or `model_io.jsonl`.
- Secrets (roles, private reasoning, other seats' private events) shown to a human who is currently playing a seat in that match, through the normal UI.
- Game rules duplicated in JavaScript. The browser renders what the server says; it never re-implements folding or validation.

## 3. Constraints

- Existing stack: Python 3 + uv, FastAPI 0.165, starlette 1.10, uvicorn, Pydantic v2. No new Python dependency unless clearly needed.
- No Node.js toolchain for the end user or the developer. Front-end files are plain static files shipped in the Python package.
- Works offline. No CDN at runtime; any third-party JS is vendored with an exact version and its license file.
- Windows 11 is the primary platform; nothing should be Windows-only except the `.bat` launcher.
- Existing CLI, server routes and tests keep working. The suite (606 passed, 3 skipped) stays green.
- Binds 127.0.0.1 only, as today.

## 4. Approaches considered

| Approach | Trade-off | Outcome |
|---|---|---|
| **A. Web app served by the existing FastAPI server + double-click launcher** | Reuses every route and the live WebSocket; one codebase; runs in any browser. Needs Python/uv on the machine (launcher installs uv). | **Chosen by owner** |
| B. A, wrapped in a native window (pywebview) | Feels like a desktop app; one extra dependency. | Deferred; can be layered on A later |
| C. Single HTML file, no server | A browser page cannot run the engine, call models, or save files. Replay-only at best. | Rejected |
| D. Godot or WinForms | Re-implements the UI in another language, still talks HTTP; WinForms is Windows-only. | Rejected (cost) |
| E. Terminal UI (Textual) | Still a terminal; weak map/replay visuals. | Rejected |

**Deviation from parent spec:** the parent spec names "Vite + TypeScript + React + PixiJS". This design uses plain ES modules with Preact + htm (vendored, no build step) and an SVG map instead. Reason: the owner's requirement that running it needs no technical experience, plus no Node toolchain to maintain; an SVG map with 15 rooms does not need a WebGL engine. The `ViewerPanel` plug-in idea from the parent spec is kept (section 7.2). Cost if wrong: a later move to a bundler is a port of view code, not of server code.

## 5. Decisions already made (owner)

- Approach A.
- Human turns have no time limit; the game waits (6.8).
- Taking a seat is optional (watch-only games), and the user can hand their seat to an AI or bot for the rest of the match at any time (6.8).
- API keys are stored in a local file under `~/.tip` (or `$TIP_HOME`), readable only by the user's account, never shown back after saving.

## 6. Design

### 6.1 Launcher and sign-in

- `Start Impostor Protocol.bat` at the repo root:
  1. If `uv` is not found, explain in plain words and ask (Y/N) to install it with the official installer; on N, show where to get it and exit.
  2. Run `uv run tip app`.
- New CLI command `tip app`:
  - If a server is already running (valid `server.json`, `/api/health` answers), reuse it; otherwise start one exactly like `tip server start` (same defaults: 127.0.0.1:8765, `data`, `matches`).
  - Mint a one-time login code and open the default browser at `http://127.0.0.1:<port>/login?code=<code>`.
  - The console window stays open with one line: "Impostor Protocol is running. Close this window to stop it."
- Login code: random, single use, expires after 2 minutes. The server exchanges it for a session cookie (`HttpOnly`, `SameSite=Strict`, path `/`) and redirects to `/`. The admin token never appears in the URL bar, page, or browser history.
- A running server mints codes through a new admin route (`POST /api/login-codes`), so `tip app` can reopen the browser against an existing server.
- The admin dependency accepts either the existing Bearer token or the session cookie.
- Browser safety (local server, but other sites can still target it):
  - Reject requests whose `Host` header is not `127.0.0.1:<port>` or `localhost:<port>` (DNS-rebinding guard).
  - State-changing requests authenticated by cookie must carry a custom header (for example `X-TIP: 1`) and a matching `Origin`; otherwise 403.
- Session lifetime: until the server stops (sessions live in memory). Opening a new tab works; restarting the server needs the launcher again, and the page says so plainly.

### 6.2 API keys (secrets store)

- File: `$TIP_HOME/secrets.json` (default `~/.tip/secrets.json`), written atomically, mode 0o600 where the OS supports it. Maps an env-var-style name to a key: `{"OPENAI_API_KEY": "sk-..."}`.
- Lookup order when a seat needs a key named by `api_key_env`: real environment variable first, then the secrets file. Existing setups keep working unchanged.
- Routes (admin): list names with "set / not set" only; set a key; delete a key. No route ever returns a key value.
- Keys must not appear in logs, `config.yaml`, `model_io.jsonl`, `prompts.jsonl`, error messages, or the event stream. A test pins this.

### 6.3 Model servers (endpoint library)

Today endpoints live inside each match file. To let a wizard pick "my local server" without retyping it:

- New editable store `endpoints` (same defaults/custom/reset layering as prompts and personalities), one YAML file per named endpoint, same fields as `EndpointConfig`.
- Match config: a seat's `endpoint:` name resolves first from the match's own `endpoints:` block, then from the library. The resolved values are written into the match's saved `config.yaml` as today, so old matches stay reproducible.
- The existing `local` and `claude` endpoints in shipped match files are copied into the library as defaults.
- "Test connection" button: calls the existing `ChatClient.ping()` (for `openai_compat`) or `check_commands` (for CLI adapters) through a new admin route, and reports the result in plain words ("Reached the server, but it refused the key").

### 6.4 Editable stores for everything

The UI edits configuration through one uniform store API (the existing `/api/{kind}` routes, extended). Kinds:

| Kind | Today | Change |
|---|---|---|
| `prompts`, `personalities` | layered store, editable | unchanged |
| `setups` (match setups) | flat `data/matches/*.yaml` | becomes a layered store; shipped files are defaults. Exposed as `/api/setups` (not `matches`, which would clash with the live-match routes) |
| `presets` | flat `data/presets/*.yaml` | becomes a layered store |
| `maps` | flat `data/maps/*.yaml` | becomes a layered store |
| `endpoints` | new | layered store (6.3) |

- Every write is validated by the same code the engine uses (config models, map loader, personality checks) before it touches disk; a bad write returns field-level errors and leaves files unchanged (as the current store routes do).
- "Reset to default" removes the custom copy. Shipped defaults are never overwritten; saving a default creates a custom copy with the same name.
- Layout (builder's call, recorded): shipped files move into `data/<kind>/defaults/`, user edits go to `data/<kind>/custom/`, matching prompts and personalities. Existing references such as `map: maps/meridian.yaml` and `preset: lean` keep resolving (custom first, then default), and old literal paths such as `tip match run data/matches/claude-vs-local.yaml` keep working through a fallback that maps them to the store entry of the same name. Docs are updated to the new paths.
- Editing a store affects matches created afterwards only (a match snapshots its config), as today. The UI says so next to Save.

### 6.5 Field help and form generation

- Config models (`MatchConfig`, `SeatConfig`, `RulesConfig`, `EndpointConfig`, memory, personality) get `Field(description=...)` text written for a non-technical reader, plus sensible `title`s, ranges and enums.
- New route `GET /api/schema/{kind}` returns the Pydantic JSON schema. The UI builds forms from it: number fields with ranges, dropdowns for enums and store names (personalities, endpoints, presets, maps), toggles for booleans, a help line under each field.
- Every form also has an "Edit as text" tab showing the YAML with validation on save, for power users.
- Screen intros and longer explanations live in `data/ui/help.yaml` (layered, editable like the other texts), keyed by screen.

### 6.6 Map drawing

- Maps have rooms and corridors but no coordinates. Add an optional `layout:` block to map YAML: room name → `{x, y}` on a 0–100 grid, and optional corridor bend points.
- Ship `meridian.yaml` with a hand-made layout.
- If a map has no layout, the UI computes a simple automatic layout (force-directed, deterministic from the room names) so custom maps still draw.
- The map is SVG: rooms as labeled rounded boxes, corridors as lines, vents marked, cameras marked, players as colored tokens with their chosen names, bodies as markers, active sabotage as a room highlight. Tokens slide between rooms when they move.

### 6.7 Replay and match-state routes

The browser never folds events itself.

- `GET /api/matches/{id}/state?seq=N` returns the world state folded to `seq` (rooms, who is where, alive/dead, roles, bodies, sabotage, task bar, meeting status, winner) in a view-ready shape.
- `GET /api/matches/{id}/state?seq=N&agent=Color` returns what that agent knows at `seq` (their own position, their role, events they could see), using the existing `can_see` rule.
- `GET /api/matches/{id}/events` (existing; add `from_seq`/`to_seq` paging) feeds the transcript and timeline.
- `GET /api/matches/{id}/prompts/{prompt_id}` returns the exact prompt text for a decision (from `prompts.jsonl`), for the inspector.
- Past matches already appear as `archived` in `GET /api/matches`; the list gains summary fields for the history screen (date, setup name, seed, winner, length, seats with names and adapters) read from the match folder.

### 6.8 Human play from the browser

- "Take a seat" when creating a match marks a seat `human`. The UI joins the seat (existing join route) and keeps the seat token in the page's memory.
- The Play screen uses only the seat token, never admin routes (builder's call, recorded: this makes the no-secrets anti-goal testable on the server rather than resting on front-end discipline). New seat-token routes:
  - `GET /api/seat/events` returns only events that seat can see (`can_see`);
  - `GET /api/seat/state` returns that seat's own view (position, role, tasks, known players and bodies), built from the same observation code the AI seats use.
  A test asserts no seat-token route ever returns another seat's private event, a role it should not know, or a `decision` payload.
- Play screen shows: the seat's own map view (only what they know), their role and tasks, their feed, and the decision panel when it is their turn:
  - an action picker built from `allowed_actions` (choices become buttons/dropdowns, hints shown as help);
  - a speech box with the token cap shown as a live counter;
  - a vote picker during meetings;
  - a name picker for the naming step, showing the rules and why a name was rejected;
  - an optional "notes to self" field mapped to `reasoning`.
- Turn timing (owner's decision): no time limit. The match waits for the human, and every other seat waits too. The UI shows a clear "The game is waiting for you" banner on every screen while a decision is pending.
- Leaving and coming back: closing or reloading the tab does not lose the turn. The play screen stores which match and seat it holds (browser storage, per match), re-joins the seat on load to get a fresh token, and picks up the pending decision. The server must keep the pending request across a re-join so it can be answered with the new token.
- Watch-only games (owner's decision): taking a seat is optional. A game with no "You" seat is all AI and bots, and the user just watches (autopilot or step, their choice).
- "Play auto from here" (owner's decision): at any point in a match, the user can hand their seat to an AI for the rest of the game. A dialog asks who takes over: any saved model server with a personality (default: the seat's personality and the first tested server), or a built-in bot. The game then continues on its own (run mode switches to autopilot; the user can switch back to step from the controls). The handover is recorded in the event log, the pending decision (if any) is answered by the new player, and the user's view stays locked to the seat's perspective until the match ends (the "Show secrets" lock rule in this section still applies). Builder decides the mechanism (for example replacing the seat's adapter in the running match); old matches must still replay.
- Rejected answers show the server's reason and let the user fix it (same retry rules as other seats).
- While the user holds a seat in a running match, the UI hides that match's world view, inspector and secrets until it ends. This is an honor-system lock (the same browser holds the admin session); the screen says so.

### 6.9 Screens

Navigation: a left sidebar with Home, New game, Matches, Library, Settings. A help (?) toggle on every screen opens a side panel with the screen's explanation.

1. **Home / first run.** On first launch (no endpoint tested, no key set) a three-step guide: (1) what this app is, (2) connect a model server or choose bots only, (3) start a quick test game (the bots-only setup, runs in seconds). Afterwards Home shows the running match (if any), recent matches, and a "New game" button.
2. **New game wizard.** Steps with a progress bar and Back/Next:
   1. Start from: a saved setup (card per setup with a one-line description) or blank.
   2. Players: an 8-seat grid; per seat choose who plays it: "Bot" (built-in random/scripted), "You", or one entry per saved model server in the endpoint library (for example "Local model (local)", "Claude (claude)", or a keyed cloud server), then personality (with its description), with advanced knobs folded away. (Builder's call: the list comes from the endpoint library so new servers appear without code changes.)
   3. Rules: preset picker (rich / lean, with the parent spec's rough targets, labeled as estimates: rich about 30–60 minutes, lean about 10–15 minutes on the local server; the text lives in the preset's help entry so it can be corrected after real runs), then the rules form with help text, grouped (meetings, tasks, sabotage, voting, naming).
   4. Options: seed (random or fixed, with why you'd fix it), run mode (autopilot vs step), memory.
   5. Review: plain-language summary ("8 players: 6 crew, 2 impostors; 7 local AI, you play Orange; rough estimate 10–15 minutes" — taken from the preset's help text, never computed), validation results, preflight check (connection pings), and "Save as setup" / "Create match".
3. **Live match.** Map (center), transcript and event feed (right), controls bar (bottom: start, pause, resume, step one, step N, autopilot toggle, stop). An inspector drawer opens when a player token is clicked: role, current plan, last reasoning, beliefs, last prompt/response. Perspective switch: World / one player.
4. **Play.** As 6.8.
5. **Matches (history).** Table of all matches (state, date, setup, winner, length), filters, open, delete-with-confirm (move to a `matches/.trash` folder, not a hard delete).
6. **Review.** Same layout as Live, driven by a timeline scrubber instead of the live stream:
   - scrubber with tick marks for kills, meetings, ejections; play/pause at chosen speed; jump to next/previous key moment;
   - map at the selected point; transcript up to that point with the current line highlighted;
   - "Show secrets" toggle (roles, private reasoning, private messages, vote choices) — off by default so the replay can be watched as a mystery;
   - per-player inspector with each decision's prompt, raw response, reasoning, plan, beliefs, retries and fallbacks;
   - end card: winner, reason, role reveal, names.
7. **Library.** Tabs: Setups, Personalities, Prompts, Presets, Maps, Model servers. Each item: form (from schema) and text tab, Save, Reset to default, Duplicate. Custom items are marked.
8. **Settings.** API keys (names with set/not set, add, replace, remove), server info (address, data folder, matches folder), "Open matches folder" button, about/version.

### 6.10 Visual style

Professional, calm, readable: dark and light themes following the OS setting, one accent color, the eight seat colors used only for players, clear typography (system UI font stack plus a monospace for prompts), generous spacing, no clutter. Empty and error states always say what to do next in plain words. The builder chooses exact palette and spacing.

## 7. Architecture

### 7.1 Server side (Python)

- `src/tip/server/web.py`: static file serving for the UI (`/` and `/static/...`), `/login`, session cookie, host/origin guards.
- `src/tip/server/secrets.py`: secrets file read/write; key lookup used by `agents/llm.py`.
- Store routes extended to the new kinds; schema route; endpoint test route; state and prompt routes; seat events route; history summary fields.
- `src/tip/cli.py`: `tip app`.
- Config loader: layered resolution for matches, presets, maps, endpoints; endpoint library lookup.

### 7.2 Browser side

- `src/tip/web/` (shipped as package data): `index.html`, `app.js`, CSS, `vendor/` (Preact + htm, exact pinned versions, license files).
- One small API client module (adds `X-TIP` header, handles 401 by showing "Session ended — restart from the launcher").
- Views per screen; panels (map, transcript, inspector, timeline, controls, decision panel) as reusable components following the parent spec's `ViewerPanel` idea: each panel takes the current match view model and renders; new panels can be added without touching others.
- Schema-driven form component used by the wizard and Library.

## 8. Testing

- Server: pytest with TestClient for every new route, including auth paths (cookie, Bearer, seat token), host/origin guards, login code single use and expiry, secrets never returned or logged, store validation and reset, layered resolution keeping old references working, state folding at a given `seq`, seat-event filtering.
- Regression: full existing suite stays green; bots-classic determinism hash unchanged unless a deliberate change says otherwise.
- Browser: a small smoke test that serves the app and checks pages load and key API calls succeed. A real-browser end-to-end run (Playwright) is optional and marked so it does not run by default.
- Manual walkthrough script added to `docs/user-guide.html`: launcher → first run → quick bots game → review.

## 9. Left to the builder

- Exact palette, spacing, icons (inline SVG, no icon font from a CDN).
- Automatic layout algorithm details.
- Exact help wording (plain language, one line per field).
- How panels share state (a small store module or Preact signals).
- Pagination sizes, debounce timing for scrubbing.
