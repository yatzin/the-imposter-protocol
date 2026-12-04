// Modern Matches: every match (live and on disk), newest first, as a mission log. Filter chips,
// open one (a match still going opens Watch, or your seat when a person plays in it; a finished
// one the replay), or move it to the trash folder.
import { html, useEffect, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../../api.js";
import { href } from "../../router.js";
import { toast } from "../../components/Toast.js";
import { ConfirmDialog } from "../../components/ConfirmDialog.js";
import { playerType } from "../../components/EndCard.js";
import { LIVE, STATE_TEXT, playedSeat } from "../../views/Live.js";
import { Avatar } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { Btn, Empty, LinkBtn, plain } from "../ui/kit.js";
import { when } from "./shared.js";

const FILTERS = [
  ["all", "All", () => true],
  ["live", "In progress", (m) => !m.unreadable && LIVE.includes(m.state)],
  ["finished", "Finished", (m) => !m.unreadable && ["ended", "archived"].includes(m.state)],
  ["stopped", "Stopped or failed", (m) => !m.unreadable && ["stopped", "failed"].includes(m.state)],
  ["unreadable", "Unreadable", (m) => !!m.unreadable],
];

export function Crew({ seats, size = 26 }) {
  return html`<span class="ip-crew">${(seats || []).map((s) => {
    const who = `${s.name && s.name !== s.color ? `${s.name} (${s.color})` : s.color}: ${playerType(s)}`;
    return html`<span key=${s.color} class=${"ip-crew-member" + (s.adapter === "human" || s.started_as === "human" ? " is-human" : "")} title=${who}>
      <${Avatar} color=${s.color} size=${size} title=${who} /></span>`;
  })}</span>`;
}

export function Outcome({ m }) {
  if (m.unreadable) return html`<span class="ip-outcome is-bad"><${Icon} name="alert" size=${14} />Unreadable</span>`;
  if (LIVE.includes(m.state)) return html`<span class="ip-outcome is-live"><span class="ip-live-dot"></span>${STATE_TEXT[m.state]}</span>`;
  if (m.winner === "crew") return html`<span class="ip-outcome is-crew"><${Icon} name="shield" size=${14} />Crew won</span>`;
  if (m.winner === "impostors") return html`<span class="ip-outcome is-imp"><${Icon} name="knife" size=${14} />Impostors won</span>`;
  if (m.winner === "timeout") return html`<span class="ip-outcome"><${Icon} name="clock" size=${14} />Time ran out</span>`;
  if (m.winner) return html`<span class="ip-outcome is-wild"><${Icon} name="target" size=${14} />${plain(m.winner)} won</span>`;
  return html`<span class="ip-outcome"><${Icon} name="stop" size=${12} />${STATE_TEXT[m.state] || m.state}</span>`;
}

export function MatchesScreen() {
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
        toast(e.status === 409 ? "This match is still going. Stop it first, then delete it." : e.message, "error", 6000);
      }
    }
    load();
  };
  if (error) {
    return html`<div class="ip-page"><div class="ip-card ip-card--alert" role="alert"><p>The match list could not be loaded: ${error}</p>
      <${Btn} onClick=${load}>Try again</${Btn}></div></div>`;
  }
  if (!matches) return html`<div class="ip-loading"><span class="ip-spinner"></span>Loading…</div>`;
  const test = (FILTERS.find(([k]) => k === filter) || FILTERS[0])[2];
  const rows = matches.filter(test);
  const counts = Object.fromEntries(FILTERS.map(([k, , f]) => [k, matches.filter(f).length]));
  return html`<div class="ip-page">
    <header class="ip-pagehead">
      <div><p class="ip-label">Mission log</p><h1 class="ip-pagetitle">Matches</h1></div>
      <${LinkBtn} variant="primary" icon="plus" href="#/new">New game</${LinkBtn}>
    </header>
    ${matches.length === 0 ? html`<${Empty} icon="list" title="No matches yet">Matches you start are listed here, so you can replay them later.</${Empty}>` : html`
    <div class="ip-chips" role="group" aria-label="Show">
      ${FILTERS.filter(([k]) => k === "all" || counts[k]).map(([k, label]) => html`<button key=${k} type="button"
        class=${"ip-chip" + (filter === k ? " is-on" : "")} aria-pressed=${filter === k ? "true" : "false"} onClick=${() => setFilter(k)}>
        ${label}<span class="ip-chip-n">${counts[k]}</span></button>`)}
    </div>
    ${rows.length === 0 ? html`<p class="ip-dim">No matches fit this filter.</p>` : html`<ul class="ip-matchlist">
      ${rows.map((m) => {
        if (m.unreadable) {
          return html`<li key=${m.id} class="ip-matchrow is-bad"><${Outcome} m=${m} />
            <span class="ip-mono">${m.id}</span><span class="ip-dim">The run may have crashed or its files are damaged.</span>
            <div class="ip-matchrow-actions"><${Btn} size="sm" variant="danger" icon="trash" onClick=${() => setDoomed(m)}>Delete</${Btn}></div></li>`;
        }
        const live = LIVE.includes(m.state);
        const mine = playedSeat(m, m.id);
        const open = mine ? href("play", m.id, mine.color) : live ? href("match", m.id) : href("review", m.id);
        return html`<li key=${m.id} class=${"ip-matchrow" + (live ? " is-live" : "")}>
          <${Outcome} m=${m} />
          <div class="ip-matchrow-main">
            <span class="ip-matchrow-when">${when(m.created) || html`<span class="ip-mono">${m.id}</span>`}</span>
            <span class="ip-dim">${m.setup || "setup not recorded"} · ${m.ticks ?? m.tick ?? 0} ticks</span>
          </div>
          <${Crew} seats=${m.seats} size=${26} />
          <div class="ip-matchrow-actions">
            <${LinkBtn} size="sm" variant=${live ? "primary" : "ghost"} icon=${mine ? "person" : live ? "eye" : "log"} href=${open}>
              ${mine ? "Your seat" : live ? "Watch" : "Replay"}</${LinkBtn}>
            <button type="button" class="ip-iconbtn" disabled=${live} aria-label="Delete this match"
              title=${live ? "Stop the match first" : "Move this match to the trash folder"} onClick=${() => setDoomed(m)}><${Icon} name="trash" size=${16} /></button>
          </div>
        </li>`;
      })}
    </ul>`}`}
    <${ConfirmDialog} open=${!!doomed} title="Delete this match?" danger confirmLabel="Delete"
      message="This moves it to the trash folder (.trash inside the matches folder). It no longer shows here; to get it back, move its folder out of the trash folder."
      onConfirm=${remove} onCancel=${() => setDoomed(null)} />
  </div>`;
}
