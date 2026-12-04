// Everyone in the match as this view knows them: avatar, name, last known room, and status.
// Roles show only when the view model carries them (World view, a revealed match, or a partner).
//   <Roster view you selected onPick onRoom title? />
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { plain } from "../ui/kit.js";
import { roleInfo } from "./Identity.js";

function name(p) {
  return p.name && p.name !== p.color ? p.name : plain(p.color);
}

export function Roster({ view, you = null, selected = null, onPick, onRoom, compact = false, events = null }) {
  const players = view?.players || [];
  if (!players.length) return null;
  const alive = players.filter((p) => p.alive !== false).length;
  const ejected = new Map((events || []).filter((e) => e.type === "ejected" && e.payload?.who)
    .map((e) => [e.payload.who, e.payload.role || null]));
  const outLabel = (p) => (ejected.has(p.color) ? `Voted out${ejected.get(p.color) ? ` · ${ejected.get(p.color)}` : ""}` : "Dead");
  return html`<div class=${"ip-roster" + (compact ? " is-compact" : "")}>
    <div class="ip-roster-head"><span class="ip-label"><${Icon} name="people" size=${14} />Crew manifest</span>
      <span class="ip-count">${alive} alive${players.some((p) => p.alive == null) ? " (known)" : ""}</span></div>
    <ul class="ip-roster-list">
      ${players.map((p) => {
        const out = p.alive === false;
        const role = p.role ? roleInfo(p.role) : null;
        return html`<li key=${p.color}>
          <button type="button" class=${"ip-roster-row" + (selected === p.color ? " is-selected" : "") + (out ? " is-out" : "") + (p.color === you ? " is-you" : "")}
              aria-pressed=${selected === p.color ? "true" : "false"} onClick=${() => onPick && onPick(p.color)}
              style=${`--av: ${seatColor(p.color)}`}>
            <${Avatar} color=${p.color} size=${30} dead=${out} />
            <span class="ip-roster-name">${name(p)}${p.color === you ? html` <span class="ip-you-tag">you</span>` : ""}</span>
            <span class=${"ip-roster-where" + (out ? (ejected.has(p.color) ? " is-ejected" : " is-dead") : "")}>${out ? outLabel(p) : p.room ? p.room : html`<span class="ip-dim">unseen</span>`}</span>
            ${role && html`<span class=${`ip-role-dot ip-role-dot--${role.tone}`} title=${role.label}><${Icon} name=${role.icon} size=${12} /></span>`}
          </button>
        </li>`;
      })}
    </ul>
  </div>`;
}
