// A player's character keywords (private words dealt before the game), as a short list.
//   <Keywords words heading />
// - words: {category: word} from the player's character (`character.words`), or null;
// - heading: the title above the list (default "Character keywords").
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";

const LABELS = { temperament: "How they act", wants: "What they want", fears: "What they fear",
                 quirks: "A habit", hobbies: "Free time", origins: "Where they come from",
                 curveballs: "Something unusual" };

export function Keywords({ words, heading = "Character keywords" }) {
  const entries = Object.entries(words || {});
  if (entries.length === 0) return null;
  return html`<div class="keywords">
    <h4>${heading}</h4>
    <ul>${entries.map(([category, word]) => html`<li key=${category}>
      ${LABELS[category] || String(category).replace(/_/g, " ")}: ${word}</li>`)}</ul>
  </div>`;
}
