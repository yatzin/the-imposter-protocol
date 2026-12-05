// A form built from a Pydantic JSON schema (GET /api/schema/<kind>).
//   <SchemaForm schema value onChange errors fields? />
// - numbers (with min/max), enums as selects, booleans as toggles, strings, lists of simple
//   values, lists of objects and nested objects as collapsible groups, name -> value tables;
// - each field's `description` shows under it;
// - fields named personality, endpoint, preset and map are selects filled from that store;
// - only fields the user touches are written; untouched fields show their default;
// - `errors` (strings from the server) show at the top, and next to a field when the message
//   names it;
// - `fields` (optional) limits which top-level fields are shown;
// - `fallback` (optional) is shown for untouched fields instead of the schema defaults (for
//   example the rules a preset sets);
// - `idPrefix` (optional) keeps element ids unique when one page shows several forms.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api } from "../api.js";

const STORE_FIELDS = { personality: "personalities", endpoint: "endpoints", preset: "presets",
                       map: "maps" };
const LONG_TEXT = new Set(["traits", "intro", "details"]);

// ---- store names (shared cache; forget after a save so lists stay current) ----
const storeCache = {};

export function storeNames(kind) {
  if (!storeCache[kind]) {
    storeCache[kind] = api("GET", `/api/${kind}`)
      .then((list) => (list || []).map((item) => item.name))
      .catch(() => { delete storeCache[kind]; return []; });
  }
  return storeCache[kind];
}

export function forgetStoreNames(kind) {
  delete storeCache[kind];
}

// How a setup refers to a store item: maps by path, the others by name without ".yaml".
function storeRef(field, fileName) {
  return field === "map" ? `maps/${fileName}` : fileName.replace(/\.yaml$/, "");
}

// ---- error messages ----
export function cleanError(message) {
  return String(message).split("\n")
    .filter((line) => !line.trim().startsWith("For further information"))
    .map((line) => line.replace(/\s*\[type=.*\]\s*$/, ""))
    .join("\n").trim();
}

// Pydantic lists each problem as a line with the field path, then an indented message.
function fieldErrors(errors) {
  const out = {};
  for (const error of errors || []) {
    const lines = String(error).split("\n");
    for (let i = 0; i + 1 < lines.length; i++) {
      const path = lines[i];
      const next = lines[i + 1];
      if (!path.trim() || /^\s/.test(path) || path.includes(" ") || !/^\s+\S/.test(next)) continue;
      out[path.trim()] = next.trim().replace(/\s*\[type=.*\]\s*$/, "");
    }
  }
  return out;
}

function errorFor(map, path) {
  if (map[path]) return map[path];
  const hit = Object.keys(map).find((p) => path.endsWith("." + p));
  return hit ? map[hit] : null;
}

function hasErrorUnder(map, path) {
  return Object.keys(map).some((p) => p.startsWith(path + ".") || path.endsWith("." + p) || p === path);
}

// ---- schema helpers ----
function lookup(root, ref) {
  const parts = ref.replace(/^#\//, "").split("/");
  return parts.reduce((node, key) => (node ? node[key] : undefined), root) || {};
}

function resolve(root, node) {
  let n = node || {};
  for (let i = 0; i < 10 && (n.$ref || (n.allOf && n.allOf.length === 1)); i++) {
    const { $ref, allOf, ...rest } = n;
    n = { ...($ref ? lookup(root, $ref) : resolve(root, allOf[0])), ...rest };
  }
  return n;
}

function describe(root, raw) {
  let node = resolve(root, raw);
  let nullable = false;
  if (Array.isArray(node.anyOf)) {
    const branches = node.anyOf.map((b) => resolve(root, b));
    const real = branches.filter((b) => b.type !== "null");
    nullable = real.length < branches.length;
    const { anyOf, ...meta } = node;
    node = real.length === 1 ? { ...real[0], ...meta } : { ...meta, union: real };
  }
  return { node, nullable };
}

function isPlainObject(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function fits(node, v) {
  switch (node.type) {
    case "boolean": return typeof v === "boolean";
    case "integer": return Number.isInteger(v);
    case "number": return typeof v === "number";
    case "string": return typeof v === "string";
    case "array": return Array.isArray(v);
    case "object": return isPlainObject(v);
    default: return true;
  }
}

const SIMPLE = new Set(["string", "number", "integer", "boolean"]);

function kindOf(root, node, v) {
  if (node.union) {
    const match = v == null ? null : node.union.find((b) => fits(b, v));
    if (match) return kindOf(root, match, v);
    if (Array.isArray(v) || isPlainObject(v)) return "json";
    return "text";
  }
  if (v != null && node.type && !fits(node, v)) {
    return Array.isArray(v) || isPlainObject(v) ? "json" : "text";
  }
  if (node.enum) return "enum";
  switch (node.type) {
    case "boolean": return "bool";
    case "integer":
    case "number": return "number";
    case "string": return "string";
    case "array": {
      if (Array.isArray(node.prefixItems)) return "tuple";
      const items = describe(root, node.items).node;
      if (items.enum || SIMPLE.has(items.type)) return "list";
      if (items.type === "object" || items.properties) return "objlist";
      return "json";
    }
    case "object": {
      if (node.properties) return "object";
      const extra = node.additionalProperties;
      if (isPlainObject(extra) && Object.keys(extra).length) return "map";
      return "json";
    }
    default:
      return node.properties ? "object" : "json";
  }
}

// The value a cleared field gets: drop the key, or null when "empty" differs from the default.
function emptyValue(node, nullable, required) {
  if (nullable) return node.default === null || node.default === undefined ? undefined : null;
  return required && node.type === "string" ? "" : undefined;
}

function fmt(v) {
  return v === null || v === undefined ? "" : String(v);
}

// An input that keeps what the user typed while it is half-finished.
function useRaw(value, shown, parse) {
  const [raw, setRaw] = useState(fmt(shown));
  useEffect(() => {
    if (parse(raw) !== value) setRaw(fmt(shown));
  }, [value]);
  return [raw, setRaw];
}

// ---- field editors ----
function NumberInput({ id, node, value, shown, nullable, required, onChange, describedBy }) {
  const empty = emptyValue(node, nullable, required);
  const parse = (r) => (r.trim() === "" ? empty : Number(r));
  const [raw, setRaw] = useRaw(value, shown, parse);
  const min = node.minimum ?? node.exclusiveMinimum;
  const max = node.maximum ?? node.exclusiveMaximum;
  return html`<input id=${id} type="number" value=${raw} min=${min} max=${max}
    step=${node.type === "integer" ? 1 : "any"} aria-describedby=${describedBy}
    placeholder=${nullable && shown == null ? "empty" : undefined}
    onInput=${(e) => { const r = e.currentTarget.value; setRaw(r); onChange(parse(r)); }} />`;
}

function TextInput({ id, node, name, value, shown, nullable, required, onChange, describedBy,
                     loose = false }) {
  const empty = emptyValue(node, nullable, required);
  const parse = (r) => {
    if (r === "") return empty;
    if (loose && /^-?\d+(\.\d+)?$/.test(r.trim())) return Number(r);
    return r;
  };
  const [raw, setRaw] = useRaw(value, shown, parse);
  const onInput = (e) => { const r = e.currentTarget.value; setRaw(r); onChange(parse(r)); };
  if (LONG_TEXT.has(name) || raw.includes("\n")) {
    return html`<textarea id=${id} rows="4" value=${raw} aria-describedby=${describedBy}
      onInput=${onInput}></textarea>`;
  }
  return html`<input id=${id} type="text" value=${raw} aria-describedby=${describedBy}
    autocomplete="off" onInput=${onInput} />`;
}

function JsonInput({ id, value, shown, onChange, describedBy, setLocalError }) {
  const show = (v) => (v === undefined ? "" : JSON.stringify(v, null, 2));
  const [raw, setRaw] = useState(show(shown));
  return html`<textarea id=${id} class="json-input" rows="4" spellcheck="false"
    value=${raw} aria-describedby=${describedBy}
    onInput=${(e) => {
      const r = e.currentTarget.value;
      setRaw(r);
      if (!r.trim()) { setLocalError(null); onChange(undefined); return; }
      try {
        onChange(JSON.parse(r));
        setLocalError(null);
      } catch {
        setLocalError("Not finished yet: write this as JSON, for example {\"key\": \"value\"}.");
      }
    }}></textarea>`;
}

// The plain name of a choice: the server's label (`x-labels`), else the value made readable.
function optLabel(node, v) {
  const label = node && node["x-labels"] && node["x-labels"][String(v)];
  if (label) return label;
  const s = String(v).replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// Values named elsewhere in the same document (`x-from`): a map's rooms or its stations.
function fromOptions(ctx, which) {
  const rooms = isPlainObject(ctx.rootValue?.rooms) ? ctx.rootValue.rooms : {};
  if (which === "rooms") return Object.keys(rooms);
  if (which === "stations") {
    return Object.values(rooms).flatMap((list) => (Array.isArray(list) ? list : []))
      .map((s) => s && s.id).filter((s) => typeof s === "string" && s);
  }
  return [];
}

// A select over `options` ({value, label}) that keeps a current value the list does not know.
function ChoiceSelect({ id, label, options, current, allowEmpty, onPick, describedBy }) {
  const known = options.some((o) => o.value === current);
  return html`<select id=${id} value=${current} aria-label=${label} aria-describedby=${describedBy}
      onChange=${(e) => onPick(e.currentTarget.value)}>
    ${(allowEmpty || current === "") && html`<option value="">(none)</option>`}
    ${current !== "" && !known && html`<option value=${current}>${current} (not found)</option>`}
    ${options.map((o) => html`<option key=${o.value} value=${o.value}>${o.label}</option>`)}
  </select>`;
}

function FromSelect({ id, node, shown, nullable, required, onChange, describedBy, ctx }) {
  const options = fromOptions(ctx, node["x-from"]).map((v) => ({ value: v, label: v }));
  return html`<${ChoiceSelect} id=${id} options=${options} current=${fmt(shown)} describedBy=${describedBy}
    allowEmpty=${nullable || !required}
    onPick=${(raw) => onChange(raw === "" ? emptyValue(node, nullable, required) : raw)} />`;
}

function StoreSelect({ id, node, field, value, shown, nullable, required, onChange, describedBy, ctx }) {
  const [names, setNames] = useState(null);
  const store = (node && node["x-store"]) || STORE_FIELDS[field];
  useEffect(() => {
    let live = true;
    storeNames(store).then((list) => live && setNames(list));
    return () => { live = false; };
  }, [store]);
  const options = [...((node && node["x-extra"]) || []),
                   ...(names || []).map((n) => storeRef(field, n))];
  if (store === "endpoints" && isPlainObject(ctx.rootValue?.endpoints)) {
    for (const key of Object.keys(ctx.rootValue.endpoints)) if (!options.includes(key)) options.push(key);
  }
  const current = typeof shown === "string" ? shown : "";
  return html`<select id=${id} value=${current} aria-describedby=${describedBy}
      onChange=${(e) => onChange(e.currentTarget.value === "" ? emptyValue({}, nullable, required)
                                                               : e.currentTarget.value)}>
    ${(nullable || !required || !current) && html`<option value="">(none)</option>`}
    ${current && !options.includes(current) && names
      && html`<option value=${current}>${current} (not found)</option>`}
    ${options.map((o) => html`<option key=${o} value=${o}>${(node && node["x-labels"] && node["x-labels"][o]) || o}</option>`)}
  </select>`;
}

function EnumSelect({ id, node, shown, nullable, onChange, describedBy }) {
  const current = fmt(shown);
  const known = node.enum.some((o) => String(o) === current);
  return html`<select id=${id} value=${current} aria-describedby=${describedBy}
      onChange=${(e) => {
        const raw = e.currentTarget.value;
        if (raw === "") { onChange(nullable ? null : undefined); return; }
        const hit = node.enum.find((o) => String(o) === raw);
        onChange(hit === undefined ? raw : hit);
      }}>
    ${(nullable || shown == null) && html`<option value="">(none)</option>`}
    ${current !== "" && !known && html`<option value=${current}>${current} (not found)</option>`}
    ${node.enum.map((o) => html`<option key=${String(o)} value=${String(o)}>${optLabel(node, o)}</option>`)}
  </select>`;
}

function SimpleList({ id, root, node, shown, onChange, label, ctx }) {
  const items = Array.isArray(shown) ? shown : [];
  const itemNode = describe(root, node.items).node;
  const numeric = itemNode.type === "number" || itemNode.type === "integer";
  const set = (i, v) => onChange(items.map((x, j) => (j === i ? v : x)));
  const choices = itemNode.enum ? itemNode.enum.map((o) => ({ value: String(o), label: optLabel(itemNode, o) }))
    : itemNode["x-from"] ? fromOptions(ctx, itemNode["x-from"]).map((v) => ({ value: v, label: v })) : null;
  const firstChoice = choices && choices.length
    ? (itemNode.enum ? itemNode.enum[0] : choices[0].value) : null;
  // A list of known values (such as the powers in play): every value shown as a checkbox, so a
  // value added since the file was saved is still offered. Values the list holds that are no
  // longer known are kept and shown as "(not found)".
  if (itemNode.enum) {
    const has = new Set(items.map(String));
    const unknown = items.filter((v) => !itemNode.enum.some((o) => String(o) === String(v)));
    const toggle = (o, on) => onChange(on
      ? [...items, o]
      : items.filter((v) => String(v) !== String(o)));
    return html`<div id=${id} class="pick-list" role="group" aria-label=${label}>
      ${itemNode.enum.map((o) => html`<label class="check" key=${String(o)}>
        <input type="checkbox" checked=${has.has(String(o))}
          onChange=${(e) => toggle(o, e.currentTarget.checked)} />
        ${optLabel(itemNode, o)}</label>`)}
      ${unknown.map((v) => html`<label class="check" key=${`x-${v}`}>
        <input type="checkbox" checked onChange=${() => toggle(v, false)} />
        ${String(v)} (not found)</label>`)}
      <div class="row">
        <button type="button" class="btn btn-small" onClick=${() => onChange([...itemNode.enum, ...unknown])}>All</button>
        <button type="button" class="btn btn-small" onClick=${() => onChange([])}>None</button>
      </div>
    </div>`;
  }
  return html`<div id=${id}>
    ${items.length === 0 && html`<p class="note">The list is empty.</p>`}
    ${items.map((item, i) => html`<div class="row" key=${i}>
      ${choices
        ? html`<${ChoiceSelect} label=${`${label} ${i + 1}`} options=${choices} current=${fmt(item)}
            onPick=${(raw) => { const hit = itemNode.enum && itemNode.enum.find((o) => String(o) === raw);
                                set(i, hit === undefined ? raw : hit); }} />`
        : html`<input type=${numeric ? "number" : "text"} aria-label=${`${label} ${i + 1}`}
            value=${fmt(item)} onInput=${(e) => {
              const r = e.currentTarget.value;
              set(i, numeric && r !== "" ? Number(r) : r);
            }} />`}
      <button type="button" class="btn btn-small" onClick=${() => onChange(items.filter((_, j) => j !== i))}
        aria-label=${`Remove ${label} ${i + 1}`}>Remove</button>
    </div>`)}
    <button type="button" class="btn btn-small"
      onClick=${() => onChange([...items, firstChoice !== null ? firstChoice : numeric ? 0 : ""])}>Add</button>
  </div>`;
}

function TupleInput({ id, root, node, shown, onChange, label }) {
  const parts = node.prefixItems.map((p) => describe(root, p).node);
  const items = Array.isArray(shown) ? shown : parts.map(() => "");
  return html`<div class="tuple" id=${id}>
    ${parts.map((p, i) => {
      const numeric = p.type === "number" || p.type === "integer";
      return html`<input key=${i} type=${numeric ? "number" : "text"} value=${fmt(items[i])}
        aria-label=${`${label}, part ${i + 1}`}
        onInput=${(e) => {
          const r = e.currentTarget.value;
          const next = parts.map((_, j) => (j === i ? (numeric && r !== "" ? Number(r) : r) : items[j] ?? ""));
          onChange(next);
        }} />`;
    })}
  </div>`;
}

function itemTitle(item, i) {
  if (isPlainObject(item)) {
    const name = item.color || item.name || item.id;
    if (name) return String(name);
  }
  return `Item ${i + 1}`;
}

function ObjectList({ root, node, path, shown, onChange, errs, ctx }) {
  const items = Array.isArray(shown) ? shown : [];
  const itemRaw = node.items;
  return html`<div>
    ${items.length === 0 && html`<p class="note">Nothing here yet.</p>`}
    ${items.map((item, i) => html`<details class="group" key=${i} open=${hasErrorUnder(errs, `${path}.${i}`)}>
      <summary>${itemTitle(item, i)}</summary>
      <div class="group-body">
        <${Fields} root=${root} raw=${itemRaw} path=${`${path}.${i}`} value=${item}
          onChange=${(v) => onChange(items.map((x, j) => (j === i ? (v ?? {}) : x)))} errs=${errs} ctx=${ctx} />
        <button type="button" class="btn btn-small btn-danger"
          onClick=${() => onChange(items.filter((_, j) => j !== i))}>Remove ${itemTitle(item, i)}</button>
      </div>
    </details>`)}
    <button type="button" class="btn btn-small" onClick=${() => onChange([...items, {}])}>Add</button>
  </div>`;
}

function KeyInput({ value, onRename, label }) {
  const [raw, setRaw] = useState(value);
  useEffect(() => setRaw(value), [value]);
  return html`<input type="text" value=${raw} aria-label=${label} autocomplete="off"
    onInput=${(e) => setRaw(e.currentTarget.value)}
    onChange=${(e) => { const k = e.currentTarget.value.trim(); if (k && k !== value) onRename(k); else setRaw(value); }} />`;
}

function MapInput({ root, node, path, shown, onChange, errs, ctx, label }) {
  const obj = isPlainObject(shown) ? shown : {};
  const entries = Object.entries(obj);
  const valueRaw = node.additionalProperties;
  const valueKind = kindOf(root, describe(root, valueRaw).node, undefined);
  const setEntry = (key, v) => onChange({ ...obj, [key]: v });
  const remove = (key) => { const next = { ...obj }; delete next[key]; onChange(next); };
  const rename = (from, to) => {
    if (to in obj) return;
    onChange(Object.fromEntries(entries.map(([k, v]) => [k === from ? to : k, v])));
  };
  const add = () => {
    let n = entries.length + 1;
    while (`new_${n}` in obj) n++;
    const d = describe(root, valueRaw).node;
    const blank = d.type === "array" ? [] : d.type === "object" || d.properties ? {} : d.default ?? "";
    onChange({ ...obj, [`new_${n}`]: blank });
  };
  const scalar = ["number", "string", "bool", "enum", "text"].includes(valueKind);
  return html`<div>
    ${entries.length === 0 && html`<p class="note">Nothing here yet.</p>`}
    ${entries.map(([key, v]) => scalar
      ? html`<div class="row" key=${key}>
          <${KeyInput} value=${key} label=${`${label}: name`} onRename=${(k) => rename(key, k)} />
          <${Editor} root=${root} raw=${valueRaw} name=${key} path=${`${path}.${key}`} value=${v}
            onChange=${(nv) => setEntry(key, nv)} errs=${errs} ctx=${ctx} bare=${true} />
          <button type="button" class="btn btn-small" onClick=${() => remove(key)}>Remove</button>
        </div>`
      : html`<details class="group" key=${key} open=${hasErrorUnder(errs, `${path}.${key}`)}>
          <summary>${key}</summary>
          <div class="group-body">
            <div class="field"><span class="field-label">Name</span>
              <${KeyInput} value=${key} label=${`${label}: name`} onRename=${(k) => rename(key, k)} /></div>
            ${valueKind === "object"
              ? html`<${Fields} root=${root} raw=${valueRaw} path=${`${path}.${key}`} value=${v}
                  onChange=${(nv) => setEntry(key, nv ?? {})} errs=${errs} ctx=${ctx} />`
              : html`<${Editor} root=${root} raw=${valueRaw} name=${key} path=${`${path}.${key}`} value=${v}
                  onChange=${(nv) => setEntry(key, nv)} errs=${errs} ctx=${ctx} bare=${true} />`}
            <button type="button" class="btn btn-small btn-danger" onClick=${() => remove(key)}>Remove ${key}</button>
          </div>
        </details>`)}
    <button type="button" class="btn btn-small" onClick=${add}>Add</button>
  </div>`;
}

// One field: label, editor, help line, error.
function Editor({ root, raw, name, path, value, fallback, onChange, required = false, errs, ctx,
                  bare = false }) {
  const { node, nullable } = describe(root, raw);
  const [localError, setLocalError] = useState(null);
  const shown = value !== undefined ? value : fallback !== undefined ? fallback : node.default;
  const plainText = (node.type === "string" || node.union) && (shown == null || typeof shown === "string");
  const kind = plainText && (STORE_FIELDS[name] || node["x-store"]) ? "store"
    : plainText && node["x-from"] ? "from" : kindOf(root, node, shown);
  const id = "f-" + (ctx.idPrefix || "") + path.replace(/[^A-Za-z0-9_-]/g, "-");
  const label = node.title || name;
  const helpId = node.description ? `${id}-help` : undefined;
  const error = localError || errorFor(errs, path);
  const common = { id, root, node, name, path, value, shown, nullable, required, onChange,
                   describedBy: helpId, errs, ctx, label, setLocalError };

  let editor;
  if (nullable && shown == null && ["list", "objlist", "map", "object", "tuple"].includes(kind)) {
    editor = html`<div><span class="note">Not set (uses the usual setting). </span>
      <button type="button" class="btn btn-small" onClick=${() => onChange(kind === "map" || kind === "object" ? {} : [])}>
        Set a value</button></div>`;
  } else {
    switch (kind) {
      case "store": editor = html`<${StoreSelect} ...${common} field=${name} />`; break;
      case "from": editor = html`<${FromSelect} ...${common} />`; break;
      case "enum": editor = html`<${EnumSelect} ...${common} />`; break;
      case "bool":
        editor = html`<label class="toggle"><input id=${id} type="checkbox" role="switch" checked=${!!shown}
          aria-describedby=${helpId} onChange=${(e) => onChange(e.currentTarget.checked)} />
          <span>${shown ? "On" : "Off"}</span></label>`;
        break;
      case "number": editor = html`<${NumberInput} ...${common} />`; break;
      case "string": editor = html`<${TextInput} ...${common} />`; break;
      case "text": editor = html`<${TextInput} ...${common} loose=${true} />`; break;
      case "list": editor = html`<${SimpleList} ...${common} />`; break;
      case "tuple": editor = html`<${TupleInput} ...${common} />`; break;
      case "objlist": editor = html`<${ObjectList} ...${common} />`; break;
      case "map": editor = html`<${MapInput} ...${common} />`; break;
      case "object":
        return html`<details class="group" open=${hasErrorUnder(errs, path)}>
          <summary>${label}</summary>
          ${node.description && html`<p class="field-help">${node.description}</p>`}
          <div class="group-body">
            <${Fields} root=${root} raw=${node} path=${path} value=${value} fallback=${shown}
              onChange=${onChange} errs=${errs} ctx=${ctx} />
          </div>
        </details>`;
      default: editor = html`<${JsonInput} ...${common} />`;
    }
  }
  if (bare && ["number", "string", "text", "bool", "enum", "store", "from"].includes(kind)) return editor;
  const labelled = ["bool", "number", "string", "text", "enum", "store", "from", "json"].includes(kind);
  return html`<div class=${"field" + (error ? " has-error" : "")}>
    ${labelled
      ? html`<label for=${id}>${label}${required && html`<span class="required" aria-hidden="true">*</span>`}</label>`
      : html`<span class="field-label">${label}${required && html`<span class="required" aria-hidden="true">*</span>`}</span>`}
    ${editor}
    ${node.description && html`<p class="field-help" id=${helpId}>${node.description}</p>`}
    ${error && html`<p class="field-error">${error}</p>`}
  </div>`;
}

// The fields of one object.
function Fields({ root, raw, path, value, fallback, onChange, errs, ctx, only }) {
  const { node } = describe(root, raw);
  const props = node.properties || {};
  const required = new Set(node.required || []);
  const obj = isPlainObject(value) ? value : {};
  const base = isPlainObject(fallback) ? fallback : isPlainObject(node.default) ? node.default : {};
  const names = Object.keys(props).filter((n) => !only || only.includes(n));
  const set = (key, v) => {
    const next = { ...obj };
    if (v === undefined) delete next[key];
    else next[key] = v;
    onChange(Object.keys(next).length || isPlainObject(value) ? next : undefined);
  };
  return html`${names.map((key) => html`<${Editor} key=${key} root=${root} raw=${props[key]} name=${key}
    path=${path ? `${path}.${key}` : key} value=${obj[key]} fallback=${base[key]}
    required=${required.has(key)} onChange=${(v) => set(key, v)} errs=${errs} ctx=${ctx} />`)}`;
}

export function SchemaForm({ schema, value, onChange, errors, fields, fallback, idPrefix }) {
  if (!schema) return html`<p class="note">Loading the form…</p>`;
  const errs = fieldErrors(errors);
  const list = (errors || []).map(cleanError).filter(Boolean);
  return html`<div class="schema-form">
    ${list.length > 0 && html`<div class="message message-error" role="alert">
      <strong>This could not be saved:</strong>
      <ul>${list.map((e, i) => html`<li key=${i}>${e}</li>`)}</ul>
    </div>`}
    <${Fields} root=${schema} raw=${schema} path="" value=${value || {}} fallback=${fallback}
      onChange=${(v) => onChange(v || {})} errs=${errs} ctx=${{ rootValue: value || {}, idPrefix }} only=${fields} />
  </div>`;
}
