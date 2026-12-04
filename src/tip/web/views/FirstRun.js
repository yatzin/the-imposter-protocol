// The first-run guide on Home, in three steps: (1) what this app is, (2) connect a model server
// or choose bots only, (3) start a quick test game (bots only) and go to its live screen.
// It shows while no API key is saved and no model server has passed a test in this browser
// (a flag in localStorage), unless the guide was finished or skipped.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, isFormError } from "../api.js";
import { navigate } from "../router.js";
import { cleanError } from "../components/SchemaForm.js";
import { useHelp } from "../components/HelpPanel.js";

const TESTED_KEY = "tip.endpointTested";
const DONE_KEY = "tip.firstRunDone";
const QUICK_SETUP = "bots-classic";

function readFlag(key) {
  try { return localStorage.getItem(key) === "1"; } catch { return false; }
}

function writeFlag(key) {
  try { localStorage.setItem(key, "1"); } catch { /* storage blocked: the guide shows again */ }
}

const TESTED_NAMES_KEY = "tip.endpointsTested"; // sessionStorage: servers tested in this session

// Call after a model server passes its connection test.
export function markEndpointTested(name) {
  writeFlag(TESTED_KEY);
  if (!name) return;
  try {
    const names = testedEndpoints().filter((n) => n !== name);
    sessionStorage.setItem(TESTED_NAMES_KEY, JSON.stringify([...names, name]));
  } catch { /* storage blocked: no default server in the handover dialog */ }
}

// Names of the model servers that passed a test in this browser session, oldest first.
export function testedEndpoints() {
  try {
    const list = JSON.parse(sessionStorage.getItem(TESTED_NAMES_KEY) || "[]");
    return Array.isArray(list) ? list.filter((n) => typeof n === "string") : [];
  } catch {
    return [];
  }
}

export function markFirstRunDone() {
  writeFlag(DONE_KEY);
}

// True when the guide should show. `secrets` is the GET /api/secrets list.
export function needsFirstRun(secrets) {
  if (readFlag(DONE_KEY) || readFlag(TESTED_KEY)) return false;
  return !(secrets || []).some((k) => k.set);
}

const STEPS = ["What this is", "Connect a model server", "Quick test game"];

function Progress({ step }) {
  return html`<ol class="steps" aria-label="Steps">
    ${STEPS.map((label, i) => html`<li key=${label} class=${i < step ? "done" : ""}
      aria-current=${i === step ? "step" : undefined}>
      <span class="step-number">${i + 1}</span><span>${label}</span></li>`)}
  </ol>`;
}

function About({ onNext, onSkip }) {
  return html`<div>
    <h2>What this is</h2>
    <p>The Impostor Protocol is a game of hidden roles on a spaceship. Eight players walk the
      ship doing tasks. A few of them are secretly impostors who try to remove the others
      without being caught. When a body is found, everyone meets, talks and votes someone out.</p>
    <p>The players can be AI models, simple built-in bots, or you. You can play a seat
      yourself, or just watch the AI players argue it out.</p>
    <div class="actions">
      <button type="button" class="btn btn-primary" onClick=${onNext}>Next</button>
      <button type="button" class="btn btn-link" onClick=${onSkip}>Skip the guide</button>
    </div>
  </div>`;
}

function Connect({ onNext, onBack }) {
  const [servers, setServers] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [picked, setPicked] = useState("");
  const [keyName, setKeyName] = useState(null);
  const [keyValue, setKeyValue] = useState("");
  const [keyErrors, setKeyErrors] = useState([]);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api("GET", "/api/endpoints")
      .then((list) => {
        const names = (list || []).map((s) => s.name);
        setServers(names);
        if (names.length) setPicked(names[0]);
      })
      .catch((e) => setLoadError(e.message));
  }, []);

  useEffect(() => {
    setKeyName(null);
    setResult(null);
    setKeyValue("");
    setKeyErrors([]);
    if (!picked) return;
    api("GET", `/api/endpoints/${encodeURIComponent(picked)}/parsed`)
      .then((r) => setKeyName((r && r.data && r.data.api_key_env) || null))
      .catch(() => setKeyName(null));
  }, [picked]);

  const test = async () => {
    setBusy(true);
    setResult(null);
    try {
      if (keyName && keyValue) {
        const saved = await api("PUT", `/api/secrets/${encodeURIComponent(keyName)}`, { value: keyValue });
        setKeyValue("");
        if (isFormError(saved)) { setKeyErrors(saved.errors); return; }
        setKeyErrors([]);
      }
      const r = await api("POST", `/api/endpoints/${encodeURIComponent(picked)}/test`);
      const out = isFormError(r) ? { ok: false, message: r.errors.join(" ") } : r;
      if (out.ok) markEndpointTested(picked.replace(/\.yaml$/, ""));
      setResult(out);
    } catch (e) {
      setResult({ ok: false, message: e.message });
    } finally {
      setBusy(false);
    }
  };

  const label = (name) => name.replace(/\.yaml$/, "");
  return html`<div>
    <h2>Connect a model server</h2>
    <p>AI players get their answers from a model server: a program on this computer or your
      network, or a service on the web. Pick one of your saved servers and test it. If you have
      none yet, start with bots: you can add a server later in Library → Model servers.</p>
    ${loadError && html`<div class="message message-error" role="alert">Could not load the model servers: ${loadError}</div>`}
    ${servers === null && !loadError && html`<p class="note">Loading…</p>`}
    ${servers && servers.length === 0 && html`<p class="note">No model servers are saved yet.</p>`}
    ${servers && servers.length > 0 && html`<div class="field">
      <label for="fr-server">Model server</label>
      <select id="fr-server" value=${picked} onChange=${(e) => setPicked(e.currentTarget.value)}>
        ${servers.map((n) => html`<option key=${n} value=${n}>${label(n)}</option>`)}
      </select>
    </div>
    ${keyName && html`<div class="field">
      <label for="fr-key">Key for ${label(picked)}</label>
      <input id="fr-key" type="password" value=${keyValue} autocomplete="new-password"
        spellcheck="false" aria-describedby="fr-key-help"
        onInput=${(e) => setKeyValue(e.currentTarget.value)} />
      <p class="field-help" id="fr-key-help">This server needs a key saved as
        <span class="mono">${keyName}</span>. Paste it here; it is kept on this computer and
        never shown again. Leave it empty if you saved it already in Settings.</p>
      ${keyErrors.length > 0 && html`<p class="field-error" role="alert">${keyErrors.map(cleanError).join(" ")}</p>`}
    </div>`}
    <div class="actions">
      <button type="button" class="btn" disabled=${busy || !picked} onClick=${test}>
        ${busy ? "Testing…" : "Test connection"}</button>
    </div>
    ${result && html`<div class=${"message " + (result.ok ? "message-success" : "message-error")}
      role="status">${result.message}</div>`}`}
    <div class="actions wizard-nav">
      <button type="button" class="btn" onClick=${onBack}>Back</button>
      <button type="button" class=${result && result.ok ? "btn btn-primary" : "btn"} onClick=${onNext}>
        ${result && result.ok ? "Next" : "Bots only for now"}</button>
    </div>
  </div>`;
}

function QuickGame({ onBack, onSkip }) {
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState([]);
  const start = async () => {
    setBusy(true);
    setErrors([]);
    try {
      const made = await api("POST", "/api/matches",
        { config: QUICK_SETUP, overrides: { run_mode: "autopilot" } });
      if (isFormError(made)) { setErrors(made.errors); return; }
      const started = await api("POST", `/api/matches/${encodeURIComponent(made.id)}/start`);
      if (isFormError(started)) { setErrors(started.errors); return; }
      markFirstRunDone();
      navigate("match", made.id);
    } catch (e) {
      setErrors([e.message]);
    } finally {
      setBusy(false);
    }
  };
  return html`<div>
    <h2>Start a quick test game</h2>
    <p>This game has eight simple bots and no AI, so it needs no model server and finishes in
      seconds. It is a good way to see the live screen before you set up a real game.</p>
    ${errors.length > 0 && html`<div class="message message-error" role="alert">
      <strong>The game could not start:</strong>
      <ul>${errors.map((e, i) => html`<li key=${i}>${cleanError(e)}</li>`)}</ul></div>`}
    <div class="actions wizard-nav">
      <button type="button" class="btn" onClick=${onBack}>Back</button>
      <button type="button" class="btn btn-primary" disabled=${busy} onClick=${start}>
        ${busy ? "Starting…" : "Start the test game"}</button>
      <button type="button" class="btn btn-link" onClick=${onSkip}>Go to Home instead</button>
    </div>
  </div>`;
}

export function FirstRun({ onDone }) {
  const [step, setStep] = useState(0);
  const intro = useHelp().first_run;
  const skip = () => { markFirstRunDone(); onDone(); };
  return html`<section class="card" aria-labelledby="fr-title">
    <h2 id="fr-title" class="visually-hidden">${intro?.title || "Welcome"}</h2>
    ${intro && html`<p class="note">${intro.intro}</p>`}
    <${Progress} step=${step} />
    ${step === 0 && html`<${About} onNext=${() => setStep(1)} onSkip=${skip} />`}
    ${step === 1 && html`<${Connect} onNext=${() => setStep(2)} onBack=${() => setStep(0)} />`}
    ${step === 2 && html`<${QuickGame} onBack=${() => setStep(1)} onSkip=${skip} />`}
  </section>`;
}
