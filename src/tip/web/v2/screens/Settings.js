// Modern Settings: the interface switch (Modern or Classic), then the API keys and app details
// from the classic screen.
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { ApiKeys, ServerInfo } from "../../views/Settings.js";
import { switchUiVersion, uiVersion } from "../../uiVersion.js";
import { Icon } from "../ui/icons.js";

function Option({ value, title, text, icon, current }) {
  const on = current === value;
  return html`<button type="button" role="radio" aria-checked=${on ? "true" : "false"} class=${"ip-uiopt" + (on ? " is-on" : "")}
      onClick=${() => !on && switchUiVersion(value)}>
    <span class="ip-uiopt-icon"><${Icon} name=${icon} size=${22} /></span>
    <span class="ip-uiopt-main"><span class="ip-uiopt-title">${title}${on ? html` <span class="ip-pill ip-pill--amber">In use</span>` : ""}</span>
      <span class="ip-uiopt-text">${text}</span></span>
  </button>`;
}

export function UiSwitch() {
  const current = uiVersion();
  return html`<section class="ip-card" aria-labelledby="ip-ui-title">
    <h2 class="ip-card-title" id="ip-ui-title"><${Icon} name="expand" size=${18} />Interface</h2>
    <p class="ip-hint">Both show the same matches and play the same game. Switching reloads this page on the
      same screen; running matches carry on untouched and your seat re-joins by itself.</p>
    <div class="ip-uiopts" role="radiogroup" aria-label="Interface">
      <${Option} value="modern" current=${current} icon="station" title="Modern" text="The tactical station HUD: big map, action bar, room intelligence." />
      <${Option} value="classic" current=${current} icon="list" title="Classic" text="The original, simpler screens." />
    </div>
  </section>`;
}

export function SettingsScreen() {
  return html`<div class="ip-page">
    <header class="ip-pagehead"><div><p class="ip-label">Configuration</p><h1 class="ip-pagetitle">Settings</h1></div></header>
    <${UiSwitch} />
    <div class="v2-compat ip-stack"><${ApiKeys} /><${ServerInfo} /></div>
  </div>`;
}
