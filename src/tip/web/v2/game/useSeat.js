// The seat this browser plays, for the modern Play screen: join, the seat's own view and events,
// the pending decision, answering it, the chat box's held message, and handing the seat over.
// The same protocol as the classic Play screen (views/Play.js), so both interfaces behave alike:
// it talks to the server with the seat token only (the /api/seat/ routes), plus the admin join
// that gets that token and the match status (which holds no secrets). Nothing here returns world
// state; a test checks this file's routes.
// sessionStorage `tip.seat.<matchId>` keeps only {color} (shared with the classic screen), so a
// reload, or switching interface, re-joins with a fresh token and the pending decision survives.
import { useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../../api.js";
import { heldSeat } from "../../views/Live.js";
import { EMPTY_DRAFT, NO_FREE_NOTE, heldOutcome, lastSpokenTo, replyPreset, restoreDraft } from "../../components/ChatBox.js";

const WAIT_S = 25;
const REFRESH_MS = 2000;
const RETRY_MS = 3000;
export const FALLBACK_TEXT = "The game picked a safe move for you because the answer could not be used.";

const seatKey = (id) => `tip.seat.${id}`;

function holdSeat(id, color) {
  try { sessionStorage.setItem(seatKey(id), JSON.stringify({ color })); } catch { /* ignore */ }
}

export function releaseSeat(id) {
  try { sessionStorage.removeItem(seatKey(id)); } catch { /* ignore */ }
}

async function seatCall(token, method, path, body, signal) {
  const init = { method, credentials: "omit", signal,
                 headers: { Authorization: `Bearer ${token}`, Accept: "application/json" } };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch (e) {
    if (e && e.name === "AbortError") throw e;
    return { status: 0, data: null };
  }
  let data = null;
  try { data = await response.json(); } catch { /* empty or not JSON */ }
  return { status: response.status, data };
}

function detail(data) {
  return data && typeof data.detail === "string" ? data.detail : "";
}

export function useSeat(id, color) {
  const [phase, setPhase] = useState("joining"); // joining | playing | handed | over | error
  const [error, setError] = useState(null);
  const [ended, setEnded] = useState(null);
  const [request, setRequest] = useState(null);
  const [notice, setNotice] = useState(null); // {kind: "error" | "warning" | "ok", text}
  const [busy, setBusy] = useState(false);
  const [mapDef, setMapDef] = useState(null);
  const [view, setView] = useState(null);
  const [events, setEvents] = useState([]);
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [held, setHeld] = useState(null);
  const [talkAsked, setTalkAsked] = useState(false);
  const [joinCount, setJoinCount] = useState(0);
  const [lastResult, setLastResult] = useState(null); // {status, at} of the last answer
  const ref = useRef({ token: null, seq: 0, abort: null, alive: false, waiting: false, hasRequest: false });
  useEffect(() => { ref.current.hasRequest = !!request; }, [request]);

  const finish = (state, winner, reason) => {
    ref.current.token = null;
    releaseSeat(id);
    setRequest(null);
    setEnded({ state, winner, reason });
    setPhase("over");
  };

  const lost = (data) => {
    ref.current.token = null;
    setRequest(null);
    if (detail(data) === "seat handed over") {
      setPhase("handed");
    } else {
      setError("This seat was opened in another tab or window, so this page stopped. Reload to play here instead.");
      setPhase("error");
    }
  };

  const refresh = async () => {
    const r = ref.current;
    if (!r.token) return;
    const signal = r.abort?.signal;
    try {
      const [st, more] = await Promise.all([
        seatCall(r.token, "GET", "/api/seat/state", undefined, signal),
        seatCall(r.token, "GET", `/api/seat/events?since=${r.seq}`, undefined, signal)]);
      if (!r.alive) return;
      if (st.status === 200) setView(st.data);
      if (more.status === 200 && Array.isArray(more.data)) {
        const fresh = more.data.filter((e) => e.seq > r.seq);
        if (fresh.length) {
          r.seq = fresh[fresh.length - 1].seq;
          setEvents((list) => [...list, ...fresh]);
        }
      }
    } catch { /* aborted */ }
  };

  const checkPending = async () => {
    const r = ref.current;
    if (!r.token || r.waiting || !r.hasRequest) return;
    try {
      const { status, data } = await seatCall(r.token, "GET", "/api/seat/wait?timeout=0", undefined, r.abort.signal);
      if (!r.alive || !r.hasRequest) return;
      if (status === 401) lost(data);
      else if (status === 200 && data && ["ended", "stopped", "failed"].includes(data.state)) {
        finish(data.state, data.winner, data.reason);
      }
    } catch { /* aborted */ }
  };

  const waitLoop = async () => {
    const r = ref.current;
    if (r.waiting) return;
    r.waiting = true;
    try {
      while (r.alive && r.token) {
        const { status, data } = await seatCall(r.token, "GET", `/api/seat/wait?timeout=${WAIT_S}`, undefined, r.abort.signal);
        if (!r.alive) return;
        if (status === 401) { lost(data); return; }
        if (status !== 200 || !data) {
          setNotice({ kind: "error", text: "Lost touch with the game; trying again…" });
          await new Promise((ok) => setTimeout(ok, RETRY_MS));
          continue;
        }
        setNotice((n) => (n && n.text.startsWith("Lost touch") ? null : n));
        refresh();
        if (data.state === "decide") { setRequest(data.request); return; }
        if (["ended", "stopped", "failed"].includes(data.state)) {
          finish(data.state, data.winner, data.reason);
          return;
        }
      }
    } catch { /* aborted */ } finally {
      r.waiting = false;
    }
  };

  useEffect(() => {
    const r = ref.current;
    r.alive = true;
    r.abort = new AbortController();
    r.token = null;
    r.seq = 0;
    setPhase("joining");
    setError(null);
    setRequest(null);
    setEvents([]);
    setView(null);
    let timer = null;
    (async () => {
      let joined;
      try {
        joined = await api("POST", `/api/matches/${encodeURIComponent(id)}/seats/${encodeURIComponent(color)}/join`);
      } catch (e) {
        if (!r.alive || (e instanceof ApiError && e.status === 401)) return;
        if (e.status === 409) { finish("ended"); return; }
        setError(e.status === 404 ? "There is no match with this id. It may have been deleted." : e.message);
        setPhase("error");
        return;
      }
      if (!r.alive) return;
      if (joined && joined.errors) {
        const hint = heldSeat(id);
        let handed = !!hint && hint.color === color;
        if (!handed) {
          try {
            const st = await api("GET", `/api/matches/${encodeURIComponent(id)}`);
            const seat = ((st && st.seats) || []).find((s) => s.color === color);
            handed = !!seat && seat.started_as === "human" && !!seat.handed_to;
          } catch { /* not handed over, as far as we can tell */ }
        }
        if (!r.alive) return;
        if (handed) setPhase("handed");
        else { setError("This seat is not played by a person in this match."); setPhase("error"); }
        return;
      }
      r.token = joined.token;
      holdSeat(id, color);
      setPhase("playing");
      seatCall(r.token, "GET", "/api/seat/map", undefined, r.abort.signal)
        .then(({ status, data }) => { if (r.alive && status === 200) setMapDef(data); })
        .catch(() => {});
      refresh();
      const loop = () => {
        Promise.all([refresh(), checkPending()])
          .finally(() => { if (r.alive) timer = setTimeout(loop, REFRESH_MS); });
      };
      timer = setTimeout(loop, REFRESH_MS);
      waitLoop();
    })();
    return () => {
      r.alive = false;
      r.token = null;
      clearTimeout(timer);
      r.abort.abort();
    };
  }, [id, color, joinCount]);

  // A quick reply: preset the composer to answer the speaker (once per request, while "To" is
  // untouched; only a speaker still in the room can be answered directly).
  useEffect(() => {
    if (request?.kind !== "quick_reply" || !view || ref.current.presetFor === request.request_id) return;
    const spoke = lastSpokenTo(events, color);
    if (!spoke) return;
    ref.current.presetFor = request.request_id;
    setDraft((d) => (d.to ? d : { ...d, ...replyPreset(spoke, view.say_targets) }));
  }, [request?.request_id, request?.kind, events.length, !!view]);

  // A free-roam turn with a message held but no free message left: it goes back into the box.
  useEffect(() => {
    if (!held || request?.kind !== "free_roam" || !view) return;
    if (heldOutcome(held, request.kind, view.chatter_left ?? 1) !== "restore") return;
    setDraft((d) => restoreDraft(d, held));
    setHeld(null);
    setNotice({ kind: "warning", text: NO_FREE_NOTE });
  }, [request?.request_id, request?.kind, !!held, view?.chatter_left]);

  const unhold = () => { setHeld(null); setTalkAsked(false); };

  const holdMessage = async (message) => {
    setHeld(message);
    const r = ref.current;
    if (request || !r.token || talkAsked) return;
    const { status, data } = await seatCall(r.token, "POST", "/api/seat/talk_now");
    if (status === 200) setTalkAsked(true);
    else if (status === 401) lost(data);
    else setNotice({ kind: "error", text: detail(data) || "The game could not be asked for your turn. Please try again." });
  };

  const submit = async (response) => {
    const r = ref.current;
    if (!request || !r.token) return;
    let sent = response;
    let restore = false;
    if (held && request.kind === "free_roam" && !response.say && response.action?.type !== "say") {
      const fresh = await seatCall(r.token, "GET", "/api/seat/state");
      const left = fresh.status === 200 && fresh.data ? fresh.data.chatter_left : view?.chatter_left;
      const outcome = heldOutcome(held, request.kind, left);
      if (outcome === "send") sent = { ...response, say: held };
      else restore = outcome === "restore";
    }
    setBusy(true);
    setNotice(null);
    let out;
    try {
      out = await seatCall(r.token, "POST", "/api/seat/act", { response: sent, request_id: request.request_id }, r.abort.signal);
    } catch {
      return;
    } finally {
      setBusy(false);
    }
    const { status, data } = out;
    if (status === 401) { lost(data); return; }
    if (status !== 200 || !data) {
      setNotice({ kind: "error", text: detail(data) || "The answer could not be sent. Please try again." });
      if (status === 409 || status === 504) { setRequest(null); waitLoop(); }
      return;
    }
    if (data.status === "retry" && !data.next) {
      setNotice({ kind: "error", text: `Your answer was not accepted: ${data.error}` });
    } else if (data.status === "fallback") {
      setNotice({ kind: "warning", text: FALLBACK_TEXT + (data.error ? ` (${data.error})` : "") });
    }
    setLastResult({ status: data.status, at: Date.now(), kind: request.kind, action: response.action?.type || null });
    const asAction = response.action?.type === "say";
    if ((sent !== response || asAction) && data.status === "accepted") setHeld(null);
    if (restore && data.status !== "retry") {
      setDraft((d) => restoreDraft(d, held));
      setHeld(null);
      setNotice({ kind: "warning", text: NO_FREE_NOTE });
    }
    if (request.kind === "free_roam") setTalkAsked(false);
    setRequest(data.next || null);
    refresh();
    if (!data.next) waitLoop();
  };

  const handOver = async (body) => {
    const r = ref.current;
    if (!r.token) return "This page has no seat to hand over. Reload and try again.";
    const { status, data } = await seatCall(r.token, "POST", "/api/seat/handover", body);
    if (status === 200) {
      r.token = null;
      setRequest(null);
      setPhase("handed");
      return null;
    }
    if (status === 401) { lost(data); return null; }
    const msg = data && data.detail;
    return typeof msg === "string" ? msg
      : Array.isArray(msg) ? msg.map((d) => d.msg || String(d)).join(" ")
      : "The seat could not be handed over. Please try again.";
  };

  return { phase, error, ended, request, notice, setNotice, busy, mapDef, view, events, draft,
           setDraft, held, talkAsked, lastResult, holdMessage, unhold, submit, handOver,
           rejoin: () => setJoinCount((n) => n + 1) };
}
