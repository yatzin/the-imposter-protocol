// The match HUD frame and its top status bar. Layout only: the screens fill the slots.
//   <HudFrame top left center right leftOpen rightOpen />   (one viewport tall; panels scroll
//                                                           inside themselves, never the page)
//   <StatusBar title phase view status alerts controls extra connection backHref />
import { html } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { roundLabel } from "../../rounds.js";
import { Icon, sabotageIcon } from "../ui/icons.js";
import { Meter, plain } from "../ui/kit.js";

const PHASE = { setup: ["Briefing", "neutral"], free_roam: ["Free roam", "cyan"], meeting: ["Meeting", "violet"],
                voting: ["Voting", "violet"], ended: ["Over", "neutral"] };

export function HudFrame({ top, left, center, right, mode = "", leftLabel = "Dossier", rightLabel = "Comms" }) {
  return html`<div class=${"ip-hud " + mode}>
    <div class="ip-hud-top">${top}</div>
    <aside class="ip-hud-left ip-panel" aria-label=${leftLabel}>${left}</aside>
    <main class="ip-hud-center" id="main">${center}</main>
    <aside class="ip-hud-right ip-panel" aria-label=${rightLabel}>${right}</aside>
  </div>`;
}

export function StatusBar({ title, view, status, controls = null, extra = null, connection = null, backHref = "#/matches",
                            subtitle = null }) {
  const phaseKey = view?.phase || status?.phase;
  const [phase, tone] = PHASE[phaseKey] || [plain(phaseKey || "…"), "neutral"];
  const players = view?.players || [];
  const known = players.filter((p) => p.alive !== false).length; // not known to be out
  const bar = view?.task_bar;
  const meeting = view?.meeting;
  const tick = view?.tick ?? status?.tick ?? 0;
  return html`<header class="ip-statusbar">
    <a class="ip-back" href=${backHref} aria-label="Back to matches"><${Icon} name="back" size=${18} /></a>
    <div class="ip-sb-title">
      <span class="ip-sb-name">${title}</span>
      ${subtitle && html`<span class="ip-sb-sub">${subtitle}</span>`}
    </div>
    <div class="ip-sb-facts">
      <span class=${`ip-phase ip-phase--${tone}`}>${phase}${meeting && phaseKey === "meeting" ? html`<span class="ip-phase-sub">${roundLabel(meeting).replace(/ — .*/, "")}</span>` : ""}</span>
      <span class="ip-stat" title="Current tick"><span class="ip-stat-k">Tick</span><span class="ip-stat-v">${tick}</span></span>
      ${players.length > 0 && html`<span class="ip-stat" title="Players not known to be out"><span class="ip-stat-k">Alive</span><span class="ip-stat-v">${known}<small>/${players.length}</small></span></span>`}
      ${bar && html`<span class="ip-stat ip-stat--meter" title=${`Crew task steps done: ${bar.done} of ${bar.total}`}>
        <span class="ip-stat-k">Tasks</span><${Meter} value=${bar.done} max=${bar.total || 1} tone="green" label="Crew tasks done" segments=${0} />
        <span class="ip-stat-v">${bar.total ? Math.round((bar.done / bar.total) * 100) : 0}<small>%</small></span></span>`}
      ${(view?.sabotage || []).map((s) => html`<span key=${s.name} class="ip-alarm" role="status">
        <${Icon} name=${sabotageIcon(s.name)} size=${14} />${plain(s.name)}${s.deadline_tick != null ? html` · <strong>${Math.max(0, s.deadline_tick - tick)}</strong> ticks` : ""}</span>`)}
      ${connection && html`<span class="ip-conn" role="status"><${Icon} name="signal" size=${13} />${connection}</span>`}
    </div>
    <div class="ip-sb-right">${extra}${controls}</div>
  </header>`;
}
