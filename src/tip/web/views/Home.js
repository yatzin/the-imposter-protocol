// Home: the first-run guide on a fresh install; afterwards the running match (if any), recent
// matches and a "New game" button.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api } from "../api.js";
import { href } from "../router.js";
import { FirstRun, needsFirstRun } from "./FirstRun.js";

const LIVE = ["created", "running", "paused"];
const RECENT = 8;
const STATE_TEXT = { created: "Ready to start", running: "Running", paused: "Paused",
                     ended: "Finished", archived: "Finished", failed: "Stopped by an error",
                     stopped: "Stopped" };

function when(created) {
  if (!created) return "";
  const d = new Date(created);
  return Number.isNaN(d.getTime()) ? String(created) : d.toLocaleString();
}

function Seats({ seats }) {
  return html`<span class="seat-dots" aria-hidden="true">
    ${(seats || []).map((s) => html`<span key=${s.color}
      class=${"seat-swatch seat-" + String(s.color).toLowerCase()} title=${s.color}></span>`)}
  </span>`;
}

export function winnerText(m) {
  if (m.unreadable) return "Could not be read";
  if (!m.winner) return "";
  if (m.winner === "timeout") return "No winner (time ran out)";
  return `${m.winner.charAt(0).toUpperCase()}${m.winner.slice(1)} won`;
}

function LiveMatches({ matches }) {
  if (!matches.length) return null;
  return html`<section class="card" aria-labelledby="live-title">
    <h2 id="live-title">${matches.length === 1 ? "Match in progress" : "Matches in progress"}</h2>
    ${matches.map((m) => html`<div key=${m.id} class="live-row">
      <div>
        <div><${Seats} seats=${m.seats} /> <strong>${STATE_TEXT[m.state] || m.state}</strong>
          ${m.seats && m.seats.some((s) => s.waiting) && html` <span class="badge">Waiting for a player</span>`}</div>
        <div class="note">Started ${when(m.created)} · tick ${m.tick ?? 0}</div>
      </div>
      <a class="btn btn-primary" href=${href("match", m.id)}>Open</a>
    </div>`)}
  </section>`;
}

function Recent({ matches }) {
  return html`<section class="card" aria-labelledby="recent-title">
    <h2 id="recent-title">Recent matches</h2>
    ${matches.length === 0
      ? html`<p class="note">No finished matches yet. Press “New game” to set one up.</p>`
      : html`<table class="list">
        <thead><tr><th scope="col">Date</th><th scope="col">Players</th><th scope="col">Result</th>
          <th scope="col"><span class="visually-hidden">Open</span></th></tr></thead>
        <tbody>
          ${matches.map((m) => html`<tr key=${m.id}>
            <td>${when(m.created) || m.id}</td>
            <td><${Seats} seats=${m.seats} /></td>
            <td>${winnerText(m) || STATE_TEXT[m.state] || m.state}</td>
            <td>${!m.unreadable && html`<a class="btn btn-small" href=${href("review", m.id)}>Replay</a>`}</td>
          </tr>`)}
        </tbody>
      </table>`}
    <p style="margin: 12px 0 0"><a href="#/matches">See all matches</a></p>
  </section>`;
}

export function Home() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [guide, setGuide] = useState(false);

  const load = async () => {
    setError(null);
    try {
      const [matches, secrets] = await Promise.all([api("GET", "/api/matches"), api("GET", "/api/secrets")]);
      setData({ matches: matches || [] });
      setGuide(needsFirstRun(secrets));
    } catch (e) {
      setError(e.message);
    }
  };
  useEffect(() => { load(); }, []);

  if (error) {
    return html`<div class="message message-error" role="alert">Could not load your matches: ${error}
      <div><button type="button" class="btn btn-small" onClick=${load}>Try again</button></div></div>`;
  }
  if (!data) return html`<p class="note">Loading…</p>`;
  if (guide) return html`<${FirstRun} onDone=${() => setGuide(false)} />`;

  const live = data.matches.filter((m) => LIVE.includes(m.state));
  const done = data.matches.filter((m) => !LIVE.includes(m.state)).slice(0, RECENT);
  return html`<div>
    <div class="actions" style="margin-bottom: 16px">
      <a class="btn btn-primary" href="#/new">New game</a>
      <button type="button" class="btn btn-link" onClick=${() => setGuide(true)}>Show the welcome guide</button>
    </div>
    <${LiveMatches} matches=${live} />
    <${Recent} matches=${done} />
  </div>`;
}
