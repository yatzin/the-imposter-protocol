// Which interface this browser shows: "modern" (the redesigned HUD, src/tip/web/v2/) or
// "classic" (the original screens). Both talk to the same server routes and game state; the
// choice is a display preference kept in browser storage, so switching never touches a match.
//   uiVersion()            the stored choice, or DEFAULT_UI when none (or storage is blocked)
//   setUiVersion(v)        store it; false when the browser would not keep it
//   switchUiVersion(v)     store it and reload the page on the same route (a seat page re-joins
//                          its seat on reload, as it always does)
export const UI_KEY = "tip.ui";
export const UI_VERSIONS = ["modern", "classic"];
export const DEFAULT_UI = "modern";

export function uiVersion() {
  try {
    const v = window.localStorage.getItem(UI_KEY);
    return UI_VERSIONS.includes(v) ? v : DEFAULT_UI;
  } catch {
    return DEFAULT_UI;
  }
}

export function setUiVersion(v) {
  if (!UI_VERSIONS.includes(v)) return false;
  try {
    window.localStorage.setItem(UI_KEY, v);
    return true;
  } catch {
    return false;
  }
}

export function switchUiVersion(v) {
  setUiVersion(v);
  location.reload();
}
