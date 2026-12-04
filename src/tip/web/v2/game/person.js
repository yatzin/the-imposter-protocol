// Everything this seat knows about one other player, from the seat's own events only (never more
// than it saw or heard): what they said (to you, to the room, in meetings), when and where you saw
// them, where they came from and went, what you saw them do, how they voted.
//   personStatus(player, events) -> {kind: "alive" | "dead" | "ejected", role?}
//   personHistory(events, you, target, nameOf) -> [{seq, tick, phase, kind, text, room}] oldest first
//   kind: "talk" | "seen" | "danger" | "vote"

export function personStatus(player, events) {
  const ej = [...(events || [])].reverse().find((e) => e.type === "ejected" && e.payload?.who === player.color);
  if (ej) return { kind: "ejected", role: ej.payload.role || null };
  if (player.alive === false) return { kind: "dead" };
  return { kind: "alive" };
}

const q = (t) => `“${t}”`;
const words = (s) => String(s || "").replace(/_/g, " ");

export function personHistory(events, you, target, nameOf = (c) => c) {
  const out = [];
  let room = null;  // where you were, for "where you saw them"
  const add = (e, kind, text, where = room) => out.push({ seq: e.seq, tick: e.tick, phase: e.phase, kind, text, room: where });
  for (const e of [...(events || [])].sort((a, b) => a.seq - b.seq)) {
    const p = e.payload || {};
    switch (e.type) {
      case "spawned":
        room = p.room;
        if ((p.agents || []).includes(target)) add(e, "seen", "with you at the start");
        break;
      case "walked_into": room = p.room; break;
      case "meeting_started":
        room = p.room;
        if (p.caller === target) add(e, "vote", `called a meeting${p.reason === "report" ? " (reported a body)" : p.reason === "emergency" ? " (emergency button)" : ""}`);
        break;
      case "said": case "private_message": {
        const secret = p.private || e.type === "private_message";
        if (p.from === target) add(e, "talk", `${secret ? "whispered" : "said"} ${p.to == null ? "to the room" : p.to === you ? "to you" : `to ${nameOf(p.to)}`}: ${q(p.text)}`);
        else if (p.from === you && p.to === target) add(e, "talk", `you ${secret ? "whispered" : "said"} to them: ${q(p.text)}`);
        break;
      }
      case "seen_talking":
        if (p.a === target) add(e, "talk", `whispered something to ${nameOf(p.b)}`);
        else if (p.b === target) add(e, "talk", `${nameOf(p.a)} whispered something to them`);
        break;
      case "introduction": if (p.who === target) add(e, "talk", `introduced themselves: ${q(p.text)}`, null); break;
      case "meeting_speech":
        if (p.who === target) add(e, "talk", `in the meeting${p.address ? `, to ${p.address === you ? "you" : nameOf(p.address)}` : ""}: ${q(p.text)}`);
        else if (p.who === you && p.address === target) add(e, "talk", `you, in the meeting, to them: ${q(p.text)}`);
        break;
      case "final_words": if (p.who === target) add(e, "talk", `last words: ${q(p.text)}`, null); break;
      case "seen_enter": if (p.who === target) add(e, "seen", `came in from ${p.from}`); break;
      case "seen_leave": if (p.who === target) add(e, "seen", `left toward ${p.toward}`); break;
      case "passed_in_corridor": if (p.who === target) add(e, "seen", `passed you in the corridor between ${(p.between || []).join(" and ")}`, null); break;
      case "seen_corridor": if (p.who === target) add(e, "seen", `walked from ${p.from} to ${p.to}`, null); break;
      case "seen_working": if (p.who === target) add(e, "seen", `working at ${words(p.station)}`); break;
      case "seen_faking": if (p.who === target) add(e, "danger", `their work at ${words(p.station)} looked fake`); break;
      case "seen_visual_task": if (p.who === target) add(e, "seen", `did the visual task ${words(p.task)} in front of you`); break;
      case "seen_vent_exit": if (p.who === target) add(e, "danger", "climbed into a vent and disappeared"); break;
      case "seen_vent_enter": if (p.who === target) add(e, "danger", "climbed out of a vent"); break;
      case "seen_hide": if (p.who === target) add(e, "seen", "hid"); break;
      case "seen_getting_up": if (p.who === target) add(e, "danger", "got up: they were only playing dead"); break;
      case "seen_dragging": if (p.who === target) add(e, "danger", `dragged ${nameOf(p.victim)}'s body from ${p.from} to ${p.to}`); break;
      case "witnessed_kill":
        if (p.killer === target) add(e, "danger", `you saw them kill ${nameOf(p.victim)}`);
        else if (p.victim === target) add(e, "danger", `you saw ${nameOf(p.killer)} kill them`);
        break;
      case "shield_blocked": if (p.attacker === target) add(e, "danger", "tried to kill you (your shield stopped it)"); break;
      case "saw_body": if (p.victim === target) add(e, "danger", `you found their body in ${p.room}`, p.room); break;
      case "inspection_result":
        if (p.victim === target) add(e, "seen", p.alive ? "you examined them: only pretending to be dead"
          : `you examined their body: died between tick ${p.death_window?.[0]} and ${p.death_window?.[1]}${p.moved ? ", body moved" : ""}`);
        break;
      case "play_dead_revealed": if (p.who === target) add(e, "danger", "was only playing dead (revealed at a meeting)"); break;
      case "camera_feed":
        for (const m of p.moves || []) if (m.who === target) add(e, "seen", `on camera: went from ${m.from} to ${m.to}`, null);
        break;
      case "access_log":
        for (const x of p.entries || []) if (x.who === target) add(e, "seen", `access log: entered ${p.room} at tick ${x.tick}`, null);
        break;
      case "votes_revealed": {
        const votes = p.votes || {};
        if (votes[target]) add(e, "vote", `voted ${votes[target] === "skip" ? "to skip" : `for ${votes[target] === you ? "you" : nameOf(votes[target])}`}`);
        const against = Object.entries(votes).filter(([, v]) => v === target).map(([w]) => (w === you ? "you" : nameOf(w)));
        if (against.length) add(e, "vote", `votes against them: ${against.join(", ")}`);
        break;
      }
      case "ejected": if (p.who === target) add(e, "vote", `was voted out${p.role ? ` (they were ${p.role})` : ""}`); break;
      case "buddy_formed":
        if (p.a === target || p.b === target) add(e, "talk", `buddied up with ${nameOf(p.a === target ? p.b : p.a)}`);
        break;
      case "last_words_played": if (p.who === target) add(e, "danger", `confirmed dead; last words: ${q(p.text)}`, null); break;
      default:
    }
  }
  return out;
}
