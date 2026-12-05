// The answer form for one pending decision of the seat this browser plays.
//   <DecisionPanel request onSubmit players you busy />
// - request: the seat request from /api/seat/wait (kind, user, system, allowed_actions, error);
// - onSubmit(response): the answer object, shaped like request.response_schema;
// - players: the seat's own list of players (from /api/seat/state), for vote and address choices;
// - you: the seat's own color;
// - held: a message waiting in the chat box to go out with the action (or null);
// - doing: the action the seat is running now (or null).
// By kind:
//   name                 a name box, the naming rules from the prompt, and (when request.needs asks)
//                        a backstory box and a secret box;
//   introduce            a speech box with the counter, "Introduce myself" and "Pass";
//   final_words          a speech box with the counter (no backstory prefill), "Say it" and "Pass"; asked
//                        once after the match is over, so it can arrive after the end;
//   free_roam            one card per allowed action: its choices as dropdowns, its hint as help
//                        (not `say`: talking is the chat box's job). A message held in the chat box
//                        goes out with the action; with an action running, a button sends only it;
//   quick_reply          a short note: the reply itself is typed and sent from the chat box;
//   speak / reply / hand a speech box with a live counter against the server's speech cap,
//                        an "address" dropdown, (speak only) a raise-hand switch, and, while the
//                        seat holds proof of presence (request.can_show_proof), a tick picker
//                        from request.proof_ticks (sent as `show_proof`: the tick);
//   vote                 one button per alive player, plus skip, and one box per vote power the
//                        seat holds (request.vote_powers), sent as `vote_power`.
// A free action (option.free) shows a "free" badge: using it does not end the turn, so the same
// panel asks again for the action itself.
// Every kind has an optional "Notes to self" box, sent as `reasoning` (never shown to others). The
// notes stay in the box between turns and across a page reload (browser storage, per match and
// seat); `reasoning` goes out only when they changed since last sent (decisionHelpers.js).
// Extra props: words (the character keywords, shown as ideas on the name form), backstory (starts
// the introduction box), matchId (with `you`, the notes storage key).
// The browser checks no game rules: the server accepts or rejects the answer and says why.
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName, seatVar } from "./ShipMap.js";
import { Keywords } from "./Keywords.js";
import { roundLabel } from "../rounds.js";
import { loadNotes, notesKey, prefillFor, prepareSend, saveNotes, settle } from "../decisionHelpers.js";

const SPEECH_KINDS = new Set(["speak", "reply", "hand", "introduce", "final_words"]);
const MEETING_KINDS = new Set(["speak", "reply", "hand", "vote"]);
const TITLES = {
  name: "Choose your name",
  introduce: "Introduce yourself",
  final_words: "Say your last words",
  free_roam: "Your move",
  speak: "Your turn to speak",
  reply: "You were spoken to: your reply",
  hand: "Your raised hand is up: speak again",
  quick_reply: "Someone spoke to you",
  vote: "Cast your vote",
};

function plain(text) {
  const s = String(text ?? "").replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// The speech length asked for: the server's `speech_cap` (a request, not enforced); for an older server, the
// prompt's "at most N characters" wording.
export function speechCap(request) {
  if (Number.isFinite(request.speech_cap)) return request.speech_cap;
  const text = `${request.system || ""}\n${request.user || ""}`;
  const m = text.match(/"speech"[^\n]*?at most (\d+) characters/);
  return m ? Number(m[1]) : null;
}

// Which speech kinds get which controls (by kind, as the engine handles them, so rewording a
// prompt never takes a control away).
const ADDRESS_KINDS = new Set(["speak", "reply", "hand"]);
const HAND_KINDS = new Set(["speak"]);

// The naming rules from the prompt: the lines after "Choose it with that in mind:".
function nameRules(request) {
  const text = `${request.system || ""}\n${request.user || ""}`;
  const at = text.indexOf("Choose it with that in mind:");
  if (at < 0) return [];
  const rest = text.slice(at).split("\n").slice(1);
  const out = [];
  for (const line of rest) {
    if (!line.startsWith("- ")) break;
    out.push(line.slice(2));
  }
  return out;
}

function PlayerLabel({ color, players }) {
  const p = (players || []).find((x) => x.color === color);
  if (!p) return displayName({ color });
  return html`<span class="who"><span class="seat-swatch" style=${`background: ${seatVar(color)}`}
    aria-hidden="true"></span> ${displayName(p)}</span>`;
}

function optionText(value, players) {
  const p = (players || []).find((x) => x.color === value);
  return displayName(p || { color: value }); // `_cloaked` reads "a cloaked figure"
}

function Notes({ value, onInput, id }) {
  return html`<div class="field">
    <label for=${id}>Notes to self <span class="note">(optional, never shown to other players; it stays here between turns)</span></label>
    <textarea id=${id} rows="2" value=${value} onInput=${(e) => onInput(e.currentTarget.value)}></textarea>
  </div>`;
}

// ---- name ----
function NameForm({ request, onSubmit, busy, notes, words }) {
  const [name, setName] = useState("");
  const [backstory, setBackstory] = useState("");
  const [secret, setSecret] = useState("");
  const rules = nameRules(request);
  const needs = request.needs || [];
  const needBackstory = needs.includes("backstory");
  const needSecret = needs.includes("secret");
  const submit = (e) => {
    e.preventDefault();
    const out = { reasoning: notes, name: name.trim() };
    if (needBackstory) out.backstory = backstory.trim();
    if (needSecret) out.secret = secret.trim();
    onSubmit(out);
  };
  const hasWords = Object.keys(words || {}).length > 0;
  const ready = name.trim() && (!needBackstory || backstory.trim()) && (!needSecret || secret.trim());
  return html`<form onSubmit=${submit}>
    <p>Everyone sees this name next to your color for the whole game. Choose it with care.</p>
    ${rules.length > 0 && html`<ul class="decision-rules">${rules.map((r, i) => html`<li key=${i}>${r}</li>`)}</ul>`}
    ${hasWords && html`<div class="name-ideas">
      <${Keywords} words=${words} heading="Ideas for your character" />
      <p class="field-help">These are ideas to use or ignore. Where you come from could shape your name.</p>
    </div>`}
    <div class="field">
      <label for="decision-name">Your name</label>
      <input id="decision-name" type="text" value=${name} maxlength="40" autocomplete="off"
        onInput=${(e) => setName(e.currentTarget.value)} />
    </div>
    ${needBackstory && html`<div class="field">
      <label for="decision-backstory">Your character's backstory</label>
      <textarea id="decision-backstory" rows="6" value=${backstory} aria-describedby="decision-backstory-help"
        onInput=${(e) => setBackstory(e.currentTarget.value)}></textarea>
      <p id="decision-backstory-help" class="field-help">Who are you, why are you aboard, what do you want? Only you see this; tell others what you like. About 150 words is plenty; nothing you write is cut.</p>
    </div>`}
    ${needSecret && html`<div class="field">
      <label for="decision-secret">Your secret</label>
      <textarea id="decision-secret" rows="3" value=${secret} aria-describedby="decision-secret-help"
        onInput=${(e) => setSecret(e.currentTarget.value)}></textarea>
      <p id="decision-secret-help" class="field-help">Why your character works against the crew. Only you see this.</p>
    </div>`}
    <div class="actions">
      <button type="submit" class="btn btn-primary" disabled=${busy || !ready}>Use this name</button>
    </div>
  </form>`;
}

// ---- free roam ----
function argDefault(prop) {
  if (prop && prop.default !== undefined && prop.default !== null) return String(prop.default);
  return "";
}

function ArgField({ id, name, prop, choices, value, onInput, players, required }) {
  const label = html`<label for=${id}>${plain(prop?.title || name)}${required ? "" : html` <span class="note">(optional)</span>`}</label>`;
  const options = choices || prop?.enum;
  if (options) {
    return html`<div class="field">${label}
      <select id=${id} value=${value} onChange=${(e) => onInput(e.currentTarget.value)}>
        <option value="">Choose…</option>
        ${options.map((v) => html`<option key=${v} value=${v}>${optionText(v, players)}</option>`)}
      </select></div>`;
  }
  if (prop?.type === "integer" || prop?.type === "number") {
    return html`<div class="field">${label}
      <input id=${id} type="number" min=${prop.minimum ?? ""} step=${prop.type === "integer" ? 1 : "any"}
        value=${value} onInput=${(e) => onInput(e.currentTarget.value)} /></div>`;
  }
  if (name === "text") {
    return html`<div class="field">${label}
      <textarea id=${id} rows="2" value=${value} onInput=${(e) => onInput(e.currentTarget.value)}></textarea></div>`;
  }
  return html`<div class="field">${label}
    <input id=${id} type="text" value=${value} onInput=${(e) => onInput(e.currentTarget.value)} /></div>`;
}

function buildArgs(option, values) {
  const props = option.args_schema?.properties || {};
  const args = {};
  for (const [name, prop] of Object.entries(props)) {
    const raw = values[name] ?? "";
    if (raw === "") continue; // left out: the server uses the default or says what is missing
    args[name] = prop.type === "integer" || prop.type === "number" ? Number(raw) : raw;
  }
  return args;
}

function ActionCard({ option, onSubmit, busy, notes, players, index }) {
  const props = option.args_schema?.properties || {};
  const required = new Set(option.args_schema?.required || []);
  const [values, setValues] = useState(() => Object.fromEntries(Object.entries(props).map(
    ([name, prop]) => {
      const only = option.choices?.[name];
      return [name, only && only.length === 1 ? only[0] : argDefault(prop)];
    })));
  const missing = [...required].some((n) => !String(values[n] ?? "").trim());
  const submit = (e) => {
    e.preventDefault();
    onSubmit({ reasoning: notes, action: { type: option.type, args: buildArgs(option, values) } });
  };
  const fields = Object.entries(props);
  return html`<form class="action-card" onSubmit=${submit}>
    <div class="action-head">
      <strong>${plain(option.type)}</strong>
      ${option.free && html`<span class="badge badge-success" title="Does not use your turn">free</span>`}
      ${fields.length === 0 && html`<button type="submit" class="btn btn-small btn-primary" disabled=${busy}>Do this</button>`}
    </div>
    ${option.hint && html`<p class="field-help">${option.hint}</p>`}
    ${fields.length > 0 && html`<div>
      ${fields.map(([name, prop]) => html`<${ArgField} key=${name} id=${`act-${index}-${name}`}
        name=${name} prop=${prop} choices=${option.choices?.[name]} value=${values[name] ?? ""}
        players=${players} required=${required.has(name)}
        onInput=${(v) => setValues({ ...values, [name]: v })} />`)}
      <button type="submit" class="btn btn-small btn-primary" disabled=${busy || missing}>Do this</button>
    </div>`}
  </form>`;
}

function FreeRoamForm({ request, onSubmit, busy, notes, players, held, doing }) {
  const options = (request.allowed_actions || []).filter((o) => o.type !== "say");
  if (!options.length) return html`<p class="note">No moves are open to you right now.</p>`;
  return html`<div class="action-list">
    ${held && html`<p class="note">Your message goes out with the action you pick.</p>`}
    ${held && doing && html`<button type="button" class="btn btn-small" disabled=${busy}
      onClick=${() => onSubmit({ reasoning: notes })}>Send only my message and keep doing: ${plain(doing)}</button>`}
    ${options.map((o, i) => html`<${ActionCard} key=${o.type} option=${o} index=${i} onSubmit=${onSubmit}
      busy=${busy} notes=${notes} players=${players} />`)}
  </div>`;
}

// ---- quick reply ----
function QuickReplyNote() {
  return html`<p>Someone spoke to you directly. You may answer right now, once, for one free
    message: type it in the chat box and press “Reply now”, or press “Skip” there.</p>`;
}

// ---- speak / reply / hand ----
function SpeechForm({ request, onSubmit, busy, notes, players, you, backstory }) {
  const [speech, setSpeech] = useState("");
  const [started, setStarted] = useState("");
  const done = useRef(false); // this request was prefilled already
  const touched = useRef(false); // the player typed
  const cap = speechCap(request);
  // An introduction starts from the backstory, cut to the speech cap, once per request and only while
  // the box is untouched. The backstory can arrive after the request does, so this runs again then.
  useEffect(() => {
    if (request.kind !== "introduce") return;
    const text = prefillFor({ done: done.current, touched: touched.current, speech, backstory, cap });
    if (!text) return;
    done.current = true;
    setSpeech(text);
    setStarted(text);
  }, [backstory, cap, request.kind]);
  const [address, setAddress] = useState("");
  const [hand, setHand] = useState(false);
  const [proof, setProof] = useState("");  // a logged tick to prove, or "" for none
  const withAddress = ADDRESS_KINDS.has(request.kind);
  const withHand = HAND_KINDS.has(request.kind);
  const introducing = request.kind === "introduce";
  const finalWords = request.kind === "final_words";
  const [want, setWant] = useState(false);  // final words: ask every AI player to reply
  const withProof = !introducing && request.can_show_proof === true;
  const others = (players || []).filter((p) => p.color !== you && p.alive !== false);
  const over = cap != null && speech.length > cap;
  const send = (text) => {
    const out = { reasoning: notes, speech: text };
    if (withAddress && address && text) out.address = address;
    if (withHand && hand) out.raise_hand = {};
    if (withProof && proof !== "") out.show_proof = Number(proof);
    if (finalWords && want && text) out.want_replies = true;
    onSubmit(out);
  };
  const submit = (e) => { e.preventDefault(); send(speech.trim()); };
  return html`<form onSubmit=${submit}>
    <div class="field">
      <label for="decision-speech">What you say to everyone</label>
      <textarea id="decision-speech" rows="4" value=${speech} aria-describedby="decision-count"
        onInput=${(e) => { touched.current = true; setSpeech(e.currentTarget.value); }}></textarea>
      <p id="decision-count" class=${"field-help" + (over ? " field-error" : "")} aria-live="polite">
        ${speech.length}${cap != null ? ` of ${cap}` : ""} characters${over ? " — longer than asked; please keep it short" : ""}
      </p>
      ${started && html`<p class="field-help">Started from your backstory. Edit it freely, or clear it.</p>`}
    </div>
    ${withAddress && html`<div class="field">
      <label for="decision-address">Speak to one player <span class="note">(optional; they get to reply next)</span></label>
      <select id="decision-address" value=${address} onChange=${(e) => setAddress(e.currentTarget.value)}>
        <option value="">Nobody in particular</option>
        ${others.map((p) => html`<option key=${p.color} value=${p.color}>${displayName(p)}</option>`)}
      </select>
    </div>`}
    ${withHand && html`<div class="field">
      <label class="toggle"><input type="checkbox" checked=${hand}
        onChange=${(e) => setHand(e.currentTarget.checked)} /> Raise my hand to speak again later</label>
    </div>`}
    ${finalWords && html`<div class="field">
      <label class="toggle"><input type="checkbox" checked=${want}
        onChange=${(e) => setWant(e.currentTarget.checked)} /> Ask everyone to reply <span class="note">(each AI player answers, then you can write again)</span></label>
    </div>`}
    ${withProof && html`<div class="field">
      <label for="decision-proof">Prove where I was <span class="note">(proof of presence: the game shows everyone your room and who was with you at that tick; once)</span></label>
      <select id="decision-proof" value=${proof} onChange=${(e) => setProof(e.currentTarget.value)}>
        <option value="">Not now (keep the power)</option>
        ${(request.proof_ticks || []).map(([t, room]) => html`<option key=${t} value=${String(t)}>tick ${t} (${room})</option>`)}
      </select>
    </div>`}
    <div class="actions">
      <button type="submit" class="btn btn-primary" disabled=${busy || !speech.trim()}>${introducing ? "Introduce myself" : "Say it"}</button>
      <button type="button" class="btn" disabled=${busy} onClick=${() => send("")}>${request.reason === "final_more" ? "I'm done" : introducing || finalWords ? "Pass" : "Pass (say nothing)"}</button>
    </div>
  </form>`;
}

// ---- vote ----
function VoteForm({ request, onSubmit, busy, notes, players, you }) {
  const alive = (players || []).filter((p) => p.alive !== false);
  const held = request.vote_powers || [];
  const [used, setUsed] = useState("");
  const cast = (vote) => {
    const out = { reasoning: notes, vote };
    if (used) out.vote_power = used;
    onSubmit(out);
  };
  return html`<div>
    <p>Vote for the player you want thrown off the ship, or skip.</p>
    ${held.length > 0 && html`<div class="field vote-powers">
      ${held.map((p) => html`<label key=${p} class="toggle"><input type="checkbox" checked=${used === p}
        onChange=${(e) => setUsed(e.currentTarget.checked ? p : "")} /> Use my ${String(p).replace(/_/g, " ")} with this vote
        <span class="note">(one time only)</span></label>`)}
    </div>`}
    <div class="vote-grid">
      ${alive.map((p) => html`<button key=${p.color} type="button" class="btn" disabled=${busy}
          onClick=${() => cast(p.color)}>
        <${PlayerLabel} color=${p.color} players=${players} />${p.color === you ? " (you)" : ""}
      </button>`)}
      <button type="button" class="btn" disabled=${busy}
        onClick=${() => cast("skip")}>Skip (vote for nobody)</button>
    </div>
  </div>`;
}

function browserStorage() {
  try { return window.localStorage; } catch { return null; }
}

export function DecisionPanel({ request, onSubmit, players, you, busy, held = null, doing = null,
                               words = null, backstory = "", matchId = "" }) {
  const key = notesKey(matchId, you);
  // The notes state {text, sent, tried} lives in a ref and in browser storage (when there is one).
  const store = useRef(null);
  if (store.current === null || store.current.key !== key) store.current = { key, state: loadNotes(browserStorage(), key) };
  const [notes, setNotesText] = useState(store.current.state.text);
  const setNotes = (text) => {
    store.current.state = { ...store.current.state, text };
    saveNotes(browserStorage(), key, store.current.state);
    setNotesText(text);
  };
  useEffect(() => { setNotesText(store.current.state.text); }, [key]); // another match or seat
  // A retry (attempt 2) is a new request; keep what the user typed so they can fix it.
  const turn = `${request.kind}-${(request.request_id ?? 0) - ((request.attempt || 1) - 1)}`;
  const retry = (request.attempt || 1) > 1 || !!request.error;
  // A new turn: what the last accepted answer carried now counts as sent. Not on a retry, so a
  // rejected answer's notes go out again.
  useEffect(() => {
    store.current.state = settle(store.current.state, retry, turn);
    saveNotes(browserStorage(), key, store.current.state);
  }, [turn]);
  // The notes go out only when they changed since last sent.
  const send = (out) => {
    const r = prepareSend(store.current.state, turn);
    store.current.state = r.state;
    saveNotes(browserStorage(), key, r.state);
    onSubmit({ ...out, reasoning: r.reasoning });
  };
  const props = { request, onSubmit: send, busy, notes, players, you, held, doing, words, backstory };
  let form;
  if (request.kind === "name") form = html`<${NameForm} ...${props} />`;
  else if (request.kind === "free_roam") form = html`<${FreeRoamForm} ...${props} />`;
  else if (request.kind === "quick_reply") form = html`<${QuickReplyNote} />`;
  else if (SPEECH_KINDS.has(request.kind)) form = html`<${SpeechForm} ...${props} />`;
  else if (request.kind === "vote") form = html`<${VoteForm} ...${props} />`;
  else form = html`<p class="message message-error">This kind of decision (${request.kind}) cannot be answered here.</p>`;
  return html`<section class="card decision-panel" aria-labelledby="decision-title">
    <h2 id="decision-title">${TITLES[request.kind] || "Your decision"}</h2>
    ${MEETING_KINDS.has(request.kind) && request.meeting && html`<p class="note decision-round">${roundLabel(request.meeting)}</p>`}
    ${request.error && html`<p class="message message-error" role="alert">Your last answer could not be used: ${request.error}. Please change it and try again.</p>`}
    <${Notes} id="decision-notes" value=${notes} onInput=${setNotes} />
    <div key=${turn}>${form}</div>
    <details class="group decision-prompt">
      <summary>Everything the game told you for this turn</summary>
      <div class="pre-line">${request.user}</div>
    </details>
  </section>`;
}
