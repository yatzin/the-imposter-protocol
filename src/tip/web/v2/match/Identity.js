// The seat's own dossier in the HUD: who you are, your role, where you are, what you are doing,
// your objectives and powers, and your character. Renders only the seat's own view (/api/seat/state
// `you` and its players), so it never shows anything this seat does not know.
//   <Identity view events you onRoom mapDef />
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { Keywords } from "../../components/Keywords.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { Meter, Pill, Section, plain } from "../ui/kit.js";
import { myTasks, taskKindText } from "../game/station.js";
import { Trail } from "./Trail.js";

export const ROLE_INFO = {
  crew: { tone: "cyan", icon: "shield", label: "Crew", goal: "Finish your tasks and find the impostors before they take the station." },
  impostor: { tone: "red", icon: "knife", label: "Impostor", goal: "Blend in, sabotage, and eliminate the crew without being caught." },
  wildcard: { tone: "violet", icon: "target", label: "Wildcard", goal: "Play your own game: you have a secret objective of your own." },
};

export function roleInfo(role) {
  return ROLE_INFO[role] || { tone: "neutral", icon: "help", label: role ? plain(role) : "Unknown", goal: "" };
}

function ownEvent(events, color, type) {
  for (const e of events || []) if (e.type === type && e.payload?.agent === color) return e.payload;
  return null;
}

function TaskRow({ t, onRoom }) {
  const total = t.steps || 1;
  const done = t.done ? total : t.step;
  const state = t.done ? "done" : "open";
  return html`<li class=${"ip-task is-" + state + (t.fake ? " is-fake" : "")}>
    <span class="ip-task-check" aria-hidden="true">${t.done ? html`<${Icon} name="check" size=${13} />` : null}</span>
    <div class="ip-task-main">
      <div class="ip-task-name">${t.name}
        ${t.fake && html`<span class="ip-task-tag" title="A pretend task: it counts for nothing, but looks real">cover</span>`}</div>
      <div class="ip-task-meta">
        ${t.done ? "Done" : t.rooms.length
          ? html`${t.steps ? `Step ${t.step + 1} of ${t.steps} · ` : ""}${t.rooms.map((r, i) => html`${i ? ", " : ""}<button type="button" class="ip-linkish" onClick=${() => onRoom(r)}>${r}</button>`)}`
          : "Location unknown"}
        <span class="ip-task-kind" title=${taskKindText(t.kind)}>${plain(t.kind || "")}</span>
      </div>
      ${t.steps > 1 && html`<${Meter} value=${done} max=${total} tone=${t.fake ? "violet" : "green"} label=${`${t.name} steps`} />`}
    </div>
  </li>`;
}

export function Identity({ view, events, you, onRoom, mapDef }) {
  const [open, setOpen] = useState(false);
  const me = view?.you;
  const color = you;
  const player = (view?.players || []).find((p) => p.color === color) || { color };
  const role = roleInfo(me?.role);
  const character = player.character || ownEvent(events, color, "character_created");
  const words = player.character?.words || ownEvent(events, color, "character_seeded")?.words;
  const partners = (view?.players || []).filter((p) => p.color !== color && p.role && p.role === me?.role && me?.role === "impostor");
  const tasks = myTasks(mapDef, me);
  const real = tasks.filter((t) => !t.fake);
  const doneCount = real.filter((t) => t.done).length;
  const powers = me?.powers || [];
  const nanobots = me?.nanobots_in_you || [];
  const alive = player.alive !== false;
  return html`<div class="ip-identity">
    <div class=${`ip-idcard ip-idcard--${role.tone}`} style=${`--av: ${seatColor(color)}`}>
      <div class="ip-idcard-portrait">
        <${Avatar} color=${color} size=${68} dead=${!alive} ring=${true} />
      </div>
      <div class="ip-idcard-main">
        <div class="ip-idcard-name">${me?.name && me.name !== color ? me.name : plain(color)}</div>
        <div class="ip-idcard-sub"><span class="ip-swatch" style=${`background: ${seatColor(color)}`}></span>${plain(color)} seat</div>
        <div class="ip-idcard-role">
          ${me?.role ? html`<${Pill} tone=${role.tone} icon=${role.icon}>${role.label}</${Pill}>` : html`<${Pill}>Role not dealt yet</${Pill}>`}
          ${!alive && html`<${Pill} tone="red" icon="skull">Out</${Pill}>`}
        </div>
      </div>
    </div>
    ${role.goal && html`<p class="ip-goal">${role.goal}</p>`}
    <dl class="ip-facts">
      <div><dt><${Icon} name="map" size=${14} />Location</dt>
        <dd>${player.room ? html`<button type="button" class="ip-linkish" onClick=${() => onRoom(player.room)}>${player.room}</button>` : "Unknown"}</dd></div>
      <div><dt><${Icon} name="pulse" size=${14} />Doing</dt><dd>${view?.doing ? plain(view.doing) : "Nothing in progress"}</dd></div>
      ${partners.length > 0 && html`<div><dt><${Icon} name="people" size=${14} />Partner${partners.length > 1 ? "s" : ""}</dt>
        <dd class="ip-partners">${partners.map((p) => html`<span key=${p.color} class="ip-who"><${Avatar} color=${p.color} size=${18} />${displayName(p)}</span>`)}</dd></div>`}
    </dl>
    ${nanobots.length > 0 && html`<div class="ip-alert ip-alert--red" role="status">
      <${Icon} name="nanobots" size=${18} /><div><strong>Nanobots inside you</strong>
        <ul>${nanobots.map((line, i) => html`<li key=${i}>${line}</li>`)}</ul></div></div>`}
    ${tasks.length > 0 && html`<${Section} title="Objectives" icon="task"
        aside=${real.length ? html`<span class="ip-count">${doneCount}/${real.length}</span>` : null}>
      ${real.length > 0 && html`<${Meter} value=${doneCount} max=${real.length} tone="green" label="Your tasks done" />`}
      <ul class="ip-tasks">${tasks.map((t) => html`<${TaskRow} key=${t.task_id} t=${t} onRoom=${onRoom} />`)}</ul>
    </${Section}>`}
    ${powers.length > 0 && html`<${Section} title="Powers" icon="power">
      <ul class="ip-powers">${powers.map((p) => html`<li key=${p.power}>
        <span class="ip-power-name"><${Icon} name="power" size=${13} />${plain(p.power)}</span>
        ${p.how && html`<span class="ip-power-how">${p.how}</span>`}
      </li>`)}</ul>
    </${Section}>`}
    <${Trail} events=${events} view=${view} you=${color} onRoom=${onRoom} />
    ${(character || words) && html`<div class="ip-character">
      <button type="button" class="ip-disclose" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>
        <${Icon} name="dossier" size=${15} />Your character<${Icon} name=${open ? "chevronUp" : "chevronDown"} size=${14} />
      </button>
      ${open && html`<div class="ip-character-body">
        ${character?.backstory && html`<p class="ip-backstory">${character.backstory}</p>`}
        <${Keywords} words=${words} />
        ${character?.secret && html`<p class="ip-label">Your secret</p><p class="ip-secret">${character.secret}</p>`}
      </div>`}
    </div>`}
  </div>`;
}
