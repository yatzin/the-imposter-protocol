// Small building blocks of the modern interface. Presentation only: no server calls.
//   <Btn variant? size? icon? ...>       variant: primary | ghost | danger | quiet | signal
//   <Pill tone? icon?>                    tone: neutral | amber | cyan | red | green | violet
//   <Meter value max tone? label?>        a segmented progress bar
//   <Section title icon? aside?>          a labelled block inside a panel
//   <Tabs tabs value onChange />          tabs: [[key, label, badge?]]
//   <Drawer open onClose title side?>     a sliding sheet over the page (Escape closes)
//   <Overlay open onClose label>          a centered dialog with a dimmed backdrop
//   <Empty icon title>text</Empty>
import { html, useEffect, useRef } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { Icon } from "./icons.js";

export function Btn({ variant = "ghost", size = "md", icon = null, iconRight = null, children,
                      class: cls = "", type = "button", ...rest }) {
  return html`<button type=${type} class=${`ip-btn ip-btn--${variant} ip-btn--${size} ${cls}`} ...${rest}>
    ${icon && html`<${Icon} name=${icon} size=${size === "sm" ? 15 : 17} />`}
    ${children != null && children !== false && html`<span class="ip-btn-label">${children}</span>`}
    ${iconRight && html`<${Icon} name=${iconRight} size=${15} />`}
  </button>`;
}

export function LinkBtn({ variant = "ghost", size = "md", icon = null, children, href, class: cls = "", ...rest }) {
  return html`<a href=${href} class=${`ip-btn ip-btn--${variant} ip-btn--${size} ${cls}`} ...${rest}>
    ${icon && html`<${Icon} name=${icon} size=${size === "sm" ? 15 : 17} />`}
    ${children != null && html`<span class="ip-btn-label">${children}</span>`}
  </a>`;
}

export function Pill({ tone = "neutral", icon = null, children, class: cls = "", title }) {
  return html`<span class=${`ip-pill ip-pill--${tone} ${cls}`} title=${title}>
    ${icon && html`<${Icon} name=${icon} size=${13} />`}${children}</span>`;
}

export function Meter({ value = 0, max = 1, tone = "green", label = null, segments = null }) {
  const total = Math.max(1, Number(max) || 1);
  const pct = Math.max(0, Math.min(100, (Number(value) / total) * 100));
  const n = segments ?? (total <= 24 ? total : 0);
  return html`<div class=${`ip-meter ip-meter--${tone}`} role="meter" aria-valuemin="0"
      aria-valuemax=${total} aria-valuenow=${value} aria-label=${label || undefined}>
    <div class="ip-meter-fill" style=${`width: ${pct}%`}></div>
    ${n > 1 && html`<div class="ip-meter-ticks" style=${`--n: ${n}`}></div>`}
  </div>`;
}

export function Section({ title, icon = null, aside = null, children, class: cls = "" }) {
  return html`<section class=${"ip-section " + cls}>
    <header class="ip-section-head">
      <h3 class="ip-label">${icon && html`<${Icon} name=${icon} size=${14} />`}${title}</h3>
      ${aside && html`<div class="ip-section-aside">${aside}</div>`}
    </header>
    ${children}
  </section>`;
}

export function Tabs({ tabs, value, onChange, label = "Views" }) {
  return html`<div class="ip-tabs" role="tablist" aria-label=${label}>
    ${tabs.map(([key, text, badge]) => html`<button key=${key} type="button" role="tab"
        class=${"ip-tab" + (value === key ? " is-on" : "")} aria-selected=${value === key ? "true" : "false"}
        onClick=${() => onChange(key)}>
      <span>${text}</span>${badge ? html`<span class="ip-tab-badge">${badge}</span>` : null}
    </button>`)}
  </div>`;
}

function useEscape(open, onClose) {
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") onClose && onClose(); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [open, onClose]);
}

export function Drawer({ open, onClose, title, icon = null, side = "right", wide = false, children, footer = null }) {
  useEscape(open, onClose);
  const box = useRef(null);
  useEffect(() => { if (open && box.current) box.current.focus(); }, [open]);
  return html`<aside class=${`ip-drawer ip-drawer--${side}${open ? " is-open" : ""}${wide ? " is-wide" : ""}`}
      aria-hidden=${open ? "false" : "true"} aria-label=${title} tabindex="-1" ref=${box}
      inert=${open ? undefined : true}>
    <header class="ip-drawer-head">
      <h2 class="ip-drawer-title">${icon && html`<${Icon} name=${icon} size=${18} />`}${title}</h2>
      <button type="button" class="ip-iconbtn" aria-label="Close" onClick=${onClose}><${Icon} name="close" /></button>
    </header>
    <div class="ip-drawer-body">${open && children}</div>
    ${footer && html`<footer class="ip-drawer-foot">${footer}</footer>`}
  </aside>`;
}

export function Overlay({ open, onClose = null, label, children, class: cls = "" }) {
  useEscape(open && !!onClose, onClose);
  if (!open) return null;
  return html`<div class=${"ip-overlay " + cls} role="dialog" aria-modal="true" aria-label=${label}>
    <div class="ip-overlay-backdrop" onClick=${onClose || undefined}></div>
    <div class="ip-overlay-card">${children}</div>
  </div>`;
}

export function Empty({ icon = "info", title, children }) {
  return html`<div class="ip-empty">
    <${Icon} name=${icon} size=${28} />
    <p class="ip-empty-title">${title}</p>
    ${children && html`<p class="ip-empty-text">${children}</p>`}
  </div>`;
}

// "red" -> "Red"; "do_task" -> "Do task"
export function plain(text) {
  const s = String(text ?? "").replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
