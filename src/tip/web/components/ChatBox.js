// The chat box of the play screen: the room's conversation and the place to say something.
//   <ChatBox events view you request busy draft onDraft held onHold onUnhold talkAsked onSubmit />
// - events, view: the seat's events and state (/api/seat/state: players, room, chatter_left,
//   chatter_pool, chatter_next, say_targets, dark);
// - request: the pending decision, or null between turns;
// - draft {to, private, text}, onDraft(next): what is typed (kept by the page so a turn's
//   buttons can use it); to "" = everyone;
// - held, onHold(message), onUnhold(): a message waiting to go out with the next action;
// - talkAsked: the player asked to talk between turns and is waiting to be asked;
// - onSubmit(response): sends an answer (the `say` action when no free message is left, a quick
//   reply, or skipping a quick reply).
// A held message that cannot go out (no free messages left on a turn) is put back into the box
// with NO_FREE_NOTE; "To" lists only players in the room. What Say does: on your turn with free messages left it holds the message, and it goes out with
// the action you pick; between turns it holds it too and asks to be asked at the next tick; with
// none left it becomes your action; on a quick-reply turn the strip's Reply now sends it.
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "./ShipMap.js";
import { Messages } from "./Messages.js";

export const EMPTY_DRAFT = { to: "", private: false, text: "" };

export const NO_FREE_NOTE = "Your message was not sent: you have no free messages left. "
  + "You can send it now as your turn, or do something else.";

// What happens to a held message when an answer is sent: "send" (it goes out as a free message
// with a free-roam action, while free messages are left), "restore" (a free-roam turn with none
// left: it goes back into the chat box), or "keep" (any other turn: it keeps waiting).
export function heldOutcome(held, kind, left) {
  if (!held || kind !== "free_roam") return "keep";
  return left > 0 ? "send" : "restore";
}

// The chat box content after a held message goes back into it: its text, To and Private as they
// were (text typed since is kept after it).
export function restoreDraft(draft, held) {
  const typed = (draft?.text || "").trim();
  return { to: held.to || "", private: !!held.to && !!held.private,
           text: typed ? `${held.text} ${typed}` : held.text };
}

// The To / Private preset for answering `spoke` (a said payload): only a speaker who is still
// in the room can be answered directly; otherwise the box stays on Everyone, not private.
export function replyPreset(spoke, targets) {
  if (!spoke || !(targets || []).includes(spoke.from)) return { to: "", private: false };
  return { to: spoke.from, private: !!spoke.private };
}

function Dots({ left, pool }) {
  const total = Math.max(pool ?? left, left);
  const dots = [];
  for (let i = 0; i < total; i++) dots.push(i < left ? "●" : "○");
  return html`<span class="chat-dots" aria-label=${`${left} of ${total}`}>${dots.join("")}</span>`;
}

function who(players, color) {
  return displayName((players || []).find((p) => p.color === color) || { color });
}

// The newest message aimed at you, for the quick-reply strip.
export function lastSpokenTo(events, you) {
  for (let i = (events || []).length - 1; i >= 0; i--) {
    const e = events[i];
    const p = e.payload || {};
    if (e.type === "said" && p.to === you && p.from !== you) return p;
  }
  return null;
}

export function ChatBox({ events, view, you, request, busy, draft, onDraft, held, onHold, onUnhold,
                          talkAsked, onSubmit }) {
  const players = view?.players || [];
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
  const over = text.length > 400;
  const set = (patch) => onDraft({ ...draft, ...patch });
  const message = () => ({ to: draft.to || null, private: !!draft.to && draft.private, text });
  const clear = () => onDraft({ ...EMPTY_DRAFT, to: draft.to, private: draft.private });
  const disabled = busy || !text || over || cannotTalk || quick;

  const say = () => {
    if (onTurn && left <= 0) {
      onSubmit({ reasoning: "", action: { type: "say", args: message() } });
    } else {
      onHold(message());
    }
    clear();
  };
  const replyNow = () => { onSubmit({ reasoning: "", say: message() }); clear(); };
  const skip = () => onSubmit({ reasoning: "" });

  let label = "Say";
  if (onTurn && left <= 0) label = "Say (uses your turn)";
  let hint = null;
  if (cannotTalk) hint = "You cannot talk while you are hiding.";
  else if (onTurn && left > 0) hint = "Say holds your message. It goes out with your action; to only talk, pick Wait.";
  else if (!request && left > 0) hint = "Say asks for your next turn; your message goes out then and your current action keeps going.";
  else if (!request && left <= 0) hint = "No free messages left: Say asks for your next turn, where you can send your message as your turn.";

  return html`<div class="card chat-box" aria-labelledby="chat-title">
    <h2 id="chat-title">${room || "Chat"}${dark ? "" : here.length ? ` · here: ${here.map((p) => displayName(p)).join(", ")}` : " · nobody else here"}</h2>
    <${Messages} events=${events} players=${players} you=${you} />
    ${quick && html`<div class="chat-strip message message-success" role="status">
      <p>${speaker ? `${who(players, speaker.from)} ${speaker.private ? "whispered to you" : "said something to you"}.` : "Someone spoke to you."}
        Type your reply below and press Reply now (it costs a free message).</p>
      <div class="actions">
        <button type="button" class="btn btn-small btn-primary" disabled=${busy || !text || over || left <= 0}
          onClick=${replyNow}>Reply now (free)</button>
        <button type="button" class="btn btn-small" disabled=${busy} onClick=${skip}>Skip</button>
      </div>
      ${left <= 0 && html`<p class="note">You have no free messages left, so you can only skip.</p>`}
    </div>`}
    ${held && html`<p class="chat-held message message-warning" role="status">
      Waiting to go out${onTurn || quick ? " with your action" : talkAsked ? " at your next turn" : ""}:
      ${held.to ? `to ${who(players, held.to)}${held.private ? " (private)" : ""}` : "to everyone"}: “${held.text}”
      <button type="button" class="btn btn-small" onClick=${onUnhold}>Cancel</button></p>`}
    <form class="chat-form" onSubmit=${(e) => { e.preventDefault(); if (!disabled) say(); }}>
      <div class="chat-row">
        <label for="chat-to">To</label>
        <select id="chat-to" value=${draft.to} disabled=${cannotTalk}
          onChange=${(e) => set({ to: e.currentTarget.value, private: e.currentTarget.value ? draft.private : false })}>
          <option value="">Everyone</option>
          ${!dark && here.map((p) => html`<option key=${p.color} value=${p.color}>${displayName(p)}</option>`)}
        </select>
        <label class="toggle"><input type="checkbox" checked=${draft.private && !!draft.to}
          disabled=${!draft.to || cannotTalk}
          onChange=${(e) => set({ private: e.currentTarget.checked })} /> Private</label>
        <span class="chat-pool">Free messages <${Dots} left=${left} pool=${pool} />
          ${next != null && html` <span class="note">+1 in ${next} tick${next === 1 ? "" : "s"}</span>`}</span>
      </div>
      ${dark && html`<p class="note">It is too dark to see who is here, so you can only talk to everyone.</p>`}
      <div class="chat-row">
        <label class="sr-only" for="chat-text">Say something</label>
        <input id="chat-text" type="text" value=${draft.text} placeholder="Say something…" autocomplete="off"
          disabled=${cannotTalk} onInput=${(e) => set({ text: e.currentTarget.value })} />
        <button type="submit" class="btn btn-primary" disabled=${disabled}>${label}</button>
      </div>
      ${over && html`<p class="field-error">That is longer than 400 characters; please shorten it.</p>`}
      ${hint && html`<p class="note">${hint}</p>`}
    </form>
  </div>`;
}
