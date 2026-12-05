// "Your trail" in the dossier: where you have been, newest first, from your own events only
// (game/trail.js). Rooms open on the map; who you saw there shows as small avatars. Times are
// rough ("a while after the first meeting"), the same words the AI players remember things by,
// with the exact ticks in small print. "Copy for meeting" puts the route on the clipboard as one
// plain paragraph, with the notes you pick (work you saw, fake work you saw, your own work).
//   <Trail events view you onRoom />
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { spanWhen, trail, trailText } from "../game/trail.js";
import { roughTime } from "../game/when.js";
import { Avatar } from "../ui/Avatar.js";
import { Icon } from "../ui/icons.js";

const NOTE_ICON = { task: "task", work: "task", seen_work: "eye", seen_fake: "alert", seen_visual: "shieldCheck",
                    body: "body", inspect: "inspect", danger: "alert", meeting: "megaphone" };
// what the copied paragraph may include (always: rooms, rough times, who you saw, meetings)
const PICKS = [["seen_work", "Work I saw"], ["seen_fake", "Fake work I saw"], ["seen_visual", "Visual tasks I saw"],
               ["work", "My own work"], ["task", "Tasks I finished"], ["body", "Bodies and kills"]];
const PICK_KINDS = { body: ["body", "danger", "inspect"] };
const ORD = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"];

function ticks(s) {
  if (s.to == null) return `since tick ${s.from}`;
  return s.to > s.from + 1 ? `ticks ${s.from}–${s.to - 1}` : `tick ${s.from}`;
}

export function Trail({ events, view, you, onRoom }) {
  const [open, setOpen] = useState(true);
  const [copyOpen, setCopyOpen] = useState(false);
  const [picks, setPicks] = useState(() => new Set(["seen_work", "seen_fake", "seen_visual", "work", "body"]));
  const [range, setRange] = useState(null);  // a meeting's start tick, "all", or null = the latest meeting
  const [copied, setCopied] = useState("");
  const players = view?.players || [];
  const person = (c) => players.find((p) => p.color === c) || { color: c };
  const name = (c) => displayName(person(c));
  const when = roughTime(events);
  const all = trail(events, you, name).filter((s) => s.room);
  if (!all.length) return null;
  const stays = [...all].reverse();

  // where the copied route starts: the start of the game, or one of the meetings (default: the
  // latest meeting that has ended, so it covers the route since then)
  const meetings = all.filter((s) => s.meeting);
  const done = meetings.filter((s) => s.to != null);
  const start = range === "all" ? null : range != null ? range : done.length ? done[done.length - 1].from : null;
  const include = new Set([...picks].flatMap((k) => PICK_KINDS[k] || [k]));
  const from = start == null ? 0 : all.findIndex((s) => s.meeting && s.from === start);
  const text = trailText(all.slice(Math.max(0, from)), when, name, { include });
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied("Copied. Paste it into your message."); }
    catch { setCopied("Could not copy here: select the text below and copy it."); }
  };
  const toggle = (k) => { const next = new Set(picks); next.has(k) ? next.delete(k) : next.add(k); setPicks(next); setCopied(""); };

  return html`<div class="ip-trail">
    <button type="button" class="ip-disclose" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>
      <${Icon} name="route" size=${15} />Your trail<span class="ip-dim">what you saw, for meetings</span>
      <${Icon} name=${open ? "chevronUp" : "chevronDown"} size=${14} />
    </button>
    ${open && html`<div class="ip-trail-copy">
      <button type="button" class="ip-linkish" aria-expanded=${copyOpen ? "true" : "false"} onClick=${() => setCopyOpen(!copyOpen)}>
        <${Icon} name="say" size=${13} />Copy for meeting</button>
      ${copyOpen && html`<div class="ip-trail-copybox">
        <label class="ip-check">Starting from
          <select value=${start == null ? "all" : String(start)} onChange=${(e) => { const v = e.currentTarget.value; setRange(v === "all" ? "all" : Number(v)); setCopied(""); }}>
            <option value="all">the start of the game</option>
            ${meetings.map((m, i) => html`<option key=${m.from} value=${String(m.from)}>the ${ORD[i] || `#${i + 1}`} meeting (tick ${m.from})</option>`)}
          </select></label>
        <div class="ip-trail-picks">
          ${PICKS.map(([k, label]) => html`<label key=${k} class="ip-check"><input type="checkbox" checked=${picks.has(k)} onChange=${() => toggle(k)} />${label}</label>`)}
        </div>
        <p class="ip-trail-preview">${text || "Nothing to say yet."}</p>
        <div class="ip-choice-row"><button type="button" class="ip-choice is-on" disabled=${!text} onClick=${copy}>Copy</button>
          <span class="ip-dim" aria-live="polite">${copied}</span></div>
      </div>`}
    </div>`}
    ${open && html`<ol class="ip-trail-list" aria-label="Where you have been, newest first">
      ${stays.map((s, i) => html`<li key=${i} class=${"ip-trail-stay" + (s.to == null ? " is-now" : "") + (s.meeting ? " is-meeting" : "")}>
        <div class="ip-trail-head">
          <button type="button" class="ip-linkish" onClick=${() => onRoom(s.room)}>${s.room}</button>
          <span class="ip-trail-when" title=${ticks(s)}>${s.meeting ? when(s.from, "meeting") : spanWhen(s, when)}
            <span class="ip-trail-ticks">${ticks(s)}</span></span>
        </div>
        ${s.people.length > 0 && html`<div class="ip-trail-people">saw ${s.people.map((c) => html`<span key=${c} class="ip-who"><${Avatar} color=${c} size=${15} />${name(c)}</span>`)}</div>`}
        ${s.notes.map((n, j) => html`<div key=${j} class=${`ip-trail-note ip-trail-note--${n.kind}`}>
          <${Icon} name=${NOTE_ICON[n.kind] || "info"} size=${12} />${n.text}</div>`)}
      </li>`)}
    </ol>`}
  </div>`;
}
