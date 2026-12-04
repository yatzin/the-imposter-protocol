// A plain text editor for prompts and YAML, in a monospace font.
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";

export function TextEditor({ id, label, value, onChange, rows = 22 }) {
  return html`<div class="field">
    <label for=${id} class="visually-hidden">${label}</label>
    <textarea id=${id} class="text-editor" rows=${rows} spellcheck="false" autocomplete="off"
      autocapitalize="off" value=${value} onInput=${(e) => onChange(e.currentTarget.value)}></textarea>
  </div>`;
}
