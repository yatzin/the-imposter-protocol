// Matches: every match (live and on disk) in a table, newest first. Filter by state, open one
// (a match still going opens the Live screen, or the seat when a person plays in it, a finished
// one the replay), or delete it (the server moves its folder to the trash folder). A match
// folder the server could not read shows greyed out with a note.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { href } from "../router.js";
import { toast } from "../components/Toast.js";
import { ConfirmDialog } from "../components/ConfirmDialog.js";
import { playerType } from "../components/EndCard.js";
import { LIVE, STATE_TEXT, playedSeat } from "./Live.js";
import { winnerText } from "./Home.js";

const FILTERS = [
  ["all", "All matches", () => true],
  ["live", "In progress", (m) => !m.unreadable && LIVE.includes(m.state)],
  ["finished", "Finished", (m) => !m.unreadable && ["ended", "archived"].includes(m.state)],
  ["stopped", "Stopped or failed", (m) => !m.unreadable && ["stopped", "failed"].includes(m.state)],
  ["unreadable", "Could not be read", (m) => !!m.unreadable],
];

function when(created) {
  if (!created) return "";
  const d = new Date(created);
  return Number.isNaN(d.getTime()) ? String(created) : d.toLocaleString();
}

function Seats({ seats }) {
  return html`<span class="seat-dots">
    ${(seats || []).map((s) => {
      const who = `${s.name && s.name !== s.color ? `${s.name} (${s.color})` : s.color}: ${playerType(s)}`;
      return html`<span key=${s.color} class=${"seat-swatch seat-" + String(s.color).toLowerCase()}
        title=${who} role="img" aria-label=${who}></span>`;
    })}
  </span>`;
}

function Row({ m, onDelete }) {
  if (m.unreadable) {
    return html`<tr class="is-unreadable">
      <td colspan="6"><span class="mono">${m.id}</span> · This match could not be read${" "}
        <span class="note">(the run may have crashed or its files are damaged).</span></td>
      <td class="row-actions"><button type="button" class="btn btn-small btn-danger"
        onClick=${() => onDelete(m)}>Delete</button></td>
    </tr>`;
  }
  const live = LIVE.includes(m.state);
  const mine = playedSeat(m, m.id); // a person plays in it: the seat, never the full view
  const open = mine ? href("play", m.id, mine.color) : live ? href("match", m.id) : href("review", m.id);
  return html`<tr>
    <td>${STATE_TEXT[m.state] || m.state}</td>
    <td>${when(m.created) || html`<span class="mono">${m.id}</span>`}</td>
    <td>${m.setup || html`<span class="note">not recorded</span>`}</td>
    <td><${Seats} seats=${m.seats} /></td>
    <td>${winnerText(m) || html`<span class="note">${live ? "not over yet" : "none"}</span>`}</td>
    <td>${m.ticks ?? m.tick ?? 0}</td>
    <td class="row-actions"><div class="actions">
      <a class="btn btn-small btn-primary" href=${open}>
        ${mine ? "Go to your seat" : live ? "Watch" : "Replay"}</a>
      <button type="button" class="btn btn-small btn-danger" disabled=${live}
        title=${live ? "Stop the match first" : "Move this match to the trash folder"}
        onClick=${() => onDelete(m)}>Delete</button>
    </div></td>
  </tr>`;
}

export function Matches() {
  const [matches, setMatches] = useState(null);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState("all");
  const [doomed, setDoomed] = useState(null);
  const load = async () => {
    setError(null);
    try {
      const list = await api("GET", "/api/matches");
      setMatches(Array.isArray(list) ? list : []);
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) setError(e.message);
    }
  };
  useEffect(() => { load(); }, []);

  const remove = async () => {
    const m = doomed;
    setDoomed(null);
    try {
      await api("DELETE", `/api/matches/${encodeURIComponent(m.id)}`);
      toast("The match was moved to the trash folder.");
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        toast(e.status === 409 ? "This match is still going. Stop it first, then delete it." : e.message,
              "error", 6000);
      }
    }
    load();
  };

  if (error) {
    return html`<div class="message message-error" role="alert">The match list could not be loaded: ${error}
      <div class="actions"><button type="button" class="btn btn-small" onClick=${load}>Try again</button></div></div>`;
  }
  if (!matches) return html`<p class="note">Loading…</p>`;
  if (!matches.length) {
    return html`<div class="card empty-state">
      <h2>No matches yet</h2>
      <p>Matches you start are listed here, so you can replay them later.</p>
      <a class="btn btn-primary" href="#/new">Start a new game</a>
    </div>`;
  }
  const test = (FILTERS.find(([k]) => k === filter) || FILTERS[0])[2];
  const rows = matches.filter(test);
  return html`<div>
    <div class="card">
      <div class="matches-head">
        <label>Show
          <select value=${filter} onChange=${(e) => setFilter(e.currentTarget.value)}>
            ${FILTERS.map(([k, label]) => html`<option key=${k} value=${k}>${label}</option>`)}
          </select>
        </label>
        <span class="note">${rows.length} of ${matches.length} matches</span>
      </div>
      ${rows.length === 0
        ? html`<p class="note">No matches fit this filter. Choose “All matches” to see every one.</p>`
        : html`<div class="table-scroll"><table class="list matches-table">
          <thead><tr><th>State</th><th>Created</th><th>Setup</th><th>Players</th><th>Winner</th>
            <th>Length (ticks)</th><th><span class="visually-hidden">Actions</span></th></tr></thead>
          <tbody>${rows.map((m) => html`<${Row} key=${m.id} m=${m} onDelete=${setDoomed} />`)}</tbody>
        </table></div>`}
    </div>
    <${ConfirmDialog} open=${!!doomed} title="Delete this match?" danger confirmLabel="Delete"
      message="This moves it to the trash folder (.trash inside the matches folder). It no longer shows here; to get it back, move its folder out of the trash folder."
      onConfirm=${remove} onCancel=${() => setDoomed(null)} />
  </div>`;
}
