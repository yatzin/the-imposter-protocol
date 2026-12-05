// The meeting stage: the seat's speech and vote decisions, shown over the map while a meeting
// runs. The same answers as the classic decision panel (components/DecisionPanel.js):
//   speak / reply / hand   a speech with a live counter against the server's speech cap, an
//                          "address one player" choice, (speak only) a raised hand, and, while the
//                          seat holds an unshown verified record, "show my record";
//   introduce / final_words a speech (introduce starts from the backstory) and Pass;
//   vote                   one card per alive player, plus skip, and the seat's vote powers.
//   <SpeechForm request onSubmit busy players you backstory />   <VoteForm ... />
//   <MeetingHeader view players />
import { html, useEffect, useRef, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { speechCap } from "../../components/DecisionPanel.js";
import { roundLabel } from "../../rounds.js";
import { prefillFor } from "../../decisionHelpers.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";
import { Btn, plain } from "../ui/kit.js";

const ADDRESS_KINDS = new Set(["speak", "reply", "hand"]);
const HAND_KINDS = new Set(["speak"]);

export const STAGE_TITLES = {
  speak: "Your turn to speak", reply: "You were addressed — reply", hand: "Your raised hand is up",
  vote: "Cast your vote", introduce: "Introduce yourself", final_words: "Your last words",
};

export function MeetingHeader({ meeting, players }) {
  if (!meeting) return null;
  const names = Object.fromEntries((players || []).map((p) => [p.color, p]));
  const speaker = meeting.speaking ? names[meeting.speaking] || { color: meeting.speaking } : null;
  return html`<div class="ip-meeting-head">
    <span class="ip-meeting-badge"><${Icon} name=${meeting.phase === "voting" ? "ballot" : "megaphone"} size=${15} />${meeting.phase === "voting" ? "Voting in progress" : "Meeting"}</span>
    ${meeting.phase !== "voting" && html`<span class="ip-meeting-round">${roundLabel(meeting)}</span>`}
    ${speaker && meeting.phase !== "voting" && html`<span class="ip-meeting-speaker">
      <${Avatar} color=${speaker.color} size=${20} pulse=${true} />Speaking: ${displayName(speaker)}</span>`}
  </div>`;
}

export function SpeechForm({ request, onSubmit, busy, players, you, backstory }) {
  const [speech, setSpeech] = useState("");
  const [started, setStarted] = useState("");
  const done = useRef(false);
  const touched = useRef(false);
  const cap = speechCap(request);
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
  const [proof, setProof] = useState("");  // a tick to prove, "" = keep the power
  const [announce, setAnnounce] = useState("");
  const [replies, setReplies] = useState(false);  // final words: ask every AI player to reply
  const inMeeting = ["speak", "hand", "reply"].includes(request.kind);
  const withAddress = ADDRESS_KINDS.has(request.kind);
  const withHand = HAND_KINDS.has(request.kind);
  const introducing = request.kind === "introduce";
  const finalWords = request.kind === "final_words";
  const proofTicks = Array.isArray(request.proof_ticks) ? [...request.proof_ticks].reverse() : [];  // newest first
  const withProof = inMeeting && proofTicks.length > 0;
  const others = (players || []).filter((p) => p.color !== you && p.alive !== false);
  const over = cap != null && speech.length > cap;
  const send = (text) => {
    const out = { speech: text };
    if (withAddress && address && text) out.address = address;
    if (withHand && hand) out.raise_hand = {};
    if (withProof && proof !== "") out.show_proof = Number(proof);
    if (inMeeting && announce.trim()) out.announce = announce.trim();
    if (finalWords && replies && text) out.want_replies = true;
    onSubmit(out);
  };
  const skip = () => onSubmit({ speech: "", skip_meeting: true, ...(announce.trim() ? { announce: announce.trim() } : {}) });
  const pct = cap ? Math.min(100, (speech.length / cap) * 100) : 0;
  return html`<form class="ip-speech" onSubmit=${(e) => { e.preventDefault(); send(speech.trim()); }}>
    <label class="visually-hidden" for="ip-speech">What you say to everyone</label>
    <textarea id="ip-speech" rows="4" value=${speech} placeholder="What you say to everyone…" aria-describedby="ip-speech-count"
      onInput=${(e) => { touched.current = true; setSpeech(e.currentTarget.value); }}></textarea>
    <div class="ip-speech-meter"><span style=${`width: ${pct}%`} class=${over ? "is-over" : ""}></span></div>
    <p id="ip-speech-count" class=${"ip-hint" + (over ? " is-error" : "")} aria-live="polite">
      ${speech.length}${cap != null ? ` of ${cap}` : ""} characters${over ? " — longer than asked; please keep it short" : ""}
      ${started && " · started from your backstory; edit freely"}</p>
    ${withAddress && others.length > 0 && html`<div class="ip-field"><span class="ip-field-label">Speak to one player <span class="ip-dim">(optional; they reply next)</span></span>
      <div class="ip-choice-row">
        <button type="button" class=${"ip-choice" + (!address ? " is-on" : "")} onClick=${() => setAddress("")}>Nobody in particular</button>
        ${others.map((p) => html`<button key=${p.color} type="button" class=${"ip-choice ip-choice--player" + (address === p.color ? " is-on" : "")}
          style=${`--av: ${seatColor(p.color)}`} onClick=${() => setAddress(p.color)}><${Avatar} color=${p.color} size=${20} />${displayName(p)}</button>`)}
      </div></div>`}
    <div class="ip-speech-opts">
      ${withHand && html`<label class="ip-check"><input type="checkbox" checked=${hand} onChange=${(e) => setHand(e.currentTarget.checked)} />
        <${Icon} name="hand" size=${15} />Raise my hand to speak again later</label>`}
      ${withProof && html`<label class="ip-check ip-proof"><${Icon} name="shieldCheck" size=${15} />Prove where I was
        <select value=${proof} onChange=${(e) => setProof(e.currentTarget.value)} aria-describedby="ip-proof-help">
          <option value="">Not now (keep the power)</option>
          ${proofTicks.map(([t, room]) => html`<option key=${t} value=${String(t)}>Tick ${t} · ${room}</option>`)}
        </select></label>
        <p id="ip-proof-help" class="ip-hint">${proof === ""
          ? "Once only. Everyone sees where you were at the end of that tick and who was with you, verified by the ship."
          : `Everyone will see the ship's log for tick ${proof}: your room and everyone in it, hiding players included. This uses the power.`}</p>`}
    </div>
    ${finalWords && html`<div class="ip-speech-opts"><label class="ip-check"><input type="checkbox" checked=${replies} onChange=${(e) => setReplies(e.currentTarget.checked)} />
      <${Icon} name="say" size=${15} />Ask everyone to reply <span class="ip-dim">(each AI player answers, then you can write again)</span></label></div>`}
    ${inMeeting && html`<${MeetingPowers} request=${request} busy=${busy} announce=${announce} setAnnounce=${setAnnounce} onSkip=${skip} />`}
    <div class="ip-stage-actions">
      <${Btn} type="submit" variant="primary" icon="megaphone" disabled=${busy || !speech.trim()}>${introducing ? "Introduce myself" : "Say it"}</${Btn}>
      <${Btn} variant="quiet" disabled=${busy} onClick=${() => send("")}>${finalWords && request.reason === "final_more" ? "I'm done" : introducing || finalWords ? "Pass" : "Pass (say nothing)"}</${Btn}>
    </div>
  </form>`;
}

// Powers that ride on any meeting answer (request.meeting_powers): an anonymous announcement sent
// with this answer, and sitting the meeting out (nobody is told; the rest of the answer is ignored).
function MeetingPowers({ request, busy, announce, setAnnounce, onSkip }) {
  const held = request.meeting_powers || [];
  const [sure, setSure] = useState(false);
  if (!held.length) return null;
  return html`<div class="ip-meeting-powers">
    ${held.includes("anonymous_announcement") && html`<label class="ip-field">
      <span class="ip-field-label"><${Icon} name="megaphone" size=${14} /> Anonymous announcement <span class="ip-dim">(optional; sent with this answer, signed by nobody; uses one)</span></span>
      <input type="text" maxlength="300" value=${announce} placeholder="A message to everyone, from nobody…"
        onInput=${(e) => setAnnounce(e.currentTarget.value)} /></label>`}
    ${held.includes("skip_meeting") && html`<div class="ip-skipmeeting">
      ${sure
        ? html`<span>Sit out the rest of this meeting? Nobody is told; you cannot speak or vote, and nobody can vote you out.</span>
            <${Btn} size="sm" variant="danger" disabled=${busy} onClick=${onSkip}>Yes, sit it out</${Btn}>
            <${Btn} size="sm" variant="quiet" onClick=${() => setSure(false)}>Cancel</${Btn}>`
        : html`<${Btn} size="sm" icon="skip" disabled=${busy} onClick=${() => setSure(true)}>Sit this meeting out <span class="ip-dim">(once)</span></${Btn}>`}
    </div>`}
  </div>`;
}

export function VoteForm({ request, onSubmit, busy, players, you }) {
  const alive = (players || []).filter((p) => p.alive !== false);
  const held = request.vote_powers || [];
  const [used, setUsed] = useState("");
  const [choice, setChoice] = useState(null);
  const [announce, setAnnounce] = useState("");
  const cast = () => {
    if (!choice) return;
    const out = { vote: choice };
    if (used) out.vote_power = used;
    if (announce.trim()) out.announce = announce.trim();
    onSubmit(out);
  };
  const skip = () => onSubmit({ vote: "skip", skip_meeting: true, ...(announce.trim() ? { announce: announce.trim() } : {}) });
  return html`<div class="ip-vote">
    <p class="ip-hint">Pick the player you want thrown off the station, or skip. Then confirm.</p>
    <div class="ip-vote-grid" role="radiogroup" aria-label="Your vote">
      ${alive.map((p) => html`<button key=${p.color} type="button" role="radio" aria-checked=${choice === p.color ? "true" : "false"}
          class=${"ip-vote-card" + (choice === p.color ? " is-on" : "")} disabled=${busy} style=${`--av: ${seatColor(p.color)}`}
          onClick=${() => setChoice(p.color)}>
        <${Avatar} color=${p.color} size=${44} />
        <span class="ip-vote-name">${p.name && p.name !== p.color ? p.name : plain(p.color)}</span>
        ${(p.color === you || (p.name && p.name !== p.color)) && html`<span class="ip-vote-sub">${p.color === you ? "you" : plain(p.color)}</span>`}
      </button>`)}
      <button type="button" role="radio" aria-checked=${choice === "skip" ? "true" : "false"} disabled=${busy}
        class=${"ip-vote-card ip-vote-card--skip" + (choice === "skip" ? " is-on" : "")} onClick=${() => setChoice("skip")}>
        <span class="ip-vote-skip"><${Icon} name="skip" size=${30} /></span>
        <span class="ip-vote-name">Skip</span><span class="ip-vote-sub">vote for nobody</span>
      </button>
    </div>
    ${held.length > 0 && html`<div class="ip-speech-opts">${held.map((p) => html`<label key=${p} class="ip-check">
      <input type="checkbox" checked=${used === p} onChange=${(e) => setUsed(e.currentTarget.checked ? p : "")} />
      <${Icon} name="power" size=${14} />Use my ${String(p).replace(/_/g, " ")} with this vote <span class="ip-dim">(one time only)</span></label>`)}</div>`}
    <${MeetingPowers} request=${request} busy=${busy} announce=${announce} setAnnounce=${setAnnounce} onSkip=${skip} />
    <div class="ip-stage-actions">
      <${Btn} variant="primary" icon="ballot" disabled=${busy || !choice} onClick=${cast}>
        ${choice === "skip" ? "Confirm: skip" : choice ? `Confirm vote: ${displayName((players || []).find((p) => p.color === choice) || { color: choice })}` : "Choose a player"}</${Btn}>
    </div>
  </div>`;
}
