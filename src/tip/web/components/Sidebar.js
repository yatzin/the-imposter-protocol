// The left navigation: Home, New game, Matches, Library, Settings.
import { html } from "../vendor/htm-preact-standalone-3.1.1.mjs";

const LINKS = [
  ["home", "Home", "#/home"],
  ["new", "New game", "#/new"],
  ["matches", "Matches", "#/matches"],
  ["library", "Library", "#/library"],
  ["settings", "Settings", "#/settings"],
];
// Screens that belong to a sidebar entry without being one.
const SECTION = { match: "matches", review: "matches", play: "matches" };

export function Sidebar({ route }) {
  const current = SECTION[route.name] || route.name;
  return html`<nav class="sidebar" aria-label="Main">
    <div class="brand">Impostor Protocol<small>AI social deduction</small></div>
    <ul class="nav">
      ${LINKS.map(([name, label, link]) => html`<li key=${name}>
        <a href=${link} aria-current=${current === name ? "page" : undefined}>${label}</a>
      </li>`)}
    </ul>
  </nav>`;
}
