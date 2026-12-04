// Meetings and the event feed, oldest first. Renders only what it is given: the events of the
// current view (World, or what one player saw), each with the server's `text` line.
//   <Transcript events view highlightSeq title? />   (title: the heading, "Transcript" by default)
// - meetings: who called it, speeches, raised hands, votes, the ejection;
// - vote choices show only when the events include them (`vote_cast` is in the World view only;
//   `votes_revealed` is public);
// - `private_message` rows (only in views that include them) read "A → B (private): “text”";
// - `said` rows read "A → everyone: “text”", "A → B: “text”" or "A → B (private): “text”". A seat
//   view has the server's `text` line for each; the match views (World, spectator) have no text
//   for it and show the speaker's own copy (the one with an `actor`) as written here;
// - everything else with a server `text` line is a compact feed row.
// - highlightSeq: the last row at or before that seq is highlighted and scrolled into view
//   (Review).
import { html, useEffect, useRef } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName, seatVar } from "./ShipMap.js";
import { messageText } from "./Messages.js";

const MEETING = new Set(["meeting_started", "meeting_speech", "hand_raised", "vote_cast",
                         "votes_revealed", "ejected", "no_ejection", "meeting_ended", "introduction", "final_words"]);
const PRIVATE = "private_message";
const SAID = "said";
const NO_EJECTION = { tie: "Nobody was ejected: the vote was a tie.",
                      skip: "Nobody was ejected: most players voted to skip." };

function namesFrom(events, view) {
  const names = {};
  for (const p of view?.players || []) names[p.color] = p;
  for (const e of events) {
    if (e.type === "agent_named") {
      names[e.payload.agent] = { color: e.payload.agent, name: e.payload.name };
    }
  }
  return names;
}

function Who({ color, names }) {
  if (!color || color === "skip") return html`<span>${color === "skip" ? "skip" : "someone"}</span>`;
  return html`<span class="who"><span class="seat-swatch" style=${`background: ${seatVar(color)}`}
    aria-hidden="true"></span> ${displayName(names[color] || { color })}</span>`;
}

function plain(text) {
  return String(text ?? "").replace(/_/g, " ");
}

function stripTick(text) {
  return String(text).replace(/^\[tick \d+\]\s*/, "");
}

function MeetingRow({ e, names }) {
  const p = e.payload || {};
  switch (e.type) {
    case "meeting_started":
      return html`<div class="tr-meeting-head">
        <strong>Meeting</strong> ·
        ${p.reason === "report"
          ? html` <${Who} color=${p.caller} names=${names} /> reported a body${p.body ? html` (<${Who} color=${p.body} names=${names} />)` : ""}`
          : p.reason === "monitor"
          ? html` <${Who} color=${p.caller} names=${names} /> reported a death seen on the life monitor${p.body ? html` (<${Who} color=${p.body} names=${names} />)` : ""}`
          : p.reason === "stall"
          ? html` the ship's computer called a meeting (nobody had done anything for ${p.idle} ticks)`
          : p.reason === "device"
          ? html` <${Who} color=${p.caller} names=${names} /> called a meeting with a portable device`
          : html` <${Who} color=${p.caller} names=${names} /> called an emergency meeting`}
        ${p.room && html` in ${p.room}`}
      </div>`;
    case "meeting_speech":
      return html`<div class="tr-speech">
        <div class="tr-speaker"><${Who} color=${p.who} names=${names} />
          ${p.address && html` <span class="note">to</span> <${Who} color=${p.address} names=${names} />`}</div>
        <div class="tr-text">“${p.text}”</div>
      </div>`;
    case "introduction":
      return html`<div class="tr-speech">
        <div class="tr-speaker"><${Who} color=${p.who} names=${names} /> <span class="note">introduced themselves</span></div>
        <div class="tr-text">“${p.text}”</div>
      </div>`;
    case "final_words":
      return html`<div class="tr-speech">
        <div class="tr-speaker"><${Who} color=${p.who} names=${names} />${p.dead ? html` <span class="note">(neural link)</span>` : ""}</div>
        <div class="tr-text">“${p.text}”</div>
      </div>`;
    case "hand_raised":
      return html`<div class="tr-line"><span aria-hidden="true">✋</span> <${Who} color=${p.who} names=${names} /> raised a hand to speak again.</div>`;
    case "vote_cast":
      return html`<div class="tr-line tr-secret"><${Who} color=${p.who} names=${names} /> voted for
        <${Who} color=${p.vote} names=${names} /><span class="note"> (secret until the votes are shown)</span></div>`;
    case "votes_revealed":
      return html`<div class="tr-votes"><strong>Votes</strong>
        <ul>${Object.entries(p.votes || {}).map(([voter, vote]) => html`<li key=${voter}>
          <${Who} color=${voter} names=${names} /> → <${Who} color=${vote} names=${names} /></li>`)}</ul>
      </div>`;
    case "ejected":
      return html`<div class="tr-line tr-strong"><${Who} color=${p.who} names=${names} /> was ejected${p.role ? ` (role: ${plain(p.role)})` : ""}.</div>`;
    case "no_ejection":
      return html`<div class="tr-line tr-strong">${NO_EJECTION[p.reason] || "Nobody was ejected."}</div>`;
    case "meeting_ended":
      return html`<div class="tr-line note">The meeting is over. Back to free roam.</div>`;
    default:
      return null;
  }
}

function PrivateRow({ e, names }) {
  const p = e.payload || {};
  const m = messageText(p);
  return html`<div class="tr-line tr-private"><${Who} color=${p.from} names=${names} /> →
    <${Who} color=${p.to} names=${names} /> <span class="note">(private):</span>
    ${m.plain ? html` ${m.text}.` : html` “${m.text}”`}</div>`;
}

function SaidRow({ e, names }) {
  const p = e.payload || {};
  return html`<div class=${"tr-line" + (p.private ? " tr-private" : "")}><${Who} color=${p.from} names=${names} /> →
    ${p.to ? html`<${Who} color=${p.to} names=${names} />` : "everyone"}${p.private ? html` <span class="note">(private)</span>` : ""}:
    “${p.text}”</div>`;
}

// A `said` row to show: the server's line, or (World and spectator views) the speaker's own copy.
const showsSaid = (e) => e.type === SAID && (!!e.text || !!e.actor);

export function Transcript({ events, view, highlightSeq, title = "Transcript" }) {
  const list = events || [];
  const names = namesFrom(list, view);
  const rows = list.filter((e) => MEETING.has(e.type) || e.type === PRIVATE || showsSaid(e)
    || (e.type !== SAID && e.text));
  const box = useRef(null);
  const stick = useRef(true);
  const last = rows.length ? rows[rows.length - 1].seq : 0;
  let current = null;
  if (highlightSeq != null) {
    for (const e of rows) if (e.seq <= highlightSeq) current = e.seq;
  }
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    if (highlightSeq != null) {
      const row = current != null && el.querySelector(`[data-seq="${current}"]`);
      if (row) { // centre it in the box (scrolls the box only, never the page)
        const r = row.getBoundingClientRect();
        const b = el.getBoundingClientRect();
        el.scrollTop += r.top - b.top - (b.height - r.height) / 2;
      }
    } else if (stick.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [last, current]);
  const onScroll = () => {
    const el = box.current;
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  };
  return html`<section class="transcript" aria-label="Transcript and events">
    <h2>${title}</h2>
    <div class="transcript-body" ref=${box} onScroll=${onScroll} tabindex="0">
      ${rows.length === 0 && html`<p class="note">Nothing has happened yet. Meetings, speeches,
        votes and ship announcements appear here as the match goes on.</p>`}
      ${rows.map((e) => html`<div key=${e.seq} data-seq=${e.seq}
          class=${"tr-row" + (MEETING.has(e.type) ? " tr-meeting" : " tr-feed")
                  + (e.seq === current ? " is-current" : "")}>
        <span class="tr-tick">tick ${e.tick}</span>
        ${MEETING.has(e.type)
          ? html`<${MeetingRow} e=${e} names=${names} />`
          : e.type === PRIVATE
            ? html`<${PrivateRow} e=${e} names=${names} />`
            : e.type === SAID && !e.text
            ? html`<${SaidRow} e=${e} names=${names} />`
            : html`<div class="tr-line">${stripTick(e.text)}</div>`}
      </div>`)}
    </div>
  </section>`;
}
