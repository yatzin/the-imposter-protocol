// One character's own log in the replay (secrets view): what they saw, as they read it, with a
// line for the kill they made or suffered. Fetched once per character, cut at the replay position.
//   <CharacterLog matchId color seq view highlightSeq />
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { api } from "../api.js";
import { Transcript } from "./Transcript.js";
import { displayName } from "./ShipMap.js";

export function CharacterLog({ matchId, color, seq, view }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let live = true;
    setState({ loading: true });
    api("GET", `/api/matches/${encodeURIComponent(matchId)}/log/${encodeURIComponent(color)}`)
      .then((events) => live && setState({ events }))
      .catch((e) => live && setState({ error: e.message }));
    return () => { live = false; };
  }, [matchId, color]);
  const player = (view?.players || []).find((p) => p.color === color);
  const title = `${displayName(player || { color })}'s log`;
  if (state.error) return html`<div class="card"><p class="message message-error">${state.error}</p></div>`;
  if (state.loading) return html`<div class="card"><p class="note">Loading ${title}…</p></div>`;
  const shown = state.events.filter((e) => e.seq <= seq);
  return html`<div class="card"><${Transcript} events=${shown} view=${view} highlightSeq=${seq}
    title=${title} /></div>`;
}
