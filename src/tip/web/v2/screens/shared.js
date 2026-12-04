// Pieces shared by the modern screens.
//   <MapTools onDirectory onBriefing? />   the map's corner controls
//   <Legend />                             what the map's marks mean
//   when(created) -> a local date/time string
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { Icon } from "../ui/icons.js";

export function when(created) {
  if (!created) return "";
  const d = new Date(created);
  return Number.isNaN(d.getTime()) ? String(created) : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function Legend() {
  return html`<div class="ip-legend" role="note">
    <div><span class="ip-legend-here"></span>Your room</div>
    <div><span class="ip-legend-sel"></span>Selected room</div>
    <div><span class="ip-legend-alarm"></span>Sabotage repair point</div>
    <div><span class="ip-legend-cam"><${Icon} name="camera" size=${12} /></span>Camera-watched corridor</div>
    <div><span class="ip-legend-vent"></span>Vent link (impostor knowledge)</div>
    <div><span class="ip-legend-body"></span>Body</div>
    <p class="ip-dim">Click a room for its intelligence; click a player for details.</p>
  </div>`;
}

export function MapTools({ onDirectory, onBriefing = null }) {
  const [legend, setLegend] = useState(false);
  return html`<div class="ip-maptools">
    <button type="button" class="ip-mapbtn" onClick=${onDirectory} title="Station directory: every room and what it offers">
      <${Icon} name="station" size=${17} /><span>Directory</span></button>
    ${onBriefing && html`<button type="button" class="ip-mapbtn" onClick=${onBriefing} title="Everything the game told you for this turn">
      <${Icon} name="brief" size=${17} /><span>Briefing</span></button>`}
    <button type="button" class=${"ip-mapbtn" + (legend ? " is-on" : "")} aria-expanded=${legend ? "true" : "false"}
      onClick=${() => setLegend(!legend)} title="Map legend"><${Icon} name="help" size=${17} /><span class="visually-hidden">Legend</span></button>
    ${legend && html`<${Legend} />`}
  </div>`;
}
