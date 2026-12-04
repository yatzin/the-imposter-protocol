// The modern interface's icon set: one drawing style (24px grid, 1.75 stroke, square-ish
// terminals) so every icon reads as part of the same console. Drawn here, no icon font.
//   <Icon name size? label? />   label: the accessible name; without it the icon is decorative.
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";

// Each entry: a list of SVG path `d` strings (stroked), or {d, fill: true} for a filled shape.
const P = {
  // navigation
  home: ["M4 11 12 4l8 7", "M6 9.5V20h12V9.5", "M10 20v-5h4v5"],
  plus: ["M12 5v14", "M5 12h14"],
  list: ["M9 6h11", "M9 12h11", "M9 18h11", "M4 6h1", "M4 12h1", "M4 18h1"],
  library: ["M4 5h5v14H4z", "M9 5h5v14H9z", "M15 6l4-1 2 13-4 1z"],
  settings: ["M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z", "M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"],
  back: ["M15 5l-7 7 7 7"],
  forward: ["M9 5l7 7-7 7"],
  close: ["M6 6l12 12", "M18 6 6 18"],
  search: ["M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z", "M15.5 15.5 20 20"],
  info: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 11v6", "M12 7.5v.5"],
  help: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7", "M12 17v.5"],
  expand: ["M4 9V4h5", "M20 9V4h-5", "M4 15v5h5", "M20 15v5h-5"],
  chevronDown: ["M6 9l6 6 6-6"],
  chevronUp: ["M6 15l6-6 6 6"],
  external: ["M14 4h6v6", "M20 4l-9 9", "M18 14v6H4V6h6"],
  trash: ["M4 7h16", "M9 7V4h6v3", "M6 7l1 13h10l1-13"],
  // turn control
  play: [{ d: "M7 4.5v15l12-7.5z", fill: true }],
  pause: [{ d: "M6.5 5h4v14h-4zM13.5 5h4v14h-4z", fill: true }],
  step: [{ d: "M5 5v14l9-7z", fill: true }, "M18 5v14"],
  stepMany: [{ d: "M3 5v14l7-7zM10 5v14l7-7z", fill: true }, "M20 5v14"],
  stop: [{ d: "M6 6h12v12H6z", fill: true }],
  autopilot: ["M12 3a9 9 0 1 0 9 9", "M12 7v5l3 2", "M17 3h4v4", "M21 3l-5 5"],
  clock: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 7v5l3 2"],
  // actions
  move: ["M5 12h12", "M13 7l5 5-5 5", "M3 5v14"],
  wait: ["M7 3h10", "M7 21h10", "M8 3c0 5 8 5 8 9s-8 4-8 9", "M16 3c0 5-8 5-8 9"],
  say: ["M4 5h16v11H9l-5 4z"],
  whisper: ["M4 5h16v11H9l-5 4z", "M9 10.5h.01M12 10.5h.01M15 10.5h.01"],
  buddy: ["M8.5 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6z", "M3 20c0-3.5 2.5-6 5.5-6s5.5 2.5 5.5 6", "M16 5.5a3 3 0 0 1 0 5.5", "M17.5 14c2 .7 3.5 3 3.5 6"],
  follow: ["M4 18l5-5", "M9 13l2 2", "M11 15l5-5", "M13 6h7v7", "M20 6l-6 6"],
  task: ["M14.5 5.5a4 4 0 0 0-5 5L4 16l4 4 5.5-5.5a4 4 0 0 0 5-5l-2.5 2.5-2.5-.5-.5-2.5z"],
  fix: ["M4 20l7-7", "M14.5 5.5a4 4 0 0 0-5 5", "M14 4l6 6-3 3-6-6z"],
  report: ["M5 21V4", "M5 4h11l-2 4 2 4H5"],
  emergency: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 3a9 9 0 1 0 0 18", { d: "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z", fill: true }],
  inspect: ["M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z", "M15.5 15.5 20 20", "M8 10.5h5"],
  hide: ["M3 12s3.5-6 9-6c1.7 0 3.2.6 4.5 1.4", "M21 12s-3.5 6-9 6c-1.7 0-3.2-.6-4.5-1.4", "M4 20 20 4"],
  map: ["M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z", "M9 4v14", "M15 6v14"],
  pulse: ["M3 12h4l2-5 4 10 2-5h6"],
  log: ["M6 3h9l4 4v14H6z", "M15 3v4h4", "M9 12h7", "M9 16h7"],
  camera: ["M3 8h12v8H3z", "M15 10.5l6-3v9l-6-3", "M7 12h.01"],
  kill: ["M5 19 19 5", "M14 5h5v5", "M8 13l3 3", "M4 20l3-3"],
  knife: ["M3 21l8-8", "M11 13l2 2 8-12-12 8z"],
  vent: ["M4 6h16v12H4z", "M7 9h10", "M7 12h10", "M7 15h10"],
  sabotage: ["M12 3 2 20h20z", "M12 9v5", "M12 17v.5"],
  drag: ["M4 12h10", "M10 8l4 4-4 4", "M18 5v14"],
  power: [{ d: "M13 2 4 14h6l-1 8 9-12h-6z", fill: true }],
  cloak: ["M12 3c-4 0-6 3-6 7v9l2-2 2 2 2-2 2 2 2-2 2 2v-9c0-4-2-7-6-7z", "M9.5 10h.01M14.5 10h.01"],
  bug: ["M9 7a3 3 0 0 1 6 0", "M7 9h10v6a5 5 0 0 1-10 0z", "M3 13h4M17 13h4M4 8l3 2M20 8l-3 2M4 19l3-2M20 19l-3-2", "M12 9v11"],
  nanobots: ["M12 4a2 2 0 1 0 0 .01", "M5 16a2 2 0 1 0 0 .01", "M19 16a2 2 0 1 0 0 .01", "M12 6v4M7 15l3-3M17 15l-3-3", "M12 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"],
  teleport: ["M12 3v4", "M12 17v4", "M3 12h4", "M17 12h4", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z", "M6 6l2 2M16 16l2 2M6 18l2-2M16 8l2-2"],
  record: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", { d: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", fill: true }],
  dossier: ["M4 6h6l2 2h8v11H4z", "M12 12a2 2 0 1 0 0 4 2 2 0 0 0 0-4z", "M15 17l2 2"],
  eye: ["M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z"],
  shield: ["M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"],
  shieldCheck: ["M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", "M8.5 12l2.5 2.5 4.5-5"],
  lock: ["M6 11h12v9H6z", "M8.5 11V8a3.5 3.5 0 0 1 7 0v3"],
  door: ["M6 3h12v18H6z", "M14 12h.01", "M3 21h18"],
  medical: ["M9 4h6v5h5v6h-5v5H9v-5H4V9h5z"],
  radio: ["M4 9h16v11H4z", "M8 9l9-5", "M8 13a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z", "M13 13h4M13 16h4"],
  table: ["M3 7h18l-2 4H5z", "M6 11v8", "M18 11v8", "M9 7V5h6v2"],
  button: ["M5 15h14v4H5z", "M8 15v-3a4 4 0 0 1 8 0v3"],
  monitor: ["M3 4h18v12H3z", "M8 20h8", "M12 16v4", "M5 11h3l1.5-3 2 5 1.5-2h6"],
  accessLog: ["M5 3h14v18H5z", "M8 7h8", "M8 11h8", "M8 15h5"],
  spot: ["M4 20V9l8-5 8 5v11", "M9 20v-6h6v6"],
  ticks: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 7v5h4"],
  vote: ["M4 12l5 5L20 6"],
  ballot: ["M5 3h14v18H5z", "M8.5 12l2.5 2.5 4.5-5"],
  skip: ["M5 5l14 14", "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z"],
  hand: ["M8 13V5.5a1.5 1.5 0 0 1 3 0V11", "M11 11V4.5a1.5 1.5 0 0 1 3 0V11", "M14 11V6a1.5 1.5 0 0 1 3 0v8c0 4-2.5 7-6 7-3 0-4.5-1.5-6-4l-1.5-3a1.5 1.5 0 0 1 2.6-1.5L8 13"],
  megaphone: ["M3 10v4h4l8 5V5L7 10z", "M18 9a4 4 0 0 1 0 6"],
  people: ["M9 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6z", "M3 20c0-3.5 2.5-6 6-6s6 2.5 6 6", "M16 5.5a3 3 0 0 1 0 5.5", "M18 14c2 .7 3 3 3 6"],
  person: ["M12 4a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z", "M5 20c0-4 3-7 7-7s7 3 7 7"],
  skull: ["M12 3c-4.5 0-7.5 3-7.5 7 0 2.5 1 4 2.5 5v3h10v-3c1.5-1 2.5-2.5 2.5-5 0-4-3-7-7.5-7z", "M9 11h.01M15 11h.01", "M10 18v3M14 18v3"],
  body: ["M4 18h16", "M6 18c0-2 1.5-3.5 3.5-3.5h5c2 0 3.5 1.5 3.5 3.5", "M15.5 9a2.5 2.5 0 1 0 0 5", "M7 10l3 3M10 10l-3 3"],
  target: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", "M12 1v4M12 19v4M1 12h4M19 12h4"],
  check: ["M5 12.5l4.5 4.5L19 7"],
  alert: ["M12 3 2 20h20z", "M12 9v5", "M12 17v.5"],
  notes: ["M5 4h14v16H5z", "M8 8h8M8 12h8M8 16h5"],
  brief: ["M4 7h16v12H4z", "M9 7V4h6v3", "M4 12h16"],
  filter: ["M4 5h16l-6 8v5l-4 2v-7z"],
  route: ["M6 19a2 2 0 1 0 0-.01", "M18 5a2 2 0 1 0 0 .01", "M6 17V9a3 3 0 0 1 3-3h3", "M18 7v8a3 3 0 0 1-3 3h-3"],
  station: ["M12 2l3 5h-6z", "M5 9h14v6H5z", "M2 12h3M19 12h3", "M9 15l-2 6M15 15l2 6"],
  signal: ["M4 20h2v-3H4zM9 20h2v-7H9zM14 20h2v-11h-2zM19 20h2V4h-2z"],
  wifiOff: ["M3 3l18 18", "M8.5 16.5a5 5 0 0 1 7 0", "M5 13a10 10 0 0 1 5-2.6", "M14.5 10.5A10 10 0 0 1 19 13", "M12 20h.01"],
  lights: ["M9 18h6", "M10 21h4", "M12 3a6 6 0 0 0-3.5 10.9V16h7v-2.1A6 6 0 0 0 12 3z"],
  reactor: ["M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z", "M12 9 9 3.8a9 9 0 0 1 6 0z", "M14.6 13.5l5.2 3a9 9 0 0 1-3 5.2z", "M9.4 13.5l-5.2 3a9 9 0 0 0 3 5.2z"],
  oxygen: ["M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z", "M10 15a2 2 0 0 0 2 2"],
};

export const ICON_NAMES = Object.keys(P);

export function Icon({ name, size = 18, label = null, class: cls = "" }) {
  const parts = P[name] || P.info;
  return html`<svg class=${"ip-icon " + cls} width=${size} height=${size} viewBox="0 0 24 24"
      role=${label ? "img" : undefined} aria-label=${label || undefined} aria-hidden=${label ? undefined : "true"}
      focusable="false">
    ${parts.map((p, i) => (typeof p === "string"
      ? html`<path key=${i} d=${p} fill="none" stroke="currentColor" stroke-width="1.75"
          stroke-linecap="round" stroke-linejoin="round" />`
      : html`<path key=${i} d=${p.d} fill="currentColor" stroke="none" />`))}
  </svg>`;
}

// The icon for each free-roam action type the engine offers (rules/actions/*.py).
const ACTION_ICONS = {
  move: "move", wait: "wait", say: "say", buddy: "buddy", buddy_accept: "buddy",
  buddy_decline: "buddy", follow: "follow", do_task: "task", fake_task: "task", fix: "fix",
  sabotage: "sabotage", kill: "knife", vent: "vent", drag_body: "drag", report: "report",
  emergency_meeting: "emergency", report_death: "monitor", inspect_body: "inspect", hide: "hide",
  read_ship_map: "table", read_life_monitor: "monitor", read_access_log: "accessLog",
  watch_cameras: "camera", inject_nanobots: "nanobots", trigger_nanobots: "nanobots",
  plant_bug: "bug", camera_hack: "camera", cloak: "cloak", record_last_words: "record",
  overclock: "power", omniscient_window: "eye", proof_of_presence: "shieldCheck",
  show_proof: "shieldCheck", dossier: "dossier", echo_recorder: "radio", play_dead: "body", announce: "megaphone", distraction: "alert",
  meeting_device: "megaphone", teleport: "teleport",
};

export function actionIcon(type) {
  return ACTION_ICONS[type] || "power";
}

const SABOTAGE_ICONS = { lights: "lights", comms: "wifiOff", doors: "lock", reactor: "reactor",
                         oxygen: "oxygen" };

export function sabotageIcon(kind) {
  return SABOTAGE_ICONS[kind] || "sabotage";
}
