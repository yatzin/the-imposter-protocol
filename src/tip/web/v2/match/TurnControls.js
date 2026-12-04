// The turn-control cluster of the HUD: run state, start / pause / resume, step 1 or N moves,
// the autopilot switch and stop. Renders only; the parent's `act(name, value)` calls the server
// (useMatchStatus). Keyboard: Space pauses or resumes, "." steps once (not while typing).
import { html, useEffect, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { ConfirmDialog } from "../../components/ConfirmDialog.js";
import { Icon } from "../ui/icons.js";

const MAX_STEP = 1000;

export function runText(status) {
  const state = status?.state;
  if (state === "created") return ["Ready", "idle", "The match is ready. Press Start to begin."];
  if (state === "paused") return ["Paused", "paused", "Paused. Press Resume (or Space) to continue."];
  if (state === "running" && status.mode === "step") return ["Step mode", "step", "The match waits until you press Step."];
  if (state === "running") return ["Autopilot", "auto", "Autopilot: the match runs on its own."];
  return ["Over", "over", "The match is no longer running."];
}

function typing(e) {
  const t = e.target;
  return t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
}

export function TurnControls({ status, busy, act, compact = false }) {
  const [n, setN] = useState(5);
  const [confirm, setConfirm] = useState(false);
  const state = status?.state;
  const mode = status?.mode;
  const running = state === "running";
  const live = running || state === "paused";
  const canStop = live || state === "created";
  const count = Math.min(MAX_STEP, Math.max(1, Math.floor(Number(n) || 1)));
  const auto = mode === "autopilot";
  const [label, tone, help] = runText(status);

  useEffect(() => {
    const onKey = (e) => {
      if (typing(e) || e.ctrlKey || e.metaKey || e.altKey || busy) return;
      if (e.key === " " && live) { e.preventDefault(); act(state === "paused" ? "resume" : "pause"); }
      else if (e.key === "." && running) { e.preventDefault(); act("step", 1); }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [state, busy, live, running]);

  if (!status || !canStop) return null;
  return html`<div class=${"ip-turn" + (compact ? " is-compact" : "")} role="toolbar" aria-label="Match controls">
    <span class=${`ip-run ip-run--${tone}`} title=${help} role="status">
      <span class="ip-run-dot"></span>${label}
    </span>
    ${state === "created" && html`<button type="button" class="ip-tbtn ip-tbtn--go" disabled=${busy}
        onClick=${() => act("start")} title="Start the match"><${Icon} name="play" size=${15} /><span>Start</span></button>`}
    ${live && (state === "paused"
      ? html`<button type="button" class="ip-tbtn ip-tbtn--go" disabled=${busy} onClick=${() => act("resume")}
          title="Resume (Space)"><${Icon} name="play" size=${15} /><span>Resume</span></button>`
      : html`<button type="button" class="ip-tbtn" disabled=${busy || !running} onClick=${() => act("pause")}
          title="Pause (Space)" aria-label="Pause"><${Icon} name="pause" size=${15} /></button>`)}
    ${live && html`<button type="button" class="ip-tbtn" disabled=${busy || !running} onClick=${() => act("step", 1)}
        title="Let the match run one more move, then hold (.)" aria-label="Step one move"><${Icon} name="step" size=${15} /><span>1</span></button>`}
    ${live && !compact && html`<span class="ip-stepn">
        <label class="visually-hidden" for="ip-step-n">Number of moves</label>
        <input id="ip-step-n" type="number" min="1" max=${MAX_STEP} value=${n} onInput=${(e) => setN(e.currentTarget.value)} />
        <button type="button" class="ip-tbtn" disabled=${busy || !running} onClick=${() => act("step", count)}
          title=${`Run ${count} moves, then hold`} aria-label=${`Step ${count} moves`}><${Icon} name="stepMany" size=${15} /></button>
      </span>`}
    ${live && html`<button type="button" role="switch" aria-checked=${auto ? "true" : "false"}
        class=${"ip-switch" + (auto ? " is-on" : "")} disabled=${busy}
        title="Autopilot runs on its own; step mode waits for you to press Step"
        onClick=${() => act("mode", auto ? "step" : "autopilot")}>
      <span class="ip-switch-track"><span class="ip-switch-knob"></span></span>
      <span class="ip-switch-label"><${Icon} name="autopilot" size=${14} />Autopilot</span>
    </button>`}
    <button type="button" class="ip-tbtn ip-tbtn--danger" disabled=${busy || !canStop} onClick=${() => setConfirm(true)}
      title="Stop the match" aria-label="Stop the match"><${Icon} name="stop" size=${13} /></button>
    <${ConfirmDialog} open=${confirm} title="Stop this match?" danger confirmLabel="Stop match"
      message="The match ends now and cannot be continued. You can still replay what happened."
      onConfirm=${() => { setConfirm(false); act("stop"); }} onCancel=${() => setConfirm(false)} />
  </div>`;
}
