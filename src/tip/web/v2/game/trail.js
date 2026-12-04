// Your trail: where your player has been, from the seat's own events only (nothing it did not
// see), so a person can answer "where were you?" without memorizing it. One entry per stay in a
// room: when you arrived (and left), who you saw there, and what happened (tasks, bodies, ...).
//   trail(events, you, nameOf?) -> [{room, from, to, meeting, people: [color], notes: [{kind, text}]}]
// Newest last. `to` is null for the room you are in now.

const SEEN = new Set(["seen_enter", "seen_leave", "seen_working", "seen_faking", "seen_visual_task",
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
  const note = (kind, text) => { if (cur) cur.notes.push({ kind, text }); };
  const sorted = [...(events || [])].sort((a, b) => a.seq - b.seq);
  for (const e of sorted) {
    const p = e.payload || {};
    switch (e.type) {
      case "spawned": open(p.room, e.tick); break;
      case "walked_into": open(p.room, e.tick); break;
      case "vented": case "teleported":
        if (e.actor === you || p.who === you) open(p.to || p.room, e.tick);
        break;
      case "meeting_started": open(p.room, e.tick, true); note("meeting", "Meeting"); break;
      case "meeting_ended": if (cur && cur.meeting) { cur.to = e.tick; cur = { ...cur, meeting: false, from: e.tick, to: null, people: [], notes: [] }; out.push(cur); } break;
      case "task_completed": note("task", `Finished ${String(p.task || "a task").replace(/_/g, " ")}`); break;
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
