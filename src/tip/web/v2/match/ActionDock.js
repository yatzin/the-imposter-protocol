// The action dock: your free-roam move as a row of action buttons, exactly the ones the engine
// offers this turn (request.allowed_actions; `say` is the comms panel's job). An action with no
// choices runs on click (a heavy one, such as a kill or a meeting, asks to confirm first); one
// with choices opens a tray: players as avatar chips, rooms as chips that also light up on the
// map so a room can be picked there, numbers as a stepper. The browser checks no rules: the
// server accepts or rejects the answer and says why.
//   <ActionDock request onSubmit busy players you held doing rooms mapPick onTargets />
// - rooms: every room name on the map (to know which choices are rooms);
// - mapPick: {room, n} from the map while a room choice is open; onTargets(rooms|null).
import { html, useEffect, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { displayName } from "../../components/ShipMap.js";
import { Avatar, seatColor } from "../ui/Avatar.js";
import { Icon, actionIcon } from "../ui/icons.js";
import { Btn, plain } from "../ui/kit.js";

const CONFIRM = new Set(["kill", "sabotage", "emergency_meeting", "report", "report_death", "trigger_nanobots",
                         "meeting_device", "play_dead", "drag_body", "cloak", "omniscient_window"]);
const LABELS = { do_task: "Do task", fake_task: "Fake task", emergency_meeting: "Emergency", read_ship_map: "Map table",
                 read_life_monitor: "Life monitor", read_access_log: "Access log", watch_cameras: "Cameras",
                 inspect_body: "Inspect body", report_death: "Report death", buddy_accept: "Accept buddy",
                 buddy_decline: "Decline buddy", drag_body: "Drag body", record_last_words: "Last words",
                 proof_of_presence: "Proof", show_proof: "Show proof", echo_recorder: "Echo", play_dead: "Play dead",
                 meeting_device: "Meeting device", omniscient_window: "Omniscience", inject_nanobots: "Inject",
                 trigger_nanobots: "Trigger", plant_bug: "Plant bug", camera_hack: "Camera hack",
                 announce: "Anonymous announcement", distraction: "Distraction" };

export function actionLabel(type) {
  return LABELS[type] || plain(type);
}

function argDefault(prop) {
  return prop && prop.default !== undefined && prop.default !== null ? String(prop.default) : "";
}

function buildArgs(option, values) {
  const props = option.args_schema?.properties || {};
  const args = {};
  for (const [name, prop] of Object.entries(props)) {
    const raw = values[name] ?? "";
    if (raw === "") continue;
    args[name] = prop.type === "integer" || prop.type === "number" ? Number(raw) : raw;
  }
  return args;
}

function initialValues(option) {
  const props = option.args_schema?.properties || {};
  return Object.fromEntries(Object.entries(props).map(([name, prop]) => {
    const only = option.choices?.[name];
    return [name, only && only.length === 1 ? only[0] : argDefault(prop)];
  }));
}

function argKind(name, prop, choices, rooms, players) {
  const opts = choices || prop?.enum;
  if (opts && opts.length) {
    if (opts.every((v) => rooms.includes(v))) return "room";
    const colors = new Set(players.map((p) => p.color));
    if (opts.every((v) => colors.has(v) || v === "_cloaked")) return "player";
    return "choice";
  }
  if (prop?.type === "integer" || prop?.type === "number") return "number";
  if (name === "text") return "text";
  return "string";
}

function Field({ name, prop, choices, value, onInput, players, rooms, required, stationRooms }) {
  const kind = argKind(name, prop, choices, rooms, players);
  const label = html`<span class="ip-field-label">${plain(prop?.title || name)}${required ? "" : html` <span class="ip-dim">(optional)</span>`}</span>`;
  const opts = choices || prop?.enum || [];
  if (kind === "room") {
    return html`<div class="ip-field">${label}<div class="ip-choice-row">
      ${opts.map((v) => html`<button key=${v} type="button" class=${"ip-choice" + (value === v ? " is-on" : "")} onClick=${() => onInput(v)}>
        <${Icon} name="map" size=${13} />${v}</button>`)}</div>
      <p class="ip-hint">Or click a highlighted room on the map.</p></div>`;
  }
  if (kind === "player") {
    return html`<div class="ip-field">${label}<div class="ip-choice-row">
      ${opts.map((v) => {
        const p = players.find((x) => x.color === v) || { color: v };
        return html`<button key=${v} type="button" class=${"ip-choice ip-choice--player" + (value === v ? " is-on" : "")}
          style=${`--av: ${seatColor(v)}`} onClick=${() => onInput(v)}>
          <${Avatar} color=${v} size=${20} cloaked=${v === "_cloaked"} />${displayName(p)}</button>`;
      })}</div></div>`;
  }
  if (kind === "choice") {
    return html`<div class="ip-field">${label}<div class="ip-choice-row">
      ${opts.map((v) => html`<button key=${v} type="button" class=${"ip-choice" + (value === v ? " is-on" : "")} onClick=${() => onInput(v)}>
        ${stationRooms[v] ? html`${plain(v)} <span class="ip-dim">· ${stationRooms[v]}</span>` : plain(v)}</button>`)}</div></div>`;
  }
  if (kind === "number") {
    const min = prop.minimum ?? 1;
    const max = prop.maximum ?? null;
    const n = value === "" ? "" : Number(value);
    const bump = (d) => {
      const base = Number.isFinite(n) && value !== "" ? n : min;
      let v = base + d;
      if (v < min) v = min;
      if (max != null && v > max) v = max;
      onInput(String(v));
    };
    return html`<div class="ip-field">${label}<div class="ip-stepper">
      <button type="button" aria-label="Less" onClick=${() => bump(-1)}>−</button>
      <input type="number" min=${min} max=${max ?? ""} value=${value} aria-label=${plain(prop?.title || name)}
        onInput=${(e) => onInput(e.currentTarget.value)} />
      <button type="button" aria-label="More" onClick=${() => bump(1)}>+</button>
      ${name === "ticks" && html`<span class="ip-dim">ticks</span>`}</div></div>`;
  }
  if (kind === "text") {
    return html`<label class="ip-field">${label}<textarea rows="2" value=${value} onInput=${(e) => onInput(e.currentTarget.value)}></textarea></label>`;
  }
  return html`<label class="ip-field">${label}<input type="text" value=${value} onInput=${(e) => onInput(e.currentTarget.value)} /></label>`;
}

export function roomArg(option, rooms) {
  const props = option?.args_schema?.properties || {};
  for (const [name, prop] of Object.entries(props)) {
    const opts = option.choices?.[name] || prop?.enum;
    if (opts && opts.length && opts.every((v) => rooms.includes(v))) return { name, rooms: opts };
  }
  return null;
}

export function ActionDock({ request, onSubmit, busy, players, you, held, doing, rooms, mapPick, onTargets,
                             stationRooms = {}, preselect = null }) {
  const options = (request?.allowed_actions || []).filter((o) => o.type !== "say");
  const [active, setActive] = useState(null); // option type
  const [values, setValues] = useState({});
  const [armed, setArmed] = useState(null);
  const option = options.find((o) => o.type === active) || null;
  const turn = request?.request_id;

  useEffect(() => { setActive(null); setValues({}); setArmed(null); }, [turn]);
  useEffect(() => {
    const arg = option && roomArg(option, rooms);
    onTargets && onTargets(arg ? arg.rooms : null);
  }, [active, turn]);
  useEffect(() => { // a room picked on the map
    const arg = option && roomArg(option, rooms);
    if (arg && mapPick && arg.rooms.includes(mapPick.room)) setValues((v) => ({ ...v, [arg.name]: mapPick.room }));
  }, [mapPick?.n]);
  useEffect(() => { // from the room panel: open Move with the room chosen, or (`run`) move at once
    if (!preselect) return;
    const o = options.find((x) => x.type === preselect.type);
    if (!o) return;
    const vals = { ...initialValues(o), ...preselect.values };
    if (preselect.run) {
      if (busy) return;
      setActive(null);
      onSubmit({ action: { type: o.type, args: buildArgs(o, vals) } });
      return;
    }
    setActive(o.type);
    setValues(vals);
  }, [preselect?.n]);

  if (!request) return null;
  const open = (o) => {
    const props = Object.keys(o.args_schema?.properties || {});
    if (props.length === 0) {
      if (CONFIRM.has(o.type) && armed !== o.type) { setArmed(o.type); return; }
      setArmed(null);
      onSubmit({ action: { type: o.type, args: {} } });
      return;
    }
    setArmed(null);
    if (active === o.type) { setActive(null); return; }
    setActive(o.type);
    setValues(initialValues(o));
  };
  const required = new Set(option?.args_schema?.required || []);
  const missing = option ? [...required].some((n) => !String(values[n] ?? "").trim()) : false;
  const run = (e) => {
    e.preventDefault();
    if (!option || missing) return;
    onSubmit({ action: { type: option.type, args: buildArgs(option, values) } });
  };
  return html`<div class="ip-dock">
    ${option && html`<form class="ip-tray" onSubmit=${run}>
      <div class="ip-tray-head">
        <span class="ip-tray-icon"><${Icon} name=${actionIcon(option.type)} size=${18} /></span>
        <div><div class="ip-tray-title">${actionLabel(option.type)}${option.free ? html` <span class="ip-free-tag">free</span>` : ""}</div>
          ${option.hint && html`<div class="ip-tray-hint">${option.hint}</div>`}</div>
        <button type="button" class="ip-iconbtn" aria-label="Close" onClick=${() => setActive(null)}><${Icon} name="close" size=${15} /></button>
      </div>
      <div class="ip-tray-fields">
        ${Object.entries(option.args_schema?.properties || {}).map(([name, prop]) => html`<${Field} key=${name} name=${name} prop=${prop}
          choices=${option.choices?.[name]} value=${values[name] ?? ""} players=${players} rooms=${rooms} stationRooms=${stationRooms}
          required=${required.has(name)} onInput=${(v) => setValues({ ...values, [name]: v })} />`)}
      </div>
      <div class="ip-tray-foot">
        <${Btn} variant=${CONFIRM.has(option.type) ? "danger" : "primary"} type="submit" icon=${actionIcon(option.type)} disabled=${busy || missing}>
          ${actionLabel(option.type)}${values.to && option.type === "move" ? ` to ${values.to}` : ""}</${Btn}>
        <${Btn} variant="quiet" onClick=${() => setActive(null)}>Cancel</${Btn}>
      </div>
    </form>`}
    <div class="ip-dock-bar">
      <div class="ip-dock-label"><span class="ip-label">Your move</span>
        ${held && html`<span class="ip-dim">message goes with it</span>`}</div>
      <div class="ip-actions" role="toolbar" aria-label="Actions">
        ${options.length === 0 && html`<span class="ip-dim">No moves are open to you right now.</span>`}
        ${options.map((o) => {
          const isArmed = armed === o.type;
          const danger = CONFIRM.has(o.type);
          return html`<button key=${o.type} type="button" disabled=${busy} data-action=${o.type}
              class=${"ip-action" + (active === o.type ? " is-open" : "") + (isArmed ? " is-armed" : "") + (danger ? " is-danger" : "") + (o.free ? " is-free" : "")}
              title=${o.hint || actionLabel(o.type)} aria-expanded=${Object.keys(o.args_schema?.properties || {}).length ? (active === o.type ? "true" : "false") : undefined}
              onClick=${() => open(o)} onBlur=${() => isArmed && setTimeout(() => setArmed((a) => (a === o.type ? null : a)), 200)}>
            <span class="ip-action-icon"><${Icon} name=${actionIcon(o.type)} size=${20} /></span>
            <span class="ip-action-label">${isArmed ? "Confirm?" : actionLabel(o.type)}</span>
            ${o.free && html`<span class="ip-free-tag" title="Does not use your turn">free</span>`}
          </button>`;
        })}
      </div>
      ${held && doing && html`<${Btn} size="sm" variant="quiet" icon="say" disabled=${busy}
        onClick=${() => onSubmit({})}>Only send message · keep ${plain(doing)}</${Btn}>`}
    </div>
  </div>`;
}
