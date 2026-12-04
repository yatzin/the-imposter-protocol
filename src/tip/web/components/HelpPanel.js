// Screen help from help.yaml (editable in Library → Help texts).
//   useHelp()                -> {screen: {title, intro, ...}} once loaded, else {}
//   <PageHeader screen />    title + one-line intro + the "?" toggle
//   <HelpPanel screen />     the side panel with the screen's explanation
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api } from "../api.js";

let cache = null;
const listeners = new Set();

function load() {
  if (!cache) {
    cache = api("GET", "/api/ui-help").catch(() => ({}));
  }
  return cache;
}

// Call after help.yaml is saved or reset so every screen picks up the new text.
export function reloadHelp() {
  cache = null;
  load().then((help) => listeners.forEach((fn) => fn(help)));
}

export function useHelp() {
  const [help, setHelp] = useState({});
  useEffect(() => {
    let live = true;
    load().then((h) => live && setHelp(h || {}));
    const fn = (h) => setHelp(h || {});
    listeners.add(fn);
    return () => { live = false; listeners.delete(fn); };
  }, []);
  return help;
}

export function PageHeader({ screen, title, helpOpen, onToggleHelp }) {
  const entry = useHelp()[screen] || {};
  return html`<header class="page-header">
    <div>
      <h1>${title || entry.title || ""}</h1>
      ${entry.intro && html`<p>${entry.intro}</p>`}
    </div>
    <button type="button" class="help-toggle" aria-expanded=${helpOpen ? "true" : "false"}
      aria-controls="help-panel" title="Help for this screen" onClick=${onToggleHelp}>
      ?<span class="visually-hidden"> Help for this screen</span>
    </button>
  </header>`;
}

export function HelpPanel({ screen, onClose }) {
  const entry = useHelp()[screen];
  return html`<aside id="help-panel" class="help-panel" aria-label="Help">
    ${onClose && html`<button type="button" class="btn btn-small help-close" onClick=${onClose}>Close</button>`}
    <h2>${entry?.title || "Help"}</h2>
    ${entry
      ? html`<p>${entry.intro}</p>${entry.details && html`<p>${entry.details}</p>`}`
      : html`<p>There is no help text for this screen yet.</p>`}
    <p class="note">You can change these help texts in Library → Help texts.</p>
  </aside>`;
}
