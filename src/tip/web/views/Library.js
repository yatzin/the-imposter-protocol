// Library: edit setups, personalities, prompts, presets, maps, model servers and help texts.
// Each item has a Form tab (built from its schema) and a Text tab; prompts and help texts are
// text only. Save, Reset to default (or Delete for an item you added) and Duplicate.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api, isFormError } from "../api.js";
import { href, navigate } from "../router.js";
import { SchemaForm, cleanError, forgetStoreNames } from "../components/SchemaForm.js";
import { TextEditor } from "../components/TextEditor.js";
import { ConfirmDialog } from "../components/ConfirmDialog.js";
import { reloadHelp } from "../components/HelpPanel.js";
import { toast } from "../components/Toast.js";
import { markEndpointTested } from "./FirstRun.js";

const KINDS = [
  { kind: "setups", label: "Setups", schema: "setups",
    intro: "Saved match setups: who sits in each seat, which ship, and which rules." },
  { kind: "personalities", label: "Personalities", schema: "personalities",
    intro: "How an AI player thinks, talks and votes." },
  { kind: "prompts", label: "Prompts",
    intro: "The instruction texts sent to AI players. Words in {braces} are filled in by the game." },
  { kind: "presets", label: "Presets", schema: "presets", fields: ["rules"],
    intro: "Ready-made rule sets that a setup can start from." },
  { kind: "maps", label: "Maps", schema: "maps",
    intro: "The ships: rooms, corridors, tasks and cameras." },
  { kind: "endpoints", label: "Model servers", schema: "endpoints", test: true,
    intro: "Where AI players get their answers: a model server on the web, or a program on this computer." },
  { kind: "ui", label: "Help texts",
    intro: "The titles and explanations shown at the top of each screen and in the help panel." },
];
const SCHEMA_CACHE = {};

function schemaFor(kind) {
  if (!SCHEMA_CACHE[kind]) {
    SCHEMA_CACHE[kind] = api("GET", `/api/schema/${kind}`).catch((e) => { delete SCHEMA_CACHE[kind]; throw e; });
  }
  return SCHEMA_CACHE[kind];
}

const path = (kind, name, extra = "") => `/api/${kind}/${encodeURIComponent(name)}${extra}`;

function suffixOf(name) {
  const m = /\.[A-Za-z0-9]+$/.exec(name);
  return m ? m[0] : "";
}

export function Library({ kind, name }) {
  const cfg = KINDS.find((k) => k.kind === kind) || KINDS[0];
  const [items, setItems] = useState(null);
  const [listError, setListError] = useState(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let live = true;
    setItems(null);
    setListError(null);
    api("GET", `/api/${cfg.kind}`)
      .then((list) => live && setItems(list || []))
      .catch((e) => live && setListError(e.message));
    return () => { live = false; };
  }, [cfg.kind, version]);

  const refresh = () => { forgetStoreNames(cfg.kind); setVersion((v) => v + 1); };

  return html`<div>
    <div class="tabs" role="navigation" aria-label="Library sections">
      ${KINDS.map((k) => html`<a key=${k.kind} class="tab" href=${href("library", k.kind)}
        aria-current=${k.kind === cfg.kind ? "page" : undefined}>${k.label}</a>`)}
    </div>
    <p class="note">${cfg.intro}</p>
    <div class="library">
      <div class="card" style="padding: 0">
        ${listError
          ? html`<div class="message message-error" role="alert">Could not load the list: ${listError}
              <div><button type="button" class="btn btn-small" onClick=${refresh}>Try again</button></div></div>`
          : items === null
            ? html`<p class="note" style="padding: 12px 16px">Loading…</p>`
            : items.length === 0
              ? html`<p class="note" style="padding: 12px 16px">Nothing here yet.</p>`
              : html`<ul class="item-list">
                  ${items.map((it) => html`<li key=${it.name}>
                    <a href=${href("library", cfg.kind, it.name)}
                      aria-current=${it.name === name ? "page" : undefined}>
                      <span>${it.name}</span>
                      ${it.is_custom && html`<span class="badge"
                        title=${it.has_default ? "You changed this item" : "You added this item"}>Custom</span>`}
                    </a>
                  </li>`)}
                </ul>`}
      </div>
      <div>
        ${name
          ? html`<${ItemEditor} key=${cfg.kind + "/" + name} cfg=${cfg} name=${name}
              items=${items || []} onChanged=${refresh} />`
          : html`<div class="card empty-state">
              <h2>Choose an item</h2>
              <p>Pick an item from the list to see and edit it. To make a new one, open an
                existing item and press Duplicate.</p>
            </div>`}
      </div>
    </div>
  </div>`;
}

function ItemEditor({ cfg, name, items, onChanged }) {
  const formKind = !!cfg.schema && name.endsWith(".yaml");
  const [item, setItem] = useState(null);       // {text, default, is_custom}
  const [loadError, setLoadError] = useState(null);
  const [schema, setSchema] = useState(null);
  const [formValue, setFormValue] = useState(null);
  const [formNote, setFormNote] = useState(null); // why the form is not available
  const [text, setText] = useState("");
  const [tab, setTab] = useState(formKind ? "form" : "text");
  const [dirty, setDirty] = useState(false);
  const [errors, setErrors] = useState([]);
  const [warnings, setWarnings] = useState([]);
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState(null);
  const [dialog, setDialog] = useState(null);   // "reset" | "duplicate" | {switchTo}
  const [dialogError, setDialogError] = useState(null);
  const [loads, setLoads] = useState(0);         // remounts the form after each load
  const listed = items.find((it) => it.name === name);
  const hasDefault = listed ? listed.has_default : item?.default != null;

  const load = async () => {
    setLoadError(null);
    try {
      const got = await api("GET", path(cfg.kind, name));
      setItem(got);
      setText(got.text);
      if (formKind) {
        const [parsed, sch] = await Promise.all([api("GET", path(cfg.kind, name, "/parsed")),
                                                 schemaFor(cfg.schema)]);
        setSchema(sch);
        if (isFormError(parsed)) {
          setFormNote("The form is not available because the text has a problem: "
            + parsed.errors.map(cleanError).join(" ") + " Fix it in the Text tab.");
          setTab("text");
        } else {
          setFormNote(null);
          setFormValue(parsed.data);
        }
      }
      setDirty(false);
      setLoads((n) => n + 1);
    } catch (e) {
      setLoadError(e.status === 404 ? "This item does not exist (it may have been deleted)." : e.message);
    }
  };
  useEffect(() => { load(); }, []);

  const after = (r, done) => {
    if (isFormError(r)) {
      setErrors(r.errors);
      toast("Not saved. See the messages on the page.", "error");
      return false;
    }
    setErrors([]);
    setWarnings(r?.warnings || []);
    toast(done);
    if (cfg.kind === "ui") reloadHelp();
    return true;
  };

  const save = async () => {
    setBusy(true);
    try {
      const r = tab === "form"
        ? await api("PUT", path(cfg.kind, name, "/parsed"), { data: formValue })
        : await api("PUT", path(cfg.kind, name), { text });
      if (after(r, "Saved")) {
        await load();
        onChanged();
      }
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    setDialog(null);
    setBusy(true);
    try {
      await api("DELETE", path(cfg.kind, name));
      if (cfg.kind === "ui") reloadHelp();
      if (hasDefault) {
        toast("Reset to the original");
        setErrors([]);
        await load();
        onChanged();
      } else {
        toast("Deleted");
        onChanged();
        navigate("library", cfg.kind);
      }
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };

  const duplicate = async (raw) => {
    const suffix = suffixOf(name);
    const newName = raw.endsWith(suffix) ? raw : raw + suffix;
    if (items.some((it) => it.name === newName)) {
      setDialogError(`There is already an item called ${newName}. Choose another name.`);
      return;
    }
    try {
      const r = await api("PUT", path(cfg.kind, newName), { text: item.text });
      if (isFormError(r)) {
        setDialogError(r.errors.map(cleanError).join("\n"));
        return;
      }
      setDialog(null);
      toast(`Copied to ${newName}`);
      onChanged();
      navigate("library", cfg.kind, newName);
    } catch (e) {
      setDialogError(e.message);
    }
  };

  const runTest = async () => {
    setTest({ busy: true });
    try {
      const r = await api("POST", path(cfg.kind, name, "/test"));
      setTest(isFormError(r) ? { ok: false, message: r.errors.join(" ") } : r);
      if (!isFormError(r) && r && r.ok) markEndpointTested(name.replace(/\.yaml$/, ""));
    } catch (e) {
      setTest({ ok: false, message: e.message });
    }
  };

  const switchTab = (next) => {
    if (next === tab) return;
    if (dirty) { setDialog({ switchTo: next }); return; }
    setErrors([]);
    setTab(next);
  };
  const discardAndSwitch = async () => {
    const next = dialog.switchTo;
    setDialog(null);
    await load();
    setErrors([]);
    setTab(next);
  };

  if (loadError) {
    return html`<div class="card empty-state"><h2>Could not open ${name}</h2><p>${loadError}</p>
      <a class="btn" href=${href("library", cfg.kind)}>Back to the list</a></div>`;
  }
  if (!item) return html`<div class="card"><p class="note">Loading…</p></div>`;

  return html`<div class="card">
    <div class="editor-head">
      <h2 style="margin: 0">${name} ${item.is_custom && html`<span class="badge">Custom</span>`}</h2>
      <div class="actions">
        <button type="button" class="btn btn-primary" disabled=${!dirty || busy} onClick=${save}>Save</button>
        <button type="button" class="btn btn-danger" disabled=${!item.is_custom || busy}
          title=${item.is_custom ? "" : "This item has not been changed"}
          onClick=${() => setDialog("reset")}>${hasDefault ? "Reset to default" : "Delete"}</button>
        <button type="button" class="btn" disabled=${busy}
          onClick=${() => { setDialogError(null); setDialog("duplicate"); }}>Duplicate</button>
      </div>
    </div>
    <p class="note">Changes apply to games created after you save.</p>

    ${cfg.test && html`<div class="actions" style="margin-bottom: 12px">
      <button type="button" class="btn" disabled=${test?.busy} onClick=${runTest}>
        ${test?.busy ? "Testing…" : "Test connection"}</button>
      <span class="note">Tests the saved settings. Save first if you changed something.</span>
    </div>
    ${test && !test.busy && html`<div class=${"message " + (test.ok ? "message-success" : "message-error")}
      role="status">${test.message}</div>`}`}

    ${formKind && html`<div class="tabs" role="tablist" aria-label="Edit as">
      <button type="button" role="tab" class="tab" aria-selected=${tab === "form" ? "true" : "false"}
        disabled=${!!formNote} onClick=${() => switchTab("form")}>Form</button>
      <button type="button" role="tab" class="tab" aria-selected=${tab === "text" ? "true" : "false"}
        onClick=${() => switchTab("text")}>Text</button>
    </div>`}
    ${formNote && html`<div class="message message-warning">${formNote}</div>`}
    ${warnings.length > 0 && html`<div class="message message-warning" role="status">
      <strong>Saved, with warnings:</strong><ul>${warnings.map((w, i) => html`<li key=${i}>${w}</li>`)}</ul></div>`}

    ${tab === "form" && formValue
      ? html`<${SchemaForm} key=${loads} schema=${schema} value=${formValue} errors=${errors} fields=${cfg.fields}
          onChange=${(v) => { setFormValue(v); setDirty(true); }} />`
      : html`
        ${errors.length > 0 && html`<div class="message message-error" role="alert">
          <strong>This could not be saved:</strong>
          <ul>${errors.map((e, i) => html`<li key=${i}>${cleanError(e)}</li>`)}</ul></div>`}
        <${TextEditor} key=${loads} id="item-text" label=${`Text of ${name}`} value=${text}
          onChange=${(v) => { setText(v); setDirty(true); }} />`}

    <${ConfirmDialog} open=${dialog === "reset"} danger=${true}
      title=${hasDefault ? "Reset to default?" : "Delete this item?"}
      message=${hasDefault
        ? `Your changes to ${name} will be removed and the original comes back. This cannot be undone.`
        : `${name} will be deleted. This cannot be undone.`}
      confirmLabel=${hasDefault ? "Reset" : "Delete"} onConfirm=${reset} onCancel=${() => setDialog(null)} />
    <${ConfirmDialog} open=${dialog === "duplicate"} title="Duplicate"
      message=${`Make a copy of the saved version of ${name}.`}
      input=${{ label: "Name for the copy", value: name.replace(/\.[^.]+$/, "") + "-copy" }}
      error=${dialogError} confirmLabel="Make copy" onConfirm=${duplicate}
      onCancel=${() => setDialog(null)} />
    <${ConfirmDialog} open=${!!dialog?.switchTo} title="Discard unsaved changes?"
      message="You have changes that are not saved. Switching tabs will throw them away."
      confirmLabel="Discard changes" danger=${true} onConfirm=${discardAndSwitch}
      onCancel=${() => setDialog(null)} />
  </div>`;
}
