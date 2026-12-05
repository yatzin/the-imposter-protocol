// Your trail: where your player has been, from the seat's own events only (nothing it did not
// see), so a person can answer "where were you?" without memorizing it. One entry per stay in a
// room: when you arrived (and left), who you saw there, and what happened (tasks, bodies, ...).
//   trail(events, you, nameOf?) -> [{room, from, to, meeting, people: [color], notes: [{kind, text, who?}]}]
// Newest last. `to` is null for the room you are in now. Note kinds: task (you finished one), work
// (you worked on a task), seen_work / seen_fake / seen_visual (someone else's work, as you saw
// it), body, inspect, danger, meeting (with what started it).

const SEEN = new Set(["seen_enter", "seen_leave",
                      "seen_talking", "seen_hide", "seen_getting_up", "seen_dragging", "seen_vent_enter",
                      "seen_vent_exit", "passed_in_corridor"]);

export function trail(events, you, nameOf = (c) => c) {
  const out = [];
  let cur = null;
  const open = (room, tick, meeting = false) => {
    if (cur && cur.room === room && !meeting && !cur.meeting) return;
    if (cur) cur.to = tick;
    cur = { room, from: tick, to: null, meeting, people: [], notes: [] };
    out.push(cur);
  };
  const saw = (who) => {
    if (cur && typeof who === "string" && who && who !== you && !who.startsWith("_") && !cur.people.includes(who)) cur.people.push(who);
  };
  const note = (kind, text, who) => { if (cur) cur.notes.push(who ? { kind, text, who } : { kind, text }); };
  // once per stay: the same sighting repeats every tick while it lasts
  const noteOnce = (kind, text, who) => {
    if (cur && !cur.notes.some((n) => n.kind === kind && n.text === text)) note(kind, text, who);
  };
  const words = (v, fallback) => String(v || fallback).replace(/_/g, " ");
  const sorted = [...(events || [])].sort((a, b) => a.seq - b.seq);
  for (const e of sorted) {
    const p = e.payload || {};
    switch (e.type) {
      case "spawned": open(p.room, e.tick); break;
      case "walked_into": open(p.room, e.tick); break;
      case "vented": case "teleported":
        if (e.actor === you || p.who === you) open(p.to || p.room, e.tick);
        break;
      case "meeting_started":
        open(p.room, e.tick, true);
        note("meeting", p.body ? `Meeting: ${nameOf(p.caller)} reported ${nameOf(p.body)}'s body`
          : p.caller ? `Emergency meeting called by ${nameOf(p.caller)}` : "Meeting");
        break;
      case "meeting_ended": if (cur && cur.meeting) { cur.to = e.tick; cur = { ...cur, meeting: false, from: e.tick, to: null, people: [], notes: [] }; out.push(cur); } break;
      case "task_completed": note("task", `Finished ${words(p.task, "a task")}`); break;
      case "task_progress":
        if (e.actor === you && !p.fake) noteOnce("work", `Worked on ${words(p.task, "a task")}`);
        break;
      case "seen_working": saw(p.who); noteOnce("seen_work", `Saw ${nameOf(p.who)} working`, p.who); break;
      case "seen_faking": saw(p.who); noteOnce("seen_fake", `Saw ${nameOf(p.who)}'s work look fake`, p.who); break;
      case "seen_visual_task": saw(p.who); noteOnce("seen_visual", `Saw ${nameOf(p.who)} do the visual task ${words(p.task, "")}`.trim(), p.who); break;
      case "saw_body": note("body", `Found ${nameOf(p.victim)}'s body`); break;
      case "inspection_result":
        note("inspect", p.alive ? `Examined ${nameOf(p.victim)}: still breathing` : `Examined ${nameOf(p.victim)}: died between tick ${p.death_window?.[0]} and ${p.death_window?.[1]}${p.moved ? ", body moved" : ""}`);
        break;
      case "shield_blocked": note("danger", `${nameOf(p.attacker)} tried to kill you (shield)`); saw(p.attacker); break;
      case "witnessed_kill": note("danger", `Saw ${nameOf(p.killer)} kill ${nameOf(p.victim)}`); saw(p.killer); break;
      case "said":
        if (p.from && p.from !== you) saw(p.from);
        break;
      default:
        if (SEEN.has(e.type)) saw(p.who);
    }
  }
  return out;
}

// The trail as one plain paragraph to paste into a meeting: rough times (the words the AI players
// remember things by), rooms, who you saw, and the notes picked in `include` (kinds above).
//   trailText(stays, when, nameOf, {include: Set, since: tick|null}) -> string
export function trailText(stays, when, nameOf, { include = new Set(), since = null } = {}) {
  // a stay that lasted no time (walked in as a meeting was called) is left out
  const picked = stays.filter((s) => s.room && (s.meeting || s.to == null || s.to > s.from)
    && (since == null || (s.to == null ? Infinity : s.to) >= since));
  const parts = picked.map((s) => {
    const at = s.meeting ? when(s.from, "meeting") : spanWhen(s, when);
    let line = s.meeting ? `${at}, the meeting in ${s.room}` : `${at}: ${s.room}`;
    if (!s.meeting && s.people.length) line += `, with ${list(s.people.map(nameOf))}`;
    if (!s.meeting && !s.people.length) line += ", alone";
    const notes = s.notes.filter((n) => include.has(n.kind) || (s.meeting && n.kind === "meeting"));
    if (notes.length) line += ` (${notes.map((n) => lower(n.text)).join("; ")})`;
    return line;
  });
  return parts.length ? `My route, from what I saw myself: ${parts.join(". Then ")}.` : "";
}

// "a while after the first meeting" for a stay, or "from X until Y" when it spans two bands
export function spanWhen(s, when) {
  const a = when(s.from, "free_roam");
  if (s.to == null) return `${a}, until now`;
  const b = when(Math.max(s.from, s.to - 1), "free_roam");
  return a === b ? a : `from ${a} until ${b}`;
}

const lower = (t) => t.charAt(0).toLowerCase() + t.slice(1);
const list = (xs) => xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
