// The end of a match: who won and why, and (when this view knows them) every player's role.
//   <EndOverlay open winner reason players you replayHref onClose />
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { LinkBtn, Btn, Overlay, plain } from "../ui/kit.js";
import { roleInfo } from "./Identity.js";

function headline(winner) {
  if (winner === "crew") return ["Crew victory", "cyan", "shield"];
  if (winner === "impostors") return ["Impostors prevail", "red", "knife"];
  if (winner === "timeout") return ["Time ran out", "neutral", "clock"];
  if (!winner) return ["Match over", "neutral", "signal"];
  return [`${plain(winner)} won`, "violet", "target"];
}

export function EndOverlay({ open, winner, reason, state = null, players = [], you = null, replayHref, onClose }) {
  const [title, tone, icon] = headline(winner);
  const yourRole = you ? players.find((p) => p.color === you)?.role : null;
  const youWon = winner && yourRole && ((winner === "crew" && yourRole === "crew") || (winner === "impostors" && yourRole === "impostor"));
  const shown = players.filter((p) => p.role || p.alive != null);
  return html`<${Overlay} open=${open} onClose=${onClose} label="Match over" class=${`ip-end ip-end--${tone}`}>
    <div class="ip-end-burst"><${Icon} name=${icon} size=${40} /></div>
    <p class="ip-label ip-end-kicker">${state === "stopped" ? "Match stopped" : state === "failed" ? "Stopped by an error" : "Match complete"}</p>
    <h2 class="ip-end-title">${title}</h2>
    ${youWon != null && yourRole && html`<p class=${"ip-end-you" + (youWon ? " is-win" : " is-loss")}>${youWon ? "Your side won." : "Your side lost."}</p>`}
    ${reason && html`<p class="ip-end-reason">${plain(reason)}.</p>`}
    ${shown.length > 0 && html`<ul class="ip-end-roster">${shown.map((p) => {
      const r = p.role ? roleInfo(p.role) : null;
      return html`<li key=${p.color} class=${"ip-end-player" + (p.role === "impostor" ? " is-impostor" : "")} style=${`--av: ${seatColor(p.color)}`}>
        <${Avatar} color=${p.color} size=${46} dead=${p.alive === false} />
        <span class="ip-end-name">${p.color === you ? "You" : displayName(p)}</span>
        <span class=${"ip-end-role" + (r ? ` is-${r.tone}` : "")}>${r ? r.label : "Role unknown"}</span>
      </li>`;
    })}</ul>`}
    <div class="ip-stage-actions ip-end-actions">
      <${LinkBtn} variant="primary" icon="log" href=${replayHref}>Open the full replay</${LinkBtn}>
      ${onClose && html`<${Btn} variant="quiet" onClick=${onClose}>Look at the board</${Btn}>`}
    </div>
  </${Overlay}>`;
}
