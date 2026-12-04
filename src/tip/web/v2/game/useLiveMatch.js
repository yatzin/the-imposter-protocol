// A live match as a spectator sees it, for the modern Watch screen: the status, the map, the
// view model (/state, world or one player's perspective) and the events, kept current over the
// stream (with a 1 s polling fallback when the server has no WebSocket support). The same
// protocol as the classic Live screen (views/Live.js); the browser never works out game state
// itself, it re-asks the server for the picture after each batch of events.
//   useLiveMatch(id, status, setStatus) -> {mapDef, mapError, view, events, perspective,
//                                           setPerspective, connection}
import { useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../../api.js";
import { LIVE, path } from "../../views/Live.js";

const REFRESH_MS = 150;
const RETRY_MS = [1000, 2000, 4000, 8000, 15000];
const POLL_MS = 1000;

export function useLiveMatch(id, setStatus) {
  const [mapDef, setMapDef] = useState(null);
  const [mapError, setMapError] = useState(null);
  const [view, setView] = useState(null);
  const [events, setEvents] = useState([]);
  const [agentEvents, setAgentEvents] = useState([]);
  const [perspective, setPerspectiveState] = useState(null);
  const [connection, setConnection] = useState("Connecting…");
  const ref = useRef({ events: [], lastSeq: 0, agentSeq: 0, perspective: null, timer: null, final: false, alive: true });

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

  useEffect(() => {
    api("GET", path(id, "/map")).then(setMapDef).catch((e) => setMapError(e.message));
  }, [id]);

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
      if (!flush) flush = setTimeout(() => { flush = null; setEvents([...r.events]); }, REFRESH_MS);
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
        const st = await api("GET", path(id));
        const more = await api("GET", path(id, `/events?since=${r.lastSeq}`));
        if (!r.alive) return;
        (Array.isArray(more) ? more : []).forEach(add);
        if (st && !st.errors) {
          setStatus(st);
          if (!LIVE.includes(st.state) && !(Array.isArray(more) && more.length)) {
            r.final = true;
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
        if (e.code === 4401) { api("GET", path(id)).catch(() => {}); return; }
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

  const setPerspective = (who) => {
    const r = ref.current;
    r.perspective = who;
    r.agentSeq = 0;
    setAgentEvents([]);
    setPerspectiveState(who);
    clearTimeout(r.timer);
    r.timer = null;
    refresh();
  };

  return { mapDef, mapError, view, events: perspective ? agentEvents : events, perspective,
           setPerspective, connection, refreshSoon: schedule };
}
