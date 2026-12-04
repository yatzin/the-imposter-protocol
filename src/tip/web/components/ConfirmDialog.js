// A modal question before a destructive or naming action. With `input`, it also asks for a text
// value and passes it to onConfirm.
//   <ConfirmDialog open title message confirmLabel danger input={{label, value}} error
//                  onConfirm=${(value) => ...} onCancel=${() => ...} />
import { html, useEffect, useRef, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";

export function ConfirmDialog({ open, title, message, confirmLabel = "OK", danger = false, input,
                                error, onConfirm, onCancel }) {
  const ref = useRef(null);
  const [value, setValue] = useState("");
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setValue(input?.value ?? "");
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);
  const submit = (e) => {
    e.preventDefault();
    onConfirm(input ? value.trim() : undefined);
  };
  return html`<dialog class="confirm" ref=${ref} aria-labelledby="confirm-title"
      onCancel=${(e) => { e.preventDefault(); onCancel(); }}>
    <form method="dialog" onSubmit=${submit}>
      <h2 id="confirm-title">${title}</h2>
      ${message && html`<p>${message}</p>`}
      ${input && html`<div class="field">
        <label for="confirm-input">${input.label}</label>
        <input id="confirm-input" type="text" value=${value} autocomplete="off"
          onInput=${(e) => setValue(e.currentTarget.value)} />
      </div>`}
      ${error && html`<p class="field-error" role="alert">${error}</p>`}
      <div class="actions">
        <button type="button" class="btn" onClick=${onCancel}>Cancel</button>
        <button type="submit" class=${danger ? "btn btn-danger-solid" : "btn btn-primary"}
          disabled=${input && !value.trim()}>${confirmLabel}</button>
      </div>
    </form>
  </dialog>`;
}
