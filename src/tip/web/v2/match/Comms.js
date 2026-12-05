// Comms: the seat's room conversation and the composer. The same rules as the classic chat box
// (components/ChatBox.js, whose helpers it uses): "To" lists only players in your room; Say on
// your turn with free messages left holds the message and it goes out with the action you pick;
// between turns it holds it and asks for your next turn; with none left it becomes your action;
// a quick-reply turn sends it straight away for one free message.
//   <Comms events view you request busy draft onDraft held onHold onUnhold talkAsked onSubmit />
import { html, useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { conversation } from "../../components/Messages.js";
import { EMPTY_DRAFT, lastSpokenTo } from "../../components/ChatBox.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { Btn } from "../ui/kit.js";

const MAX = 400;
const FILTERS = [["all", "All"], ["me", "To me"], ["private", "Private"]];

// What everyone heard said aloud outside the room chat: the character introductions, the meeting
// speeches and the last words after the match. Each keeps its kind for the label.
const SPOKEN = { introduction: "intro", meeting_speech: "meeting", final_words: "final",
                 anonymous_announcement: "anon", station_alert: "alert" };

// a ship alert, as everyone hears it (there is no sender)
function alertText(p) {
  return `Attention! Emergency in the ${p.room}! All hands report to the ${p.room} immediately! `
    + (p.problem || "A malfunction is happening that needs all hands to fix.");
}

export function publicSpeech(events, you) {
  return (events || []).filter((e) => SPOKEN[e.type] && (e.payload?.text || e.type === "station_alert"))
    .map((e) => ({ seq: e.seq, tick: e.tick, from: e.payload.who || null, to: e.payload.address || null,
                   text: e.type === "station_alert" ? alertText(e.payload) : e.payload.text,
                   room: e.payload.room || null, spoken: SPOKEN[e.type], mine: e.payload.who === you,
                   toMe: !!you && e.payload.address === you, after: e.payload.after || 0 }));
}

function spokenLabel(m, name) {
  if (m.spoken === "intro") return `introduced ${m.mine ? "yourself" : "themselves"}`;
  if (m.spoken === "final") return m.after ? "after the game" : "last words";
  return m.to ? `in the meeting, to ${m.toMe ? "you" : name(m.to)}` : "in the meeting";
}

function shows(m, filter) {
  if (m.spoken) return filter === "all" || (filter === "me" && m.toMe);
  if (filter === "me") return m.toMe || (m.private && m.mine);
  if (filter === "private") return m.private && (m.mine || m.toMe);
  return true;
}

function Pips({ left, pool }) {
  const total = Math.max(pool ?? left, left, 0);
  return html`<span class="ip-pips" aria-label=${`${left} of ${total} free messages left`} title="Free messages: talking without using your turn">
    ${Array.from({ length: total }, (_, i) => html`<span key=${i} class=${"ip-pip" + (i < left ? " is-on" : "")}></span>`)}
  </span>`;
}

export function Comms({ events, view, you, request, busy, draft, onDraft, held, onHold, onUnhold, talkAsked, onSubmit }) {
  const [filter, setFilter] = useState("all");
  const players = view?.players || [];
  const person = (c) => players.find((p) => p.color === c) || { color: c };
  const list = [...publicSpeech(events, you), ...conversation(events, you)]
    .sort((a, b) => a.seq - b.seq).filter((m) => shows(m, filter));
  const left = view?.chatter_left ?? 0;
  const pool = view?.chatter_pool ?? null;
  const next = view?.chatter_next ?? null;
  const dark = !!view?.dark;
  const targets = view?.say_targets || [];
  const here = players.filter((p) => p.color !== you && targets.includes(p.color));
  const room = players.find((p) => p.color === you)?.room || "";
  const kind = request?.kind || null;
  const quick = kind === "quick_reply";
  const onTurn = kind === "free_roam";
  const cannotTalk = onTurn && !(request.allowed_actions || []).some((o) => o.type === "say");
  const speaker = quick ? lastSpokenTo(events, you) : null;
  const text = draft.text.trim();
  const over = text.length > MAX;
  const set = (patch) => onDraft({ ...draft, ...patch });
  const message = () => ({ to: draft.to || null, private: !!draft.to && draft.private, text });
  const clear = () => onDraft({ ...EMPTY_DRAFT, to: draft.to, private: draft.private });
  const disabled = busy || !text || over || cannotTalk || quick;
  const say = () => {
    if (onTurn && left <= 0) onSubmit({ reasoning: "", action: { type: "say", args: message() } });
    else onHold(message());
    clear();
  };
  const replyNow = () => { onSubmit({ reasoning: "", say: message() }); clear(); };
  const skip = () => onSubmit({ reasoning: "" });

  const box = useRef(null);
  const stick = useRef(true);
  const last = list.length ? list[list.length - 1].seq : 0;
  useEffect(() => { const el = box.current; if (el && stick.current) el.scrollTop = el.scrollHeight; }, [last, filter]);

  let label = "Send";
  if (onTurn && left <= 0) label = "Send (uses turn)";
  let hint = null;
  if (cannotTalk) hint = "You cannot talk while you are hiding.";
  else if (onTurn && left > 0) hint = "Your message goes out with the action you pick. To only talk, pick Wait.";
  else if (!request && left > 0) hint = "Sends at your next turn; your current action keeps going.";
  else if (!request && left <= 0) hint = "No free messages left: it waits for your next turn, where it can be sent as your turn.";

  const toName = draft.to ? displayName(person(draft.to)) : null;
  return html`<div class="ip-comms">
    <div class="ip-comms-head">
      <div class="ip-comms-room"><${Icon} name="radio" size=${14} /><span>${room || "Comms"}</span>
        <span class="ip-dim">${dark ? "· too dark to see who is here" : here.length ? `· ${here.length} here` : "· nobody else here"}</span></div>
      <div class="ip-chips ip-chips--tight" role="group" aria-label="Show messages">
        ${FILTERS.map(([k, l]) => html`<button key=${k} type="button" class=${"ip-chip" + (filter === k ? " is-on" : "")}
          aria-pressed=${filter === k ? "true" : "false"} onClick=${() => setFilter(k)}>${l}</button>`)}
      </div>
    </div>
    <ol class="ip-msgs" ref=${box} tabindex="0" aria-label="Messages"
        onScroll=${() => { const el = box.current; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
      ${list.length === 0 && html`<li class="ip-log-empty">${filter === "all" ? "Nothing has been said within earshot yet." : "No messages here yet."}</li>`}
      ${list.map((m) => {
        if (m.spoken === "alert") {
          return html`<li key=${m.seq} class="ip-msg ip-msg--anon ip-msg--alert">
            <span class="ip-anon-badge" aria-hidden="true"><${Icon} name="alert" size=${15} /></span>
            <div class="ip-msg-bubble">
              <div class="ip-msg-meta"><span class="ip-msg-from">Ship alert</span><span class="ip-msg-to">all hands</span>
                <span class="ip-msg-tick">T${m.tick}</span></div>
              <div class="ip-msg-text">${m.text}</div>
            </div></li>`;
        }
        if (m.spoken === "anon") {
          return html`<li key=${m.seq} class="ip-msg ip-msg--anon">
            <span class="ip-anon-badge" aria-hidden="true"><${Icon} name="megaphone" size=${15} /></span>
            <div class="ip-msg-bubble">
              <div class="ip-msg-meta"><span class="ip-msg-from">Anonymous announcement</span><span class="ip-msg-to">to everyone aboard</span>
                <span class="ip-msg-tick">T${m.tick}</span></div>
              <div class="ip-msg-text">${m.text}</div>
            </div></li>`;
        }
        if (m.whisper) {
          return html`<li key=${m.seq} class="ip-msg ip-msg--whisper"><${Icon} name="whisper" size=${13} />
            <span>${displayName(person(m.from))} whispered to ${displayName(person(m.to))}</span><span class="ip-msg-tick">T${m.tick}</span></li>`;
        }
        const cls = ["ip-msg", m.mine && "is-mine", m.private && "is-private", m.toMe && "is-tome", m.spoken && `is-${m.spoken}`].filter(Boolean).join(" ");
        return html`<li key=${m.seq} class=${cls} style=${`--av: ${seatColor(m.from)}`}>
          ${!m.mine && html`<${Avatar} color=${m.from} size=${26} />`}
          <div class="ip-msg-bubble">
            <div class="ip-msg-meta">
              <span class="ip-msg-from">${m.mine ? "You" : displayName(person(m.from))}</span>
              ${m.spoken ? html`<span class="ip-msg-to"><${Icon} name=${m.spoken === "intro" ? "brief" : "megaphone"} size=${11} />${spokenLabel(m, (c) => displayName(person(c)))}</span>` : html`<span class="ip-msg-to">${m.private ? html`<${Icon} name="lock" size=${11} />` : ""}${m.to == null ? "to the room" : m.toMe ? "to you" : `to ${displayName(person(m.to))}`}</span>`}
              <span class="ip-msg-tick">T${m.tick}</span>
            </div>
            <div class="ip-msg-text">${m.plain ? `${m.text}.` : m.text}</div>
          </div>
        </li>`;
      })}
    </ol>
    ${quick && html`<div class="ip-quick" role="status">
      <${Icon} name="say" size=${16} />
      <div class="ip-quick-text">${speaker ? html`<strong>${displayName(person(speaker.from))}</strong> ${speaker.private ? "whispered to you" : "spoke to you"}.` : "Someone spoke to you."}
        Reply now for one free message, or skip.</div>
      <div class="ip-quick-actions">
        <${Btn} variant="primary" size="sm" icon="say" disabled=${busy || !text || over || left <= 0} onClick=${replyNow}>Reply now</${Btn}>
        <${Btn} size="sm" disabled=${busy} onClick=${skip}>Skip</${Btn}>
      </div>
      ${left <= 0 && html`<p class="ip-dim">No free messages left, so you can only skip.</p>`}
    </div>`}
    ${held && html`<div class="ip-held" role="status">
      <${Icon} name="clock" size=${14} />
      <span>Waiting to go out${onTurn || quick ? " with your action" : talkAsked ? " at your next turn" : ""}
        ${held.to ? ` to ${displayName(person(held.to))}${held.private ? " (private)" : ""}` : " to the room"}: “${held.text}”</span>
      <button type="button" class="ip-iconbtn" aria-label="Cancel the waiting message" onClick=${onUnhold}><${Icon} name="close" size=${14} /></button>
    </div>`}
    <form class="ip-compose" onSubmit=${(e) => { e.preventDefault(); if (!disabled) say(); }}>
      <div class="ip-compose-to" role="radiogroup" aria-label="Send to">
        <button type="button" role="radio" aria-checked=${!draft.to ? "true" : "false"} class=${"ip-to" + (!draft.to ? " is-on" : "")}
          disabled=${cannotTalk} onClick=${() => set({ to: "", private: false })}><${Icon} name="people" size=${14} />Room</button>
        ${!dark && here.map((p) => html`<button key=${p.color} type="button" role="radio" aria-checked=${draft.to === p.color ? "true" : "false"}
            class=${"ip-to" + (draft.to === p.color ? " is-on" : "")} disabled=${cannotTalk} title=${`Talk to ${displayName(p)}`}
            style=${`--av: ${seatColor(p.color)}`} onClick=${() => set({ to: p.color })}>
          <${Avatar} color=${p.color} size=${18} />${p.name && p.name !== p.color ? p.name : p.color}</button>`)}
        <label class=${"ip-private" + (draft.to ? "" : " is-off")} title="Only they hear the words; others in the room see you whisper">
          <input type="checkbox" checked=${draft.private && !!draft.to} disabled=${!draft.to || cannotTalk}
            onChange=${(e) => set({ private: e.currentTarget.checked })} /><${Icon} name="lock" size=${13} />Private
        </label>
      </div>
      <div class="ip-compose-row">
        <label class="visually-hidden" for="ip-chat-text">Message</label>
        <input id="ip-chat-text" type="text" value=${draft.text} autocomplete="off" disabled=${cannotTalk}
          placeholder=${toName ? `${draft.private ? "Whisper" : "Say"} to ${toName}…` : "Say something to the room…"}
          onInput=${(e) => set({ text: e.currentTarget.value })} />
        <${Btn} type="submit" variant="primary" icon="say" disabled=${disabled}>${label}</${Btn}>
      </div>
      <div class="ip-compose-foot">
        <span class="ip-free"><${Pips} left=${left} pool=${pool} />${next != null ? html`<span class="ip-dim">+1 in ${next} tick${next === 1 ? "" : "s"}</span>` : ""}</span>
        <span class=${"ip-counter" + (over ? " is-over" : "")}>${text.length}/${MAX}</span>
      </div>
      ${hint && html`<p class="ip-hint">${hint}</p>`}
    </form>
  </div>`;
}
