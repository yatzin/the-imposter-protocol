"""The browser files under `src/tip/web/`: the page loads the app module, every import resolves
locally, the vendored library is pinned with its licenses, and nothing points at a CDN."""
import re
from pathlib import Path

from tests.helpers import api_client
from tip.server.web import WEB_DIR

IMPORT_RE = re.compile(r"""(?:^|[\s;])(?:import|export)\s[^;]*?\bfrom\s*["']([^"']+)["']"""
                       r"""|(?:^|[\s;])import\s*["']([^"']+)["']""", re.MULTILINE)
VENDOR = WEB_DIR / "vendor"


def _js_files() -> list[Path]:
    return sorted(p for p in WEB_DIR.rglob("*.js") if "vendor" not in p.parts)


def test_index_loads_app_module(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.get("/")
        assert r.status_code == 200
        assert '<script type="module" src="/static/app.js">' in r.text


def test_all_static_imports_resolve():
    files = _js_files()
    assert files, "no JavaScript files found"
    seen = 0
    for js in files:
        for m in IMPORT_RE.finditer(js.read_text(encoding="utf-8")):
            spec = m.group(1) or m.group(2)
            seen += 1
            assert not spec.startswith(("http://", "https://")), f"{js.name}: {spec}"
            if spec.startswith("/static/"):
                target = WEB_DIR / spec.removeprefix("/static/")
            else:
                assert spec.startswith(("./", "../")), f"{js.name}: bare import {spec}"
                target = js.parent / spec
            assert target.resolve().is_file(), f"{js.name}: {spec} does not exist"
            assert target.resolve().is_relative_to(WEB_DIR), f"{js.name}: {spec} outside web"
    assert seen > 0


def test_vendor_pinned_with_license():
    modules = [p for p in VENDOR.iterdir() if p.suffix in (".js", ".mjs")]
    assert modules and all("3.1.1" in p.name for p in modules)
    for name in ("LICENSE-htm.txt", "LICENSE-preact.txt"):
        assert (VENDOR / name).read_text(encoding="utf-8").strip()


def test_no_cdn_references():
    for p in WEB_DIR.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            text = p.read_text(encoding="utf-8", errors="replace")
            for bad in ("cdn.", "unpkg.com", "googleapis"):
                assert bad not in text, f"{p.relative_to(WEB_DIR)} mentions {bad}"


def test_vendor_module_served_as_javascript(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.get("/static/vendor/htm-preact-standalone-3.1.1.mjs")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")


def _route_patterns() -> dict[str, list[str]]:
    """The PATTERNS table of router.js: route name -> parameter names ("x?" = optional)."""
    text = (WEB_DIR / "router.js").read_text(encoding="utf-8")
    table = re.search(r"const PATTERNS = \[(.*?)\n\];", text, re.S).group(1)
    return {m.group(1): re.findall(r'"([^"]+)"', m.group(2))
            for m in re.finditer(r'\["(\w+)",\s*\[([^\]]*)\]\]', table)}


def _parses(hash_: str, patterns: dict[str, list[str]]) -> bool:
    """Mirrors parseRoute: True when the hash matches a route instead of falling back."""
    head, *rest = [p for p in hash_.removeprefix("#").strip("/").split("/") if p]
    params = patterns.get(head)
    if params is None:
        return False
    required = sum(1 for p in params if not p.endswith("?"))
    return required <= len(rest) <= len(params)


def test_static_links_parse_to_real_routes():
    patterns = _route_patterns()
    assert {"home", "library", "settings", "play"} <= set(patterns)
    links = set()
    for js in [*_js_files(), WEB_DIR / "index.html"]:
        links |= set(re.findall(r'["\'](#/[A-Za-z0-9_./-]*)["\']', js.read_text(encoding="utf-8")))
    links.discard("#/")  # router.js builds links from this prefix
    assert "#/library" in links
    for link in sorted(links):
        assert _parses(link, patterns), f"{link} falls back to Home"


def test_live_screen_modules_export_their_components():
    """The Live screen's panels exist and export the names Review and Play reuse."""
    exports = {"views/Live.js": ["Live"], "components/ShipMap.js": ["ShipMap"],
               "components/Transcript.js": ["Transcript"], "components/Inspector.js": ["Inspector"],
               "components/Controls.js": ["Controls"], "layout.js": ["autoLayout"]}
    for rel, names in exports.items():
        text = (WEB_DIR / rel).read_text(encoding="utf-8")
        for name in names:
            assert re.search(rf"export function {name}\(", text), f"{rel} does not export {name}"
    app = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert 'route.name === "match"' in app and "<${Live}" in app


def test_user_guide_mentions_launcher():
    guide = Path(__file__).resolve().parents[2] / "docs" / "user-guide.html"
    assert "Start Impostor Protocol.bat" in guide.read_text(encoding="utf-8")


def test_page_and_static_files_revalidate(tmp_path):
    """Browsers must re-check the page and its scripts, so an update is never half-applied."""
    client, _, _ = api_client(tmp_path)
    with client:
        for url in ("/", "/static/app.js", "/static/vendor/htm-preact-standalone-3.1.1.mjs",
                    "/static/style.css"):
            r = client.get(url)
            assert r.status_code == 200, url
            assert r.headers.get("cache-control") == "no-cache", url


def test_api_client_reads_errors_bodies():
    """A 400/422 shaped {errors, warnings} (no `detail`, e.g. a failed match create) reaches
    the form; with no messages at all there is still a plain fallback line."""
    text = (WEB_DIR / "api.js").read_text(encoding="utf-8")
    assert re.search(r"Array\.isArray\(data\.errors\)", text)
    assert "data.errors.map(String)" in text
    assert "data.warnings" in text
    assert "The server refused this (error ${response.status})." in text


def test_review_secrets_route_and_character_views():
    """`#/review/<id>/secrets` is a route, the end-of-match links use it, and the character
    and private-conversation pieces exist."""
    router = (WEB_DIR / "router.js").read_text(encoding="utf-8")
    assert '["review", ["id", "secrets?"]]' in router
    for rel in ("views/Play.js", "views/PlayAfterHandover.js", "views/Live.js"):
        assert re.search(r'href\("review", \w+, "secrets"\)', (WEB_DIR / rel).read_text(encoding="utf-8")), rel
    messages = (WEB_DIR / "components/Messages.js").read_text(encoding="utf-8")
    for name in ("pairMessages", "messageText", "PrivateConversations"):
        assert re.search(rf"export function {name}\(", messages), name
    assert "No private messages in this match so far." in messages
    assert "Secret motive" in (WEB_DIR / "components/EndCard.js").read_text(encoding="utf-8")
    assert "Secret motive" in (WEB_DIR / "components/Inspector.js").read_text(encoding="utf-8")


def test_cloaked_key_shows_as_a_cloaked_figure_in_the_web_names():
    ship_map = (WEB_DIR / "components" / "ShipMap.js").read_text(encoding="utf-8")
    assert 'CLOAKED_KEY = "_cloaked"' in ship_map and 'CLOAKED_TEXT = "a cloaked figure"' in ship_map
    body = ship_map.split("export function displayName", 1)[1].split("export function seatVar", 1)[0]
    assert "CLOAKED_KEY" in body and "CLOAKED_TEXT" in body
    # the conversation names every sender through displayName from the raw key, so a cloaked
    # sender shows as "a cloaked figure" and is never merged with a real player's name
    messages = (WEB_DIR / "components" / "Messages.js").read_text(encoding="utf-8")
    assert "displayName(person(c))" in messages
    from tip.agents.prompt.render import default_renderer
    assert default_renderer().templates["_cloaked"] == "a cloaked figure"


def test_decision_panel_choices_use_display_name_for_unknown_players():
    panel = (WEB_DIR / "components" / "DecisionPanel.js").read_text(encoding="utf-8")
    assert "displayName(p || { color: value })" in panel and "displayName({ color })" in panel


def test_powers_have_their_own_rule_group():
    src = (WEB_DIR / "views" / "NewGame.js").read_text(encoding="utf-8")
    assert '["Secret powers", ["powers"' in src and "cloak_ticks" in src
