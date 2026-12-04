// Play: the seat this browser plays in a match ("You" in the New game wizard).
// It talks to the server with the seat token only (the /api/seat/ routes), plus three kinds of
// admin call: the join that gets that token, the match status (it holds no secrets), and the
// match controls (start, pause, step, autopilot, stop: the ControlBar) so a step-mode game can
// be moved on from here. Nothing it calls returns the world state; a test checks the routes. The token lives in this page's memory; sessionStorage
// `tip.seat.<matchId>` keeps only {color}, so a reload re-joins (a fresh token; the pending
// decision survives) and carries on. No time limit: the match waits for the answer.
// Shows the seat's own map view, role and tasks, its meeting transcript, and the decision panel
// when it is this seat's turn. "Play auto from here" hands the seat to an AI or bot; then
// PlayAfterHandover shows the seat's view until the match ends.
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { href } from "../router.js";
import { ShipMap, displayName } from "../components/ShipMap.js";
import { Keywords } from "../components/Keywords.js";
import { Transcript } from "../components/Transcript.js";
import { DecisionPanel } from "../components/DecisionPanel.js";
import { ChatBox, EMPTY_DRAFT, NO_FREE_NOTE, heldOutcome, lastSpokenTo, replyPreset, restoreDraft } from "../components/ChatBox.js";
import { HandoverDialog } from "../components/HandoverDialog.js";
import { Header, Players, heldSeat, winnerText } from "./Live.js";
import { PlayAfterHandover } from "./PlayAfterHandover.js";
import { ControlBar } from "../components/ControlBar.js";

const WAIT_S = 25;
const REFRESH_MS = 2000;
const RETRY_MS = 3000;
const FALLBACK_TEXT = "The game picked a safe move for you because the answer could not be used.";
const END_TEXT = { stopped: "The match was stopped.", failed: "The match stopped because of an error." };

const seatKey = (id) => `tip.seat.${id}`;

function holdSeat(id, color) {
  try { sessionStorage.setItem(seatKey(id), JSON.stringify({ color })); } catch { /* ignore */ }
}

function releaseSeat(id) {
  try { sessionStorage.removeItem(seatKey(id)); } catch { /* ignore */ }
}

// One call to a seat route with the seat token (never the cookie). {status, data}; status 0
// when the app could not be reached.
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

// Your own character, from the private `character_created` event.
function ownCharacter(events, color) {
  for (const e of events || []) {
    if (e.type === "character_created" && e.payload?.agent === color) return e.payload;
  }
  return null;
}

// Your own character keywords, from the private `character_seeded` event.
function ownWords(events, color) {
  for (const e of events || []) {
    if (e.type === "character_seeded" && e.payload?.agent === color) return e.payload.words;
  }
  return null;
}

function YouCard({ you, events }) {
  if (!you) return null;
  const character = ownCharacter(events, you.color);
  const words = ownWords(events, you.color);
  const tasks = you.tasks || [];
  const powers = you.powers || [];
  const nanobots = you.nanobots_in_you || [];
  return html`<div class="card you-card">
    <h2>You are ${displayName({ color: you.color, name: you.name })}</h2>
    <p>Your role: <strong>${String(you.role || "unknown").replace(/_/g, " ")}</strong></p>
    ${tasks.length > 0 && html`<p class="field-label">Your tasks</p>
      <ul class="you-tasks">${tasks.map((t) => html`<li key=${t.task_id}>
        ${t.task_id.replace(/_/g, " ")}${t.done ? " — done" : t.step ? ` — step ${t.step + 1}` : ""}
        ${t.fake ? html` <span class="note">(pretend task: it counts for nothing)</span>` : ""}
      </li>`)}</ul>`}
    ${powers.length > 0 && html`<div class="you-powers">
      <p class="field-label">Your powers</p>
      <ul>${powers.map((p) => html`<li key=${p.power}>${p.how || String(p.power).replace(/_/g, " ")}</li>`)}</ul>
    </div>`}
    ${nanobots.length > 0 && html`<div class="you-nanobots message message-warning" role="status">
      <p class="field-label">Nanobots inside you</p>
      <ul>${nanobots.map((line, i) => html`<li key=${i}>${line}</li>`)}</ul>
    </div>`}
    ${(character || words) && html`<details class="you-character">
      <summary>Your character</summary>
      ${character && html`<p class="you-backstory">${character.backstory}</p>`}
      <${Keywords} words=${words} />
      ${character?.secret && html`<p class="field-label">Your secret</p><p class="you-secret">${character.secret}</p>`}
    </details>`}
  </div>`;
}

function waitingText(match) {
  const state = match?.state;
  if (state === "created") return "The match has not started yet. Press Start below to begin.";
  if (state === "paused") return "The match is paused. Press Resume below to carry on.";
  if (state === "running" && match.mode === "step") {
    return "Step mode: the other players move only when you press Step below. Your next turn appears here by itself.";
  }
  return "Waiting for the other players… Your next turn appears here by itself.";
}

export function Play({ id, color }) {
  const [phase, setPhase] = useState("joining"); // joining | playing | handed | over | error
  const [error, setError] = useState(null);
  const [ended, setEnded] = useState(null); // {state, winner, reason}
  const [request, setRequest] = useState(null);
  const [notice, setNotice] = useState(null); // {kind: "error" | "warning", text}
  const [busy, setBusy] = useState(false);
  const [mapDef, setMapDef] = useState(null);
  const [view, setView] = useState(null);
  const [events, setEvents] = useState([]);
  const [draft, setDraft] = useState(EMPTY_DRAFT); // what is typed in the chat box
  const [held, setHeld] = useState(null); // a message waiting to go out with the next action
  const [talkAsked, setTalkAsked] = useState(false); // "talk now" was sent; waiting for the next turn
  const [handing, setHanding] = useState(false);
  const [joinCount, setJoinCount] = useState(0);
  const [match, setMatch] = useState(null); // the match status, from the control bar
  const ref = useRef({ token: null, seq: 0, abort: null, alive: false, waiting: false,
                       hasRequest: false });
  useEffect(() => { ref.current.hasRequest = !!request; }, [request]);

  const finish = (state, winner, reason) => {
    ref.current.token = null; // stops the refresh loop
    releaseSeat(id);
    setRequest(null);
    setEnded({ state, winner, reason });
    setPhase("over");
  };

  // A 401 from a seat route: the seat was handed over, or another tab re-joined it.
  const lost = (data) => {
    ref.current.token = null;
    if (detail(data) === "seat handed over") {
      setRequest(null);
      setPhase("handed");
    } else {
      setRequest(null);
      setError("This seat was opened in another tab or window, so this page stopped. "
        + "Reload to play here instead.");
      setPhase("error");
    }
  };

  // Seat view: state and new events. Errors are left for the next round.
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

  // While a decision is on screen the long poll is idle: ask once (no waiting) so a match that
  // was stopped, ended, or handed over elsewhere meanwhile is noticed.
  const checkPending = async () => {
    const r = ref.current;
    if (!r.token || r.waiting || !r.hasRequest) return;
    try {
      const { status, data } = await seatCall(r.token, "GET", "/api/seat/wait?timeout=0",
        undefined, r.abort.signal);
      if (!r.alive || !r.hasRequest) return;
      if (status === 401) lost(data);
      else if (status === 200 && data && ["ended", "stopped", "failed"].includes(data.state)) {
        finish(data.state, data.winner, data.reason);
      }
    } catch { /* aborted */ }
  };

  // Wait for the next decision (long poll) until there is one or the match is over.
  const waitLoop = async () => {
    const r = ref.current;
    if (r.waiting) return;
    r.waiting = true;
    try {
      while (r.alive && r.token) {
        const { status, data } = await seatCall(r.token, "GET", `/api/seat/wait?timeout=${WAIT_S}`,
          undefined, r.abort.signal);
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
        if (data.state === "ended" || data.state === "stopped" || data.state === "failed") {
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
        joined = await api("POST",
          `/api/matches/${encodeURIComponent(id)}/seats/${encodeURIComponent(color)}/join`);
      } catch (e) {
        if (!r.alive || (e instanceof ApiError && e.status === 401)) return;
        if (e.status === 409) { finish("ended"); return; } // not live any more
        setError(e.status === 404 ? "There is no match with this id. It may have been deleted." : e.message);
        setPhase("error");
        return;
      }
      if (!r.alive) return;
      if (joined && joined.errors) {
        // not a seat a person plays (any more): handed over earlier, or never a person's seat
        const held = heldSeat(id);
        let handed = !!held && held.color === color;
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

  // A quick reply is asked for a speaker: preset the chat box to answer them.
  // The events with the triggering message may arrive after the request, so this also runs when
  // they grow; it applies once per request and only while "To" is still untouched.
  useEffect(() => {
    if (request?.kind !== "quick_reply" || !view || ref.current.presetFor === request.request_id) return;
    const spoke = lastSpokenTo(events, color);
    if (!spoke) return;
    ref.current.presetFor = request.request_id;
    // only a speaker still in the room can be answered directly; otherwise Everyone, not private
    setDraft((d) => (d.to ? d : { ...d, ...replyPreset(spoke, view.say_targets) }));
  }, [request?.request_id, request?.kind, events.length, !!view]);

  // A free-roam turn arrives with a message held but no free message left: it goes back into
  // the chat box to be edited, with a note, never dropped (the Say button then reads
  // "Say (uses your turn)").
  useEffect(() => {
    if (!held || request?.kind !== "free_roam" || !view) return;
    if (heldOutcome(held, request.kind, view.chatter_left ?? 1) !== "restore") return;
    setDraft((d) => restoreDraft(d, held));
    setHeld(null);
    setNotice({ kind: "warning", text: NO_FREE_NOTE });
  }, [request?.request_id, request?.kind, !!held, view?.chatter_left]);

  const unhold = () => { setHeld(null); setTalkAsked(false); };

  // The chat box's Say between turns: keep the message and ask to be asked at the next tick.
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
    // A held message goes out with the action chosen on a free-roam turn, as a free message while
    // one is left. With none left it is kept (never dropped) and can be sent as the action.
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
      out = await seatCall(r.token, "POST", "/api/seat/act",
        { response: sent, request_id: request.request_id }, r.abort.signal);
    } catch {
      return; // left the page
    } finally {
      setBusy(false);
    }
    const { status, data } = out;
    if (status === 401) { lost(data); return; }
    if (status !== 200 || !data) {
      // 409: this decision is gone (answered elsewhere or timed out); 504: no verdict in time
      setNotice({ kind: "error", text: detail(data) || "The answer could not be sent. Please try again." });
      if (status === 409 || status === 504) { setRequest(null); waitLoop(); }
      return;
    }
    if (data.status === "retry" && !data.next) { // with `next`, the panel shows the reason
      setNotice({ kind: "error", text: `Your answer was not accepted: ${data.error}` });
    } else if (data.status === "fallback") {
      setNotice({ kind: "warning", text: FALLBACK_TEXT + (data.error ? ` (${data.error})` : "") });
    }
    const asAction = response.action?.type === "say";
    const went = data.status === "accepted";
    if ((sent !== response || asAction) && went) setHeld(null); // it went out
    if (restore && data.status !== "retry") { // no free message left: back into the box
      setDraft((d) => restoreDraft(d, held));
      setHeld(null);
      setNotice({ kind: "warning", text: NO_FREE_NOTE });
    }
    if (request.kind === "free_roam") setTalkAsked(false); // the "talk now" press is used up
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
      setHanding(false);
      setRequest(null);
      setPhase("handed");
      return null;
    }
    if (status === 401) { setHanding(false); lost(data); return null; }
    const msg = data && data.detail;
    return typeof msg === "string" ? msg
      : Array.isArray(msg) ? msg.map((d) => d.msg || String(d)).join(" ")
      : "The seat could not be handed over. Please try again.";
  };

  if (phase === "handed") {
    return html`<${PlayAfterHandover} matchId=${id} color=${color} mapDef=${mapDef}
      onOver=${() => releaseSeat(id)} />`;
  }
  if (phase === "error") {
    return html`<div class="message message-error" role="alert">${error}
      <div class="actions">
        <button type="button" class="btn btn-small" onClick=${() => setJoinCount((n) => n + 1)}>Try again</button>
        <a class="btn btn-small" href="#/matches">See all matches</a></div></div>`;
  }
  if (phase === "over") {
    const text = winnerText(ended?.winner, ended?.reason) || END_TEXT[ended?.state] || "";
    return html`<div class="card empty-state">
      <h2>The match is over.</h2>
      ${text && html`<p>${text}</p>`}
      <a class="btn btn-primary" href=${href("review", id, "secrets")}>Open the replay</a>
    </div>`;
  }
  if (phase === "joining") return html`<p class="note">Taking your seat…</p>`;

  const you = view?.you;
  const mine = (view?.players || []).find((p) => p.color === color)?.character;
  const myWords = mine?.words || ownWords(events, color);
  const myBackstory = mine?.backstory || ownCharacter(events, color)?.backstory || "";
  const status = { state: "In play", tick: view?.tick, phase: view?.phase };
  return html`<div class="live play">
    <${Header} id=${id} status=${status} view=${view} perspective=${color} alerts=${true}>
      <button type="button" class="btn btn-small" onClick=${() => setHanding(true)}>Play auto from here</button>
    <//>
    <p class="note">You see only what your player knows. The full match view stays hidden until the
      match ends (an honor-system lock: this browser could still open it).</p>
    ${notice && html`<p class=${"message " + (notice.kind === "warning" ? "message-warning" : "message-error")} role="alert">${notice.text}</p>`}
    ${request
      ? html`<${DecisionPanel} request=${request} onSubmit=${submit} busy=${busy}
          players=${view?.players || []} you=${color} held=${held} doing=${view?.doing}
          words=${myWords} backstory=${myBackstory} matchId=${id} />`
      : html`<p class="message message-success" role="status">${waitingText(match)}</p>`}
    <${ControlBar} matchId=${id} onStatus=${setMatch} />
    <div class="live-grid">
      <div class="live-map card">
        <div class="map-scroll"><${ShipMap} mapDef=${mapDef} view=${view} selected=${color} /></div>
        <${Players} view=${view} selected=${color} />
      </div>
      <div class="live-side">
        <${YouCard} you=${you} events=${events} />
        <${ChatBox} events=${events} view=${view} you=${color} request=${request} busy=${busy}
          draft=${draft} onDraft=${setDraft} held=${held} onHold=${holdMessage}
          onUnhold=${unhold} talkAsked=${talkAsked} onSubmit=${submit} />
        <div class="card"><${Transcript} events=${events} view=${view} /></div>
      </div>
    </div>
    <${HandoverDialog} open=${handing} onConfirm=${handOver} onCancel=${() => setHanding(false)} />
  </div>`;
}
