// Station intelligence: what each room offers, read from the map definition (GET .../map or
// /api/seat/map: rooms with their stations, corridors, cameras, tasks). Pure functions, no page
// code. Permanent facts come only from the map; live facts (who is where, active sabotage) come
// from the view model the caller already has, which the server cut to what this viewer knows.
//   roomNames(mapDef)                     every room, sorted
//   neighbors(mapDef, room)               rooms one corridor away, sorted
//   hops(mapDef, from)                    {room: corridors to walk} (a move walks one per tick)
//   route(mapDef, from, to)               the shortest list of rooms from -> to, or null
//   roomIntel(mapDef, room, {ventsKnown}) {room, caps, tasks, cameras, neighbors, summary}
//   CAPS                                  the capability catalog (filters of the directory)
//   capsKnown(mapDef, {ventsKnown})       the capability keys that some room has
//   taskStatus(task, you)                 the seat's own progress on one task station
// Vents are impostor knowledge: they show only when the caller says the viewer knows them
// (the server sends `vents` in the view model only then).

export const CAPS = {
  task: { icon: "task", label: "Tasks", detail: "Work stations for crew tasks." },
  emergency_button: { icon: "emergency", label: "Emergency button",
                      detail: "Calls an emergency meeting (a limited number per player; not during a critical sabotage)." },
  camera_monitor: { icon: "camera", label: "Camera monitor",
                    detail: "Watch the corridor cameras: they record players walking the watched corridors.", info: true },
  cameras: { icon: "eye", label: "Watched corridors",
             detail: "A camera records anyone walking these corridors. Vents and teleports are never recorded." },
  life_monitor: { icon: "monitor", label: "Life monitor",
                  detail: "Shows who is alive and roughly when each death happened; an unannounced death can be reported here.", info: true },
  access_log: { icon: "accessLog", label: "Access log",
                detail: "Lists recent corridor entries into any room. It can miss some.", info: true },
  ship_map_table: { icon: "table", label: "Station map table",
                    detail: "Shows how many people are alive in each room right now.", info: true },
  hiding_spot: { icon: "hide", label: "Hiding spot",
                 detail: "Hide here: unseen and safe from attack, but you cannot act while hidden." },
  sabotage_fix: { icon: "fix", label: "Repair point",
                  detail: "Fixes a sabotage when it is active." },
  vent: { icon: "vent", label: "Vent", detail: "Impostors travel instantly between vents of the same group, unseen by cameras.",
          secret: true },
};

const ORDER = ["task", "emergency_button", "camera_monitor", "cameras", "life_monitor", "access_log",
               "ship_map_table", "hiding_spot", "sabotage_fix", "vent"];

export function roomNames(mapDef) {
  return Object.keys(mapDef?.rooms || {}).sort();
}

function links(mapDef) {
  const out = {};
  for (const r of roomNames(mapDef)) out[r] = new Set();
  for (const [a, b] of mapDef?.corridors || []) {
    if (out[a] && out[b]) { out[a].add(b); out[b].add(a); }
  }
  return out;
}

export function neighbors(mapDef, room) {
  return [...(links(mapDef)[room] || [])].sort();
}

export function hops(mapDef, from) {
  const graph = links(mapDef);
  if (!graph[from]) return {};
  const out = { [from]: 0 };
  const queue = [from];
  while (queue.length) {
    const r = queue.shift();
    for (const n of graph[r]) {
      if (out[n] === undefined) { out[n] = out[r] + 1; queue.push(n); }
    }
  }
  return out;
}

export function route(mapDef, from, to) {
  const graph = links(mapDef);
  if (!graph[from] || !graph[to]) return null;
  const prev = { [from]: null };
  const queue = [from];
  while (queue.length) {
    const r = queue.shift();
    if (r === to) break;
    for (const n of [...graph[r]].sort()) {
      if (!(n in prev)) { prev[n] = r; queue.push(n); }
    }
  }
  if (!(to in prev)) return null;
  const path = [];
  for (let r = to; r != null; r = prev[r]) path.unshift(r);
  return path;
}

function taskDef(mapDef, id) {
  return (mapDef?.tasks || {})[id] || { id, name: String(id).replace(/_/g, " ") };
}

const KIND_TEXT = {
  short: "Short task", long: "Long task", multistep: "Multi-step task",
  visual: "Visual task: others in the room can see it done, which can clear a crewmate",
  shared: "Shared task: it only advances while two or more people work it together",
};

export function taskKindText(kind) {
  return KIND_TEXT[kind] || (kind ? `${kind} task` : "Task");
}

export function roomIntel(mapDef, room, { ventsKnown = false } = {}) {
  const stations = (mapDef?.rooms || {})[room] || [];
  const caps = {};
  const tasks = [];
  for (const s of stations) {
    const kind = s.kind;
    if (kind === "vent" && !ventsKnown) continue;
    if (kind === "task") {
      const def = taskDef(mapDef, s.params?.task);
      const steps = (Array.isArray(def.steps) && def.steps.length ? def.steps : null);
      tasks.push({ station: s.id, task: def.id || s.params?.task, name: def.name, kind: def.kind,
                   ticks: def.ticks, stepIndex: steps ? steps.indexOf(s.id) : -1,
                   stepCount: steps ? steps.length : 0, steps });
      caps.task = (caps.task || 0) + 1;
      continue;
    }
    if (!CAPS[kind]) continue;
    (caps[kind] ||= []).push(s);
  }
  const watched = (mapDef?.cameras || []).filter(([a, b]) => a === room || b === room)
    .map(([a, b]) => (a === room ? b : a)).sort();
  if (watched.length) caps.cameras = watched;
  const list = ORDER.filter((k) => caps[k]).map((k) => ({
    key: k, ...CAPS[k], value: caps[k],
    note: k === "sabotage_fix" ? caps[k].map((s) => s.params?.sabotage).filter(Boolean)
      : k === "vent" ? caps[k].map((s) => s.params?.group).filter(Boolean)
      : k === "cameras" ? watched : null,
  }));
  return { room, caps: list, tasks, neighbors: neighbors(mapDef, room), watched,
           summary: summary(list, tasks) };
}

function summary(caps, tasks) {
  const keys = new Set(caps.map((c) => c.key));
  const bits = [];
  if (keys.has("emergency_button")) bits.push("the emergency button");
  if (keys.has("camera_monitor")) bits.push("the camera monitor");
  if (keys.has("life_monitor")) bits.push("the life monitor");
  if (keys.has("access_log")) bits.push("the access log");
  if (keys.has("ship_map_table")) bits.push("the station map table");
  const lead = bits.length ? `Home of ${bits.join(", ").replace(/, ([^,]*)$/, " and $1")}.` : "";
  const work = tasks.length ? `${tasks.length} task station${tasks.length === 1 ? "" : "s"}.` : "No task stations.";
  const extra = [];
  if (keys.has("sabotage_fix")) extra.push("a repair point");
  if (keys.has("hiding_spot")) extra.push("a hiding spot");
  return [lead, work, extra.length ? `Also ${extra.join(" and ")}.` : ""].filter(Boolean).join(" ");
}

export function capsKnown(mapDef, { ventsKnown = false } = {}) {
  const found = new Set();
  for (const room of roomNames(mapDef)) {
    for (const c of roomIntel(mapDef, room, { ventsKnown }).caps) found.add(c.key);
  }
  return ORDER.filter((k) => found.has(k));
}

// The seat's own progress at one task station (`task` from roomIntel), from /api/seat/state
// `you.tasks` ({task_id, step, done, fake}): null when it is not one of your tasks; else
// {state: "done" | "now" | "later" | "earlier", fake, step}. A multi-step task is "now" only at the
// station of its current step.
export function taskStatus(task, you) {
  const mine = (you?.tasks || []).find((t) => t.task_id === task.task);
  if (!mine) return null;
  const base = { fake: !!mine.fake, step: mine.step || 0 };
  if (mine.done) return { ...base, state: "done" };
  if (task.stepIndex < 0) return { ...base, state: "now" };
  const step = mine.step || 0;
  if (task.stepIndex === step) return { ...base, state: "now" };
  return { ...base, state: task.stepIndex < step ? "earlier" : "later" };
}

// Where each of your tasks is: [{task_id, name, kind, done, fake, step, steps, rooms: [room]
// (the room to go to now), total}] — for the objectives list.
export function myTasks(mapDef, you) {
  const where = {}; // station id -> room
  for (const [room, stations] of Object.entries(mapDef?.rooms || {})) {
    for (const s of stations || []) where[s.id] = room;
  }
  const taskRooms = {}; // task id -> rooms with one of its stations
  for (const [room, stations] of Object.entries(mapDef?.rooms || {})) {
    for (const s of stations || []) {
      if (s.kind === "task" && s.params?.task) (taskRooms[s.params.task] ||= new Set()).add(room);
    }
  }
  return (you?.tasks || []).map((t) => {
    const def = taskDef(mapDef, t.task_id);
    const steps = (Array.isArray(def.steps) && def.steps.length ? def.steps : null);
    const step = t.step || 0;
    const rooms = steps ? (steps[step] && where[steps[step]] ? [where[steps[step]]] : [])
      : [...(taskRooms[t.task_id] || [])].sort();
    return { task_id: t.task_id, name: def.name || String(t.task_id).replace(/_/g, " "), kind: def.kind,
             done: !!t.done, fake: !!t.fake, step, steps: steps ? steps.length : 0, rooms,
             ticks: def.ticks, ticksDone: t.ticks_done || 0 };
  });
}

// The rooms where an active sabotage can be fixed: {room: [sabotage names]}.
export function repairRooms(mapDef, sabotage) {
  const names = new Set((sabotage || []).map((s) => s.name));
  const out = {};
  if (!names.size) return out;
  for (const [room, stations] of Object.entries(mapDef?.rooms || {})) {
    for (const s of stations || []) {
      if (s.kind === "sabotage_fix" && names.has(s.params?.sabotage)) (out[room] ||= []).push(s.params.sabotage);
    }
  }
  return out;
}
