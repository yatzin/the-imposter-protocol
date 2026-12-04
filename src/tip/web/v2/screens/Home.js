// Modern Home: the command deck. The first-run guide on a fresh install (the classic guide);
// afterwards the matches in progress, the latest results and a big "New game".
import { html, useEffect, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api } from "../../api.js";
import { href } from "../../router.js";
import { FirstRun, needsFirstRun } from "../../views/FirstRun.js";
import { LIVE, STATE_TEXT, playedSeat } from "../../views/Live.js";
import { Icon } from "../ui/icons.js";
import { Btn, Empty, LinkBtn } from "../ui/kit.js";
import { Crew, Outcome } from "./Matches.js";
import { when } from "./shared.js";

const RECENT = 6;

export function HomeScreen() {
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
    return html`<div class="ip-page"><div class="ip-card ip-card--alert" role="alert"><${Icon} name="alert" size=${24} />
      <p>Could not load your matches: ${error}</p><${Btn} onClick=${load}>Try again</${Btn}></div></div>`;
  }
  if (!data) return html`<div class="ip-loading"><span class="ip-spinner"></span>Loading…</div>`;
  if (guide) return html`<div class="ip-page v2-compat"><${FirstRun} onDone=${() => setGuide(false)} /></div>`;
  const live = data.matches.filter((m) => !m.unreadable && LIVE.includes(m.state));
  const done = data.matches.filter((m) => !LIVE.includes(m.state)).slice(0, RECENT);
  const finished = data.matches.filter((m) => !m.unreadable && m.winner);
  const crew = finished.filter((m) => m.winner === "crew").length;
  return html`<div class="ip-page ip-home">
    <section class="ip-hero">
      <div class="ip-hero-grid" aria-hidden="true"></div>
      <div class="ip-hero-text">
        <p class="ip-label ip-hero-kicker">Social deduction · AI operatives</p>
        <h1 class="ip-hero-title">Trust no signal.</h1>
        <p class="ip-hero-sub">Crew and AI operatives share a station. Someone aboard is not who they claim.
          Run tasks, read the cameras, call the meeting — and vote out the impostor before it is too late.</p>
        <div class="ip-hero-cta">
          <${LinkBtn} variant="primary" size="lg" icon="plus" href="#/new">New game</${LinkBtn}>
          <${LinkBtn} size="lg" icon="list" href="#/matches">All matches</${LinkBtn}>
          <${Btn} variant="quiet" onClick=${() => setGuide(true)}>Welcome guide</${Btn}>
        </div>
      </div>
      <div class="ip-hero-stats">
        <div class="ip-bigstat"><span class="ip-bigstat-v">${live.length}</span><span class="ip-label">In progress</span></div>
        <div class="ip-bigstat"><span class="ip-bigstat-v">${finished.length}</span><span class="ip-label">Completed</span></div>
        <div class="ip-bigstat"><span class="ip-bigstat-v">${finished.length ? Math.round((crew / finished.length) * 100) : 0}<small>%</small></span><span class="ip-label">Crew wins</span></div>
      </div>
    </section>

    ${live.length > 0 && html`<section class="ip-block" aria-labelledby="ip-live-title">
      <h2 class="ip-block-title" id="ip-live-title"><span class="ip-live-dot"></span>Active operations</h2>
      <div class="ip-ops">${live.map((m) => {
        const mine = playedSeat(m, m.id);
        const waiting = (m.seats || []).some((s) => s.waiting);
        return html`<a key=${m.id} class="ip-op" href=${mine ? href("play", m.id, mine.color) : href("match", m.id)}>
          <div class="ip-op-top"><span class=${"ip-run ip-run--" + (m.state === "running" ? "auto" : m.state === "paused" ? "paused" : "idle")}>
            <span class="ip-run-dot"></span>${STATE_TEXT[m.state] || m.state}</span>
            ${waiting && html`<span class="ip-pill ip-pill--amber">Waiting for a player</span>`}</div>
          <${Crew} seats=${m.seats} size=${30} />
          <div class="ip-op-meta">Started ${when(m.created)} · tick ${m.tick ?? 0}${m.setup ? ` · ${m.setup}` : ""}</div>
          <span class="ip-op-go">${mine ? "Go to your seat" : "Watch"}<${Icon} name="forward" size=${15} /></span>
        </a>`;
      })}</div>
    </section>`}

    <section class="ip-block" aria-labelledby="ip-recent-title">
      <div class="ip-block-head"><h2 class="ip-block-title" id="ip-recent-title">Recent results</h2>
        <a class="ip-linkish" href="#/matches">See all</a></div>
      ${done.length === 0 ? html`<${Empty} icon="log" title="No finished matches yet">Start a new game; finished matches show up here for replay.</${Empty}>`
        : html`<ul class="ip-results">${done.map((m) => html`<li key=${m.id}>
          <${Outcome} m=${m} />
          <${Crew} seats=${m.seats} size=${24} />
          <span class="ip-dim">${when(m.created) || m.id}</span>
          ${!m.unreadable && html`<${LinkBtn} size="sm" icon="log" href=${href("review", m.id)}>Replay</${LinkBtn}>`}
        </li>`)}</ul>`}
    </section>
  </div>`;
}
