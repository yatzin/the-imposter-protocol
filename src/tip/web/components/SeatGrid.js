// The eight seats of a new game. Per seat: who plays it ("Bot", "You", or one saved model
// server), the personality (with its description), and the advanced seat settings folded away.
//   <SeatGrid seats onChange servers personalities seatSchema roles />
// - servers: [{name, adapter}] — the model servers (library plus any defined in the setup);
// - personalities: [{name, traits}];
// - roles: {role: count} of the setup, for the per-seat "Role" choice (empty: dealt at random);
// - only one seat may be "You".
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { SchemaForm } from "./SchemaForm.js";

const BOT = "random";
const HUMAN = "human";
const ADVANCED = ["budget_multiplier", "hand_raise_limit", "vote_evidence_threshold",
                  "temperature_offset", "traits", "salience", "options"];

// The "Who plays" value of a seat.
export function whoPlays(seat) {
  if (seat.adapter === HUMAN) return "you";
  if (seat.endpoint) return "ep:" + seat.endpoint;
  if (!seat.adapter || seat.adapter === BOT) return "bot";
  return "other:" + seat.adapter;
}

function withoutAi(seat) {
  const { endpoint, personality, ...rest } = seat;
  return rest;
}

function choose(seat, value, servers) {
  if (value === "bot") return { ...withoutAi(seat), adapter: BOT };
  if (value === "you") return { ...withoutAi(seat), adapter: HUMAN };
  if (value.startsWith("ep:")) {
    const name = value.slice(3);
    const server = servers.find((s) => s.name === name);
    return { ...seat, adapter: server?.adapter || "openai_compat", endpoint: name };
  }
  return seat;
}

function SeatCard({ seat, index, seats, servers, personalities, seatSchema, roles, onSeat }) {
  const who = whoPlays(seat);
  const youElsewhere = seats.find((s, i) => i !== index && s.adapter === HUMAN);
  const id = `seat-${index}`;
  const isAi = who.startsWith("ep:") || who.startsWith("other:");
  const pName = typeof seat.personality === "string" ? seat.personality : "";
  const picked = personalities.find((p) => p.name === pName);
  return html`<div class=${"seat-card" + (who === "you" ? " seat-card-you" : "")}>
    <div class="seat-card-head">
      <span class=${"seat-swatch seat-" + String(seat.color).toLowerCase()} aria-hidden="true"></span>
      <strong>${seat.color}</strong>
      ${who === "you" && html`<span class="badge">You</span>`}
    </div>
    <div class="field">
      <label for=${id + "-who"}>Who plays</label>
      <select id=${id + "-who"} value=${who}
        onChange=${(e) => onSeat(choose(seat, e.currentTarget.value, servers))}>
        <option value="bot">Bot (built-in, no AI)</option>
        <option value="you" disabled=${!!youElsewhere}>
          ${youElsewhere ? `You (already ${youElsewhere.color})` : "You"}</option>
        ${servers.map((s) => html`<option key=${s.name} value=${"ep:" + s.name}>
          ${s.name} (AI)</option>`)}
        ${who.startsWith("other:") && html`<option value=${who}>Other: ${who.slice(6)}</option>`}
      </select>
    </div>
    ${isAi && html`<div class="field">
      <label for=${id + "-pers"}>Personality</label>
      <select id=${id + "-pers"} value=${pName} aria-describedby=${id + "-pers-help"}
        onChange=${(e) => {
          const next = { ...seat };
          if (e.currentTarget.value) next.personality = e.currentTarget.value;
          else delete next.personality;
          onSeat(next);
        }}>
        <option value="">None (plain player)</option>
        ${personalities.map((p) => html`<option key=${p.name} value=${p.name}>${p.name}</option>`)}
        ${pName && !picked && html`<option value=${pName}>${pName} (not found)</option>`}
      </select>
      <p class="field-help" id=${id + "-pers-help"}>
        ${typeof seat.personality === "object" && seat.personality
          ? "A personality written into this setup."
          : picked ? picked.traits : "Plays without a set personality."}</p>
    </div>`}
    <div class="field">
      <label for=${id + "-role"}>Role</label>
      <select id=${id + "-role"} value=${seat.role || ""} aria-describedby=${id + "-role-help"}
        onChange=${(e) => {
          const next = { ...seat };
          if (e.currentTarget.value) next.role = e.currentTarget.value;
          else delete next.role;
          onSeat(next);
        }}>
        <option value="">Random</option>
        ${Object.keys(roles || {}).map((r) => html`<option key=${r} value=${r}>${roleLabel(r)}</option>`)}
        ${seat.role && !(seat.role in (roles || {})) && html`<option value=${seat.role}>${roleLabel(seat.role)} (not in this game)</option>`}
      </select>
      ${seat.role && html`<p class="field-help" id=${id + "-role-help"}>Always dealt ${roleLabel(seat.role).toLowerCase()}.
        ${who === "you" ? "The other players are not told." : ""}</p>`}
    </div>
    ${who === "bot" && html`<p class="note">Makes random moves. Fast and free; good for testing.</p>`}
    ${who === "you" && html`<p class="note">You play this seat in your browser. No time limit on
      your turns.</p>`}
    ${seatSchema && isAi && html`<details class="group">
      <summary>More settings</summary>
      <${SchemaForm} schema=${seatSchema} value=${seat} fields=${ADVANCED} idPrefix=${id + "-"}
        onChange=${(v) => onSeat({ ...v, color: seat.color })} />
    </details>`}
  </div>`;
}

const roleLabel = (r) => { const t = String(r).replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };

export function SeatGrid({ seats, onChange, servers, personalities, seatSchema, roles }) {
  const onSeat = (index) => (next) => onChange(seats.map((s, i) => (i === index ? next : s)));
  return html`<div class="seat-grid">
    ${seats.map((seat, i) => html`<${SeatCard} key=${seat.color} seat=${seat} index=${i}
      seats=${seats} servers=${servers} personalities=${personalities} seatSchema=${seatSchema}
      roles=${roles} onSeat=${onSeat(i)} />`)}
  </div>`;
}
