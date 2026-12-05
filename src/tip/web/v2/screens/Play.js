// Modern Play: the seat this browser plays, as a game HUD. Left: your dossier (identity, role,
// objectives, powers, notes). Center: the station map, with the action dock for your move and the
// meeting stage for speeches and votes. Right: comms, the event log and the crew manifest.
// All game traffic goes through useSeat (seat token routes only); the match controls use the
// match status and control routes, which hold no secrets. You see only what your player knows.
import { html, useEffect, useMemo, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { href } from "../../router.js";
import { HandoverDialog } from "../../components/HandoverDialog.js";
import { useSeat } from "../game/useSeat.js";
import { useSeatWatch } from "../game/useSeatWatch.js";
import { useMatchStatus } from "../game/useMatchStatus.js";
import { useNotes } from "../game/useNotes.js";
import { roomNames } from "../game/station.js";
import { Icon } from "../ui/icons.js";
import { Btn, Drawer, LinkBtn, Pill, Tabs, plain } from "../ui/kit.js";
import { HudFrame, StatusBar } from "../match/Hud.js";
import { TurnControls } from "../match/TurnControls.js";
import { StationMap } from "../match/StationMap.js";
import { Identity } from "../match/Identity.js";
import { Roster } from "../match/Roster.js";
import { PersonCard } from "../match/PersonCard.js";
import { EventLog } from "../match/EventLog.js";
import { Comms } from "../match/Comms.js";
import { ActionDock, actionLabel, roomArg } from "../match/ActionDock.js";
import { MeetingHeader, STAGE_TITLES, SpeechForm, VoteForm } from "../match/MeetingStage.js";
import { NameForm } from "../match/Briefing.js";
import { RoomPanel } from "../match/RoomPanel.js";
import { Directory } from "../match/Directory.js";
import { EndOverlay } from "../match/EndOverlay.js";
import { MapTools } from "./shared.js";

const SPEECH = new Set(["speak", "reply", "hand", "introduce", "final_words"]);

function waitingText(match) {
  const state = match?.state;
  if (state === "created") return "The match has not started yet. Press Start to begin.";
  if (state === "paused") return "Paused. Press Resume to carry on.";
  if (state === "running" && match.mode === "step") return "Step mode: the others move only when you press Step. Your next turn appears here by itself.";
  return "The others are making their moves… your next turn appears here by itself.";
}

function ownPayload(events, color, type) {
  for (const e of events || []) if (e.type === type && e.payload?.agent === color) return e.payload;
  return null;
}

function Notes({ notes, setNotes }) {
  const [open, setOpen] = useState(!!notes);
  return html`<div class="ip-notes">
    <button type="button" class="ip-disclose" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>
      <${Icon} name="notes" size=${15} />Private notes<span class="ip-dim">never shown to others</span><${Icon} name=${open ? "chevronUp" : "chevronDown"} size=${14} /></button>
    ${open && html`<textarea class="ip-notes-text" rows="4" aria-label="Notes to self" value=${notes}
      placeholder="Suspicions, alibis, plans… kept between turns and sent with your next answer."
      onInput=${(e) => setNotes(e.currentTarget.value)}></textarea>`}
  </div>`;
}

function Flash({ result }) {
  const [shown, setShown] = useState(null);
  useEffect(() => {
    if (!result || result.status !== "accepted") return undefined;
    setShown(result);
    const t = setTimeout(() => setShown(null), 1800);
    return () => clearTimeout(t);
  }, [result?.at]);
  if (!shown) return null;
  return html`<div class="ip-flash" role="status"><${Icon} name="check" size=${16} />
    ${shown.action ? `Order confirmed: ${actionLabel(shown.action)}` : "Answer sent"}</div>`;
}

function SeatHud({ id, color, seat }) {
  const { request, view, events, mapDef, busy } = seat;
  const notes = useNotes(id, color, request);
  const submit = notes.wrap(seat.submit);
  const match = useMatchStatus(id);
  const [room, setRoom] = useState(null);
  const [drawer, setDrawer] = useState(false);
  const [directory, setDirectory] = useState(false);
  const [briefing, setBriefing] = useState(false);
  const [targets, setTargets] = useState(null);
  const [mapPick, setMapPick] = useState(null);
  const [preselect, setPreselect] = useState(null);
  const [tab, setTab] = useState("comms");
  const [handing, setHanding] = useState(false);
  const [endSeen, setEndSeen] = useState(false);
  const [unread, setUnread] = useState(0);
  const [person, setPerson] = useState(null);  // the Crew tab's open player
  const rooms = useMemo(() => roomNames(mapDef), [mapDef]);
  const stationRooms = useMemo(() => {
    const out = {};
    for (const [r, ss] of Object.entries(mapDef?.rooms || {})) for (const s of ss || []) out[s.id] = r;
    return out;
  }, [mapDef]);
  const ventsKnown = (view?.vents || []).length > 0;
  const me = (view?.players || []).find((p) => p.color === color);
  const kind = request?.kind || null;
  const moveOption = kind === "free_roam" ? (request.allowed_actions || []).find((o) => o.type === "move") : null;
  const canMoveTo = moveOption ? roomArg(moveOption, rooms)?.rooms || null : null;
  const words = me?.character?.words || ownPayload(events, color, "character_seeded")?.words;
  const backstory = me?.character?.backstory || ownPayload(events, color, "character_created")?.backstory || "";

  // a message aimed at you while another tab is open: count it on the Comms tab
  const said = events.filter((e) => e.type === "said").length;
  useEffect(() => { if (tab !== "comms" && said) setUnread((n) => n + 1); }, [said]);
  useEffect(() => { if (tab === "comms") setUnread(0); }, [tab]);
  useEffect(() => { if (kind === "quick_reply") setTab("comms"); }, [kind, request?.request_id]);

  const openRoom = (r) => { setRoom(r); setDrawer(true); };
  const personPlayer = person ? (view?.players || []).find((p) => p.color === person) || null : null;
  const onMapRoom = (r) => {
    if (targets && targets.includes(r)) { setMapPick({ room: r, n: (mapPick?.n || 0) + 1 }); return; }
    openRoom(r);
  };
  const onMove = (r) => {
    // "Move to" in the room panel: the move is sent at once (your turn's action)
    setPreselect({ type: "move", values: { [roomArg(moveOption, rooms)?.name || "to"]: r }, run: true, n: (preselect?.n || 0) + 1 });
    setDirectory(false);
    setDrawer(false);
  };
  const over = seat.phase === "over";
  const stage = request && (SPEECH.has(kind) || kind === "vote" || kind === "name");
  const left = html`<${Identity} view=${view} events=${events} you=${color} onRoom=${openRoom} mapDef=${mapDef} />
    <${Notes} notes=${notes.notes} setNotes=${notes.setNotes} />`;
  const right = html`<${Tabs} value=${tab} onChange=${setTab} label="Side panel"
      tabs=${[["comms", "Comms", unread ? String(unread) : null], ["log", "Log"], ["crew", "Crew"]]} />
    <div class="ip-tabpanel" hidden=${tab !== "comms"}>
      <${Comms} events=${events} view=${view} you=${color} request=${request} busy=${busy} draft=${seat.draft}
        onDraft=${seat.setDraft} held=${seat.held} onHold=${seat.holdMessage} onUnhold=${seat.unhold}
        talkAsked=${seat.talkAsked} onSubmit=${seat.submit} />
    </div>
    <div class="ip-tabpanel" hidden=${tab !== "log"}><${EventLog} events=${events} view=${view} you=${color} /></div>
    <div class="ip-tabpanel" hidden=${tab !== "crew"}>
      ${personPlayer
        ? html`<${PersonCard} player=${personPlayer} events=${events} view=${view} you=${color}
            onBack=${() => setPerson(null)} onRoom=${openRoom} />`
        : html`<${Roster} view=${view} you=${color} events=${events}
            onPick=${(c) => { if (c !== color) setPerson(c); }} />`}
    </div>`;
  const center = html`<div class="ip-stage">
    <div class=${"ip-map" + (targets ? " is-targeting" : "")}>
      <${StationMap} mapDef=${mapDef} view=${view} you=${color} selectedRoom=${drawer ? room : null}
        targets=${targets} onRoom=${onMapRoom} onPlayer=${(c) => { setTab("crew"); if (c && c !== color) setPerson(c); }} ventsKnown=${ventsKnown} />
    </div>
    <div class="ip-stage-top">
      <${MeetingHeader} meeting=${view?.meeting} players=${view?.players} />
      ${view?.ghost && html`<div class="ip-ghost-note" role="status"><${Icon} name="eye" size=${15} />
        <span>You are out of the game, so you now see the whole station: everyone's room and every body. Roles stay hidden until the end.</span></div>`}
      ${seat.notice && html`<div class=${`ip-toast ip-toast--${seat.notice.kind}`} role="alert">
        <${Icon} name=${seat.notice.kind === "warning" ? "alert" : "info"} size=${16} /><span>${seat.notice.text}</span>
        <button type="button" class="ip-iconbtn" aria-label="Dismiss" onClick=${() => seat.setNotice(null)}><${Icon} name="close" size=${14} /></button></div>`}
      ${targets && html`<div class="ip-targeting" role="status"><${Icon} name="target" size=${15} />Pick a highlighted room on the map</div>`}
      <${Flash} result=${seat.lastResult} />
    </div>
    <${MapTools} onDirectory=${() => setDirectory(true)} onBriefing=${request ? () => setBriefing(true) : null} />
    ${stage && html`<section class=${"ip-stagecard" + (kind === "vote" ? " is-vote" : "")} aria-labelledby="ip-stage-title">
      <header class="ip-stagecard-head">
        <span class="ip-stagecard-icon"><${Icon} name=${kind === "vote" ? "ballot" : kind === "name" ? "person" : "megaphone"} size=${20} /></span>
        <h2 id="ip-stage-title">${kind === "name" ? "Choose your name" : request.reason === "final_more" ? "Keep talking" : STAGE_TITLES[kind] || "Your decision"}</h2>
        ${request.meeting && kind !== "introduce" && kind !== "final_words" && html`<${Pill} tone="violet">${plain(request.meeting.phase || "")}</${Pill}>`}
      </header>
      ${request.error && html`<p class="ip-alert ip-alert--red" role="alert"><${Icon} name="alert" size=${16} />Your last answer could not be used: ${request.error}. Change it and try again.</p>`}
      <div key=${notes.turn}>
        ${kind === "name" && html`<${NameForm} request=${request} onSubmit=${submit} busy=${busy} words=${words} />`}
        ${SPEECH.has(kind) && html`<${SpeechForm} key=${request.request_id} request=${request} onSubmit=${submit} busy=${busy} players=${view?.players || []} you=${color} backstory=${backstory} />`}
        ${kind === "vote" && html`<${VoteForm} request=${request} onSubmit=${submit} busy=${busy} players=${view?.players || []} you=${color} />`}
      </div>
    </section>`}
    <div class="ip-stage-bottom">
      ${kind === "free_roam" && html`<div>
        ${request.error && html`<p class="ip-alert ip-alert--red" role="alert"><${Icon} name="alert" size=${16} />Your last answer could not be used: ${request.error}</p>`}
        <${ActionDock} request=${request} onSubmit=${submit} busy=${busy} players=${view?.players || []} you=${color}
          held=${seat.held} doing=${view?.doing} rooms=${rooms} mapPick=${mapPick} onTargets=${setTargets}
          stationRooms=${stationRooms} preselect=${preselect} />
      </div>`}
      ${kind === "quick_reply" && html`<div class="ip-waitbar is-alert"><${Icon} name="say" size=${18} />
        <span>Someone spoke to you. Answer in Comms with one free message, or skip.</span></div>`}
      ${!request && !over && html`<div class="ip-waitbar"><span class="ip-radar"></span><span>${waitingText(match.status)}</span></div>`}
    </div>
  </div>`;
  const top = html`<${StatusBar} title=${`Match ${id}`} subtitle=${`Playing as ${me?.name && me.name !== color ? me.name : plain(color)}`}
    view=${view} status=${match.status}
    controls=${html`<${TurnControls} status=${match.status} busy=${match.busy} act=${match.act} />`}
    extra=${!over && html`<${Btn} size="sm" variant="quiet" icon="autopilot" onClick=${() => setHanding(true)} title="Hand your seat to an AI or the built-in bot">Play auto</${Btn}>`} />`;
  return html`<div class="ip-screen-hud">
    <${HudFrame} top=${top} left=${left} center=${center} right=${right} mode="is-seat" />
    <${Drawer} open=${drawer} onClose=${() => setDrawer(false)} title="Room intelligence" icon="info">
      <${RoomPanel} mapDef=${mapDef} room=${room} view=${view} events=${events} you=${color} ventsKnown=${ventsKnown}
        onRoom=${setRoom} onMove=${onMove} canMoveTo=${canMoveTo} />
    </${Drawer}>
    <${Drawer} open=${briefing} onClose=${() => setBriefing(false)} title="Everything the game told you this turn" icon="brief" wide=${true}>
      <div class="ip-briefing">${request?.user || "No turn is waiting."}</div>
    </${Drawer}>
    <${Directory} open=${directory} onClose=${() => setDirectory(false)} mapDef=${mapDef} view=${view} events=${events}
      you=${color} ventsKnown=${ventsKnown} room=${room || me?.room} onRoom=${setRoom} onMove=${onMove} canMoveTo=${canMoveTo} />
    <${HandoverDialog} open=${handing} onConfirm=${async (body) => { const err = await seat.handOver(body); if (!err) setHanding(false); return err; }}
      onCancel=${() => setHanding(false)} />
    <${EndOverlay} open=${over && !endSeen} winner=${seat.ended?.winner} reason=${seat.ended?.reason} state=${seat.ended?.state}
      players=${view?.players || []} you=${color} replayHref=${href("review", id, "secrets")} onClose=${() => setEndSeen(true)} />
  </div>`;
}

// After "Play auto": watch from the seat's point of view until the end.
function SeatWatch({ id, color, mapDef }) {
  const watch = useSeatWatch(id, color, true, () => { try { sessionStorage.removeItem(`tip.seat.${id}`); } catch { /* ignore */ } });
  const match = useMatchStatus(id, watch.status, watch.setStatus);
  const [room, setRoom] = useState(null);
  const [directory, setDirectory] = useState(false);
  const [endSeen, setEndSeen] = useState(false);
  const map = mapDef || watch.mapDef;
  const view = watch.view;
  const status = watch.status;
  const over = !!status && !["created", "running", "paused"].includes(status.state);
  const ventsKnown = (view?.vents || []).length > 0;
  const seatInfo = (status?.seats || []).find((s) => s.color === color);
  const taker = seatInfo?.handed_to?.adapter ? (["random", "scripted"].includes(seatInfo.handed_to.adapter) ? "The built-in bot"
    : seatInfo.handed_to.endpoint ? `An AI (${seatInfo.handed_to.endpoint})` : "An AI") : "Someone else";
  const top = html`<${StatusBar} title=${`Match ${id}`} subtitle=${`${taker} is playing your seat`} view=${view} status=${status}
    connection=${watch.error} controls=${!over && html`<${TurnControls} status=${status} busy=${match.busy} act=${match.act} />`} />`;
  const left = html`<div class="ip-handed"><${Icon} name="autopilot" size=${22} /><p><strong>${taker}</strong> is playing your seat (${plain(color)}) now.
    You see what your player knows; the full view unlocks when the match ends.</p></div>
    <${Roster} view=${view} you=${color} events=${watch.events} />`;
  const center = html`<div class="ip-stage">
    <div class="ip-map"><${StationMap} mapDef=${map} view=${view} you=${color} selectedRoom=${room} onRoom=${(r) => { setRoom(r); setDirectory(true); }} ventsKnown=${ventsKnown} /></div>
    <div class="ip-stage-top"><${MeetingHeader} meeting=${view?.meeting} players=${view?.players} />
      ${view?.ghost && html`<div class="ip-ghost-note" role="status"><${Icon} name="eye" size=${15} />
        <span>Your player is out of the game, so you see the whole station. Roles stay hidden until the end.</span></div>`}</div>
    <${MapTools} onDirectory=${() => setDirectory(true)} />
  </div>`;
  const right = html`<${EventLog} events=${watch.events} view=${view} you=${color} />`;
  if (!status) return html`<div class="ip-loading"><span class="ip-spinner"></span>Loading…</div>`;
  return html`<div class="ip-screen-hud">
    <${HudFrame} top=${top} left=${left} center=${center} right=${right} mode="is-watch" />
    <${Directory} open=${directory} onClose=${() => setDirectory(false)} mapDef=${map} view=${view} events=${watch.events}
      you=${color} ventsKnown=${ventsKnown} room=${room} onRoom=${setRoom} />
    <${EndOverlay} open=${over && !endSeen} winner=${view?.winner || status.winner} reason=${view?.reason || status.reason}
      state=${status.state} players=${view?.players || []} you=${color} replayHref=${href("review", id, "secrets")} onClose=${() => setEndSeen(true)} />
  </div>`;
}

export function PlayScreen({ id, color }) {
  const seat = useSeat(id, color);
  if (seat.phase === "handed") return html`<${SeatWatch} id=${id} color=${color} mapDef=${seat.mapDef} />`;
  if (seat.phase === "error") {
    return html`<div class="ip-page ip-page--center"><div class="ip-card ip-card--alert" role="alert">
      <${Icon} name="alert" size=${28} /><h2>Could not take your seat</h2><p>${seat.error}</p>
      <div class="ip-stage-actions"><${Btn} variant="primary" onClick=${seat.rejoin}>Try again</${Btn}>
        <${LinkBtn} href="#/matches">All matches</${LinkBtn}></div></div></div>`;
  }
  if (seat.phase === "joining") return html`<div class="ip-loading"><span class="ip-spinner"></span>Taking your seat…</div>`;
  return html`<${SeatHud} id=${id} color=${color} seat=${seat} />`;
}
