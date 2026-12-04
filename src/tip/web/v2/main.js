// Entry of the modern interface (loaded by app.js when it is the chosen one). Marks the page as
// modern (the design tokens re-point the classic colors too, for the classic screens it reuses),
// loads its stylesheets, then renders the shell.
import { html, render } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { App } from "./App.js";

const SHEETS = ["tokens", "base", "hud", "map", "panels", "screens", "compat"];

function loadSheets() {
  return Promise.all(SHEETS.map((name) => new Promise((done) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = `/static/v2/css/${name}.css`;
    link.onload = done;
    link.onerror = done; // a missing sheet must not keep the game from opening
    document.head.append(link);
  })));
}

export async function mount(root) {
  document.documentElement.classList.add("ui-modern");
  await loadSheets();
  root.replaceChildren();
  render(html`<${App} />`, root);
}
