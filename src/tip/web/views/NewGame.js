// New game wizard: Start from → Players → Rules → Options → Review. The setup is built in the
// page as a plain setup document and checked by the server (POST /api/setups/preview); the
// browser does not judge rules itself.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, isFormError } from "../api.js";
import { href, navigate } from "../router.js";
import { SchemaForm, cleanError, forgetStoreNames } from "../components/SchemaForm.js";
import { SeatGrid } from "../components/SeatGrid.js";
import { ConfirmDialog } from "../components/ConfirmDialog.js";
import { useHelp } from "../components/HelpPanel.js";
import { toast } from "../components/Toast.js";

const COLORS = ["Red", "Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"];
const STEPS = [
  { label: "Start from", help: "wizard_start" },
  { label: "Players", help: "wizard_players" },
  { label: "Rules", help: "wizard_rules" },
  { label: "Options", help: "wizard_options" },
  { label: "Review", help: "wizard_review" },
];
const RULE_GROUPS = [
  ["Meetings", ["meeting_rounds", "emergency_meetings_per_agent", "message_budget",
                "hand_raise_limit", "reply_cap", "talk_cap_per_target"]],
  ["Tasks", ["tasks_per_crew", "visual_tasks_prove_innocence", "access_log_window",
             "access_log_reliability"]],
  ["Sabotage and kills", ["kill_cooldown", "body_drag", "sabotage_cooldown", "reactor_countdown",
                          "oxygen_countdown", "doors_lock_ticks"]],
  ["Voting", ["reveal_role_on_eject"]],
  ["Roles", ["fair_rotation"]],
  ["Secret powers", ["powers", "power_chance", "powers_per_game", "powers_per_player", "power_deck",
                     "bug_ticks", "camera_hack_ticks", "cloak_ticks", "nanobot_delay",
                     "nanobot_window", "echo_ticks", "play_dead_ticks", "dead_switch_sabotage", "last_words_cooldown", "meeting_device_cooldown",
                     "teleporter_uses", "announce_uses", "distraction_uses"]],
  ["Naming", ["self_naming", "character_words", "curveball_chance", "reserved_names", "hide_human"]],
];
const BLANK = {
  mode: "classic", map: "maps/meridian.yaml", seed: "random", preset: "lean",
  run_mode: "autopilot", seats: COLORS.map((color) => ({ color, adapter: "random" })),
};
const bare = (name) => name.replace(/\.yaml$/, "");
const clone = (v) => JSON.parse(JSON.stringify(v));

// The one-line description of a setup: its `description` field, else its top comment.
function describeSetup(data, text) {
  if (data && typeof data.description === "string" && data.description.trim()) return data.description.trim();
  const lines = [];
  for (const line of String(text || "").split("\n")) {
    if (!line.startsWith("#")) break;
    lines.push(line.replace(/^#\s?/, ""));
  }
  const joined = lines.join(" ").trim();
  const first = joined.match(/^.*?[.!?](\s|$)/);
  return (first ? first[0] : joined).trim();
}

async function loadAll() {
  const [setupList, serverList, personList, presetList, rulesSchema, seatSchema, setupsSchema] =
    await Promise.all([
      api("GET", "/api/setups"), api("GET", "/api/endpoints"), api("GET", "/api/personalities"),
      api("GET", "/api/presets"), api("GET", "/api/schema/rules"), api("GET", "/api/schema/seat"),
      api("GET", "/api/schema/setups")]);
  const parsed = (kind, name) => api("GET", `/api/${kind}/${encodeURIComponent(name)}/parsed`)
    .then((r) => (r && r.data) || {}).catch(() => ({}));
  const setups = await Promise.all((setupList || []).map(async ({ name, is_custom }) => {
    const [data, raw] = await Promise.all([
      parsed("setups", name),
      api("GET", `/api/setups/${encodeURIComponent(name)}`).catch(() => ({}))]);
    return { name, isCustom: is_custom, data, description: describeSetup(data, raw && raw.text) };
  }));
  const servers = await Promise.all((serverList || []).map(async ({ name }) => {
    const data = await parsed("endpoints", name);
    return { name: bare(name), adapter: data.adapter || "openai_compat" };
  }));
  const personalities = await Promise.all((personList || []).filter(({ name }) => name.endsWith(".yaml"))
    .map(async ({ name }) => ({ name: bare(name), traits: (await parsed("personalities", name)).traits || "" })));
  const presets = await Promise.all((presetList || []).map(async ({ name }) => ({
    name: bare(name), rules: (await parsed("presets", name)).rules || {} })));
  return { setups, servers, personalities, presets, rulesSchema, seatSchema, setupsSchema };
}

// Library servers plus any server the setup defines itself.
function serverChoices(lib, doc) {
  const out = [...lib.servers];
  for (const [name, ep] of Object.entries((doc && doc.endpoints) || {})) {
    if (!out.some((s) => s.name === name)) out.push({ name, adapter: (ep && ep.adapter) || "openai_compat" });
  }
  return out;
}

function Progress({ step, onPick, maxStep }) {
  return html`<ol class="steps" aria-label="Steps">
    ${STEPS.map((s, i) => html`<li key=${s.label} class=${i < step ? "done" : ""}
      aria-current=${i === step ? "step" : undefined}>
      ${i <= maxStep && i !== step
        ? html`<button type="button" class="step-link" onClick=${() => onPick(i)}>
            <span class="step-number">${i + 1}</span><span>${s.label}</span></button>`
        : html`<span class="step-number">${i + 1}</span><span>${s.label}</span>`}
    </li>`)}
  </ol>`;
}

function StartStep({ lib, chosen, onChoose }) {
  const cards = [{ name: "", title: "Blank", description: "Eight bots on Meridian with the lean rules. Change anything in the next steps." },
    ...lib.setups.map((s) => ({ name: s.name, title: bare(s.name), description: s.description, isCustom: s.isCustom }))];
  return html`<div class="choice-grid" role="radiogroup" aria-label="Start from">
    ${cards.map((c) => html`<button type="button" key=${c.name || "-blank"} role="radio"
        aria-checked=${chosen === c.name ? "true" : "false"} class="choice-card"
        onClick=${() => onChoose(c.name)}>
      <strong>${c.title}</strong>${c.isCustom && html` <span class="badge">Custom</span>`}
      <span class="note">${c.description || "No description."}</span>
    </button>`)}
  </div>`;
}

function RulesStep({ lib, doc, setDoc, help }) {
  const preset = doc.preset || "rich";
  const fallback = (lib.presets.find((p) => p.name === preset) || {}).rules || {};
  const rules = doc.rules || {};
  const setRules = (v) => {
    const next = { ...doc };
    if (v && Object.keys(v).length) next.rules = v; else delete next.rules;
    setDoc(next);
  };
  const known = new Set(RULE_GROUPS.flatMap(([, f]) => f));
  const other = Object.keys((lib.rulesSchema && lib.rulesSchema.properties) || {}).filter((f) => !known.has(f));
  const groups = [...RULE_GROUPS, ["Pace and other", other]].filter(([, f]) => f.length);
  return html`<div>
    <h3>Length</h3>
    <div class="choice-grid" role="radiogroup" aria-label="Length preset">
      ${lib.presets.map((p) => {
        const entry = help[`preset_${p.name}`] || {};
        return html`<button type="button" key=${p.name} role="radio" class="choice-card"
            aria-checked=${preset === p.name ? "true" : "false"}
            onClick=${() => setDoc({ ...doc, preset: p.name })}>
          <strong>${entry.title || p.name}</strong>
          <span class="note">${entry.intro || "No estimate for this preset yet."}</span>
        </button>`;
      })}
    </div>
    <p class="note">Times are rough estimates, not promises.</p>
    <h3 style="margin-top: 20px">Rules</h3>
    <p class="note">Each rule shows the preset's value until you change it.</p>
    ${groups.map(([title, fields]) => html`<details class="group" key=${title}>
      <summary>${title}</summary>
      <${SchemaForm} schema=${lib.rulesSchema} value=${rules} fallback=${fallback} fields=${fields}
        onChange=${setRules} />
    </details>`)}
  </div>`;
}

function OptionsStep({ lib, doc, setDoc }) {
  const fixed = typeof doc.seed === "number";
  const set = (key, value) => setDoc({ ...doc, [key]: value });
  return html`<div>
    <fieldset class="field">
      <legend class="field-label">Seed</legend>
      <label class="radio"><input type="radio" name="seed" checked=${!fixed}
        onChange=${() => set("seed", "random")} /> Random (a new deal every game)</label>
      <label class="radio"><input type="radio" name="seed" checked=${fixed}
        onChange=${() => set("seed", fixed ? doc.seed : 1)} /> Fixed number</label>
      ${fixed && html`<div><label class="visually-hidden" for="opt-seed">Seed number</label>
        <input id="opt-seed" type="number" min="0" step="1" value=${doc.seed}
          onInput=${(e) => { const n = parseInt(e.currentTarget.value, 10); if (!Number.isNaN(n)) set("seed", n); }} /></div>`}
      <p class="field-help">The seed decides the random parts: who the impostors are, the tasks
        and the bots' moves. Fix it to replay the same deal, for example to compare two AI models
        or personalities on the same game.</p>
    </fieldset>
    <fieldset class="field">
      <legend class="field-label">How the match runs</legend>
      <label class="radio"><input type="radio" name="run" checked=${(doc.run_mode || "autopilot") === "autopilot"}
        onChange=${() => set("run_mode", "autopilot")} /> Autopilot: runs by itself</label>
      <label class="radio"><input type="radio" name="run" checked=${doc.run_mode === "step"}
        onChange=${() => set("run_mode", "step")} /> Step: waits for you to move it forward</label>
      <p class="field-help">You can switch between these during the match.</p>
    </fieldset>
    <${SchemaForm} schema=${lib.setupsSchema} value=${doc} fields=${["memory"]} onChange=${setDoc} />
  </div>`;
}

function ReviewStep({ preview, createErrors }) {
  if (!preview) return html`<p class="note">Checking the setup…</p>`;
  return html`<div>
    ${preview.ok && html`<p class="summary">${preview.summary}</p>`}
    ${preview.errors.length > 0 && html`<div class="message message-error" role="alert">
      <strong>Fix these before starting:</strong>
      <ul>${preview.errors.map((e, i) => html`<li key=${i}>${cleanError(e)}</li>`)}</ul>
      <div class="note">Go back to the step that sets it, or start from another setup.</div></div>`}
    ${preview.warnings.length > 0 && html`<div class="message message-warning">
      <strong>Worth knowing (the game can still start):</strong>
      <ul>${preview.warnings.map((e, i) => html`<li key=${i}>${e}</li>`)}</ul></div>`}
    ${preview.ok && preview.errors.length === 0 && html`<div class="message message-success">
      The setup looks fine. Model servers are contacted when you start.</div>`}
    ${createErrors.length > 0 && html`<div class="message message-error" role="alert">
      <strong>The game could not be created:</strong>
      <ul>${createErrors.map((e, i) => html`<li key=${i}>${cleanError(e)}</li>`)}</ul></div>`}
  </div>`;
}

export function NewGame({ onScreen }) {
  const help = useHelp();
  const [lib, setLib] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [step, setStep] = useState(0);
  const [maxStep, setMaxStep] = useState(0);
  const [chosen, setChosen] = useState(null);
  const [doc, setDoc] = useState(null);
  const [preview, setPreview] = useState(null);
  const [createErrors, setCreateErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);

  const load = () => {
    setLoadError(null);
    loadAll().then(setLib).catch((e) => setLoadError(e.message));
  };
  useEffect(load, []);
  useEffect(() => { onScreen && onScreen(STEPS[step].help); }, [step]);
  useEffect(() => () => onScreen && onScreen(null), []);
  useEffect(() => {
    if (step !== 4 || !doc) return;
    let live = true;
    setPreview(null);
    api("POST", "/api/setups/preview", { doc })
      // A preview answer also has `errors`, so tell it from a rejected request by its `ok`.
      .then((r) => live && setPreview(r && typeof r.ok === "boolean" ? r
        : { ok: false, errors: (r && r.errors) || ["The setup could not be checked."], warnings: [], summary: "" }))
      .catch((e) => live && setPreview({ ok: false, errors: [e.message], warnings: [], summary: "" }));
    return () => { live = false; };
  }, [step, doc]);

  if (loadError) {
    return html`<div class="message message-error" role="alert">Could not load your setups: ${loadError}
      <div><button type="button" class="btn btn-small" onClick=${load}>Try again</button></div></div>`;
  }
  if (!lib) return html`<p class="note">Loading…</p>`;

  const goTo = (i) => { setStep(i); setMaxStep((m) => Math.max(m, i)); setCreateErrors([]); };
  const choose = (name) => {
    const found = lib.setups.find((s) => s.name === name);
    setChosen(name);
    setDoc(clone(found ? found.data : BLANK));
    setMaxStep(0);
  };
  const changeDoc = (next) => { setDoc(next); setCreateErrors([]); };

  const create = async () => {
    setBusy(true);
    setCreateErrors([]);
    try {
      const made = await api("POST", "/api/matches",
        chosen ? { config: doc, setup: chosen } : { config: doc });
      if (isFormError(made)) { setCreateErrors(made.errors); return; }
      const you = (doc.seats || []).find((s) => s.adapter === "human");
      if (you) {
        const joined = await api("POST", `/api/matches/${encodeURIComponent(made.id)}/seats/${encodeURIComponent(you.color)}/join`);
        if (isFormError(joined)) { setCreateErrors(joined.errors); return; }
        try { sessionStorage.setItem(`tip.seat.${made.id}`, JSON.stringify({ color: you.color })); } catch { /* the play screen asks again */ }
      }
      let problem = null;
      try {
        const started = await api("POST", `/api/matches/${encodeURIComponent(made.id)}/start`);
        if (isFormError(started)) problem = started.errors.join(" ");
      } catch (e) {
        problem = e.message;
      }
      if (problem) {
        toast(`The game was created but did not start: ${problem} You can press Start on the next screen once that is sorted out.`,
              "error", 10000);
      }
      if (you) navigate("play", made.id, you.color);
      else navigate("match", made.id);
    } catch (e) {
      setCreateErrors([e.message]);
    } finally {
      setBusy(false);
    }
  };

  const saveSetup = async (name) => {
    const file = name.toLowerCase().replace(/\.yaml$/, "").replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
    if (!file) { setSaveError("Use letters, digits, dashes or underscores."); return; }
    if (lib.setups.some((s) => s.name === `${file}.yaml`)) {
      setSaveError(`There is already a setup called ${file}. Pick another name.`);
      return;
    }
    try {
      const r = await api("PUT", `/api/setups/${encodeURIComponent(file + ".yaml")}/parsed`, { data: doc });
      if (isFormError(r)) { setSaveError(r.errors.map(cleanError).join("\n")); return; }
      forgetStoreNames("setups");
      setLib({ ...lib, setups: [...lib.setups, { name: `${file}.yaml`, isCustom: true, data: clone(doc),
                                                 description: describeSetup(doc, "") }] });
      setSaving(false);
      setSaveError(null);
      toast(`Saved as setup ${file}`);
    } catch (e) {
      setSaveError(e.message);
    }
  };

  const canNext = step === 0 ? doc !== null : true;
  return html`<section class="card wizard" aria-labelledby="wiz-title">
    <${Progress} step=${step} maxStep=${maxStep} onPick=${goTo} />
    <h2 id="wiz-title">${STEPS[step].label}</h2>

    ${step === 0 && html`<${StartStep} lib=${lib} chosen=${chosen} onChoose=${choose} />`}
    ${step === 1 && html`<${SeatGrid} seats=${doc.seats || []} servers=${serverChoices(lib, doc)}
      personalities=${lib.personalities} seatSchema=${lib.seatSchema}
      roles=${doc.roles || { crew: 6, impostor: 2 }}
      onChange=${(seats) => changeDoc({ ...doc, seats })} />`}
    ${step === 2 && html`<${RulesStep} lib=${lib} doc=${doc} setDoc=${changeDoc} help=${help} />`}
    ${step === 3 && html`<${OptionsStep} lib=${lib} doc=${doc} setDoc=${changeDoc} />`}
    ${step === 4 && html`<${ReviewStep} preview=${preview} createErrors=${createErrors} />`}

    <div class="actions wizard-nav">
      ${step > 0 && html`<button type="button" class="btn" onClick=${() => goTo(step - 1)}>Back</button>`}
      ${step < 4 && html`<button type="button" class="btn btn-primary" disabled=${!canNext}
        onClick=${() => goTo(step + 1)}>Next</button>`}
      ${step === 4 && html`
        <button type="button" class="btn" onClick=${() => { setSaveError(null); setSaving(true); }}>Save as setup</button>
        <button type="button" class="btn btn-primary" disabled=${busy || !preview || !preview.ok}
          onClick=${create}>${busy ? "Starting…" : "Create and start"}</button>`}
      ${step === 0 && html`<a class="btn btn-link" href=${href("library", "setups")}>Edit setups in the Library</a>`}
    </div>

    <${ConfirmDialog} open=${saving} title="Save as setup"
      message="Save these choices as a setup you can start from next time."
      input=${{ label: "Setup name", value: chosen ? bare(chosen) + "-copy" : "my-setup" }}
      error=${saveError} confirmLabel="Save"
      onConfirm=${saveSetup} onCancel=${() => { setSaving(false); setSaveError(null); }} />
  </section>`;
}
