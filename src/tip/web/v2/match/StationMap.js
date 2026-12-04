// The station map of the modern HUD, as SVG. Renders only what it is given: the map definition
// (rooms, corridors, cameras, layout) and the view model (players where this viewer knows them,
// bodies, vents only when known, sabotage). Rooms are inspectable; in targeting mode (a Move or
// other room choice is open) the legal rooms light up and a click picks one.
//   <StationMap mapDef view you selectedRoom selectedPlayer targets onRoom onPlayer />
// - you: the viewer's own color (its room glows amber), or null for a spectator;
// - targets: null, or the list of rooms a pending choice allows;
// - onRoom(room), onPlayer(color).
// Tokens slide between rooms (CSS transform transition); players with no known room are not drawn.
import { html, useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { roomPositions } from "../../layout.js";
import { displayName } from "../../components/ShipMap.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { CAPS, repairRooms, roomIntel } from "../game/station.js";

const W = 1700;
const H = 880;
const BOX_W = 168;
const BOX_H = 146;
const CUT = 14;
const TOKEN = 30;
const PER_ROW = 3;
const HEAD = 30;

function point(pos) {
  return { x: 100 + pos.x * 15, y: 80 + pos.y * 7 };
}

const PRIMARY = [["emergency_button", "emergency"], ["camera_monitor", "camera"], ["life_monitor", "medical"],
                 ["access_log", "accessLog"], ["ship_map_table", "table"]];

export function roomIcon(intel) {
  const keys = new Set(intel.caps.map((c) => c.key));
  for (const [k, icon] of PRIMARY) if (keys.has(k)) return icon;
  if (keys.has("sabotage_fix")) return "fix";
  if (keys.has("task")) return "task";
  return "station";
}

function chamfer(x, y, w, h, c) {
  return `M${x + c} ${y} H${x + w} V${y + h - c} L${x + w - c} ${y + h} H${x} V${y + c} Z`;
}

function short(p) {
  const base = String(p.name && p.name !== p.color ? p.name : p.color);
  return base.length > 7 ? base.slice(0, 6) + "…" : base;
}

const CAP_GLYPHS = { task: "task", camera_monitor: "camera", cameras: "eye", emergency_button: "emergency",
                     life_monitor: "monitor", access_log: "accessLog", ship_map_table: "table",
                     hiding_spot: "hide", sabotage_fix: "fix", vent: "vent" };

const MAX_ZOOM = 4;
const NO_ZOOM = { z: 1, dx: 0, dy: 0 };

// The map with zoom and pan: the mouse wheel (or a pinch on a trackpad) zooms around the pointer,
// dragging pans, the buttons zoom in, out and back to the whole station. A drag never clicks a
// room. Same props as MapSvg.
export function StationMap(props) {
  const wrap = useRef(null);
  const [zoom, setZoom] = useState(NO_ZOOM);
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const drag = useRef(null);
  const svgOf = () => wrap.current && wrap.current.querySelector("svg.ip-map-svg");
  const toSvg = (svg, clientX, clientY) => {
    const m = svg.getScreenCTM();
    if (!m) return null;
    const pt = svg.createSVGPoint();
    pt.x = clientX; pt.y = clientY;
    return pt.matrixTransform(m.inverse());
  };
  const zoomAt = (factor, clientX, clientY) => {
    const svg = svgOf();
    const cur = zoomRef.current;
    const z = Math.min(MAX_ZOOM, Math.max(1, cur.z * factor));
    if (!svg || z === cur.z) return;
    if (z === 1) { setZoom(NO_ZOOM); return; }
    const vb = svg.viewBox.baseVal;
    const rect = svg.getBoundingClientRect();
    const p = clientX == null ? null : toSvg(svg, clientX, clientY);
    const c = { x: vb.x + vb.width / 2, y: vb.y + vb.height / 2 };
    const at = p || { x: c.x, y: c.y };
    const next = { x: at.x - (at.x - c.x) * (cur.z / z), y: at.y - (at.y - c.y) * (cur.z / z) };
    const base = baseCenter(svg);
    setZoom({ z, dx: next.x - base.x, dy: next.y - base.y, rect: rect.width });
  };
  // the offset of what is shown now (after the map kept the view on the station)
  const baseCenter = (svg) => ({ x: Number(svg.dataset.bcx), y: Number(svg.dataset.bcy) });
  const shownOffset = (svg) => {
    const vb = svg.viewBox.baseVal;
    const base = baseCenter(svg);
    return { dx: vb.x + vb.width / 2 - base.x, dy: vb.y + vb.height / 2 - base.y };
  };
  useEffect(() => {
    const el = wrap.current;
    if (!el) return undefined;
    const onWheel = (e) => { e.preventDefault(); zoomAt(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX, e.clientY); };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);
  const onPointerDown = (e) => {
    if (e.button !== 0 || zoomRef.current.z === 1) return;
    const svg = svgOf();
    if (!svg) return;
    const vb = svg.viewBox.baseVal;
    const rect = svg.getBoundingClientRect();
    const shown = shownOffset(svg);
    drag.current = { x: e.clientX, y: e.clientY, dx: shown.dx, dy: shown.dy, moved: false,
                     upp: Math.max(vb.width / rect.width, vb.height / rect.height), id: e.pointerId };
  };
  const onPointerMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const mx = e.clientX - d.x;
    const my = e.clientY - d.y;
    if (!d.moved && Math.hypot(mx, my) < 5) return;
    if (!d.moved) { d.moved = true; wrap.current.setPointerCapture?.(d.id); }
    setZoom({ ...zoomRef.current, dx: d.dx - mx * d.upp, dy: d.dy - my * d.upp });
  };
  const onPointerUp = () => {
    const d = drag.current;
    drag.current = null;
    if (d && d.moved) {
      wrap.current.releasePointerCapture?.(d.id);
      wrap.current.dataset.dragged = "1";  // the click that ends a drag is not a room pick
      setTimeout(() => { if (wrap.current) delete wrap.current.dataset.dragged; }, 0);
    }
  };
  const onClickCapture = (e) => {
    if (wrap.current && wrap.current.dataset.dragged) { e.stopPropagation(); e.preventDefault(); }
  };
  return html`<div class=${"ip-mapzoom" + (zoom.z > 1 ? " is-zoomed" : "") + (drag.current?.moved ? " is-dragging" : "")} ref=${wrap}
      onPointerDown=${onPointerDown} onPointerMove=${onPointerMove} onPointerUp=${onPointerUp}
      onPointerCancel=${onPointerUp} onClickCapture=${onClickCapture}>
    <${MapSvg} ...${props} zoom=${zoom} />
    ${props.mapDef && html`<div class="ip-mapzoom-ctl" role="group" aria-label="Map zoom">
      <button type="button" class="ip-iconbtn" aria-label="Zoom in" title="Zoom in (or use the mouse wheel)"
        onClick=${() => zoomAt(1.4)}><${Icon} name="plus" size=${16} /></button>
      <button type="button" class="ip-iconbtn" aria-label="Zoom out" title="Zoom out" disabled=${zoom.z === 1}
        onClick=${() => zoomAt(1 / 1.4)}><span class="ip-minus" aria-hidden="true">−</span></button>
      <button type="button" class="ip-iconbtn" aria-label="Show the whole station" title="Show the whole station"
        disabled=${zoom.z === 1} onClick=${() => setZoom(NO_ZOOM)}><${Icon} name="expand" size=${15} /></button>
    </div>`}
    ${zoom.z > 1 && html`<div class="ip-mapzoom-hint">Drag to move around</div>`}
  </div>`;
}

function MapSvg({ mapDef, view, you = null, selectedRoom = null, selectedPlayer = null,
                  targets = null, onRoom, onPlayer, ventsKnown = false, zoom = NO_ZOOM }) {
  if (!mapDef) return html`<div class="ip-map-loading"><span class="ip-spinner"></span> Loading station schematics…</div>`;
  const positions = roomPositions(mapDef);
  const at = Object.fromEntries(Object.entries(positions).map(([r, p]) => [r, point(p)]));
  const rooms = Object.keys(at);
  const intel = Object.fromEntries(rooms.map((r) => [r, roomIntel(mapDef, r, { ventsKnown })]));
  const repairs = repairRooms(mapDef, view?.sabotage);
  const cameras = new Set((mapDef.cameras || []).map(([a, b]) => [a, b].sort().join("|")));
  const players = (view?.players || []).filter((p) => p.room && p.alive !== false && at[p.room]);
  const myRoom = you ? (view?.players || []).find((p) => p.color === you)?.room : null;
  const byRoom = {};
  for (const p of players) (byRoom[p.room] ||= []).push(p);
  const bodies = {};
  for (const b of view?.bodies || []) if (at[b.room]) (bodies[b.room] ||= []).push(b);
  // One grid per room: bodies first (so they are never pushed out of sight), then the living.
  const slot = (room, i) => {
    const c = at[room];
    return { x: c.x - BOX_W / 2 + 14 + (i % PER_ROW) * 50, y: c.y - BOX_H / 2 + HEAD + 6 + Math.floor(i / PER_ROW) * (TOKEN + 14),
             hidden: i >= PER_ROW * 2 };
  };
  const bodyAt = {};
  for (const [room, list] of Object.entries(bodies)) list.forEach((b, i) => { bodyAt[`${room}|${b.color}`] = slot(room, i); });
  const tokenAt = {};
  for (const [room, list] of Object.entries(byRoom)) {
    const skip = (bodies[room] || []).length;
    list.forEach((p, i) => { tokenAt[p.color] = slot(room, skip + i); });
  }
  const names = Object.fromEntries((view?.players || []).map((p) => [p.color, p]));
  const targetSet = targets ? new Set(targets) : null;
  const xs = Object.values(at).map((c) => c.x);
  const ys = Object.values(at).map((c) => c.y);
  const pad = 30;
  const x0 = Math.max(0, Math.min(W, ...xs) - BOX_W / 2 - pad);
  const y0 = Math.max(0, Math.min(H, ...ys) - BOX_H / 2 - pad);
  const x1 = Math.min(W, Math.max(0, ...xs) + BOX_W / 2 + pad);
  const y1 = Math.min(H, Math.max(0, ...ys) + BOX_H / 2 + pad);
  const [bx, by, bw, bh] = xs.length ? [x0, y0, x1 - x0, y1 - y0] : [0, 0, W, H];
  // zoomed: a smaller window around the base center moved by (dx, dy), kept on the station
  const vw = bw / zoom.z;
  const vh = bh / zoom.z;
  const cx = Math.min(bx + bw - vw / 2, Math.max(bx + vw / 2, bx + bw / 2 + zoom.dx));
  const cy = Math.min(by + bh - vh / 2, Math.max(by + vh / 2, by + bh / 2 + zoom.dy));
  const box = `${cx - vw / 2} ${cy - vh / 2} ${vw} ${vh}`;
  const line = (a, b) => at[a] && at[b];
  const pick = (room) => onRoom && onRoom(room);
  return html`<svg class=${"ip-map-svg" + (targetSet ? " is-targeting" : "")} viewBox=${box}
      data-bcx=${bx + bw / 2} data-bcy=${by + bh / 2}
      preserveAspectRatio="xMidYMid meet" role="group" aria-label=${`Map of ${mapDef.name || "the station"}`}>
    <g class="ip-map-corridors">
      ${(mapDef.corridors || []).filter(([a, b]) => line(a, b)).map(([a, b]) => {
        const key = [a, b].sort().join("|");
        const [p, q] = [at[a], at[b]];
        const lit = (myRoom && (a === myRoom || b === myRoom)) || (selectedRoom && (a === selectedRoom || b === selectedRoom));
        return html`<g key=${"c" + key} class=${"ip-corridor" + (lit ? " is-lit" : "")}>
          <line x1=${p.x} y1=${p.y} x2=${q.x} y2=${q.y} class="ip-corridor-bed" />
          <line x1=${p.x} y1=${p.y} x2=${q.x} y2=${q.y} class="ip-corridor-line" />
          ${cameras.has(key) && html`<g class="ip-map-camera" transform=${`translate(${(p.x + q.x) / 2 - 11}, ${(p.y + q.y) / 2 - 11})`}>
            <title>Camera on the corridor ${a} – ${b}</title>
            <rect x="-3" y="-3" width="28" height="28" rx="6" />
            <svg x="2" y="2" width="18" height="18" viewBox="0 0 24 24"><path d="M3 8h12v8H3zM15 10.5l6-3v9l-6-3" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" /></svg>
          </g>`}
        </g>`;
      })}
    </g>
    <g class="ip-map-vents">
      ${(view?.vents || []).filter(([a, b]) => line(a, b)).map(([a, b]) => {
        const [p, q] = [at[a], at[b]];
        const mx = (p.x + q.x) / 2 + (q.y - p.y) * 0.18;
        const my = (p.y + q.y) / 2 - (q.x - p.x) * 0.18;
        return html`<path key=${"v" + a + b} d=${`M${p.x} ${p.y} Q${mx} ${my} ${q.x} ${q.y}`} class="ip-vent-line"><title>Vent link: ${a} – ${b}</title></path>`;
      })}
    </g>
    <g class="ip-map-rooms">
      ${rooms.map((room) => {
        const c = at[room];
        const x = c.x - BOX_W / 2;
        const y = c.y - BOX_H / 2;
        const info = intel[room];
        const isTarget = targetSet && targetSet.has(room);
        const cls = ["ip-room", room === myRoom && "is-here", room === selectedRoom && "is-selected",
                     repairs[room] && "is-alarm", isTarget && "is-target", targetSet && !isTarget && "is-dim",
                     bodies[room] && "has-body"].filter(Boolean).join(" ");
        const glyphs = info.caps.filter((k) => CAP_GLYPHS[k.key]).slice(0, 6)
          .map((k) => ({ icon: CAP_GLYPHS[k.key], tip: CAPS[k.key] ? `${CAPS[k.key].label}: ${CAPS[k.key].detail}` : k.key }));
        const headCap = info.caps.find((k) => CAP_GLYPHS[k.key] === roomIcon(info) || (roomIcon(info) === "medical" && k.key === "life_monitor"));
        const count = (byRoom[room] || []).length;
        const label = `${room}${room === myRoom ? " (you are here)" : ""}${isTarget ? " — choose this room" : ""}${count ? `, ${count} seen here` : ""}`;
        return html`<g key=${"r" + room} class=${cls} role="button" tabindex="0" aria-label=${label}
            onClick=${() => pick(room)}
            onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(room); } }}>
          <path d=${chamfer(x, y, BOX_W, BOX_H, CUT)} class="ip-room-shell" />
          <path d=${`M${x + CUT} ${y} H${x + BOX_W} V${y + HEAD} H${x} V${y + CUT} Z`} class="ip-room-head" />
          <g class="ip-room-iconwrap">
            <title>${headCap && CAPS[headCap.key] ? `${CAPS[headCap.key].label}: ${CAPS[headCap.key].detail}` : "Room"}</title>
            <rect x=${x + 7} y=${y + 5} width="20" height="20" fill="transparent" />
            <svg x=${x + 9} y=${y + 7} width="16" height="16" viewBox="0 0 24 24" class="ip-room-icon">
              <${Icon} name=${roomIcon(info)} size=${24} />
            </svg>
          </g>
          <text x=${x + 31} y=${y + 20} class="ip-room-name">${room}</text>
          ${isTarget && html`<path d=${chamfer(x - 5, y - 5, BOX_W + 10, BOX_H + 10, CUT + 3)} class="ip-room-target" />`}
          <g class="ip-room-glyphs" transform=${`translate(${x + BOX_W - 8 - glyphs.length * 17}, ${y + BOX_H - 20})`}>
            ${glyphs.map((g, i) => html`<g key=${g.icon + i} class="ip-room-glyph"><title>${g.tip}</title>
              <rect x=${i * 17 - 2} y="-2" width="18" height="18" fill="transparent" />
              <svg x=${i * 17} y="0" width="14" height="14" viewBox="0 0 24 24"><${Icon} name=${g.icon} size=${24} /></svg></g>`)}
          </g>
          ${repairs[room] && html`<g class="ip-room-alarm" transform=${`translate(${x + 8}, ${y + BOX_H - 21})`}>
            <rect width="60" height="16" rx="3" /><text x="30" y="12">REPAIR</text></g>`}
          ${bodies[room] && html`<g class="ip-room-bodyflag" transform=${`translate(${x + (repairs[room] ? 72 : 8)}, ${y + BOX_H - 21})`}>
            <rect width="54" height="16" rx="3" /><text x="27" y="12">BODY</text></g>`}
          ${count + (bodies[room] || []).length > PER_ROW * 2 && html`<text x=${x + BOX_W - 8} y=${y + 20} class="ip-room-more">+${count + (bodies[room] || []).length - PER_ROW * 2}</text>`}
        </g>`;
      })}
    </g>
    <g class="ip-map-tokens">
      ${(view?.players || []).filter((p) => tokenAt[p.color] && !tokenAt[p.color].hidden).map((p) => {
        const t = tokenAt[p.color];
        const mine = p.color === you;
        return html`<g key=${p.color} class=${"ip-token" + (mine ? " is-you" : "") + (selectedPlayer === p.color ? " is-selected" : "")}
            style=${`transform: translate(${t.x}px, ${t.y}px)`} role="button" tabindex="0"
            aria-label=${`${displayName(p)}${mine ? " (you)" : ""}: details`}
            onClick=${(e) => { e.stopPropagation(); onPlayer && onPlayer(p.color); }}
            onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); onPlayer && onPlayer(p.color); } }}>
          <title>${displayName(p)}${mine ? " (you)" : ""}</title>
          <circle cx=${TOKEN / 2} cy=${TOKEN / 2} r=${TOKEN / 2 + 3} class="ip-token-halo" style=${`--av: ${seatColor(p.color)}`} />
          <svg x="0" y="0" width=${TOKEN} height=${TOKEN} viewBox="0 0 64 64" class="ip-token-av">
            <${Avatar} color=${p.color} size=${64} cloaked=${p.color === "_cloaked"} />
          </svg>
          <text x=${TOKEN / 2} y=${TOKEN + 11} class="ip-token-name">${short(p)}</text>
        </g>`;
      })}
      ${Object.entries(bodies).flatMap(([room, list]) => list.map((b) => {
        const t = bodyAt[`${room}|${b.color}`];
        if (!t || t.hidden) return null;
        const who = displayName(names[b.color] || { color: b.color });
        return html`<g key=${"body-" + room + b.color} class="ip-token ip-token--body" style=${`transform: translate(${t.x}px, ${t.y}px)`}
            role="img" aria-label=${`Body: ${who}`}>
          <title>Body: ${who}</title>
          <circle cx=${TOKEN / 2} cy=${TOKEN / 2} r=${TOKEN / 2 + 3} class="ip-token-halo ip-body-halo" />
          <svg x="0" y="0" width=${TOKEN} height=${TOKEN} viewBox="0 0 64 64" class="ip-token-av">
            <${Avatar} color=${b.color} size=${64} dead=${true} />
          </svg>
          <text x=${TOKEN / 2} y=${TOKEN + 11} class="ip-token-name ip-body-name">${short(names[b.color] || { color: b.color })}</text>
        </g>`;
      }))}
    </g>
  </svg>`;
}
