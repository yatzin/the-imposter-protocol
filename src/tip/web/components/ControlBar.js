// The match controls (start, pause, resume, step, autopilot, stop) and the calls behind them.
//   runControl(matchId, name, value) -> the new match status, or {errors} (Live uses it too);
//   <ControlBar matchId status? onStatus? />
// - status: the match status when the parent already reads it; without it the bar reads
//   GET /api/matches/{id} itself every few seconds;
// - onStatus(status): every status the bar reads or gets back from a control call.
// The Play screens use this bar, so it calls only the match status and the control routes:
// the status holds no secrets (no roles, no positions) and nothing here returns world state
// (a test checks this file's routes).
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { toast } from "./Toast.js";
import { Controls } from "./Controls.js";

const LIVE_STATES = ["created", "running", "paused"];
const POLL_MS = 2000;

export async function runControl(matchId, name, value) {
  const id = encodeURIComponent(matchId);
  if (name === "start") return api("POST", `/api/matches/${id}/start`);
  if (name === "pause") return api("POST", `/api/matches/${id}/pause`);
  if (name === "resume") return api("POST", `/api/matches/${id}/resume`);
  if (name === "stop") return api("POST", `/api/matches/${id}/stop`);
  if (name === "step") return api("POST", `/api/matches/${id}/step`, { n: value });
  if (name === "mode") return api("PUT", `/api/matches/${id}/mode`, { mode: value });
  throw new Error(`Unknown control ${name}`);
}

// One control call with the usual handling: errors become a toast, a new status is passed on.
export async function controlAction(matchId, name, value, onStatus) {
  try {
    const st = await runControl(matchId, name, value);
    if (st && st.errors) toast(st.errors.join(" "), "error", 6000);
    else if (st && onStatus) onStatus(st);
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 401)) toast(e.message, "error", 6000);
  }
}

export function ControlBar({ matchId, status: given, onStatus }) {
  const [own, setOwn] = useState(null);
  const [busy, setBusy] = useState(false);
  const status = given || own;
  const take = (st) => { setOwn(st); if (onStatus) onStatus(st); };

  useEffect(() => {
    if (given !== undefined) return undefined; // the parent reads the status
    let alive = true;
    let timer = null;
    const id = encodeURIComponent(matchId);
    const tick = async () => {
      try {
        const st = await api("GET", `/api/matches/${id}`);
        if (alive && st && !st.errors) take(st);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return;
      }
      if (alive) timer = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [matchId, given === undefined]);

  if (!status || !LIVE_STATES.includes(status.state)) return null;
  const act = async (name, value) => {
    setBusy(true);
    await controlAction(matchId, name, value, take);
    setBusy(false);
  };
  return html`<div class="live-controls card">
    <${Controls} status=${status} onAction=${act} busy=${busy} />
  </div>`;
}
