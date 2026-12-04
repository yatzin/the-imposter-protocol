// The station directory: browse every room without walking there. A searchable room index with
// capability filters (only capabilities this station has), grouped by distance from you when you
// have a room, a full station map where matching rooms light up, and the selected room's
// intelligence. Permanent facts come from the map; live facts only from this view.
//   <Directory open onClose mapDef view events you ventsKnown room onRoom onMove canMoveTo />
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { Icon } from "../ui/icons.js";
import { Overlay } from "../ui/kit.js";
import { StationMap, roomIcon } from "./StationMap.js";
import { RoomPanel } from "./RoomPanel.js";
import { CAPS, capsKnown, hops, roomIntel, roomNames } from "../game/station.js";

export function Directory({ open, onClose, mapDef, view, events, you = null, ventsKnown = false, room, onRoom,
                            onMove = null, canMoveTo = null }) {
  const [query, setQuery] = useState("");
  const [caps, setCaps] = useState([]);
  if (!open || !mapDef) return null;
  const known = capsKnown(mapDef, { ventsKnown });
  const myRoom = you ? (view?.players || []).find((p) => p.color === you)?.room : null;
  const dist = myRoom ? hops(mapDef, myRoom) : null;
  const q = query.trim().toLowerCase();
  const all = roomNames(mapDef).map((r) => ({ room: r, info: roomIntel(mapDef, r, { ventsKnown }) }));
  const match = all.filter(({ room: r, info }) => {
    const keys = new Set(info.caps.map((c) => c.key));
    if (caps.some((c) => !keys.has(c))) return false;
    if (!q) return true;
    return r.toLowerCase().includes(q) || info.tasks.some((t) => String(t.name).toLowerCase().includes(q))
      || info.caps.some((c) => c.label.toLowerCase().includes(q));
  });
  const groups = {};
  for (const m of match) {
    const d = dist ? dist[m.room] : null;
    const key = d == null ? "Rooms" : d === 0 ? "You are here" : `${d} corridor${d === 1 ? "" : "s"} away`;
    (groups[key] ||= { order: d ?? 99, list: [] }).list.push(m);
  }
  const ordered = Object.entries(groups).sort((a, b) => a[1].order - b[1].order);
  const toggle = (k) => setCaps(caps.includes(k) ? caps.filter((c) => c !== k) : [...caps, k]);
  const selected = room && match.some((m) => m.room === room) ? room : room || (match[0] && match[0].room);
  return html`<${Overlay} open=${open} onClose=${onClose} label="Station directory" class="ip-directory">
    <header class="ip-dir-head">
      <h2 class="ip-dir-title"><${Icon} name="station" size=${20} />Station directory<span class="ip-dim"> · ${mapDef.name || "Station"} · ${all.length} rooms</span></h2>
      <button type="button" class="ip-iconbtn" aria-label="Close the directory" onClick=${onClose}><${Icon} name="close" /></button>
    </header>
    <div class="ip-dir-body">
      <div class="ip-dir-index">
        <label class="ip-search"><${Icon} name="search" size=${15} />
          <input type="search" placeholder="Search rooms, tasks, equipment…" value=${query} aria-label="Search the station"
            onInput=${(e) => setQuery(e.currentTarget.value)} /></label>
        <div class="ip-chips ip-dir-filters" role="group" aria-label="Find rooms with">
          ${known.map((k) => html`<button key=${k} type="button" class=${"ip-chip" + (caps.includes(k) ? " is-on" : "")}
              aria-pressed=${caps.includes(k) ? "true" : "false"} title=${CAPS[k].detail} onClick=${() => toggle(k)}>
            <${Icon} name=${CAPS[k].icon} size=${13} />${CAPS[k].label}</button>`)}
        </div>
        <div class="ip-dir-list">
          ${match.length === 0 && html`<p class="ip-dim">No room matches. Clear the search or a filter.</p>`}
          ${ordered.map(([title, g]) => html`<div key=${title} class="ip-dir-group">
            <div class="ip-label">${title}</div>
            ${g.list.map(({ room: r, info }) => html`<button key=${r} type="button" class=${"ip-dir-room" + (r === selected ? " is-on" : "") + (r === myRoom ? " is-here" : "")}
                onClick=${() => onRoom(r)}>
              <span class="ip-dir-room-icon"><${Icon} name=${roomIcon(info)} size=${18} /></span>
              <span class="ip-dir-room-main"><span class="ip-dir-room-name">${r}</span>
                <span class="ip-dir-room-caps">${info.caps.map((c) => html`<span key=${c.key} title=${c.label}><${Icon} name=${c.icon} size=${12} /></span>`)}</span></span>
            </button>`)}
          </div>`)}
        </div>
      </div>
      <div class="ip-dir-map">
        <${StationMap} mapDef=${mapDef} view=${view} you=${you} selectedRoom=${selected}
          targets=${caps.length || q ? match.map((m) => m.room) : null} onRoom=${onRoom} ventsKnown=${ventsKnown} />
        <p class="ip-dir-legend"><span class="ip-legend-here"></span>You <span class="ip-legend-sel"></span>Selected
          ${(caps.length || q) ? html`<span class="ip-legend-match"></span>Matches filter` : ""}
          <span class="ip-legend-cam"><${Icon} name="camera" size=${12} /></span>Corridor camera</p>
      </div>
      <div class="ip-dir-detail">
        <${RoomPanel} mapDef=${mapDef} room=${selected} view=${view} events=${events} you=${you} ventsKnown=${ventsKnown}
          onRoom=${onRoom} onMove=${onMove} canMoveTo=${canMoveTo} />
      </div>
    </div>
  </${Overlay}>`;
}
