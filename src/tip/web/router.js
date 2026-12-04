// Hash routes:
//   #/home  #/new  #/matches  #/match/<id>  #/review/<id>[/secrets]  #/play/<id>/<color>
//   #/library[/<kind>[/<name>]]  #/settings
import { useEffect, useState } from "./vendor/htm-preact-standalone-3.1.1.mjs";

const PATTERNS = [
  ["home", []],
  ["new", []],
  ["matches", []],
  ["match", ["id"]],
  ["review", ["id", "secrets?"]],
  ["play", ["id", "color"]],
  ["library", ["kind?", "name?"]],
  ["settings", []],
];

export function parseRoute(hash) {
  const parts = String(hash || "").replace(/^#\/?/, "").split("/").filter(Boolean)
    .map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
  const [head, ...rest] = parts;
  for (const [name, params] of PATTERNS) {
    if (head !== name) continue;
    const required = params.filter((p) => !p.endsWith("?")).length;
    if (rest.length < required || rest.length > params.length) break;
    const out = {};
    params.forEach((p, i) => { if (rest[i] !== undefined) out[p.replace("?", "")] = rest[i]; });
    return { name, params: out };
  }
  return { name: "home", params: {} };
}

export function href(...parts) {
  return "#/" + parts.filter((p) => p !== undefined && p !== null && p !== "")
    .map((p) => encodeURIComponent(p)).join("/");
}

export function navigate(...parts) {
  location.hash = href(...parts);
}

export function useRoute() {
  const [route, setRoute] = useState(() => parseRoute(location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseRoute(location.hash));
    addEventListener("hashchange", onChange);
    return () => removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
