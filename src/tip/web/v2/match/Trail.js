// "Your trail" in the dossier: where you have been, newest first, from your own events only
// (game/trail.js). Rooms open on the map; who you saw there shows as small avatars.
//   <Trail events view you onRoom />
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { trail } from "../game/trail.js";
import { Avatar } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";

const NOTE_ICON = { task: "task", body: "body", inspect: "inspect", danger: "alert", meeting: "megaphone" };

export function Trail({ events, view, you, onRoom }) {
  const [open, setOpen] = useState(true);
  const players = view?.players || [];
  const person = (c) => players.find((p) => p.color === c) || { color: c };
  const name = (c) => displayName(person(c));
  const stays = trail(events, you, name).filter((s) => s.room).reverse();
  if (!stays.length) return null;
  return html`<div class="ip-trail">
    <button type="button" class="ip-disclose" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>
      <${Icon} name="route" size=${15} />Your trail<span class="ip-dim">what you saw, for meetings</span>
      <${Icon} name=${open ? "chevronUp" : "chevronDown"} size=${14} />
    </button>
    ${open && html`<ol class="ip-trail-list" aria-label="Where you have been, newest first">
      ${stays.map((s, i) => html`<li key=${i} class=${"ip-trail-stay" + (s.to == null ? " is-now" : "") + (s.meeting ? " is-meeting" : "")}>
        <div class="ip-trail-head">
          <button type="button" class="ip-linkish" onClick=${() => onRoom(s.room)}>${s.room}</button>
          <span class="ip-trail-when">${s.to == null ? `since tick ${s.from}` : s.to > s.from + 1 ? `ticks ${s.from}–${s.to}` : `tick ${s.from}`}</span>
        </div>
        ${s.people.length > 0 && html`<div class="ip-trail-people">saw ${s.people.map((c) => html`<span key=${c} class="ip-who"><${Avatar} color=${c} size=${15} />${name(c)}</span>`)}</div>`}
        ${s.notes.filter((n) => n.kind !== "meeting").map((n, j) => html`<div key=${j} class=${`ip-trail-note ip-trail-note--${n.kind}`}>
          <${Icon} name=${NOTE_ICON[n.kind] || "info"} size=${12} />${n.text}</div>`)}
        ${s.meeting && html`<div class="ip-trail-note ip-trail-note--meeting"><${Icon} name="megaphone" size=${12} />Meeting here</div>`}
      </li>`)}
    </ol>`}
  </div>`;
}
