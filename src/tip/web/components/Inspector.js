// One player's details: role, latest plan, last reasoning, beliefs, retries and fallbacks, and
// the last decision's prompt and response. Renders only the events it is given (the World view
// has every decision; a player's own view has none of them).
//   <Inspector color events view matchId onClose />
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api } from "../api.js";
import { displayName, seatVar } from "./ShipMap.js";
import { Keywords } from "./Keywords.js";

function plain(text) {
  return String(text ?? "").replace(/_/g, " ");
}

function summary(color, events) {
  const mine = events.filter((e) => e.type === "decision" && e.payload?.agent === color);
  const out = { count: mine.length, retries: 0, fallbacks: 0, last: mine[mine.length - 1] || null,
                plan: null, reasoning: null, beliefs: {} };
  for (const e of mine) {
    const p = e.payload;
    out.retries += p.retries || 0;
    if (p.fallback) out.fallbacks += 1;
    const parsed = p.parsed || {};
    if (parsed.plan) out.plan = { text: parsed.plan, tick: e.tick };
    if (parsed.reasoning) out.reasoning = { text: parsed.reasoning, tick: e.tick };
    for (const [who, b] of Object.entries(parsed.beliefs || {})) out.beliefs[who] = b; // latest wins
  }
  return out;
}

function PromptText({ matchId, promptId }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let live = true;
    setState({ loading: true });
    api("GET", `/api/matches/${encodeURIComponent(matchId)}/prompts/${promptId}`)
      .then((r) => live && setState({ record: r }))
      .catch((e) => live && setState({ error: e.status === 404 ? "This prompt was not saved." : e.message }));
    return () => { live = false; };
  }, [matchId, promptId]);
  if (state.loading) return html`<p class="note">Loading…</p>`;
  if (state.error) return html`<p class="note">${state.error}</p>`;
  const r = state.record || {};
  return html`<div>
    <p class="note">Attempt ${r.attempt ?? 1} · tick ${r.tick ?? "?"} · ${plain(r.kind)}</p>
    ${r.session ? html`
      <h4>Instructions (system)</h4>
      <pre class="code-block">${r.session.system || ""}</pre>
      <h4>First turn</h4>
      <pre class="code-block">${r.session.start || ""}</pre>
      <h4>Later turns</h4>
      <pre class="code-block">${r.session.turn || ""}</pre>
    ` : html`
      <h4>Instructions (system)</h4>
      <pre class="code-block">${r.system || ""}</pre>
      <h4>Message (user)</h4>
      <pre class="code-block">${r.user || ""}</pre>
    `}
  </div>`;
}

function Expander({ label, children }) {
  const [open, setOpen] = useState(false);
  return html`<details class="group" onToggle=${(e) => setOpen(e.currentTarget.open)}>
    <summary>${label}</summary>
    ${open && children}
  </details>`;
}

function Beliefs({ beliefs, names }) {
  const rows = Object.entries(beliefs);
  if (!rows.length) return html`<p class="note">No opinions stated yet.</p>`;
  return html`<ul class="beliefs">
    ${rows.map(([who, b]) => html`<li key=${who}>
      <span class="seat-swatch" style=${`background: ${seatVar(who)}`} aria-hidden="true"></span>
      ${displayName(names[who] || { color: who })}:
      ${b.suspicion != null && html` suspicion ${b.suspicion}`}${b.suspicion != null && b.trust != null && ","}
      ${b.trust != null && html` trust ${b.trust}`}
      ${b.note && html` <span class="note">“${b.note}”</span>`}
    </li>`)}
  </ul>`;
}

export function Inspector({ color, events, view, matchId, onClose }) {
  const names = Object.fromEntries((view?.players || []).map((p) => [p.color, p]));
  const player = names[color] || { color };
  const s = summary(color, events || []);
  const last = s.last?.payload;
  const role = player.role ? plain(player.role) : "Not known in this view";
  const where = player.alive === false ? "Out of the game"
    : player.room ? `In ${player.room}` : "Location not known in this view";
  return html`<section class="inspector card" aria-label=${`Details for ${displayName(player)}`}>
    <div class="inspector-head">
      <h2><span class="seat-swatch" style=${`background: ${seatVar(color)}`} aria-hidden="true"></span>
        ${displayName(player)}</h2>
      ${onClose && html`<button type="button" class="btn btn-small" onClick=${onClose}>Close</button>`}
    </div>
    <dl class="info inspector-info">
      <dt>Role</dt><dd>${role}</dd>
      <dt>Status</dt><dd>${where}</dd>
      <dt>Decisions</dt><dd>${s.count}${s.count > 0 && ` (retries: ${s.retries}, fallbacks: ${s.fallbacks})`}</dd>
    </dl>
    ${player.character && html`<div class="inspector-character">
      <h3>Character</h3>
      <h4>Backstory</h4>
      <p class="pre-line">${player.character.backstory}</p>
      <${Keywords} words=${player.character.words} />
      ${player.character.secret && html`<h4>Secret motive</h4><p class="pre-line">${player.character.secret}</p>`}
    </div>`}
    ${s.count === 0
      ? html`<p class="note">No decisions to show in this view yet. Switch the view to World to
          see each player's plans and reasoning.</p>`
      : html`<div>
        <h3>Latest plan</h3>
        <p>${s.plan ? html`${s.plan.text} <span class="note">(tick ${s.plan.tick})</span>` : html`<span class="note">No plan stated yet.</span>`}</p>
        <h3>Last reasoning</h3>
        <p class="pre-line">${s.reasoning ? html`${s.reasoning.text} <span class="note">(tick ${s.reasoning.tick})</span>` : html`<span class="note">No reasoning given yet.</span>`}</p>
        <h3>Beliefs</h3>
        <${Beliefs} beliefs=${s.beliefs} names=${names} />
        <h3>Last decision</h3>
        <p class="note">Tick ${s.last.tick} · ${plain(last.kind)}${last.retries ? ` · retried ${last.retries} time(s)` : ""}${last.fallback ? " · the answer was unusable, so a safe default was used" : ""}</p>
        ${last.error && html`<p class="message message-warning">${last.error}</p>`}
        ${last.prompt_id != null
          ? html`<${Expander} key=${"p" + last.prompt_id} label="Show prompt">
              <${PromptText} matchId=${matchId} promptId=${last.prompt_id} /></${Expander}>`
          : html`<p class="note">This player does not use a prompt (a built-in bot or a person).</p>`}
        <${Expander} key=${"r" + s.last.seq} label="Show response">
          <pre class="code-block">${last.raw || "(empty)"}</pre>
        </${Expander}>
      </div>`}
  </section>`;
}
