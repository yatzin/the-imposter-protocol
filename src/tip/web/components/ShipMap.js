// The ship map as SVG. Renders only; the server's view model says where everyone is.
//   <ShipMap mapDef view onPick selected />
// - mapDef: GET /api/matches/{id}/map (rooms with their stations, corridors, cameras, layout);
// - view: GET /api/matches/{id}/state (players, bodies, vents, sabotage);
// - onPick(color): a player token was clicked; selected: the picked color (outlined).
// Each player shows as a dot in its seat color with its chosen name beside it (cut to
// NAME_MAX characters; the full `Name (Color)` is the tooltip and the accessible label),
// two per row inside the room box (room for 8 players per room).
// Rooms sit at the map's own layout or an automatic one (layout.js). Tokens slide between rooms
// (CSS transform transition); players whose room is unknown in this view are not drawn.
// The picture is cropped to the rooms, so a map that uses only part of the grid still fills it.
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { roomPositions } from "../layout.js";

const W = 1700;
const H = 880;
const BOX_W = 176;
const BOX_H = 142; // name (up to 2 lines) + 4 rows of 2 players
const PER_ROW = 2;
const CELL_W = 84; // one player: dot + chosen name
const TOKEN_R = 9;
const ROW_GAP = 22;
const LINE = 20; // room name line height
const NAME_MAX = 7; // longer names are cut with "…" (the full name is in the tooltip)

// What a cloaked player shows as (the engine's key `_cloaked`; same words as event_text.yaml).
export const CLOAKED_KEY = "_cloaked";
export const CLOAKED_TEXT = "a cloaked figure";

export function displayName(p) {
  if (!p) return "";
  if (p.color === CLOAKED_KEY) return CLOAKED_TEXT; // "someone" stays as it is (it has no name entry)
  return p.name && p.name !== p.color ? `${p.name} (${p.color})` : p.color;
}

export function seatVar(color) {
  return `var(--seat-${String(color).toLowerCase()}, var(--text-muted))`;
}

function point(pos) {
  return { x: 100 + pos.x * 15, y: 80 + pos.y * 7 };
}

function shortName(p) {
  const base = String(p.name && p.name !== p.color ? p.name : p.color);
  return base.length > NAME_MAX ? base.slice(0, NAME_MAX - 1) + "…" : base;
}

// A room name on one line, or two when it is long (split at the space nearest the middle).
function nameLines(room) {
  if (room.length <= 11 || !room.includes(" ")) return [room];
  const mid = room.length / 2;
  let best = -1;
  for (let i = 0; i < room.length; i++) {
    if (room[i] === " " && (best < 0 || Math.abs(i - mid) < Math.abs(best - mid))) best = i;
  }
  return [room.slice(0, best), room.slice(best + 1)];
}

function sabotagedRooms(mapDef, view) {
  const names = new Set((view?.sabotage || []).map((s) => s.name));
  const out = new Set();
  if (!names.size) return out;
  for (const [room, stations] of Object.entries(mapDef.rooms || {})) {
    if ((stations || []).some((s) => s.kind === "sabotage_fix" && names.has(s.params?.sabotage))) {
      out.add(room);
    }
  }
  return out;
}

function Token({ player, at, selected, onPick }) {
  const label = displayName(player);
  const pick = () => onPick && onPick(player.color);
  return html`<g class=${"map-token" + (selected ? " is-selected" : "")}
      style=${`transform: translate(${at.x}px, ${at.y}px)`}
      role="button" tabindex="0" aria-label=${`${label}: show details`}
      onClick=${pick}
      onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } }}>
    <title>${label}</title>
    ${selected && html`<rect x=${-TOKEN_R - 4} y=${-TOKEN_R - 3} width=${CELL_W - 2} height=${2 * TOKEN_R + 6}
      rx="6" class="map-token-ring" />`}
    <circle r=${TOKEN_R} style=${`fill: ${seatVar(player.color)}`} class="map-token-dot" />
    <text x=${TOKEN_R + 5} dy="5" class="map-token-name">${shortName(player)}</text>
  </g>`;
}

export function ShipMap({ mapDef, view, onPick, selected }) {
  if (!mapDef) return html`<p class="note">Loading the map…</p>`;
  const positions = roomPositions(mapDef);
  const at = Object.fromEntries(Object.entries(positions).map(([r, p]) => [r, point(p)]));
  const hot = sabotagedRooms(mapDef, view);
  const cameras = new Set((mapDef.cameras || []).map(([a, b]) => [a, b].sort().join("|")));
  const players = (view?.players || []).filter((p) => p.room && p.alive !== false && at[p.room]);
  const byRoom = {};
  for (const p of players) (byRoom[p.room] ||= []).push(p);
  const tokenAt = {};
  for (const [room, list] of Object.entries(byRoom)) {
    const c = at[room];
    list.forEach((p, i) => {
      const row = Math.floor(i / PER_ROW);
      const col = i % PER_ROW;
      const top = c.y - BOX_H / 2 + 22 + nameLines(room).length * LINE; // below the room name
      tokenAt[p.color] = { x: c.x - BOX_W / 2 + 12 + col * CELL_W, y: top + row * ROW_GAP };
    });
  }
  const bodies = view?.bodies || [];
  const bodyCount = {};
  const names = Object.fromEntries((view?.players || []).map((p) => [p.color, p]));
  const line = (a, b) => at[a] && at[b];
  const xs = Object.values(at).map((c) => c.x);
  const ys = Object.values(at).map((c) => c.y);
  const pad = 16;
  const x0 = Math.max(0, Math.min(W, ...xs) - BOX_W / 2 - pad);
  const y0 = Math.max(0, Math.min(H, ...ys) - BOX_H / 2 - pad);
  const x1 = Math.min(W, Math.max(0, ...xs) + BOX_W / 2 + pad);
  const y1 = Math.min(H, Math.max(0, ...ys) + BOX_H / 2 + 28 + pad); // room for body markers
  const box = xs.length ? `${x0} ${y0} ${x1 - x0} ${y1 - y0}` : `0 0 ${W} ${H}`;
  return html`<svg class="ship-map" viewBox=${box} role="img"
      aria-label=${`Map of ${mapDef.name || "the ship"}`}>
    <g class="map-corridors">
      ${(mapDef.corridors || []).filter(([a, b]) => line(a, b)).map(([a, b]) => {
        const key = [a, b].sort().join("|");
        const [p, q] = [at[a], at[b]];
        return html`<g key=${"c" + key}>
          <line x1=${p.x} y1=${p.y} x2=${q.x} y2=${q.y} class="map-corridor" />
          ${cameras.has(key) && html`<g class="map-camera"
              transform=${`translate(${(p.x + q.x) / 2}, ${(p.y + q.y) / 2})`}>
            <title>Camera on the corridor ${a} – ${b}</title>
            <rect x="-12" y="-8" width="24" height="16" rx="4" />
            <circle r="4" />
          </g>`}
        </g>`;
      })}
    </g>
    <g class="map-vents">
      ${(view?.vents || []).filter(([a, b]) => line(a, b)).map(([a, b]) => html`<line
          key=${"v" + a + "|" + b} x1=${at[a].x} y1=${at[a].y} x2=${at[b].x} y2=${at[b].y}
          class="map-vent"><title>Vent between ${a} and ${b}</title></line>`)}
    </g>
    <g class="map-rooms">
      ${Object.entries(at).map(([room, c]) => html`<g key=${"r" + room}
          class=${"map-room" + (hot.has(room) ? " is-sabotaged" : "")}>
        <rect x=${c.x - BOX_W / 2} y=${c.y - BOX_H / 2} width=${BOX_W} height=${BOX_H} rx="10" />
        <text x=${c.x} y=${c.y - BOX_H / 2 + 24} class="map-room-name">
          ${nameLines(room).map((t, i) => html`<tspan key=${i} x=${c.x} dy=${i ? LINE : 0}>${t}</tspan>`)}
        </text>
        ${hot.has(room) && html`<title>${room}: a sabotage can be fixed here</title>`}
      </g>`)}
    </g>
    <g class="map-bodies">
      ${bodies.filter((b) => at[b.room]).map((b) => {
        const c = at[b.room];
        const n = (bodyCount[b.room] = (bodyCount[b.room] || 0) + 1) - 1;
        const x = c.x - BOX_W / 2 + 12 + n * 22;
        const y = c.y + BOX_H / 2 + 14;
        return html`<g key=${"b" + b.color} class="map-body" transform=${`translate(${x}, ${y})`}>
          <title>Body of ${displayName(names[b.color] || { color: b.color })}</title>
          <path d="M -7 -7 L 7 7 M 7 -7 L -7 7" class="map-body-outline" />
          <path d="M -7 -7 L 7 7 M 7 -7 L -7 7" style=${`stroke: ${seatVar(b.color)}`} class="map-body-cross" />
        </g>`;
      })}
    </g>
    <g class="map-tokens">
      ${(view?.players || []).filter((p) => tokenAt[p.color]).map((p) => html`<${Token}
          key=${p.color} player=${p} at=${tokenAt[p.color]} selected=${selected === p.color}
          onPick=${onPick} />`)}
    </g>
  </svg>`;
}
