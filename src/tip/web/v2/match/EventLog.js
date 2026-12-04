// The event timeline of the HUD: every event this view was given, oldest first, each with an icon
// for its kind, the tick, and the server's line for it. Meetings, speeches and votes get richer
// rows; deaths, alarms and ejections stand out. Filter chips narrow it by kind. It only shows the
// events it is handed (a seat's own events, or the spectator's chosen view).
//   <EventLog events view you? />
import { html, useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { messageText } from "../../components/Messages.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { CATEGORIES, classify, namesFrom, stripTick } from "../game/feed.js";

const NO_EJECTION = { tie: "Nobody was ejected: the vote was a tie.", skip: "Nobody was ejected: most players voted to skip." };
const REASON = {
  report: "reported a body", monitor: "reported a death seen on the life monitor",
  device: "called a meeting with a portable device", emergency: "called an emergency meeting",
};

function Who({ color, names, you }) {
  if (!color || color === "skip") return html`<span class="ip-who">${color === "skip" ? "skip" : "someone"}</span>`;
  const p = names[color] || { color };
  return html`<span class="ip-who" style=${`--av: ${seatColor(color)}`}><${Avatar} color=${color} size=${16} />${color === you ? "You" : displayName(p)}</span>`;
}

function Body({ e, names, you }) {
  const p = e.payload || {};
  switch (e.type) {
    case "meeting_started":
      return html`<div class="ip-ev-title">Meeting called</div>
        <div class="ip-ev-text">${p.reason === "stall"
          ? `The station computer called it (nobody had done anything for ${p.idle} ticks)`
          : html`<${Who} color=${p.caller} names=${names} you=${you} /> ${REASON[p.reason] || REASON.emergency}${p.body ? html` (<${Who} color=${p.body} names=${names} you=${you} />)` : ""}`}${p.room ? ` in ${p.room}` : ""}.</div>`;
    case "meeting_speech":
    case "introduction":
    case "final_words":
      return html`<div class="ip-ev-speaker"><${Who} color=${p.who} names=${names} you=${you} />
          ${e.type === "introduction" && html`<span class="ip-dim">introduced themselves</span>`}
          ${e.type === "final_words" && html`<span class="ip-dim">last words${p.dead ? " (neural link)" : ""}</span>`}
          ${p.address && html`<span class="ip-dim">to</span> <${Who} color=${p.address} names=${names} you=${you} />`}</div>
        <blockquote class="ip-ev-quote">${p.text}</blockquote>`;
    case "hand_raised":
      return html`<div class="ip-ev-text"><${Who} color=${p.who} names=${names} you=${you} /> raised a hand to speak again.</div>`;
    case "vote_cast":
      return html`<div class="ip-ev-text"><${Who} color=${p.who} names=${names} you=${you} /> voted for <${Who} color=${p.vote} names=${names} you=${you} /> <span class="ip-dim">(secret until the votes are shown)</span></div>`;
    case "votes_revealed":
      return html`<div class="ip-ev-title">Votes revealed</div>
        <ul class="ip-ev-votes">${Object.entries(p.votes || {}).map(([voter, vote]) => html`<li key=${voter}>
          <${Who} color=${voter} names=${names} you=${you} /><${Icon} name="forward" size=${12} /><${Who} color=${vote} names=${names} you=${you} /></li>`)}</ul>`;
    case "ejected":
      return html`<div class="ip-ev-title"><${Who} color=${p.who} names=${names} you=${you} /> was ejected</div>
        ${p.role && html`<div class="ip-ev-text">Role: ${String(p.role).replace(/_/g, " ")}</div>`}`;
    case "no_ejection":
      return html`<div class="ip-ev-title">${NO_EJECTION[p.reason] || "Nobody was ejected."}</div>`;
    case "meeting_ended":
      return html`<div class="ip-ev-text ip-dim">The meeting is over. Back to free roam.</div>`;
    case "said":
      if (e.text) break;
      return html`<div class="ip-ev-text"><${Who} color=${p.from} names=${names} you=${you} /> <span class="ip-dim">to ${p.to ? "" : "everyone"}</span>${p.to ? html`<${Who} color=${p.to} names=${names} you=${you} />` : ""}${p.private ? html` <span class="ip-dim">(private)</span>` : ""}: “${p.text}”</div>`;
    case "private_message": {
      const m = messageText(p);
      return html`<div class="ip-ev-text"><${Who} color=${p.from} names=${names} you=${you} /> <span class="ip-dim">to</span> <${Who} color=${p.to} names=${names} you=${you} /> <span class="ip-dim">(private)</span>: ${m.plain ? m.text : `“${m.text}”`}</div>`;
    }
    default:
      break;
  }
  return html`<div class="ip-ev-text">${stripTick(e.text)}</div>`;
}

const SPECIAL = new Set(["meeting_started", "meeting_speech", "introduction", "final_words", "hand_raised", "vote_cast",
                         "votes_revealed", "ejected", "no_ejection", "meeting_ended", "private_message"]);

function shown(e) {
  if (SPECIAL.has(e.type)) return true;
  if (e.type === "said") return !!e.text || !!e.actor;
  return !!e.text;
}

export function EventLog({ events, view, you = null, empty = null }) {
  const [filter, setFilter] = useState("all");
  const list = (events || []).filter(shown);
  const names = namesFrom(events, view?.players);
  const rows = list.map((e) => ({ e, c: classify(e) })).filter(({ c }) => filter === "all" || c.filter === filter);
  const counts = {};
  for (const e of list) { const f = classify(e).filter; counts[f] = (counts[f] || 0) + 1; }
  const box = useRef(null);
  const stick = useRef(true);
  const last = rows.length ? rows[rows.length - 1].e.seq : 0;
  useEffect(() => {
    const el = box.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [last, filter]);
  const onScroll = () => {
    const el = box.current;
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  };
  let lastTick = null;
  return html`<div class="ip-log">
    <div class="ip-chips" role="group" aria-label="Show events">
      ${CATEGORIES.filter(([k]) => k === "all" || counts[k]).map(([k, label, icon]) => html`<button key=${k} type="button"
          class=${"ip-chip" + (filter === k ? " is-on" : "")} aria-pressed=${filter === k ? "true" : "false"} onClick=${() => setFilter(k)}>
        <${Icon} name=${icon} size=${13} />${label}${k !== "all" ? html`<span class="ip-chip-n">${counts[k]}</span>` : ""}</button>`)}
    </div>
    <ol class="ip-log-list" ref=${box} onScroll=${onScroll} tabindex="0" aria-label="Event log">
      ${rows.length === 0 && html`<li class="ip-log-empty">${empty || "Nothing has happened yet. Moves, meetings, votes and station alerts appear here as the match goes on."}</li>`}
      ${rows.map(({ e, c }) => {
        const tick = e.tick !== lastTick ? e.tick : null;
        lastTick = e.tick;
        return html`<li key=${e.seq} class=${`ip-ev ip-ev--${c.cat}${c.major ? " is-major" : ""}`}>
          <span class="ip-ev-tick">${tick != null ? `T${tick}` : ""}</span>
          <span class="ip-ev-icon"><${Icon} name=${c.icon} size=${13} /></span>
          <div class="ip-ev-body"><${Body} e=${e} names=${names} you=${you} /></div>
        </li>`;
      })}
    </ol>
  </div>`;
}
