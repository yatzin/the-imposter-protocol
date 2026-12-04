// Settings: API keys (names and whether each is set; values are never shown), server info and
// version.
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, isFormError } from "../api.js";
import { ConfirmDialog } from "../components/ConfirmDialog.js";
import { cleanError } from "../components/SchemaForm.js";
import { toast } from "../components/Toast.js";
import { UiVersionPicker } from "../components/UiVersionPicker.js";

// Key names the saved model servers ask for: {KEY_NAME: ["server.yaml", ...]}.
async function neededKeys() {
  const out = {};
  const servers = (await api("GET", "/api/endpoints")) || [];
  await Promise.all(servers.map(async ({ name }) => {
    const got = await api("GET", `/api/endpoints/${encodeURIComponent(name)}/parsed`);
    const key = got && got.data && got.data.api_key_env;
    if (typeof key === "string" && key) (out[key] = out[key] || []).push(name);
  }));
  return out;
}

export function ApiKeys() {
  const [rows, setRows] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [keyName, setKeyName] = useState("");
  const [keyValue, setKeyValue] = useState("");
  const [errors, setErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(null);
  const valueRef = useRef(null);

  const load = async () => {
    setLoadError(null);
    try {
      const [keys, needed] = await Promise.all([api("GET", "/api/secrets"),
                                                neededKeys().catch(() => ({}))]);
      const set = new Set((keys || []).filter((k) => k.set).map((k) => k.name));
      const names = [...new Set([...set, ...Object.keys(needed)])].sort();
      setRows(names.map((n) => ({ name: n, set: set.has(n), usedBy: needed[n] || [] })));
    } catch (e) {
      setLoadError(e.message);
    }
  };
  useEffect(() => { load(); }, []);

  const pick = (name) => {
    setKeyName(name);
    setKeyValue("");
    setErrors([]);
    valueRef.current?.focus();
  };

  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api("PUT", `/api/secrets/${encodeURIComponent(keyName.trim())}`, { value: keyValue });
      if (isFormError(r)) {
        setErrors(r.errors);
        return;
      }
      setErrors([]);
      setKeyValue("");
      setKeyName("");
      toast(`Key ${r.name} saved`);
      await load();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setKeyValue("");
      setBusy(false);
    }
  };

  const remove = async () => {
    const name = removing;
    setRemoving(null);
    try {
      const r = await api("DELETE", `/api/secrets/${encodeURIComponent(name)}`);
      if (isFormError(r)) { toast(r.errors.join(" "), "error"); return; }
      toast(`Key ${name} removed`);
      await load();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  return html`<section class="card" aria-labelledby="keys-title">
    <h2 id="keys-title">API keys</h2>
    <p class="note">Some model servers need a secret key. Keys are kept on this computer and are
      never shown again after you save them.</p>
    ${loadError && html`<div class="message message-error" role="alert">Could not load the keys: ${loadError}
      <div><button type="button" class="btn btn-small" onClick=${load}>Try again</button></div></div>`}
    ${rows === null && !loadError && html`<p class="note">Loading…</p>`}
    ${rows && rows.length === 0 && html`<p>No keys yet. If a model server needs one, add it below.</p>`}
    ${rows && rows.length > 0 && html`<table class="list">
      <thead><tr><th scope="col">Name</th><th scope="col">Status</th><th scope="col"><span class="visually-hidden">Actions</span></th></tr></thead>
      <tbody>
        ${rows.map((r) => html`<tr key=${r.name}>
          <td><span class="mono">${r.name}</span>
            ${r.usedBy.length > 0 && html`<div class="note">Used by ${r.usedBy.join(", ")}</div>`}</td>
          <td>${r.set ? html`<span class="badge badge-success">Set</span>`
                      : html`<span class="badge badge-muted">Not set</span>`}</td>
          <td><div class="actions">
            <button type="button" class="btn btn-small" onClick=${() => pick(r.name)}>
              ${r.set ? "Replace" : "Add"}</button>
            ${r.set && html`<button type="button" class="btn btn-small btn-danger"
              onClick=${() => setRemoving(r.name)}>Remove</button>`}
          </div></td>
        </tr>`)}
      </tbody>
    </table>`}

    <h3 style="margin-top: 20px">Add or replace a key</h3>
    <form onSubmit=${save} autocomplete="off">
      <div class="field">
        <label for="key-name">Key name</label>
        <input id="key-name" type="text" value=${keyName} autocomplete="off" spellcheck="false"
          aria-describedby="key-name-help"
          onInput=${(e) => setKeyName(e.currentTarget.value.toUpperCase())} />
        <p class="field-help" id="key-name-help">Capital letters, digits and underscores, for
          example OPENAI_API_KEY. Use the name your model server asks for.</p>
      </div>
      <div class="field">
        <label for="key-value">Key</label>
        <input id="key-value" type="password" ref=${valueRef} value=${keyValue}
          autocomplete="new-password" spellcheck="false" aria-describedby="key-value-help"
          onInput=${(e) => setKeyValue(e.currentTarget.value)} />
        <p class="field-help" id="key-value-help">Paste the key. Spaces and line breaks at the
          ends are removed. Saving replaces any key already saved under this name.</p>
      </div>
      ${errors.length > 0 && html`<div class="message message-error" role="alert">
        ${errors.map((e, i) => html`<div key=${i}>${cleanError(e)}</div>`)}</div>`}
      <button type="submit" class="btn btn-primary" disabled=${busy || !keyName.trim() || !keyValue}>
        Save key</button>
    </form>

    <${ConfirmDialog} open=${!!removing} danger=${true} title="Remove this key?"
      message=${`The key ${removing || ""} will be deleted from this computer. Model servers that use it will stop working until you add it again.`}
      confirmLabel="Remove" onConfirm=${remove} onCancel=${() => setRemoving(null)} />
  </section>`;
}

export function ServerInfo() {
  const [info, setInfo] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api("GET", "/api/ui-info").then(setInfo).catch((e) => setError(e.message));
  }, []);
  return html`<section class="card" aria-labelledby="server-title">
    <h2 id="server-title">This app</h2>
    ${error && html`<div class="message message-error" role="alert">Could not load the details: ${error}</div>`}
    <dl class="info">
      <dt>Address</dt><dd>${location.origin}</dd>
      <dt>Data folder</dt><dd>${info ? info.data_dir : "…"}</dd>
      <dt>Matches folder</dt><dd>${info ? info.matches_dir : "…"}</dd>
      <dt>Version</dt><dd>${info ? info.version : "…"}</dd>
    </dl>
  </section>`;
}

export function Settings() {
  return html`<div>
    <${UiVersionPicker} />
    <${ApiKeys} />
    <${ServerInfo} />
  </div>`;
}
