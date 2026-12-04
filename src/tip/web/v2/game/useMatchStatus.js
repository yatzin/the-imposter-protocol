// The match status (GET /api/matches/{id}: state, mode, tick, seats; no secrets) and the match
// controls, for the turn-control strip. Uses the classic ControlBar's calls (runControl /
// controlAction) so both interfaces drive a match the same way.
//   useMatchStatus(matchId, given?, onStatus?) -> {status, busy, act(name, value)}
// With `given` the parent already reads the status; without it this polls every 2 s.
import { useEffect, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../../api.js";
import { controlAction } from "../../components/ControlBar.js";

const POLL_MS = 2000;

export function useMatchStatus(matchId, given, onStatus) {
  const [own, setOwn] = useState(null);
  const [busy, setBusy] = useState(false);
  const status = given || own;
  const take = (st) => { setOwn(st); if (onStatus) onStatus(st); };

  useEffect(() => {
    if (given !== undefined) return undefined;
    let alive = true;
    let timer = null;
    const tick = async () => {
      try {
        const st = await api("GET", `/api/matches/${encodeURIComponent(matchId)}`);
        if (alive && st && !st.errors) take(st);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return;
      }
      if (alive) timer = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [matchId, given === undefined]);

  const act = async (name, value) => {
    setBusy(true);
    await controlAction(matchId, name, value, take);
    setBusy(false);
  };
  return { status, busy, act };
}
