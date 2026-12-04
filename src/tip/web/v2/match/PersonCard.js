// One player as this seat knows them (Crew tab): status, then a history of everything you saw
// or heard of them, newest first, with rough times. Only the seat's own events (game/person.js).
//   <PersonCard player events view you onBack onRoom />
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { personHistory, personStatus } from "../game/person.js";
import { roughTime } from "../game/when.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { Pill } from "../ui/kit.js";

const FILTERS = [["all", "All"], ["talk", "Talk"], ["seen", "Seen"], ["vote", "Votes"]];
const KIND_ICON = { talk: "say", seen: "eye", danger: "alert", vote: "ballot" };

export function PersonCard({ player, events, view, you, onBack, onRoom }) {
  const [filter, setFilter] = useState("all");
  const players = view?.players || [];
  const person = (c) => players.find((p) => p.color === c) || { color: c };
  const nameOf = (c) => displayName(person(c));
  const status = personStatus(player, events);
  const when = roughTime(events);
  const all = personHistory(events, you, player.color, nameOf);
  const shown = all.filter((h) => filter === "all" || h.kind === filter || (filter === "seen" && h.kind === "danger")).reverse();
  const lastSeen = [...all].reverse().find((h) => h.kind === "seen" && h.room);
  return html`<div class="ip-person">
    <button type="button" class="ip-linkish ip-person-back" onClick=${onBack}><${Icon} name="back" size=${14} /> Crew</button>
    <div class="ip-person-head" style=${`--av: ${seatColor(player.color)}`}>
      <${Avatar} color=${player.color} size=${46} dead=${status.kind !== "alive"} ring=${true} />
      <div>
        <div class="ip-person-name">${displayName(player)}</div>
        <div class="ip-person-status">
          ${status.kind === "ejected" ? html`<${Pill} tone="violet" icon="ballot">Voted out${status.role ? ` · ${status.role}` : ""}</${Pill}>`
            : status.kind === "dead" ? html`<${Pill} tone="red" icon="skull">Dead</${Pill}>`
            : html`<${Pill} tone="green" icon="pulse">Alive</${Pill}>`}
          ${player.role && status.kind !== "ejected" && html`<${Pill} tone="red">${player.role}</${Pill}>`}
        </div>
        ${status.kind === "alive" && html`<div class="ip-person-where">${player.room
          ? html`With you now in <button type="button" class="ip-linkish" onClick=${() => onRoom && onRoom(player.room)}>${player.room}</button>`
          : lastSeen ? html`Last seen in <button type="button" class="ip-linkish" onClick=${() => onRoom && onRoom(lastSeen.room)}>${lastSeen.room}</button>, ${when(lastSeen.tick, lastSeen.phase)}`
          : html`<span class="ip-dim">Not seen yet</span>`}</div>`}
      </div>
    </div>
    <div class="ip-chips ip-chips--tight" role="group" aria-label="Show">
      ${FILTERS.map(([k, l]) => html`<button key=${k} type="button" class=${"ip-chip" + (filter === k ? " is-on" : "")}
        aria-pressed=${filter === k ? "true" : "false"} onClick=${() => setFilter(k)}>${l}</button>`)}
    </div>
    <ol class="ip-person-history" aria-label=${`What you know about ${displayName(player)}, newest first`}>
      ${shown.length === 0 && html`<li class="ip-log-empty">Nothing yet: you have not seen or heard from them${filter === "all" ? "" : " in this way"}.</li>`}
      ${shown.map((h) => html`<li key=${h.seq + h.text} class=${`ip-person-item ip-person-item--${h.kind}`}>
        <${Icon} name=${KIND_ICON[h.kind]} size=${13} />
        <div>
          <div class="ip-person-text">${h.text}</div>
          <div class="ip-person-when">${when(h.tick, h.phase)}${h.room ? ` · ${h.room}` : ""} <span class="ip-dim">· T${h.tick}</span></div>
        </div>
      </li>`)}
    </ol>
  </div>`;
}
