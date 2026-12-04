// The end of a replay: who won and why, and every player with their role and who played them.
//   <EndCard view seats events />
// - view: GET /api/matches/{id}/state at the last seq (the server reveals roles once it is over);
// - seats: the match status seats ({color, adapter, handed_to, started_as}).
// playerType(seat) is the plain "who played this seat" text, also used by the Matches list:
// - events: the match events (optional): each player's `final_words` message shows under their role line,
//   tagged "(neural link)" when they were out of the game. With none (an old log) the card is unchanged.
// a seat handed over mid-match reads e.g. "you, then built-in bot".
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName, seatVar } from "./ShipMap.js";
import { Keywords } from "./Keywords.js";

const TYPES = { human: "you", random: "built-in bot", scripted: "built-in bot",
                cli: "an outside program", cli_subprocess: "AI (command line)",
                openai_compat: "AI" };

function typeText(adapter, endpoint) {
  const base = TYPES[adapter] || String(adapter || "unknown").replace(/_/g, " ");
  return endpoint ? `${base} (${endpoint})` : base;
}

export function playerType(seat) {
  if (!seat) return "";
  if (seat.handed_to) {
    return `${typeText(seat.started_as)}, then ${typeText(seat.handed_to.adapter, seat.handed_to.endpoint)}`;
  }
  return typeText(seat.adapter, seat.endpoint);
}

function plain(text) {
  return String(text ?? "").replace(/_/g, " ");
}

function headline(winner) {
  if (winner === "timeout") return "No winner: time ran out";
  if (winner === "crew") return "The crew won";
  if (winner === "impostors") return "The impostors won";
  return `${plain(winner)} won`;
}

export function EndCard({ view, seats, events }) {
  if (!view?.winner) return null;
  const bySeat = Object.fromEntries((seats || []).map((s) => [s.color, s]));
  const words = {};
  for (const e of events || []) if (e.type === "final_words" && e.payload?.who) words[e.payload.who] = e.payload;
  return html`<section class="card end-card" aria-labelledby="end-title">
    <h2 id="end-title">${headline(view.winner)}</h2>
    ${view.reason && html`<p>${plain(view.reason).replace(/^./, (c) => c.toUpperCase())}.</p>`}
    <table class="list">
      <thead><tr><th>Player</th><th>Role</th><th>At the end</th><th>Played by</th></tr></thead>
      <tbody>
        ${(view.players || []).map((p) => [html`<tr key=${p.color}
            class=${p.role === "impostor" ? "is-impostor" : ""}>
          <td><span class="seat-swatch" style=${`background: ${seatVar(p.color)}`} aria-hidden="true"></span>
            ${" "}${displayName(p)}</td>
          <td>${p.role ? plain(p.role) : "not known"}</td>
          <td>${p.alive === false ? "out" : "alive"}</td>
          <td>${playerType(bySeat[p.color])}</td>
        </tr>`,
        words[p.color]?.text && html`<tr key=${p.color + "-words"} class="final-words">
          <td colspan="4"><span class="note">${words[p.color].dead ? "(neural link) " : ""}Last words:</span>
            ${" "}“${words[p.color].text}”</td>
        </tr>`])}
      </tbody>
    </table>
    ${(view.players || []).some((p) => p.character) && html`<div class="end-characters">
      <h3>Characters</h3>
      ${(view.players || []).filter((p) => p.character).map((p) => html`<details key=${p.color} class="group">
        <summary><span class="seat-swatch" style=${`background: ${seatVar(p.color)}`} aria-hidden="true"></span>
          ${" "}${displayName(p)}</summary>
        ${p.character.backstory && html`<h4>Backstory</h4>
        <p class="pre-line">${p.character.backstory}</p>`}
        <${Keywords} words=${p.character.words} />
        ${p.character.secret && html`<h4>Secret motive</h4><p class="pre-line">${p.character.secret}</p>`}
      </details>`)}
    </div>`}
  </section>`;
}
