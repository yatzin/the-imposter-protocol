# Modern interface (UI v2) — design and status

Date: 2026-12-04. Status: implemented, uncommitted.

## Goal

A second, game-grade interface for Impostor Protocol that sits beside the original ("Classic")
one. Same server, routes, game state and engine; only the presentation differs. Switching never
touches a match.

## Findings that shaped it

- Frontend: Preact + htm, no build step, ES modules served from `src/tip/web/`. Hash routes
  (`router.js`). Tests read many classic files by string (`tests/server/test_seat_views.py`,
  `test_web_static.py`, ...), so classic files are left alone.
- Classic match screens hold their data loops inside the view (`views/Live.js`, `views/Play.js`).
- Information leaks are guarded by route discipline: the seat screen may only use `/api/seat/*`,
  the join and the match status. The modern seat screen follows the same rule (tested).
- Classic usability problems: the map shares a card with a player list and a key paragraph; the
  decision panel is a long form above the map, so the page scrolls; actions are dropdown forms;
  the chat and transcript compete in one narrow column; nothing explains what a room offers.

## Architecture

- `uiVersion.js`: the choice (`localStorage["tip.ui"]`: `modern` default, or `classic`).
  `app.js` imports `v2/main.js` only when modern is chosen and falls back to classic if it fails.
  Switching reloads on the same route; a seat page re-joins (as a reload always did), so the
  pending decision survives. Both Settings screens offer the switch.
- `v2/game/` (state, no markup): `useSeat` (seat protocol, mirrors `views/Play.js`),
  `useLiveMatch` (spectator stream/poll, mirrors `views/Live.js`), `useSeatWatch` (after
  handover), `useMatchStatus` (controls via the classic `controlAction`), `useNotes` (notes via
  `decisionHelpers.js`), `station.js` (room intelligence from the map), `feed.js` (event kinds).
- `v2/ui/`: icon set (SVG, one drawing style), operative avatars (SVG, a silhouette per seat
  color), kit (buttons, pills, meters, tabs, drawer, overlay).
- `v2/match/`: HUD frame + status bar, turn controls, station map, identity, roster, comms,
  event log, action dock, meeting stage, name form, room panel, station directory, end overlay.
- `v2/screens/`: Home, Matches, Watch, Play, Settings. New game, Library and the replay reuse the
  classic screens inside the modern shell, restyled by `css/compat.css`.
- Styles: `v2/css/{tokens,base,hud,map,panels,screens,compat}.css`, every rule scoped under
  `html.ui-modern` (tested), so the classic look is unchanged.

Known duplication: the seat and live data loops exist in both `views/` (classic) and `v2/game/`
(modern). Moving the classic screens onto the `v2/game` hooks would remove it but means editing
files the classic tests pin; left as a follow-up.

## Design system

Dark station console. Amber = you and primary actions; cyan = information and selection; red =
threats; violet = meetings; green = progress and running. Bahnschrift (display, labels),
Segoe UI Variable (text), Cascadia Mono (ticks). 4 px spacing scale, chamfered buttons, corner
brackets on the stage. Motion: CSS only, short, and off under `prefers-reduced-motion`.

## Match HUD

One viewport at 1920×1080 and 1440×900 (no page scroll; panels scroll inside). Top: phase,
tick, alive (not known to be out), crew task meter, sabotage countdowns, turn controls
(start/pause/resume, step 1 / N, autopilot switch, stop with confirm; Space and "." shortcuts).
Left: dossier (identity, role and goal, location, current action, partners, objectives with
locations, powers, nanobots, character, private notes) or, watching, the view picker and crew
manifest. Center: the map, with the action dock (one button per offered action; arguments in a
tray; room arguments light up rooms on the map; heavy actions confirm) or the meeting stage
(speech with cap meter and address chips; vote cards then confirm). Right: Comms / Log / Crew
tabs (Watch: Log / Player, the classic inspector). Below 1180 px the panels reflow; on phones the
map comes first and the page scrolls.

## Station intelligence

Room panel (drawer) and directory (overlay: search, capability filters, distance groups, map,
detail). Two marked layers: Permanent (from the map: tasks with kind and time, camera monitor,
watched corridors, life monitor, access log, map table, hiding spot, repair points, emergency
button, connections, route and hops from you) and Live (only the viewer's view model: who is seen
here, bodies, active repairs, comms outage, doors sabotage, recent events this viewer saw).
Vents show only when the view model carries vents (impostor or World view).

Not in the game, so not shown: per-room doors, lockable doors as a room property, camera
disabling (only comms sabotage stops the feed), room descriptions, decks or areas.

## Verification (2026-12-04)

- `uv run pytest`: full suite passes, plus `tests/server/test_web_v2.py`.
- Headless Chrome (DevTools protocol) against a real server: Home, Matches, Settings, New game,
  Library, replay; Watch (step, room panel, directory, filters, perspective switch, inspector);
  Play: Start, name, introduction, Move by clicking a map room, a held chat message sent with the
  move, Emergency (confirm) → speech → vote, final words, switching Classic ↔ Modern mid-turn
  (same decision shown), Play auto dialog. No console errors except the known WebSocket 404
  (the polling fallback, as in Classic). 1920×1080, 1440×900 and 1280×720: no page scroll.

## Follow-ups

- A modern replay screen (today: classic replay, restyled).
- Move the classic screens onto the shared `v2/game` hooks.
- Optional map data the panel could show if added to maps: room descriptions, areas.
