// The modern interface's shell: a slim command bar and the routed screen. The match screens
// (Watch, Play) take the whole viewport as a game HUD; the others sit in a page under the bar.
// The New game wizard, the Library and the replay reuse the classic screens, restyled.
// Routes are the classic ones (router.js), so links and bookmarks work in both interfaces.
import { html, useEffect, useState } from "../vendor/htm-preact-standalone-3.1.1.mjs";
import { useRoute } from "../router.js";
import { ToastHost } from "../components/Toast.js";
import { HelpPanel } from "../components/HelpPanel.js";
import { WaitingBanner } from "../components/WaitingBanner.js";
import { NewGame } from "../views/NewGame.js";
import { Library } from "../views/Library.js";
import { Review } from "../views/Review.js";
import { Icon } from "./ui/icons.js";
import { Drawer } from "./ui/kit.js";
import { HomeScreen } from "./screens/Home.js";
import { MatchesScreen } from "./screens/Matches.js";
import { WatchScreen } from "./screens/Watch.js";
import { PlayScreen } from "./screens/Play.js";
import { SettingsScreen } from "./screens/Settings.js";

const LINKS = [["home", "Home", "#/home", "home"], ["new", "New game", "#/new", "plus"],
               ["matches", "Matches", "#/matches", "list"], ["library", "Library", "#/library", "library"],
               ["settings", "Settings", "#/settings", "settings"]];
const SECTION = { match: "matches", review: "matches", play: "matches" };
const HELP = { home: "home", new: "wizard_start", matches: "matches", match: "live", review: "review", play: "play",
               library: "library", settings: "settings" };
const HUD = new Set(["match", "play"]);

export function Brand() {
  return html`<a class="ip-brand" href="#/home" aria-label="Impostor Protocol home">
    <svg class="ip-brand-mark" viewBox="0 0 32 32" aria-hidden="true">
      <path d="M16 2 28 9v14l-12 7L4 23V9z" class="ip-brand-hex" />
      <path d="M9 15.5c2-3 4.4-4.5 7-4.5s5 1.5 7 4.5c-2 3-4.4 4.5-7 4.5s-5-1.5-7-4.5z" class="ip-brand-eye" />
      <circle cx="16" cy="15.5" r="2.6" class="ip-brand-pupil" />
    </svg>
    <span class="ip-brand-text"><span class="ip-brand-name">Impostor</span><span class="ip-brand-sub">Protocol</span></span>
  </a>`;
}

function NavBar({ route, onHelp }) {
  const current = SECTION[route.name] || route.name;
  return html`<header class="ip-nav">
    <${Brand} />
    <nav aria-label="Main"><ul class="ip-nav-links">
      ${LINKS.map(([name, label, link, icon]) => html`<li key=${name}><a href=${link} class="ip-nav-link"
          aria-current=${current === name ? "page" : undefined}><${Icon} name=${icon} size=${16} /><span>${label}</span></a></li>`)}
    </ul></nav>
    <button type="button" class="ip-iconbtn ip-nav-help" aria-label="Help for this screen" title="Help for this screen" onClick=${onHelp}>
      <${Icon} name="help" size=${19} /></button>
  </header>`;
}

function Classic({ title, kicker, children }) {
  return html`<div class="ip-page">
    ${title && html`<header class="ip-pagehead"><div><p class="ip-label">${kicker}</p><h1 class="ip-pagetitle">${title}</h1></div></header>`}
    <div class="v2-compat">${children}</div>
  </div>`;
}

function Screen({ route, onScreen }) {
  const p = route.params;
  switch (route.name) {
    case "new": return html`<${Classic} title="New game" kicker="Mission setup"><${NewGame} onScreen=${onScreen} /></${Classic}>`;
    case "library": return html`<${Classic} title="Library" kicker="Characters, maps and texts"><${Library} kind=${p.kind} name=${p.name} /></${Classic}>`;
    case "settings": return html`<${SettingsScreen} />`;
    case "match": return html`<${WatchScreen} id=${p.id} />`;
    case "matches": return html`<${MatchesScreen} />`;
    case "review": return html`<${Classic} title="Replay" kicker=${`Match ${p.id}`}><${Review} id=${p.id} secrets=${p.secrets === "secrets"} /></${Classic}>`;
    case "play": return html`<${PlayScreen} key=${p.id + "/" + p.color} id=${p.id} color=${p.color} />`;
    default: return html`<${HomeScreen} />`;
  }
}

export function App() {
  const route = useRoute();
  const [help, setHelp] = useState(false);
  const [subScreen, setSubScreen] = useState(null);
  const hud = HUD.has(route.name);
  const screen = subScreen || HELP[route.name] || "home";
  useEffect(() => { window.scrollTo(0, 0); }, [route.name]);
  useEffect(() => { document.documentElement.classList.toggle("ip-hud-mode", hud); }, [hud]);
  return html`<div class=${"ip-app" + (hud ? " is-hud" : "")}>
    ${!hud && html`<${NavBar} route=${route} onHelp=${() => setHelp(true)} />`}
    <div class="ip-app-body">
      ${!hud && html`<div class="v2-compat ip-banner"><${WaitingBanner} route=${route} /></div>`}
      <div class="ip-route" key=${route.name}><${Screen} route=${route} onScreen=${setSubScreen} /></div>
    </div>
    <${Drawer} open=${help} onClose=${() => setHelp(false)} title="Help" icon="help">
      <div class="v2-compat"><${HelpPanel} screen=${screen} /></div>
    </${Drawer}>
    <div class="v2-compat"><${ToastHost} /></div>
  </div>`;
}
