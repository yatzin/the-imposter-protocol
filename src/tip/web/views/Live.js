// Live match: header, map (center), transcript and feed (right), inspector (opens on a token),
// controls (bottom). Events arrive over the stream; after each batch the browser re-asks the
// server for the match picture (/state) instead of working it out itself.
// A live match with a seat played by a person ("You": adapter human, or a seat that started as
// one and was handed over) shows only a notice with a link to that seat until the match is
// over, in every tab (the server's status says so). sessionStorage `tip.seat.<id>` only hints
// which seat is this browser's when there are several.
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { href } from "../router.js";
import { ShipMap, displayName, seatVar } from "../components/ShipMap.js";
import { Transcript } from "../components/Transcript.js";
import { Inspector } from "../components/Inspector.js";
import { roundLabel } from "../rounds.js";
import { Controls } from "../components/Controls.js";
import { controlAction } from "../components/ControlBar.js";

export const LIVE = ["created", "running", "paused"];
export const STATE_TEXT = { created: "Ready to start", running: "Running", paused: "Paused",
                            ended: "Finished", archived: "Finished", failed: "Stopped by an error",
                            stopped: "Stopped" };
const PHASE_TEXT = { setup: "Getting ready", free_roam: "Free roam", meeting: "Meeting",
                     voting: "Voting", ended: "Over" };
const REFRESH_MS = 150;
const RETRY_MS = [1000, 2000, 4000, 8000, 15000];
const LOCK_POLL_MS = 5000;
const POLL_MS = 1000;

export function path(id, rest = "") {
  return `/api/matches/${encodeURIComponent(id)}${rest}`;
}

function plain(text) {
  return String(text ?? "").replace(/_/g, " ");
}

export function heldSeat(id) {
  try {
    const raw = sessionStorage.getItem(`tip.seat.${id}`);
    if (!raw) return null;
    const seat = JSON.parse(raw);
    return seat && seat.color ? seat : null;
  } catch {
    return null;
  }
}

// The person-played seat of a live match (the hinted one first), or null: the seat lock.
export function playedSeat(status, id) {
  if (!status || !LIVE.includes(status.state)) return null;
  const mine = (status.seats || []).filter((s) => s.adapter === "human" || s.started_as === "human");
  if (!mine.length) return null;
  const hint = heldSeat(id);
  return mine.find((s) => hint && s.color === hint.color) || mine[0];
}

export function winnerText(winner, reason) {
  if (!winner) return "";
  const who = winner === "timeout" ? "No winner (time ran out)"
    : `${winner.charAt(0).toUpperCase()}${winner.slice(1)} won`;
  return reason ? `${who}: ${plain(reason)}.` : `${who}.`;
}

function SeatLock({ id, seat }) {
  return html`<div class="card empty-state">
    <h2>You are playing in this match. The full view unlocks when it ends.</h2>
    <p>Until then this screen stays hidden, in every tab, so you only know what your player
      knows.${seat.handed_to ? " Your seat is played for you now; you can still watch it from there." : ""}</p>
    <a class="btn btn-primary" href=${href("play", id, seat.color)}>Go to your seat</a>
  </div>`;
}

// Shared with Review: without `onPerspective` there is no view picker; `alerts` (default: the
// match is live) shows the meeting and sabotage lines; `children` go at the end of the facts row.
export function Header({ id, status, view, perspective, onPerspective, connection, alerts,
                         children }) {
  const players = view?.players || [];
  const alive = players.filter((p) => p.alive === true).length;
  const bar = view?.task_bar;
  const meeting = view?.meeting;
  const names = Object.fromEntries(players.map((p) => [p.color, p]));
  const live = alerts ?? LIVE.includes(status.state); // alerts are about the running match only
  return html`<div class="live-header card">
    <div class="live-title">
      <h2>Match ${id}</h2>
      <span class="badge">${STATE_TEXT[status.state] || status.state}</span>
      ${status.setup && html`<span class="note">Setup: ${status.setup}</span>`}
      ${connection && html`<span class="badge badge-muted" role="status">${connection}</span>`}
    </div>
    <div class="live-facts">
      <span>Tick <strong>${view?.tick ?? status.tick ?? 0}</strong></span>
      <span>${PHASE_TEXT[view?.phase || status.phase] || plain(view?.phase || status.phase)}</span>
      ${players.length > 0 && html`<span>Alive: <strong>${alive}</strong> of ${players.length}${perspective ? " (as far as this player knows)" : ""}</span>`}
      ${bar && html`<span class="task-bar" title="Task steps done">
        Tasks <meter min="0" max=${bar.total || 1} value=${bar.done}></meter> ${bar.done} of ${bar.total}</span>`}
      ${onPerspective && html`<label class="perspective">View:
        <select value=${perspective || ""} onChange=${(e) => onPerspective(e.currentTarget.value || null)}>
          <option value="">World (everything)</option>
          ${players.map((p) => html`<option key=${p.color} value=${p.color}>What ${displayName(p)} knows</option>`)}
        </select>
      </label>`}
      ${children}
    </div>
    ${live && meeting && html`<p class="live-alert">Meeting in progress (${roundLabel(meeting)})${meeting.speaking ? html` · speaking now: ${displayName(names[meeting.speaking] || { color: meeting.speaking })}` : ""}</p>`}
    ${live && (view?.sabotage || []).map((s) => html`<p key=${s.name} class="live-alert live-alert-danger">
      ${plain(s.name)} sabotage${s.deadline_tick != null ? ` — it must be fixed by tick ${s.deadline_tick}` : ""}</p>`)}
  </div>`;
}

export function Players({ view, selected, onPick }) {
  const players = view?.players || [];
  if (!players.length) return null;
  return html`<ul class="player-list" aria-label="Players">
    ${players.map((p) => html`<li key=${p.color}>
      <button type="button" class=${"player-chip" + (selected === p.color ? " is-selected" : "")}
        aria-pressed=${selected === p.color ? "true" : "false"} onClick=${() => onPick && onPick(p.color)}>
        <span class="seat-swatch" style=${`background: ${seatVar(p.color)}`} aria-hidden="true"></span>
        <span>${displayName(p)}</span>
        <span class="note">${p.alive === false ? "out" : p.room || "?"}</span>
      </button>
    </li>`)}
  </ul>`;
}

function Ended({ id, status, view }) {
  const text = winnerText(view?.winner || status.winner, view?.reason || status.reason);
  return html`<div class="message message-success live-ended">
    <strong>The match is over.</strong> ${text || STATE_TEXT[status.state] || ""}
    <a class="btn btn-small" href=${href("review", id, "secrets")}>Open the replay</a>
  </div>`;
}

function LiveMatch({ id, status, setStatus }) {
  const [mapDef, setMapDef] = useState(null);
  const [mapError, setMapError] = useState(null);
  const [view, setView] = useState(null);
  const [events, setEvents] = useState([]);
  const [agentEvents, setAgentEvents] = useState([]);
  const [perspective, setPerspective] = useState(null);
  const [selected, setSelected] = useState(null);
  const [connection, setConnection] = useState("Connecting…");
  const [busy, setBusy] = useState(false);
  const ref = useRef({ events: [], lastSeq: 0, agentSeq: 0, perspective: null, timer: null,
                       final: false, alive: true });

  const refresh = async () => {
    const r = ref.current;
    r.timer = null;
    const who = r.perspective;
    try {
      const agentQ = who ? `agent=${encodeURIComponent(who)}` : "";
      const [st, v, more] = await Promise.all([
        api("GET", path(id)),
        api("GET", path(id, `/state${who ? "?" + agentQ : ""}`)),
        who ? api("GET", path(id, `/events?since=${r.agentSeq}&${agentQ}`)) : null,
      ]);
      if (!r.alive || who !== r.perspective) return;
      if (st && !st.errors) setStatus(st);
      if (v && !v.errors) setView(v);
      // two refreshes can overlap (a perspective switch runs one at once): keep only new events
      const fresh = Array.isArray(more) ? more.filter((e) => e.seq > r.agentSeq) : [];
      if (fresh.length) {
        r.agentSeq = fresh[fresh.length - 1].seq;
        setAgentEvents((list) => [...list, ...fresh]);
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return;
      if (r.alive) setConnection("Could not refresh the match; retrying…");
    }
  };
  const schedule = () => {
    const r = ref.current;
    if (!r.timer) r.timer = setTimeout(refresh, REFRESH_MS);
  };

  // map, once
  useEffect(() => {
    api("GET", path(id, "/map")).then(setMapDef).catch((e) => setMapError(e.message));
  }, [id]);

  // The stream, with reconnects. When the server cannot open a stream at all (it lacks
  // WebSocket support), the same events are fetched every second instead.
  useEffect(() => {
    const r = ref.current;
    r.alive = true;
    let ws = null;
    let attempt = 0;
    let everOpened = false;
    let retry = null;
    let flush = null;
    const add = (e) => {
      if (typeof e.seq !== "number" || e.seq <= r.lastSeq) return;
      r.events.push(e);
      r.lastSeq = e.seq;
      if (!flush) {
        flush = setTimeout(() => { flush = null; setEvents([...r.events]); }, REFRESH_MS);
      }
      schedule();
    };
    const backoff = () => {
      const wait = RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)];
      attempt += 1;
      setConnection("Connection lost. Reconnecting…");
      return wait;
    };
    const poll = async () => {
      if (!r.alive) return;
      let wait = POLL_MS;
      try {
        // status first: once it says "over", this later event fetch holds the last events
        const st = await api("GET", path(id));
        const more = await api("GET", path(id, `/events?since=${r.lastSeq}`));
        if (!r.alive) return;
        (Array.isArray(more) ? more : []).forEach(add);
        if (st && !st.errors) {
          setStatus(st);
          if (!LIVE.includes(st.state) && !(Array.isArray(more) && more.length)) {
            r.final = true; // over, and nothing left to fetch
            schedule();
          }
        }
        attempt = 0;
        setConnection(null);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return;
        wait = backoff();
      }
      if (r.alive && !r.final) retry = setTimeout(poll, wait);
    };
    const open = () => {
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${location.host}${path(id, "/stream")}?since=${r.lastSeq}`);
      ws.onopen = () => { everOpened = true; attempt = 0; setConnection(null); };
      ws.onmessage = (msg) => {
        let data;
        try { data = JSON.parse(msg.data); } catch { return; }
        if (data.type === "_status") {
          const { type, ...st } = data;
          r.final = !LIVE.includes(st.state);
          setStatus(st);
          schedule();
          return;
        }
        add(data);
      };
      ws.onclose = (e) => {
        ws = null;
        if (!r.alive || r.final) return;
        if (e.code === 4401) { api("GET", path(id)).catch(() => {}); return; } // shows "Session ended"
        if (e.code === 4404) { setConnection("This match no longer exists."); return; }
        if (!everOpened) { poll(); return; }
        const wait = backoff();
        retry = setTimeout(() => { schedule(); open(); }, wait);
      };
    };
    open();
    schedule();
    return () => {
      r.alive = false;
      clearTimeout(retry);
      clearTimeout(flush);
      clearTimeout(r.timer);
      r.timer = null;
      if (ws) ws.close();
    };
  }, [id]);

  const changePerspective = (who) => {
    const r = ref.current;
    r.perspective = who;
    r.agentSeq = 0;
    setAgentEvents([]);
    setPerspective(who);
    clearTimeout(r.timer);
    r.timer = null;
    refresh();
  };

  const act = async (name, value) => {
    setBusy(true);
    await controlAction(id, name, value, setStatus);
    schedule();
    setBusy(false);
  };

  const shown = perspective ? agentEvents : events;
  const over = !LIVE.includes(status.state);
  return html`<div class="live">
    <${Header} id=${id} status=${status} view=${view} perspective=${perspective}
      onPerspective=${changePerspective} connection=${over ? null : connection} />
    ${over && html`<${Ended} id=${id} status=${status} view=${view} />`}
    <div class="live-grid">
      <div class="live-map card">
        ${mapError
          ? html`<p class="message message-error">The map could not be shown: ${mapError}</p>`
          : html`<div class="map-scroll"><${ShipMap} mapDef=${mapDef} view=${view} selected=${selected}
              onPick=${(c) => setSelected(c === selected ? null : c)} /></div>`}
        <p class="note map-key">Click a player to see their details. Dashed lines are vents;
          small boxes on corridors are cameras; a red room is where a sabotage can be fixed.</p>
        <${Players} view=${view} selected=${selected}
          onPick=${(c) => setSelected(c === selected ? null : c)} />
      </div>
      <div class="live-side">
        ${selected && html`<${Inspector} color=${selected} events=${shown} view=${view} matchId=${id}
          onClose=${() => setSelected(null)} />`}
        <div class="card"><${Transcript} events=${shown} view=${view} /></div>
      </div>
    </div>
    ${!over && html`<div class="live-controls card"><${Controls} status=${status} onAction=${act} busy=${busy} /></div>`}
  </div>`;
}

export function Live({ id }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(null);
  const load = async () => {
    setError(null);
    try {
      setStatus(await api("GET", path(id)));
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        setError(e.status === 404 ? "There is no match with this id. It may have been deleted." : e.message);
      }
    }
  };
  useEffect(() => { setStatus(null); load(); }, [id]);
  const seat = playedSeat(status, id);
  const locked = !!seat;
  useEffect(() => {
    if (!locked) return undefined;
    const t = setInterval(load, LOCK_POLL_MS);
    return () => clearInterval(t);
  }, [locked, id]);

  if (error) {
    return html`<div class="message message-error" role="alert">${error}
      <div class="actions"><button type="button" class="btn btn-small" onClick=${load}>Try again</button>
        <a class="btn btn-small" href="#/matches">See all matches</a></div></div>`;
  }
  if (!status) return html`<p class="note">Loading…</p>`;
  if (locked) return html`<${SeatLock} id=${id} seat=${seat} />`;
  return html`<${LiveMatch} key=${id} id=${id} status=${status} setStatus=${setStatus} />`;
}
