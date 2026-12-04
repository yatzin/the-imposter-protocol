// After "Play auto from here": an AI or bot plays the seat now and the person keeps watching from
// that seat's point of view until the match ends (as views/PlayAfterHandover.js does). The seat
// token stops working at the handover, so this reads the admin routes, but only the match status
// and the seat's own perspective (`agent=<color>`, never the world view), plus the public map;
// a test checks the routes.
import { useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../../api.js";
import { LIVE } from "../../views/Live.js";

const POLL_MS = 1500;

export function useSeatWatch(matchId, color, enabled, onOver) {
  const [status, setStatus] = useState(null);
  const [view, setView] = useState(null);
  const [events, setEvents] = useState([]);
  const [error, setError] = useState(null);
  const [mapDef, setMapDef] = useState(null);
  const ref = useRef({ seq: 0 });

  // the map is public (the same as /api/seat/map), so it is drawn again after a reload
  useEffect(() => {
    if (!enabled) return;
    api("GET", `/api/matches/${encodeURIComponent(matchId)}/map`).then(setMapDef).catch(() => {});
  }, [matchId, enabled]);

  useEffect(() => {
    if (!enabled) return undefined;
    const id = encodeURIComponent(matchId);
    const agent = encodeURIComponent(color);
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
        if (over && onOver) onOver();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return;
        if (alive) setError("Could not refresh the match; retrying…");
      }
      if (alive && !over) timer = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [matchId, color, enabled]);

  return { status, setStatus, view, events, error, mapDef };
}
