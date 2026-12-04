"""Schema routes, UI help texts and the endpoint connection test."""
import yaml

from tests.helpers import ADMIN, DATA_DIR, api_client, auth
from tip.agents.llm import ChatClient, LLMError

A = auth(ADMIN)
KINDS = ["setups", "presets", "maps", "endpoints", "personalities", "rules", "seat"]
SCREENS = ["home", "first_run", "wizard_start", "wizard_players", "wizard_rules",
           "wizard_options", "wizard_review", "live", "play", "matches", "review", "library",
           "settings"]


def _missing(schema: dict, node: dict, path: str, out: list[str]) -> None:
    node = _resolve(schema, node)
    for name, prop in node.get("properties", {}).items():
        where = f"{path}.{name}"
        if not prop.get("description"):
            out.append(where)
        _walk_children(schema, prop, where, out)


def _resolve(schema: dict, node: dict) -> dict:
    if "$ref" in node:
        return schema["$defs"][node["$ref"].rsplit("/", 1)[-1]]
    return node


def _walk_children(schema: dict, prop: dict, where: str, out: list[str]) -> None:
    children = [prop, *prop.get("anyOf", []), *prop.get("allOf", [])]
    if isinstance(prop.get("items"), dict):
        children.append(prop["items"])
    if isinstance(prop.get("additionalProperties"), dict):
        children.append(prop["additionalProperties"])
    for child in children:
        if "$ref" in child or "properties" in child:
            _missing(schema, child, where, out)


def test_every_field_has_description(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        for kind in KINDS:
            schema = client.get(f"/api/schema/{kind}", headers=A).json()
            out: list[str] = []
            _missing(schema, schema, kind, out)
            assert out == []


def test_schema_unknown_kind_404(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert client.get("/api/schema/nope", headers=A).status_code == 404
        assert client.get("/api/schema/rules").status_code == 401


def test_help_has_every_screen():
    help_ = yaml.safe_load((DATA_DIR / "ui" / "defaults" / "help.yaml").read_text(encoding="utf-8"))
    assert set(SCREENS) <= set(help_)
    for screen in SCREENS:
        assert help_[screen]["title"].strip() and help_[screen]["intro"].strip()
    assert "30–60" in help_["preset_rich"]["intro"]
    assert "10–15" in help_["preset_lean"]["intro"]


def test_help_is_an_editable_store(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert "help.yaml" in [n["name"] for n in client.get("/api/ui", headers=A).json()]
        r = client.put("/api/ui/help.yaml", headers=A, json={"text": "home: {title: T, intro: I}"})
        assert r.status_code == 200
        assert client.put("/api/ui/help.yaml", headers=A, json={"text": "- x"}).status_code == 422
        assert client.delete("/api/ui/help.yaml", headers=A).json()["is_custom"] is False


def _endpoint(client, name, doc):
    r = client.put(f"/api/endpoints/{name}.yaml", headers=A, json={"text": yaml.safe_dump(doc)})
    assert r.status_code == 200, r.text


def test_endpoint_test_unreachable(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        _endpoint(client, "dead", {"base_url": "http://127.0.0.1:9/v1", "timeout_s": 2})
        body = client.post("/api/endpoints/dead.yaml/test", headers=A).json()
        assert body["ok"] is False and body["message"].startswith("Could not reach")
        assert "127.0.0.1:9" in body["message"]
        assert client.post("/api/endpoints/nope.yaml/test", headers=A).status_code == 404
        assert client.post("/api/endpoints/dead.yaml/test").status_code == 401


def test_endpoint_test_refused_key(tmp_path, monkeypatch):
    async def refuse(self):
        raise LLMError("HTTP 401")

    monkeypatch.setattr(ChatClient, "ping", refuse)
    client, _, _ = api_client(tmp_path)
    with client:
        _endpoint(client, "keyed", {"base_url": "http://127.0.0.1:9/v1", "api_key_env": "K"})
        r = client.post("/api/endpoints/keyed.yaml/test", headers=A)
        assert "refused the key" in r.json()["message"] and r.json()["ok"] is False
        assert "sekrit-value" not in r.text


def test_endpoint_test_ok(tmp_path, monkeypatch):
    async def fine(self):
        return None

    monkeypatch.setattr(ChatClient, "ping", fine)
    client, _, _ = api_client(tmp_path)
    with client:
        _endpoint(client, "good", {"base_url": "http://127.0.0.1:9/v1"})
        body = client.post("/api/endpoints/good.yaml/test", headers=A).json()
        assert body["ok"] is True and "reachable" in body["message"]


def test_endpoint_test_cli_missing_and_found(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        _endpoint(client, "nocli", {"adapter": "cli_subprocess", "command": ["no-such-prog-xyz"]})
        body = client.post("/api/endpoints/nocli.yaml/test", headers=A).json()
        assert body["ok"] is False and "no-such-prog-xyz" in body["message"]
        import sys
        _endpoint(client, "cli", {"adapter": "cli_subprocess", "command": [sys.executable]})
        body = client.post("/api/endpoints/cli.yaml/test", headers=A).json()
        assert body["ok"] is True and body["message"].startswith("Found ")


def test_ui_help_parsed(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        body = client.get("/api/ui-help", headers=A).json()
        assert body["library"]["title"] == "Library" and body["settings"]["intro"]
        client.put("/api/ui/help.yaml", headers=A, json={"text": "home: {title: T, intro: I}"})
        assert client.get("/api/ui-help", headers=A).json() == {"home": {"title": "T", "intro": "I"}}
        assert client.get("/api/ui-help").status_code == 401


def test_ui_info(tmp_path):
    client, _, data = api_client(tmp_path)
    with client:
        body = client.get("/api/ui-info", headers=A).json()
        assert body["data_dir"] == str(data.resolve())
        assert body["matches_dir"] == str((tmp_path / "matches").resolve())
        assert body["version"]
        assert client.get("/api/ui-info").status_code == 401


# -- setup preview (the New game wizard's Review step) --

def _setup_doc(name: str) -> dict:
    return yaml.safe_load((DATA_DIR / "matches" / "defaults" / name).read_text(encoding="utf-8"))


def test_preview_summary_counts(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        body = client.post("/api/setups/preview", headers=A,
                           json={"doc": _setup_doc("claude-seat-classic.yaml")}).json()
        assert body["ok"] is True and body["errors"] == []
        for part in ("8 players", "6 crew", "2 impostors"):
            assert part in body["summary"]
        assert isinstance(body["warnings"], list)
        matches = tmp_path / "matches"
        assert not matches.exists() or not any(matches.iterdir())  # no match folder made
        assert client.post("/api/setups/preview", json={"doc": {}}).status_code == 401


def test_preview_seat_kinds(tmp_path):
    client, _, _ = api_client(tmp_path)
    doc = _setup_doc("bots-classic.yaml")
    doc["seats"][4] = {"color": "Orange", "adapter": "human"}
    with client:
        summary = client.post("/api/setups/preview", headers=A, json={"doc": doc}).json()["summary"]
        assert "7 bots" in summary and "1 played by you (Orange)" in summary


def test_preview_errors_plain(tmp_path):
    client, _, _ = api_client(tmp_path)
    doc = _setup_doc("bots-classic.yaml")
    doc["seats"] = doc["seats"][:7]
    with client:
        body = client.post("/api/setups/preview", headers=A, json={"doc": doc}).json()
        assert body["ok"] is False and body["summary"] == ""
        assert any("seats" in e and "roles" in e for e in body["errors"])
        assert not any("pydantic" in e or "Value error" in e for e in body["errors"])
        doc = _setup_doc("bots-classic.yaml")
        doc["seats"][0]["personality"] = "nobody-like-this"
        body = client.post("/api/setups/preview", headers=A, json={"doc": doc}).json()
        assert body["ok"] is False and "nobody-like-this" in body["errors"][0]


def test_preview_estimate_from_help(tmp_path):
    client, _, _ = api_client(tmp_path)
    doc = _setup_doc("bots-classic.yaml")
    doc["preset"] = "lean"
    with client:
        summary = client.post("/api/setups/preview", headers=A, json={"doc": doc}).json()["summary"]
        assert "lean" in summary and "10–15" in summary
        help_ = yaml.safe_load((DATA_DIR / "ui" / "defaults" / "help.yaml").read_text(encoding="utf-8"))
        help_["preset_lean"]["intro"] = "Short. Estimate - a match takes about 5–8 minutes."
        r = client.put("/api/ui/help.yaml", headers=A,
                       json={"text": yaml.safe_dump(help_, allow_unicode=True)})
        assert r.status_code == 200
        summary = client.post("/api/setups/preview", headers=A, json={"doc": doc}).json()["summary"]
        assert "5–8" in summary and "10–15" not in summary


def test_description_field_ignored_by_engine(tmp_path):
    import asyncio
    import hashlib

    from tip.core.config import load_match_config_doc
    from tip.core.log import MatchLog
    from tip.runner.match import MatchRunner, build_seats
    from tests.runner.test_ai_runner import BOTS_CLASSIC_SHA

    doc = {**_setup_doc("bots-classic.yaml"), "description": "x"}
    cfg = load_match_config_doc(doc, data_dir=DATA_DIR)
    assert cfg.description == "x"
    runner = MatchRunner(cfg, build_seats(cfg), MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)
    asyncio.run(runner.run())
    data = (runner.log.path / "events.jsonl").read_bytes()
    assert hashlib.sha256(data).hexdigest() == BOTS_CLASSIC_SHA
    client, _, _ = api_client(tmp_path / "api")
    with client:
        assert client.post("/api/setups/preview", headers=A, json={"doc": doc}).json()["ok"] is True
        assert "description" in client.get("/api/schema/setups", headers=A).json()["properties"]


def test_endpoint_test_cli_without_command_checks_default_program(tmp_path, monkeypatch):
    """No command set: the adapter's default program is checked, and the message names it."""
    from tip.agents.seat_cli import DEFAULT_COMMAND
    import tip.server.ui_api as ui_api

    program = DEFAULT_COMMAND[0]
    seen = []
    monkeypatch.setattr(ui_api.shutil, "which",
                        lambda p: seen.append(p) or None)
    client, _, _ = api_client(tmp_path)
    with client:
        _endpoint(client, "bare", {"adapter": "cli_subprocess"})
        body = client.post("/api/endpoints/bare.yaml/test", headers=A).json()
        assert body["ok"] is False and program in body["message"]
        assert seen == [program]
        monkeypatch.setattr(ui_api.shutil, "which", lambda p: f"/bin/{p}")
        body = client.post("/api/endpoints/bare.yaml/test", headers=A).json()
        assert body == {"ok": True, "message": f"Found {program}"}
