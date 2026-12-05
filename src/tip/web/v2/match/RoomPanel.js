// Room intelligence: everything about one room, in two clearly marked layers.
//   Station record (permanent, from the map): purpose, tasks, surveillance, access, special
//   features, connections and the route from you.
//   Live intel (only what this view knows right now): who is seen here, bodies, active
//   sabotage repairs, recent events here that this viewer saw.
//   <RoomPanel mapDef room view events you ventsKnown onRoom onMove canMoveTo />
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon, sabotageIcon } from "../ui/icons.js";
import { Btn, Pill, plain } from "../ui/kit.js";
import { roomIcon } from "./StationMap.js";
import { hops, repairRooms, roomIntel, route, taskKindText, taskStatus } from "../game/station.js";
import { stripTick } from "../game/feed.js";

const STATUS_TEXT = { now: ["Your task — do it here", "amber"], later: ["Your task — a later step", "neutral"],
                      earlier: ["Your task — step done", "green"], done: ["Your task — done", "green"] };

function Layer({ kind, title, icon, children }) {
  return html`<section class=${`ip-intel ip-intel--${kind}`}>
    <h3 class="ip-intel-title"><${Icon} name=${icon} size=${14} />${title}
      <span class=${`ip-layer ip-layer--${kind}`}>${kind === "live" ? "Live" : "Permanent"}</span></h3>
    ${children}
  </section>`;
}

function Fact({ icon, title, children, tone = "" }) {
  return html`<div class=${"ip-fact " + tone}><span class="ip-fact-icon"><${Icon} name=${icon} size=${16} /></span>
    <div><div class="ip-fact-title">${title}</div>${children && html`<div class="ip-fact-text">${children}</div>`}</div></div>`;
}

function mentions(e, room) {
  const p = e.payload || {};
  return p.room === room || p.to === room || p.from === room || p.dest === room;
}

export function RoomPanel({ mapDef, room, view, events, you = null, ventsKnown = false, onRoom, onMove = null, canMoveTo = null }) {
  if (!mapDef || !room) return null;
  const info = roomIntel(mapDef, room, { ventsKnown });
  const me = you ? (view?.players || []).find((p) => p.color === you) : null;
  const here = me?.room === room;
  const dist = me?.room ? hops(mapDef, me.room)[room] : null;
  const path = me?.room && !here ? route(mapDef, me.room, room) : null;
  const caps = Object.fromEntries(info.caps.map((c) => [c.key, c]));
  const sabotage = view?.sabotage || [];
  const comms = sabotage.some((s) => s.name === "comms");
  const doors = sabotage.find((s) => s.name === "doors");
  const repairs = repairRooms(mapDef, sabotage)[room] || [];
  const seen = (view?.players || []).filter((p) => p.room === room && p.alive !== false);
  const bodies = (view?.bodies || []).filter((b) => b.room === room);
  const names = Object.fromEntries((view?.players || []).map((p) => [p.color, p]));
  const recent = (events || []).filter((e) => e.text && mentions(e, room)).slice(-5).reverse();
  const special = ["emergency_button", "hiding_spot", "sabotage_fix", "vent"].filter((k) => caps[k]);
  const surveillance = ["camera_monitor", "cameras", "life_monitor", "access_log", "ship_map_table"].filter((k) => caps[k]);
  const canMove = onMove && canMoveTo && canMoveTo.includes(room);
  return html`<div class="ip-roompanel">
    <div class="ip-roomhero">
      <span class="ip-roomhero-icon"><${Icon} name=${roomIcon(info)} size=${30} /></span>
      <div class="ip-roomhero-main">
        <div class="ip-roomhero-name">${room}</div>
        <div class="ip-roomhero-sub">
          ${here ? html`<${Pill} tone="amber" icon="person">You are here</${Pill}>`
            : dist != null ? html`<${Pill} tone="cyan" icon="route">${dist} corridor${dist === 1 ? "" : "s"} away · about ${dist} tick${dist === 1 ? "" : "s"}</${Pill}>` : null}
          ${mapDef.spawn_room === room && html`<${Pill} icon="home">Starting room</${Pill}>`}
        </div>
      </div>
    </div>
    <p class="ip-roomsummary">${info.summary}</p>
    <div class="ip-capstrip" aria-label="Capabilities">
      ${info.caps.map((c) => html`<span key=${c.key} class="ip-cap" title=${c.detail}><${Icon} name=${c.icon} size=${14} />${c.label}${c.key === "task" ? ` · ${c.value}` : ""}</span>`)}
    </div>
    ${canMove && html`<div class="ip-roomcta"><${Btn} variant="primary" icon="move" onClick=${() => onMove(room)}>Move to ${room}</${Btn}>
      ${path && html`<span class="ip-dim">Route: ${path.join(" → ")}</span>`}</div>`}
    ${!canMove && path && html`<p class="ip-route"><${Icon} name="route" size=${14} />${path.join(" → ")}</p>`}

    <${Layer} kind="live" title="Live intel" icon="pulse">
      ${repairs.length > 0 && html`<${Fact} icon="sabotage" tone="is-red" title=${`Repair needed: ${repairs.map(plain).join(", ")}`}>An active sabotage can be fixed here.</${Fact}>`}
      ${doors && html`<${Fact} icon="lock" tone="is-red" title="Doors sabotage active">A room is sealed for a few ticks; moving into it is blocked until it opens.</${Fact}>`}
      ${comms && surveillance.some((k) => CAPS_INFO.has(k)) && html`<${Fact} icon="wifiOff" tone="is-red" title="Info stations offline">Comms is sabotaged: the monitor, logs and map table here do not work until it is fixed.</${Fact}>`}
      <div class="ip-occupants">
        <span class="ip-field-label">${you ? "Seen here (as far as you know)" : "Here now"}</span>
        ${seen.length === 0 ? html`<span class="ip-dim">${you && !here ? "You cannot see this room from where you are." : "Nobody."}</span>`
          : html`<div class="ip-who-row">${seen.map((p) => html`<span key=${p.color} class="ip-who-chip" style=${`--av: ${seatColor(p.color)}`}>
            <${Avatar} color=${p.color} size=${22} cloaked=${p.color === "_cloaked"} />${p.color === you ? "You" : displayName(p)}</span>`)}</div>`}
      </div>
      ${bodies.length > 0 && html`<div class="ip-occupants"><span class="ip-field-label">Bodies</span>
        <div class="ip-who-row">${bodies.map((b) => html`<span key=${b.color} class="ip-who-chip is-dead"><${Avatar} color=${b.color} size=${22} dead=${true} />${displayName(names[b.color] || { color: b.color })}</span>`)}</div></div>`}
      ${recent.length > 0 && html`<div class="ip-occupants"><span class="ip-field-label">Recent here</span>
        <ul class="ip-recent">${recent.map((e) => html`<li key=${e.seq}><span class="ip-ev-tick">T${e.tick}</span>${stripTick(e.text)}</li>`)}</ul></div>`}
    </${Layer}>

    ${info.tasks.length > 0 && html`<${Layer} kind="perm" title="Tasks" icon="task">
      <ul class="ip-roomtasks">${info.tasks.map((t) => {
        const st = you ? taskStatus(t, view?.you) : null;
        const [label, tone] = st ? STATUS_TEXT[st.state] : [null, null];
        return html`<li key=${t.station} class=${st?.state === "now" ? "is-now" : ""}>
          <div class="ip-roomtask-name">${t.name}${t.stepCount > 1 ? html` <span class="ip-dim">· step ${t.stepIndex + 1} of ${t.stepCount}</span>` : ""}</div>
          <div class="ip-roomtask-meta">${taskKindText(t.kind)}${t.ticks ? ` · ${t.ticks} tick${t.ticks === 1 ? "" : "s"}${t.stepCount > 1 ? " per step" : ""}` : ""}</div>
          ${st && html`<${Pill} tone=${tone}>${label}${st.fake ? " (cover)" : ""}</${Pill}>`}
        </li>`;
      })}</ul>
      <p class="ip-hint">Crew do real tasks; impostors can only pretend (visual tasks cannot be faked).</p>
    </${Layer}>`}

    ${surveillance.length > 0 && html`<${Layer} kind="perm" title="Security and surveillance" icon="camera">
      ${surveillance.map((k) => html`<${Fact} key=${k} icon=${caps[k].icon} title=${caps[k].label}>
        ${k === "cameras" ? html`${caps[k].detail} <span class="ip-list-inline">${caps[k].note.map((r) => html`<button key=${r} type="button" class="ip-linkish" onClick=${() => onRoom(r)}>${room} – ${r}</button>`)}</span>`
          : k === "camera_monitor" ? html`${caps[k].detail} Watched corridors on this station: ${(mapDef.cameras || []).length}.`
          : caps[k].detail}
        ${CAPS_INFO.has(k) && html` <span class="ip-dim">Goes offline while Comms is sabotaged.</span>`}
      </${Fact}>`)}
    </${Layer}>`}

    ${special.length > 0 && html`<${Layer} kind="perm" title="Special features" icon="station">
      ${special.map((k) => html`<${Fact} key=${k} icon=${k === "sabotage_fix" && caps[k].note.length ? sabotageIcon(caps[k].note[0]) : caps[k].icon}
          title=${k === "sabotage_fix" ? `Repair point: ${caps[k].note.map(plain).join(", ")}` : k === "vent" ? `Vent (group ${caps[k].note.join(", ")})` : caps[k].label}>
        ${caps[k].detail}${k === "vent" && html` <span class="ip-dim">Shown to you because your role knows the vents.</span>`}
      </${Fact}>`)}
    </${Layer}>`}

    <${Layer} kind="perm" title="Access and connections" icon="door">
      <div class="ip-links">${info.neighbors.map((r) => html`<button key=${r} type="button" class="ip-linkchip" onClick=${() => onRoom(r)}>
        <${Icon} name="forward" size=${13} />${r}${info.watched.includes(r) ? html`<span title="Camera on this corridor"><${Icon} name="camera" size=${12} /></span>` : ""}</button>`)}</div>
      <${Fact} icon="lock" title="Doors">No fixed doors. An impostor's doors sabotage can seal any room for a few ticks; walking in is blocked until it opens. Teleports ignore it.</${Fact}>
    </${Layer}>
  </div>`;
}

const CAPS_INFO = new Set(["camera_monitor", "life_monitor", "access_log", "ship_map_table"]);
