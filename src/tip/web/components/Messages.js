// The conversation of the chat box, and the review's private-conversations card.
//   <Messages events players you />            what this seat heard, newest last, with filters
//   <PrivateConversations events players />    every private message of the match, by pair
// - events: the seat's own events (never world state): `said` (open or private, sent by you or
//   heard by you), `seen_talking` (a whisper between two others: no words), and the older
//   `private_message` / `message_received` of match logs made before open talk;
// - filters: All, To me (aimed at you), Private (whispers you sent or got).
import { html, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName, seatVar } from "./ShipMap.js";

// What to show for a message with no text: buddy proposals, or the kind in plain words.
function textless(kind) {
  if (kind === "buddy_proposal") return "asked to be buddies";
  return String(kind || "sent a message").replace(/_/g, " ");
}

// Everything this seat heard, oldest first: [{seq, tick, from, to, mine, toMe, private, whisper,
// quick, text, plain, kind}]. `to` null: said to the room. `whisper`: two others, no words.
export function conversation(events, you) {
  const out = [];
  for (const e of events || []) {
    const p = e.payload || {};
    if (e.type === "said") {
      out.push({ seq: e.seq, tick: e.tick, from: p.from, to: p.to ?? null, mine: p.from === you,
        toMe: p.to === you, private: !!p.private, whisper: false, quick: !!p.quick,
        ...messageText(p) });
    } else if (e.type === "seen_talking") {
      out.push({ seq: e.seq, tick: e.tick, from: p.a, to: p.b, mine: false, toMe: false,
        private: false, whisper: true, quick: false, text: "", plain: false });
    } else if (e.type === "private_message" || e.type === "message_received") {
      if (p.from !== you && p.to !== you) continue;
      out.push({ seq: e.seq, tick: e.tick, from: p.from, to: p.to, mine: p.from === you,
        toMe: p.to === you, private: true, whisper: false, quick: false, kind: p.kind,
        ...messageText(p) });
    }
  }
  return out;
}

// The text of one private message, with the same plain fallbacks for kinds without text.
export function messageText(p) {
  return { text: p.text || textless(p.kind), plain: !p.text };
}

// Every private message of the match (World view), grouped by pair of players: [{a, b, msgs}],
// pairs ordered by their latest message (newest first), messages oldest first:
// msgs = [{seq, from, to, text, plain, kind}]. A private `said` counts once, by the speaker's own
// copy (it has an `actor`; the target's copy does not), together with the older `private_message`.
export function pairMessages(events) {
  const pairs = new Map();
  for (const e of events || []) {
    const p = e.payload || {};
    const legacy = e.type === "private_message";
    if (!legacy && !(e.type === "said" && p.private && e.actor)) continue;
    if (!p.from || !p.to) continue;
    const [a, b] = [p.from, p.to].sort();
    const key = `${a}|${b}`;
    if (!pairs.has(key)) pairs.set(key, { a, b, msgs: [] });
    pairs.get(key).msgs.push({ seq: e.seq, from: p.from, to: p.to, kind: p.kind, ...messageText(p) });
  }
  return [...pairs.values()].sort((x, y) => y.msgs[y.msgs.length - 1].seq - x.msgs[x.msgs.length - 1].seq);
}

const FILTERS = [["all", "All"], ["me", "To me"], ["private", "Private"]];

function shows(m, filter) {
  if (filter === "me") return m.toMe || (m.private && m.mine);
  if (filter === "private") return m.private && (m.mine || m.toMe);
  return true;
}

// The one line of a message: "Owen → everyone: ...", "You → Owen (private): ...", or, for a
// whisper between two others, "Juniper whispered to Arthur".
function Line({ m, person }) {
  const name = (c) => displayName(person(c));
  if (m.whisper) {
    return html`<span class="msg-from">${name(m.from)}</span> <span class="note">whispered to</span> ${name(m.to)}`;
  }
  const from = m.mine ? "You" : name(m.from);
  const to = m.to == null ? "everyone" : m.toMe ? "you" : name(m.to);
  return html`<span class="msg-from">${from}</span> <span class="note">→ ${to}${m.private ? " (private)" : ""}:</span>
    <span class="msg-text">${m.plain ? `${m.text}.` : m.text}</span>`;
}

export function Messages({ events, players, you }) {
  const [filter, setFilter] = useState("all");
  const list = conversation(events, you).filter((m) => shows(m, filter));
  const person = (color) => (players || []).find((p) => p.color === color) || { color };
  return html`<div class="chat-conversation">
    <div class="chat-filters" role="group" aria-label="Show messages">
      ${FILTERS.map(([key, label]) => html`<button key=${key} type="button"
        class=${"btn btn-small" + (filter === key ? " is-on" : "")} aria-pressed=${filter === key}
        onClick=${() => setFilter(key)}>${label}</button>`)}
    </div>
    <ul class="msg-list chat-lines" tabindex="0" aria-label="Messages">
      ${list.length === 0 && html`<li class="note">${filter === "all"
        ? "Nothing has been said yet." : "No messages here yet."}</li>`}
      ${list.map((m) => html`<li key=${m.seq} class=${"msg" + (m.mine ? " msg-mine" : "") + (m.private ? " msg-private" : "")}>
        <span class="tr-tick">t${m.tick}</span> <${Line} m=${m} person=${person} />
      </li>`)}
    </ul>
  </div>`;
}

// Review with secrets on: every private message up to the timeline point, grouped by pair.
export function PrivateConversations({ events, players }) {
  const pairs = pairMessages(events);
  const person = (color) => (players || []).find((p) => p.color === color) || { color };
  return html`<div class="card messages-card">
    <h2>Private conversations</h2>
    ${pairs.length === 0 && html`<p class="note">No private messages in this match so far.</p>`}
    ${pairs.map(({ a, b, msgs }) => html`<section key=${a + b} class="msg-group">
      <h3 class="who"><span class="seat-swatch" style=${`background: ${seatVar(a)}`} aria-hidden="true"></span>
        ${displayName(person(a))} ↔
        <span class="seat-swatch" style=${`background: ${seatVar(b)}`} aria-hidden="true"></span>
        ${displayName(person(b))}</h3>
      <ul class="msg-list">${msgs.map((m) => html`<li key=${m.seq} class="msg">
        <span class="msg-from">${displayName(person(m.from))}:</span>
        <span class="msg-text">${m.plain ? `${m.text}.` : m.text}</span>
      </li>`)}</ul>
    </section>`)}
  </div>`;
}
