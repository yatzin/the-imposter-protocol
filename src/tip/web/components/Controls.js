// The control bar of a live match. Renders only; the parent calls the server.
//   <Controls status onAction busy />
// - status: GET /api/matches/{id} (state, mode);
// - onAction(name, value): "start" | "pause" | "resume" | "step" (value: n) |
//   "mode" (value: "autopilot" | "step") | "stop" (after the confirm dialog).
import { html, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { ConfirmDialog } from "./ConfirmDialog.js";

const MAX_STEP = 1000;

export function Controls({ status, onAction, busy = false }) {
  const [n, setN] = useState(5);
  const [confirm, setConfirm] = useState(false);
  const state = status?.state;
  const mode = status?.mode;
  const running = state === "running";
  const live = running || state === "paused";
  const canStop = live || state === "created";
  const count = Math.min(MAX_STEP, Math.max(1, Math.floor(Number(n) || 1)));
  return html`<div class="controls" role="toolbar" aria-label="Match controls">
    <div class="actions">
      ${state === "created" && html`<button type="button" class="btn btn-primary" disabled=${busy}
        onClick=${() => onAction("start")}>Start</button>`}
      ${state === "paused"
        ? html`<button type="button" class="btn btn-primary" disabled=${busy}
            onClick=${() => onAction("resume")}>Resume</button>`
        : html`<button type="button" class="btn" disabled=${busy || !running}
            onClick=${() => onAction("pause")}>Pause</button>`}
      <button type="button" class="btn" disabled=${busy || !running}
        title="Let the match run one more move, then hold"
        onClick=${() => onAction("step", 1)}>Step 1</button>
      <span class="step-n">
        <label class="visually-hidden" for="step-n">Number of moves</label>
        <input id="step-n" type="number" min="1" max=${MAX_STEP} value=${n}
          onInput=${(e) => setN(e.currentTarget.value)} />
        <button type="button" class="btn" disabled=${busy || !running}
          onClick=${() => onAction("step", count)}>Step ${count}</button>
      </span>
      <label class="toggle" title="Autopilot runs on its own; step mode waits for you to press Step">
        <input type="checkbox" checked=${mode === "autopilot"} disabled=${busy || !live}
          onChange=${(e) => onAction("mode", e.currentTarget.checked ? "autopilot" : "step")} />
        Autopilot
      </label>
      <button type="button" class="btn btn-danger" disabled=${busy || !canStop}
        onClick=${() => setConfirm(true)}>Stop</button>
    </div>
    <p class="note controls-note">${
      state === "created" ? "The match is ready. Press Start to begin."
      : state === "paused" ? "Paused. Press Resume to continue."
      : running && mode === "step" ? "Step mode: the match waits until you press Step."
      : running ? "Autopilot: the match runs on its own."
      : "The match is no longer running."}</p>
    <${ConfirmDialog} open=${confirm} title="Stop this match?" danger confirmLabel="Stop match"
      message="The match ends now and cannot be continued. You can still replay what happened."
      onConfirm=${() => { setConfirm(false); onAction("stop"); }}
      onCancel=${() => setConfirm(false)} />
  </div>`;
}
