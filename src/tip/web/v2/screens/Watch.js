// Modern Watch: a live match as a spectator, as a game HUD. Left: the crew manifest and the view
// picker (World, or what one player knows). Center: the station map. Right: the event log, or the
// selected player's details (plans, reasoning, beliefs; the classic Inspector). A match with a
// person-played seat stays locked until it ends, as in the classic screen.
import { html, useEffect, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../../api.js";
import { href } from "../../router.js";
import { LIVE, path, playedSeat } from "../../views/Live.js";
import { Inspector } from "../../components/Inspector.js";
import { displayName } from "../../components/ShipMap.js";
import { useLiveMatch } from "../game/useLiveMatch.js";
import { useMatchStatus } from "../game/useMatchStatus.js";
import { Icon } from "../ui/icons.js";
import { Btn, Drawer, LinkBtn, Tabs } from "../ui/kit.js";
import { HudFrame, StatusBar } from "../match/Hud.js";
import { TurnControls } from "../match/TurnControls.js";
import { StationMap } from "../match/StationMap.js";
import { Roster } from "../match/Roster.js";
import { EventLog } from "../match/EventLog.js";
import { MeetingHeader } from "../match/MeetingStage.js";
import { RoomPanel } from "../match/RoomPanel.js";
import { Directory } from "../match/Directory.js";
import { EndOverlay } from "../match/EndOverlay.js";
import { MapTools } from "./shared.js";

const LOCK_POLL_MS = 5000;

function WatchHud({ id, status, setStatus }) {
  const live = useLiveMatch(id, setStatus);
  const match = useMatchStatus(id, status, setStatus);
  const { mapDef, view, events, perspective } = live;
  const [selected, setSelected] = useState(null);
  const [tab, setTab] = useState("log");
  const [room, setRoom] = useState(null);
  const [drawer, setDrawer] = useState(false);
  const [directory, setDirectory] = useState(false);
  const [endSeen, setEndSeen] = useState(false);
  const over = !LIVE.includes(status.state);
  const ventsKnown = (view?.vents || []).length > 0;
  const pick = (c) => { setSelected(c); setTab("player"); };
  const players = view?.players || [];
  const left = html`<div class="ip-viewpick">
      <label class="ip-label" for="ip-view">Viewing</label>
      <select id="ip-view" class="ip-select" value=${perspective || ""} onChange=${(e) => live.setPerspective(e.currentTarget.value || null)}>
        <option value="">World — everything</option>
        ${players.map((p) => html`<option key=${p.color} value=${p.color}>What ${displayName(p)} knows</option>`)}
      </select>
      <p class="ip-hint">${perspective ? "Only what this player has seen or heard." : "Everything: every position, role and private event."}</p>
    </div>
    <${Roster} view=${view} you=${perspective} selected=${selected} onPick=${pick} events=${events} />`;
  const right = html`<${Tabs} value=${tab} onChange=${setTab} label="Side panel" tabs=${[["log", "Event log"], ["player", selected ? "Player" : "Player"]]} />
    <div class="ip-tabpanel" hidden=${tab !== "log"}><${EventLog} events=${events} view=${view} you=${perspective} /></div>
    <div class="ip-tabpanel v2-compat ip-inspector" hidden=${tab !== "player"}>
      ${selected ? html`<${Inspector} color=${selected} events=${events} view=${view} matchId=${id} onClose=${() => { setSelected(null); setTab("log"); }} />`
        : html`<p class="ip-dim ip-pad">Click a player on the map or in the manifest to see their plans, reasoning and beliefs.</p>`}
    </div>`;
  const center = html`<div class="ip-stage">
    <div class="ip-map">
      ${live.mapError ? html`<p class="ip-alert ip-alert--red">The map could not be shown: ${live.mapError}</p>`
        : html`<${StationMap} mapDef=${mapDef} view=${view} you=${perspective} selectedRoom=${drawer ? room : null}
            selectedPlayer=${selected} onRoom=${(r) => { setRoom(r); setDrawer(true); }} onPlayer=${pick} ventsKnown=${ventsKnown} />`}
    </div>
    <div class="ip-stage-top"><${MeetingHeader} meeting=${view?.meeting} players=${players} /></div>
    <${MapTools} onDirectory=${() => setDirectory(true)} />
    ${over && endSeen && html`<div class="ip-stage-bottom"><div class="ip-waitbar"><${Icon} name="check" size=${16} />
      <span>The match is over.</span><${LinkBtn} size="sm" variant="primary" href=${href("review", id, "secrets")}>Open the replay</${LinkBtn}></div></div>`}
  </div>`;
  const top = html`<${StatusBar} title=${`Match ${id}`} subtitle=${status.setup ? `Setup: ${status.setup}` : "Spectating"}
    view=${view} status=${status} connection=${over ? null : live.connection}
    controls=${!over && html`<${TurnControls} status=${status} busy=${match.busy} act=${(n, v) => { match.act(n, v).then(live.refreshSoon); }} />`} />`;
  return html`<div class="ip-screen-hud">
    <${HudFrame} top=${top} left=${left} center=${center} right=${right} mode="is-watch" leftLabel="Crew manifest" rightLabel="Event log" />
    <${Drawer} open=${drawer} onClose=${() => setDrawer(false)} title="Room intelligence" icon="info">
      <${RoomPanel} mapDef=${mapDef} room=${room} view=${view} events=${events} you=${perspective} ventsKnown=${ventsKnown} onRoom=${setRoom} />
    </${Drawer}>
    <${Directory} open=${directory} onClose=${() => setDirectory(false)} mapDef=${mapDef} view=${view} events=${events}
      you=${perspective} ventsKnown=${ventsKnown} room=${room} onRoom=${setRoom} />
    <${EndOverlay} open=${over && !endSeen && !!view} winner=${view?.winner || status.winner} reason=${view?.reason || status.reason}
      state=${status.state} players=${perspective ? [] : players} replayHref=${href("review", id, "secrets")} onClose=${() => setEndSeen(true)} />
  </div>`;
}

function SeatLock({ id, seat }) {
  return html`<div class="ip-page ip-page--center"><div class="ip-card ip-lock">
    <span class="ip-lock-icon"><${Icon} name="lock" size=${30} /></span>
    <h2>You are playing in this match</h2>
    <p>The full view stays sealed until it ends, in every tab, so you only know what your player knows.
      ${seat.handed_to ? " Your seat is played for you now; you can still watch it from there." : ""}</p>
    <${LinkBtn} variant="primary" icon="person" href=${href("play", id, seat.color)}>Go to your seat</${LinkBtn}>
  </div></div>`;
}

export function WatchScreen({ id }) {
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
    return html`<div class="ip-page ip-page--center"><div class="ip-card ip-card--alert" role="alert">
      <${Icon} name="alert" size=${28} /><h2>Match unavailable</h2><p>${error}</p>
      <div class="ip-stage-actions"><${Btn} onClick=${load}>Try again</${Btn}><${LinkBtn} href="#/matches">All matches</${LinkBtn}></div></div></div>`;
  }
  if (!status) return html`<div class="ip-loading"><span class="ip-spinner"></span>Opening the match…</div>`;
  if (locked) return html`<${SeatLock} id=${id} seat=${seat} />`;
  return html`<${WatchHud} key=${id} id=${id} status=${status} setStatus=${setStatus} />`;
}
