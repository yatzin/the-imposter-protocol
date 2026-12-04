// Character avatars: an original "station operative" bust drawn in SVG, tinted with the seat
// color. Each seat color gets its own silhouette (visor and headgear) so players stay apart at
// a glance even for color-blind players, and on the map at token size.
//   <Avatar color size? dead? cloaked? ring? title? pulse? />
// - color: the seat color key ("red", "blue", ...), "_cloaked" or "someone" for an unknown figure;
// - dead: drawn as signal-lost (grey, struck through); ring: an outer ring in the seat color.
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { CLOAKED_KEY } from "../../components/ShipMap.js";

const SILHOUETTE = { // [visor, headgear]
  red: [0, 1], blue: [1, 2], green: [2, 0], pink: [3, 4], orange: [4, 3],
  yellow: [1, 1], black: [2, 2], white: [0, 3], purple: [4, 4], cyan: [3, 0],
};

function hash(text) {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) >>> 0;
  return h;
}

export function seatColor(color) {
  return `var(--seat-${String(color).toLowerCase()}, #6f7e96)`;
}

function silhouette(color) {
  const key = String(color || "").toLowerCase();
  if (SILHOUETTE[key]) return SILHOUETTE[key];
  const h = hash(key);
  return [h % 5, (h >> 3) % 5];
}

function Visor({ kind }) {
  const glass = "ip-av-visor";
  if (kind === 1) return html`<rect class=${glass} x="19" y="25" width="26" height="5" rx="2.5" />`;
  if (kind === 2) return html`<circle class=${glass} cx="32" cy="27.5" r="7" />`;
  if (kind === 3) return html`<g><circle class=${glass} cx="26.5" cy="27.5" r="4.6" /><circle class=${glass} cx="37.5" cy="27.5" r="4.6" /></g>`;
  if (kind === 4) return html`<path class=${glass} d="M18 23.5 32 30l14-6.5v4.5L32 34.5 18 28z" />`;
  return html`<rect class=${glass} x="18" y="22.5" width="28" height="10" rx="5" />`;
}

function Headgear({ kind, fill }) {
  if (kind === 1) return html`<g><path d="M40 12 44 4" stroke=${fill} stroke-width="2" stroke-linecap="round" /><circle cx="44.5" cy="3.8" r="2.2" fill=${fill} /></g>`;
  if (kind === 2) return html`<path d="M27 11c2-5 8-5 10 0z" fill=${fill} />`;
  if (kind === 3) return html`<g fill=${fill}><rect x="13" y="22" width="5" height="11" rx="2" /><rect x="46" y="22" width="5" height="11" rx="2" /></g>`;
  if (kind === 4) return html`<ellipse cx="32" cy="13.5" rx="13" ry="3" fill="none" stroke=${fill} stroke-width="2" />`;
  return null;
}

export function Avatar({ color, size = 40, dead = false, cloaked = false, ring = false, title = null,
                         pulse = false, class: cls = "" }) {
  const unknown = !color || color === "someone" || color === CLOAKED_KEY || cloaked;
  const fill = unknown ? "#5b6576" : seatColor(color);
  const [visor, gear] = unknown ? [0, 0] : silhouette(color);
  const classes = ["ip-avatar", dead && "is-dead", unknown && "is-unknown", pulse && "is-pulse", cls]
    .filter(Boolean).join(" ");
  return html`<svg class=${classes} width=${size} height=${size} viewBox="0 0 64 64"
      role=${title ? "img" : undefined} aria-label=${title || undefined} aria-hidden=${title ? undefined : "true"}
      style=${`--av: ${fill}`}>
    ${title && html`<title>${title}</title>`}
    <circle cx="32" cy="32" r="31" class="ip-av-bg" />
    ${ring && html`<circle cx="32" cy="32" r="30" class="ip-av-ring" />`}
    <g class="ip-av-figure">
      <path d="M10 64c0-13 9.5-21 22-21s22 8 22 21z" fill=${fill} />
      <path d="M10 64c0-13 9.5-21 22-21s22 8 22 21z" class="ip-av-shade" />
      <path d="M24 44h16l-2 6h-12z" class="ip-av-collar" />
      <${Headgear} kind=${gear} fill=${fill} />
      <circle cx="32" cy="27" r="15" fill=${fill} />
      <path d="M32 12a15 15 0 0 1 15 15 15 15 0 0 1-3 9 13 13 0 0 0-12-21z" class="ip-av-shade" />
      <path d="M22 17a13 13 0 0 1 8-4.5" class="ip-av-shine" />
      <${Visor} kind=${visor} />
      ${unknown && html`<text x="32" y="31.5" class="ip-av-q">?</text>`}
    </g>
    ${dead && html`<path d="M14 50 50 14" class="ip-av-strike" />`}
  </svg>`;
}
