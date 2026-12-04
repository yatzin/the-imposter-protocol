// The app shell: sidebar, page header with help, and the routed screen.
import { html, render, useEffect, useState } from "./vendor/htm-preact-standalone-3.1.1.mjs";
import { useRoute } from "./router.js";
import { Sidebar } from "./components/Sidebar.js";
import { HelpPanel, PageHeader } from "./components/HelpPanel.js";
import { ToastHost } from "./components/Toast.js";
import { Library } from "./views/Library.js";
import { Settings } from "./views/Settings.js";
import { Home } from "./views/Home.js";
import { NewGame } from "./views/NewGame.js";
import { Live } from "./views/Live.js";
import { Matches } from "./views/Matches.js";
import { Review } from "./views/Review.js";
import { Play } from "./views/Play.js";
import { WaitingBanner } from "./components/WaitingBanner.js";
import { setUiVersion, uiVersion } from "./uiVersion.js";

// route name -> help.yaml screen key
const SCREENS = {
  home: "home",
  new: "wizard_start",
  matches: "matches",
  match: "live",
  review: "review",
  play: "play",
  library: "library",
  settings: "settings",
};
const TITLES = { new: "New game" };

function Screen({ route, onScreen }) {
  if (route.name === "home") return html`<${Home} />`;
  if (route.name === "new") return html`<${NewGame} onScreen=${onScreen} />`;
  if (route.name === "library") {
    return html`<${Library} kind=${route.params.kind} name=${route.params.name} />`;
  }
  if (route.name === "settings") return html`<${Settings} />`;
  if (route.name === "match") return html`<${Live} id=${route.params.id} />`;
  if (route.name === "matches") return html`<${Matches} />`;
  if (route.name === "review") return html`<${Review} id=${route.params.id} secrets=${route.params.secrets === "secrets"} />`;
  if (route.name === "play") {
    return html`<${Play} key=${route.params.id + "/" + route.params.color} id=${route.params.id}
      color=${route.params.color} />`;
  }
  return html`<${Home} />`;
}

function App() {
  const route = useRoute();
  const [helpOpen, setHelpOpen] = useState(false);
  // A screen with steps (the New game wizard) names the help entry of its current step.
  const [subScreen, setSubScreen] = useState(null);
  const screen = subScreen || SCREENS[route.name] || "home";
  useEffect(() => { window.scrollTo(0, 0); }, [route.name]);
  return html`<div class="layout">
    <${Sidebar} route=${route} />
    <main class="content" id="main">
      <${WaitingBanner} route=${route} />
      <${PageHeader} screen=${screen} title=${TITLES[route.name]} helpOpen=${helpOpen}
        onToggleHelp=${() => setHelpOpen(!helpOpen)} />
      <div class="page-body">
        <div class="page-main"><${Screen} route=${route} onScreen=${setSubScreen} /></div>
        ${helpOpen && html`<${HelpPanel} screen=${screen} onClose=${() => setHelpOpen(false)} />`}
      </div>
    </main>
    <${ToastHost} />
  </div>`;
}

// The interface this browser chose (uiVersion.js): the modern one lives in v2/ and is loaded only
// when picked, so the classic screens below run exactly as before.
const root = document.getElementById("app");
if (uiVersion() === "modern") {
  import("./v2/main.js").then((m) => m.mount(root)).catch((e) => {
    console.error(e); // the modern interface failed to load: fall back to the classic one
    setUiVersion("classic");
    root.replaceChildren();
    render(html`<${App} />`, root);
  });
} else {
  root.replaceChildren(); // drop the "Loading…" placeholder from index.html (render keeps it)
  render(html`<${App} />`, root);
}
