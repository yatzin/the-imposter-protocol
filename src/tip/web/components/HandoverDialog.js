// "Play auto from here": hand the seat this browser plays to an AI or the built-in bot for the
// rest of the match.
//   <HandoverDialog open onConfirm=${async (body) => ...} onCancel />
// - Reads the saved model servers and personalities from the Library (admin, cookie) only;
//   the handover itself is sent by the caller with the seat token: onConfirm({adapter,
//   endpoint, personality}) resolves to an error message, or nothing when it worked.
// - Defaults: the first model server that passed a test in this browser session, and no
//   personality (a "You" seat has none).
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, ApiError } from "../api.js";
import { testedEndpoints } from "../views/FirstRun.js";

export const BOT = "__bot__";
export const CONFIRM_TEXT = "An AI will play your seat for the rest of this game. You can keep watching from your seat's point of view.";
const bare = (name) => String(name).replace(/\.yaml$/, "");

async function loadChoices() {
  const [servers, people] = await Promise.all([
    api("GET", "/api/endpoints"), api("GET", "/api/personalities")]);
  const endpoints = await Promise.all((servers || []).map(async ({ name }) => {
    const parsed = await api("GET", `/api/endpoints/${encodeURIComponent(name)}/parsed`)
      .catch(() => null);
    return { name: bare(name), adapter: (parsed && parsed.data && parsed.data.adapter) || "openai_compat" };
  }));
  const personalities = (people || []).map(({ name }) => name).filter((n) => n.endsWith(".yaml")).map(bare);
  return { endpoints, personalities };
}

export function HandoverDialog({ open, onConfirm, onCancel }) {
  const ref = useRef(null);
  const [choices, setChoices] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [who, setWho] = useState(BOT);
  const [personality, setPersonality] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    if (!open || choices) return;
    loadChoices().then((c) => {
      setChoices(c);
      const tested = testedEndpoints().find((n) => c.endpoints.some((e) => e.name === n));
      setWho(tested || BOT);
    }).catch((e) => {
      if (!(e instanceof ApiError && e.status === 401)) setLoadError(e.message);
    });
  }, [open]);

  const submit = async (e) => {
    e.preventDefault();
    let body;
    if (who === BOT) body = { adapter: "random" };
    else {
      const ep = choices.endpoints.find((x) => x.name === who);
      body = { adapter: ep.adapter, endpoint: ep.name };
    }
    if (personality) body.personality = personality;
    setBusy(true);
    setError(null);
    const problem = await onConfirm(body);
    setBusy(false);
    if (problem) setError(problem);
  };

  const tested = new Set(testedEndpoints());
  return html`<dialog class="confirm" ref=${ref} aria-labelledby="handover-title"
      onCancel=${(e) => { e.preventDefault(); if (!busy) onCancel(); }}>
    <form method="dialog" onSubmit=${submit}>
      <h2 id="handover-title">Play auto from here</h2>
      <p>${CONFIRM_TEXT}</p>
      ${loadError && html`<p class="field-error" role="alert">The saved model servers could not be
        loaded: ${loadError}. You can still hand your seat to the built-in bot.</p>`}
      <div class="field">
        <label for="handover-who">Who takes over</label>
        <select id="handover-who" value=${who} onChange=${(e) => setWho(e.currentTarget.value)}>
          <option value=${BOT}>Built-in bot (random moves, no AI)</option>
          ${(choices?.endpoints || []).map((ep) => html`<option key=${ep.name} value=${ep.name}>
            ${ep.name} (AI)${tested.has(ep.name) ? " — tested" : ""}</option>`)}
        </select>
        <p class="field-help">An AI player needs its model server running. "Tested" means it passed
          a connection test in this browser session.</p>
      </div>
      <div class="field">
        <label for="handover-personality">Personality</label>
        <select id="handover-personality" value=${personality}
          onChange=${(e) => setPersonality(e.currentTarget.value)}>
          <option value="">None (plain player)</option>
          ${(choices?.personalities || []).map((p) => html`<option key=${p} value=${p}>${p}</option>`)}
        </select>
      </div>
      ${error && html`<p class="field-error" role="alert">${error}</p>`}
      <div class="actions">
        <button type="button" class="btn" disabled=${busy} onClick=${onCancel}>Keep playing myself</button>
        <button type="submit" class="btn btn-primary" disabled=${busy}>
          ${busy ? "Handing over…" : "Hand over my seat"}</button>
      </div>
    </form>
  </dialog>`;
}
