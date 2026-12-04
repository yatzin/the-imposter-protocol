// Review: the Live layout driven by a timeline instead of the stream. The browser asks the
// server for the match picture at the chosen point (/state?seq=, 150 ms after the last move).
// "Show secrets" off (the default) asks for the spectator view (no roles until the end, no
// reasoning, no vote choices, no private messages) and hides the inspector; on shows the world
// view and the inspector. `#/review/<id>/secrets` opens with it on (the full view after a game). The end card shows at the last event.
// A match that is still going opens the Live screen instead (which keeps the seat lock).
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { href } from "../router.js";
import { ShipMap } from "../components/ShipMap.js";
import { Transcript } from "../components/Transcript.js";
import { Inspector } from "../components/Inspector.js";
import { CharacterLog } from "../components/CharacterLog.js";
import { PrivateConversations } from "../components/Messages.js";
import { Timeline } from "../components/Timeline.js";
import { EndCard } from "../components/EndCard.js";
import { Header, LIVE, Players, path } from "./Live.js";

const FETCH_MS = 150;

function Replay({ id, status, initialSecrets }) {
  const last = status.events || 0;
  const [secrets, setSecrets] = useState(initialSecrets);
  const [seq, setSeq] = useState(0);
  const [mapDef, setMapDef] = useState(null);
  const [mapError, setMapError] = useState(null);
  const [events, setEvents] = useState(null);
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState(null);
  // One /state request at a time, and the latest point wins: while one is in flight, a newer
  // point is only remembered; when the answer arrives it is shown, then the newest point is
  // fetched if it moved. Manual scrubbing waits FETCH_MS after the last move first; playback
  // asks at once, so the picture keeps up at every speed even when a replay is slow.
  const fetcher = useRef({ inflight: false, want: 0, gen: 0, timer: null, secrets: initialSecrets });
  const spectator = secrets ? "" : "view=spectator";

  const fire = async () => {
    const f = fetcher.current;
    const at = f.want;
    const gen = f.gen;
    f.inflight = true;
    try {
      const v = await api("GET", path(id, `/state?seq=${at}${f.secrets ? "" : "&view=spectator"}`));
      if (gen === f.gen) {
        if (v && v.errors) setError(v.errors.join(" "));
        else { setView(v); setError(null); }
      }
    } catch (e) {
      if (gen === f.gen && !(e instanceof ApiError && e.status === 401)) setError(e.message);
    } finally {
      f.inflight = false;
    }
    if (f.alive && (gen !== f.gen || f.want !== at)) fire(); // the point (or the view) moved meanwhile
  };
  const request = (at) => {
    const f = fetcher.current;
    clearTimeout(f.timer);
    f.timer = null;
    f.want = at;
    if (!f.inflight) fire();
  };
  const seek = (at, playing = false) => {
    setSeq(at);
    const f = fetcher.current;
    if (playing) { request(at); return; }
    clearTimeout(f.timer);
    f.timer = setTimeout(() => request(at), FETCH_MS);
  };

  useEffect(() => {
    const f = fetcher.current;
    f.alive = true;
    request(0);
    return () => { f.alive = false; f.gen += 1; clearTimeout(f.timer); };
  }, [id]);

  useEffect(() => {
    api("GET", path(id, "/map")).then(setMapDef).catch((e) => setMapError(e.message));
  }, [id]);

  useEffect(() => {
    let live = true;
    setEvents(null);
    api("GET", path(id, `/events${spectator ? "?" + spectator : ""}`))
      .then((list) => live && setEvents(Array.isArray(list) ? list : []))
      .catch((e) => live && !(e instanceof ApiError && e.status === 401) && setError(e.message));
    return () => { live = false; };
  }, [id, secrets]);

  const toggleSecrets = (on) => {
    const f = fetcher.current;
    f.secrets = on;
    f.gen += 1; // answers for the other view are dropped
    setView(null); // never leave the world view (with roles) on screen
    setSecrets(on);
    if (!on) setSelected(null);
    request(seq);
  };
  const pick = secrets ? (c) => setSelected(c === selected ? null : c) : null;
  const shown = (events || []).filter((e) => e.seq <= seq);
  const atEnd = seq === last && view?.seq === last;
  return html`<div class="live review">
    <${Header} id=${id} status=${status} view=${view} alerts=${view?.phase !== "ended"}>
      <label class="toggle" title="Roles, private reasoning, private messages and vote choices">
        <input type="checkbox" checked=${secrets}
          onChange=${(e) => toggleSecrets(e.currentTarget.checked)} />
        Show secrets
      </label>
    </${Header}>
    <div class="card review-timeline">
      ${events
        ? html`<${Timeline} events=${events} seq=${seq} last=${last} onSeek=${seek} />`
        : html`<p class="note">Loading the timeline…</p>`}
      <p class="note review-mode">${secrets
        ? "Secrets are shown: roles, reasoning, private messages and vote choices. Click a player for their details."
        : "Secrets are hidden, so you can watch it as a mystery. Roles are revealed at the end."}</p>
    </div>
    ${error && html`<p class="message message-error" role="alert">${error}</p>`}
    ${atEnd && html`<${EndCard} view=${view} seats=${status.seats} events=${events} />`}
    <div class="live-grid">
      <div class="live-map card">
        ${mapError
          ? html`<p class="message message-error">The map could not be shown: ${mapError}</p>`
          : html`<div class="map-scroll"><${ShipMap} mapDef=${mapDef} view=${view}
              selected=${secrets ? selected : null} onPick=${pick} /></div>`}
        <p class="note map-key">Dashed lines are vents; small boxes on corridors are cameras; a red
          room is where a sabotage can be fixed; a cross is a body.</p>
        <${Players} view=${view} selected=${secrets ? selected : null} onPick=${pick} />
      </div>
      <div class="live-side">
        ${secrets && selected && html`<${Inspector} color=${selected} events=${shown} view=${view}
          matchId=${id} onClose=${() => setSelected(null)} />`}
        ${secrets && selected && html`<${CharacterLog} matchId=${id} color=${selected} seq=${seq}
          view=${view} />`}
        ${secrets && html`<${PrivateConversations} events=${shown} players=${view?.players} />`}
        <div class="card"><${Transcript} events=${shown} view=${view} highlightSeq=${seq} /></div>
      </div>
    </div>
  </div>`;
}

export function Review({ id, secrets = false }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState(null);
  const load = async () => {
    setError(null);
    try {
      const st = await api("GET", path(id));
      if (st && LIVE.includes(st.state)) {
        location.replace(href("match", id)); // still going: the Live screen (and its seat lock)
        return;
      }
      setStatus(st);
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        setError(e.status === 404 ? "There is no match with this id. It may have been deleted." : e.message);
      }
    }
  };
  useEffect(() => { setStatus(null); load(); }, [id]);

  if (error) {
    return html`<div class="message message-error" role="alert">${error}
      <div class="actions"><button type="button" class="btn btn-small" onClick=${load}>Try again</button>
        <a class="btn btn-small" href="#/matches">See all matches</a></div></div>`;
  }
  if (!status) return html`<p class="note">Loading…</p>`;
  return html`<${Replay} key=${id} id=${id} status=${status} initialSecrets=${secrets} />`;
}
