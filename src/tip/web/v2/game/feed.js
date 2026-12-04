// How the event log is presented: each event type gets a category (icon, color, filter) and an
// importance. Pure, no page code. It only labels events the caller was given (the server already
// cut them to what this viewer may see); it never adds facts.
//   classify(event) -> {cat, icon, major}
//   CATEGORIES       [[key, label, icon]] for the log filters
//   namesFrom(events, players) -> {color: {color, name}}
//   stripTick(text)  the server line without its "[tick N]" lead

const CAT = {
  movement: ["moved", "walked_into", "seen_enter", "seen_leave", "passed_in_corridor", "seen_corridor",
             "seen_vent_exit", "seen_vent_enter", "vanished", "appeared", "teleported", "spawned",
             "seen_dragging", "intent_set", "intent_done", "intent_failed", "intent_cleared"],
  danger: ["killed", "witnessed_kill", "saw_body", "collapsed", "nanobots_triggered", "nanobots_effect",
           "kill_failed", "shield_blocked", "body_found", "last_words_played", "play_dead_revealed"],
  meeting: ["meeting_started", "meeting_speech", "hand_raised", "meeting_ended", "introduction",
            "final_words", "vote_vetoed"],
  vote: ["vote_cast", "votes_revealed", "ejected", "no_ejection"],
  task: ["task_progress", "task_completed", "task_worked", "task_bar", "seen_working", "seen_faking",
         "seen_visual_task", "tasks_assigned"],
  sabotage: ["alarm", "sabotage_fixed", "sabotage_expired", "system_fault", "station_alert"],
  intel: ["camera_feed", "ship_map", "life_monitor", "access_log", "inspection_result", "bug_report",
          "camera_hack_feed", "omniscient_view", "dossier_result", "echo_heard", "presence_record",
          "proof_shown", "location_broadcast", "seen_hide", "hide_started"],
  chat: ["said", "private_message", "message_received", "seen_talking", "buddy_formed", "buddy_declined",
         "anonymous_announcement",
         "chatter_spent", "chatter_refilled"],
};
const BY_TYPE = {};
for (const [cat, types] of Object.entries(CAT)) for (const t of types) BY_TYPE[t] = cat;

const ICON = { movement: "move", danger: "skull", meeting: "megaphone", vote: "ballot", task: "task",
               sabotage: "sabotage", intel: "eye", chat: "say", power: "power", system: "signal" };

const MAJOR = new Set(["killed", "witnessed_kill", "saw_body", "collapsed", "meeting_started", "votes_revealed",
                       "ejected", "no_ejection", "alarm", "sabotage_fixed", "sabotage_expired", "match_ended",
                       "last_words_played", "nanobots_triggered", "role_assigned", "power_granted",
                       "station_alert", "anonymous_announcement"]);

export const CATEGORIES = [
  ["all", "All", "list"], ["meeting", "Meetings", "megaphone"], ["danger", "Threats", "skull"],
  ["movement", "Movement", "move"], ["task", "Tasks", "task"], ["sabotage", "Sabotage", "sabotage"],
  ["intel", "Intel", "eye"], ["chat", "Talk", "say"],
];

export function classify(e) {
  const t = e?.type || "";
  let cat = BY_TYPE[t];
  if (!cat) {
    if (/^(power|nanobots|bug|camera_hack|cloak|overclock|omniscient|proof|echo|play_dead|last_words|free_action)/.test(t)) cat = "power";
    else cat = "system";
  }
  // a vote is part of a meeting for filtering
  return { cat, filter: cat === "vote" ? "meeting" : cat === "power" ? "intel" : cat, icon: ICON[cat] || "signal", major: MAJOR.has(t) };
}

export function namesFrom(events, players) {
  const names = {};
  for (const p of players || []) names[p.color] = p;
  for (const e of events || []) {
    if (e.type === "agent_named") names[e.payload.agent] = { ...(names[e.payload.agent] || {}), color: e.payload.agent, name: e.payload.name };
  }
  return names;
}

export function stripTick(text) {
  return String(text ?? "").replace(/^\[tick \d+\]\s*/, "");
}
