// The interface switch of the classic Settings screen: Modern or Classic. Switching reloads the
// page on the same screen; matches keep running on the server and nothing about them changes.
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { switchUiVersion, uiVersion } from "../uiVersion.js";

export function UiVersionPicker() {
  const current = uiVersion();
  return html`<section class="card" aria-labelledby="ui-title">
    <h2 id="ui-title">Interface</h2>
    <p class="note">Choose how the app looks. Both show the same matches and play the same game;
      switching does not change or restart anything.</p>
    <div class="actions" role="radiogroup" aria-label="Interface">
      <button type="button" role="radio" aria-checked=${current === "modern" ? "true" : "false"}
        class=${"btn" + (current === "modern" ? " btn-primary" : "")}
        onClick=${() => current !== "modern" && switchUiVersion("modern")}>Modern</button>
      <button type="button" role="radio" aria-checked=${current === "classic" ? "true" : "false"}
        class=${"btn" + (current === "classic" ? " btn-primary" : "")}
        onClick=${() => current !== "classic" && switchUiVersion("classic")}>Classic</button>
    </div>
  </section>`;
}
