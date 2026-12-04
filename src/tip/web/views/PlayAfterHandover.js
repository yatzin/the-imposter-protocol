// The Play screen after "Play auto from here": an AI or bot plays the seat now, and the user
// keeps watching from that seat's point of view until the match ends, then gets a link to the
// replay. The seat token stops working at the handover, so this view reads the admin routes,
// but only the match status and the seat's own perspective (`agent=<color>`, never the world
// view; a test checks this file's routes), plus the match controls (the ControlBar: pause,
// step, switch autopilot off again, stop).
//   <PlayAfterHandover matchId color mapDef onOver />
// - mapDef: the map the Play screen already loaded (absent after a reload: no map then);
// - onOver(): the match is over (the caller lifts the seat lock).
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { href } from "../router.js";
import { ShipMap } from "../components/ShipMap.js";
import { Transcript } from "../components/Transcript.js";
import { ControlBar } from "../components/ControlBar.js";
import { Header, LIVE, Players, STATE_TEXT, winnerText } from "./Live.js";

const BOTS = ["random", "scripted"];

// Who plays the seat now, in words: "The built-in bot", "An AI (local)", "An AI".
function takerText(seat) {
  const to = seat?.handed_to || seat;
  if (!to || !to.adapter) return "Someone else";
  if (BOTS.includes(to.adapter)) return "The built-in bot";
  return to.endpoint ? `An AI (${to.endpoint})` : "An AI";
}

const POLL_MS = 1500;

export function PlayAfterHandover({ matchId, color, mapDef, onOver }) {
  const id = encodeURIComponent(matchId);
  const agent = encodeURIComponent(color);
  const [status, setStatus] = useState(null);
  const [view, setView] = useState(null);
  const [events, setEvents] = useState([]);
  const [error, setError] = useState(null);
  const ref = useRef({ seq: 0 });

  useEffect(() => {
    let alive = true;
    let timer = null;
    const r = ref.current;
    const tick = async () => {
      let over = false;
      try {
        const st = await api("GET", `/api/matches/${id}`);
        const [v, more] = await Promise.all([
          api("GET", `/api/matches/${id}/state?agent=${agent}`),
          api("GET", `/api/matches/${id}/events?since=${r.seq}&agent=${agent}`)]);
        if (!alive) return;
        setError(null);
        if (st && !st.errors) setStatus(st);
        if (v && !v.errors) setView(v);
        const fresh = Array.isArray(more) ? more.filter((e) => e.seq > r.seq) : [];
        if (fresh.length) {
          r.seq = fresh[fresh.length - 1].seq;
          setEvents((list) => [...list, ...fresh]);
        }
        over = !!st && !LIVE.includes(st.state);
        if (over) onOver && onOver();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return;
        if (alive) setError("Could not refresh the match; retrying…");
      }
      if (alive && !over) timer = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [matchId, color]);

  if (!status) return html`<p class="note">Loading…</p>`;
  const over = !LIVE.includes(status.state);
  return html`<div class="live">
    <${Header} id=${matchId} status=${status} view=${view} perspective=${color} connection=${error} />
    ${over
      ? html`<div class="message message-success live-ended"><strong>The match is over.</strong> ${winnerText(view?.winner || status.winner, view?.reason || status.reason) || STATE_TEXT[status.state] || ""} <a class="btn btn-small" href=${href("review", matchId, "secrets")}>Open the replay</a></div>`
      : html`<p class="message message-warning">${takerText((status.seats || []).find((s) => s.color === color))} is playing your seat (${color}) now. You are watching what your player knows; the full view unlocks when the match ends.</p>`}
    <div class="live-grid">
      <div class="live-map card">
        ${mapDef
          ? html`<div class="map-scroll"><${ShipMap} mapDef=${mapDef} view=${view} /></div>`
          : html`<p class="note">The map is not shown after a reload. The players list below
              shows where your player last knew everyone to be.</p>`}
        <${Players} view=${view} />
      </div>
      <div class="live-side">
        <div class="card"><${Transcript} events=${events} view=${view} /></div>
      </div>
    </div>
    ${!over && html`<${ControlBar} matchId=${matchId} status=${status} onStatus=${setStatus} />`}
  </div>`;
}
