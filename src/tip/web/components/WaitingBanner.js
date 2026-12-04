// "The game is waiting for you", on every screen, while this browser holds a seat (sessionStorage
// `tip.seat.<matchId>` = {color}) whose match has a decision pending for it. It reads the match
// status (admin; it holds no secrets) every few seconds, and only while such a seat is held.
// Hidden on that seat's own Play screen, which shows the decision itself.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { href } from "../router.js";

const POLL_MS = 3000;
const PREFIX = "tip.seat.";

export function heldSeats() {
  const out = [];
  try {
    for (let i = 0; i < sessionStorage.length; i++) {
      const key = sessionStorage.key(i);
      if (!key || !key.startsWith(PREFIX)) continue;
      const seat = JSON.parse(sessionStorage.getItem(key) || "null");
      if (seat && seat.color) out.push({ id: key.slice(PREFIX.length), color: seat.color });
    }
  } catch { /* storage blocked: no seats held */ }
  return out;
}

export function WaitingBanner({ route }) {
  const [waiting, setWaiting] = useState([]);
  useEffect(() => {
    let alive = true;
    let timer = null;
    const check = async () => {
      const seats = heldSeats();
      const found = [];
      for (const seat of seats) {
        try {
          const st = await api("GET", `/api/matches/${encodeURIComponent(seat.id)}`);
          const mine = (st?.seats || []).find((s) => s.color === seat.color);
          if (mine && mine.waiting && ["running", "paused"].includes(st.state)) found.push(seat);
        } catch (e) {
          if (e instanceof ApiError && e.status === 401) return; // the page says "Session ended"
          if (e instanceof ApiError && e.status === 404) {
            try { sessionStorage.removeItem(PREFIX + seat.id); } catch { /* ignore */ }
          }
        }
      }
      if (!alive) return;
      setWaiting(found);
      if (seats.length) timer = setTimeout(check, POLL_MS);
    };
    check();
    return () => { alive = false; clearTimeout(timer); };
  }, [route.name, route.params.id]);

  const shown = waiting.filter((s) => !(route.name === "play" && route.params.id === s.id));
  if (!shown.length) return null;
  return html`<div class="waiting-banner" role="status">
    ${shown.map((s) => html`<p key=${s.id}>
      <strong>The game is waiting for you.</strong> It is your turn as ${s.color} in match ${s.id}.
      <a class="btn btn-small btn-primary" href=${href("play", s.id, s.color)}>Go to your seat</a>
    </p>`)}
  </div>`;
}
