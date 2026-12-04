// Short messages after save, reset and similar actions. Call toast("Saved"); render <ToastHost />
// once near the top of the app.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";

const listeners = new Set();
let nextId = 1;

export function toast(message, kind = "info", ms = 4000) {
  const item = { id: nextId++, message, kind };
  listeners.forEach((fn) => fn(item, ms));
}

export function ToastHost() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    const add = (item, ms) => {
      setItems((list) => [...list, item]);
      setTimeout(() => setItems((list) => list.filter((t) => t.id !== item.id)), ms);
    };
    listeners.add(add);
    return () => listeners.delete(add);
  }, []);
  return html`<div class="toasts" role="status" aria-live="polite">
    ${items.map((t) => html`<div key=${t.id} class=${"toast" + (t.kind === "error" ? " toast-error" : "")}>
      ${t.message}</div>`)}
  </div>`;
}
