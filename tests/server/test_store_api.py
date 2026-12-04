"""HTTP store routes: prompts and personalities (list, get, set, reset)."""
import json

import yaml

from tests.helpers import ADMIN, DATA_DIR, api_client, auth

BOTS = yaml.safe_load((DATA_DIR / "matches" / "defaults" / "bots-classic.yaml").read_text(encoding="utf-8"))
A = auth(ADMIN)


def _files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_list_get_set_reset_prompt(tmp_path):
    client, _, data = api_client(tmp_path)
    shipped = (DATA_DIR / "prompts" / "defaults" / "system.md").read_text(encoding="utf-8")
    with client:
        names = client.get("/api/prompts", headers=A).json()
        assert [n["name"] for n in names] == sorted(n["name"] for n in names)
        entry = next(n for n in names if n["name"] == "system.md")
        assert entry == {"name": "system.md", "is_custom": False, "has_default": True}
        r = client.put("/api/prompts/system.md", headers=A, json={"text": "mine"})
        assert r.status_code == 200
        assert r.json() == {"name": "system.md", "is_custom": True, "warnings": []}
        got = client.get("/api/prompts/system.md", headers=A).json()
        assert got == {"name": "system.md", "text": "mine", "default": shipped, "is_custom": True}
        r = client.delete("/api/prompts/system.md", headers=A)
        assert r.json() == {"name": "system.md", "text": shipped, "is_custom": False}
        assert client.get("/api/prompts/system.md", headers=A).json()["is_custom"] is False
        assert client.get("/api/prompts/nope.md", headers=A).status_code == 404


def test_put_md_unknown_placeholder_warns(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.put("/api/prompts/system.md", headers=A, json={"text": "hi ${nope}"})
        assert r.status_code == 200
        assert any("nope" in w for w in r.json()["warnings"])


def test_put_bad_yaml_400_untouched(tmp_path):
    client, _, data = api_client(tmp_path)
    before = _files(data)
    with client:
        r = client.put("/api/prompts/event_text.yaml", headers=A, json={"text": "- a list"})
        assert r.status_code == 400 and isinstance(r.json()["detail"], str)
        r = client.put("/api/prompts/formats.yaml", headers=A, json={"text": "a: [1, 2]"})
        assert r.status_code == 400
        r = client.put("/api/prompts/formats.yaml", headers=A, json={"text": "a: {"})
        assert r.status_code == 400
    assert _files(data) == before


def test_put_bad_personality_400(tmp_path):
    client, _, data = api_client(tmp_path)
    before = _files(data)
    with client:
        bad = "name: x\ntraits: t\nmessage_budget_multiplier: lots\n"
        r = client.put("/api/personalities/quiet.yaml", headers=A, json={"text": bad})
        assert r.status_code == 400 and isinstance(r.json()["detail"], str)
        r = client.put("/api/personalities/quiet.yaml", headers=A, json={"text": "- x"})
        assert r.status_code == 400
        r = client.put("/api/personalities/quiet.yaml", headers=A, json={"text": "a: ["})
        assert r.status_code == 400
    assert _files(data) == before


def test_new_custom_personality(tmp_path):
    client, _, _ = api_client(tmp_path)
    text = "name: pirate\ntraits: Talks like a pirate.\n"
    with client:
        assert client.put("/api/personalities/pirate.yaml", headers=A,
                          json={"text": text}).status_code == 200
        names = client.get("/api/personalities", headers=A).json()
        assert {"name": "pirate.yaml", "is_custom": True, "has_default": False} in names
        got = client.get("/api/personalities/pirate.yaml", headers=A).json()
        assert got["default"] is None and got["text"] == text
        seats = [dict(s) for s in BOTS["seats"]]
        seats[0]["personality"] = "pirate"
        r = client.post("/api/matches", headers=A, json={"config": {**BOTS, "seats": seats}})
        assert r.status_code == 201, r.text
        r = client.delete("/api/personalities/pirate.yaml", headers=A)
        assert r.status_code == 200 and r.json()["is_custom"] is False
        assert client.get("/api/personalities/pirate.yaml", headers=A).status_code == 404
        assert "pirate.yaml" not in [n["name"] for n in
                                     client.get("/api/personalities", headers=A).json()]


def test_store_rejects_bad_names_http(tmp_path):
    client, _, data = api_client(tmp_path)
    before = _files(data)
    with client:
        for store in ("prompts", "personalities"):
            for name in ("..%2Fx.md", "a%2Fb.md", "CON.yaml", "nul.md", "x.exe"):
                for method in ("GET", "PUT", "DELETE"):
                    r = client.request(method, f"/api/{store}/{name}", headers=A,
                                       json={"text": "x"})
                    # an encoded slash may not even reach the route: 404 is fine there
                    allowed = (400, 404) if "%2F" in name else (400,)
                    assert r.status_code in allowed, (store, name, method, r.status_code)
    assert _files(data) == before
    assert not list(tmp_path.rglob("x.md")) and not list(tmp_path.rglob("x.exe"))


def test_stores_admin_only(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        seats = [dict(s) for s in BOTS["seats"]]
        seats[4]["adapter"] = "cli"  # Orange
        assert seats[4]["color"] == "Orange"
        r = client.post("/api/matches", headers=A, json={"config": {**BOTS, "seats": seats}})
        mid = r.json()["id"]
        token = client.post(f"/api/matches/{mid}/seats/Orange/join", headers=A).json()["token"]
        for method, path in [("GET", "/api/prompts"), ("GET", "/api/prompts/system.md"),
                             ("PUT", "/api/prompts/system.md"), ("DELETE", "/api/prompts/system.md"),
                             ("GET", "/api/personalities"), ("DELETE", "/api/personalities/quiet.yaml")]:
            assert client.request(method, path, json={"text": "x"}).status_code == 401
            assert client.request(method, path, headers=auth("wrong"),
                                  json={"text": "x"}).status_code == 401
            assert client.request(method, path, headers=auth(token),
                                  json={"text": "x"}).status_code == 403


def test_put_text_too_long_422(tmp_path):
    client, _, data = api_client(tmp_path)
    before = _files(data)
    with client:
        r = client.put("/api/prompts/system.md", headers=A, json={"text": "x" * 200_001})
        assert r.status_code == 422
    assert _files(data) == before


def test_edit_applies_to_new_matches_only(tmp_path):
    client, _, _ = api_client(tmp_path)
    shipped = (DATA_DIR / "prompts" / "defaults" / "system.md").read_text(encoding="utf-8")
    seats = [dict(s) for s in BOTS["seats"]]
    seats[4]["adapter"] = "cli"  # a prompted seat, so the match snapshots its texts
    cfg = {**BOTS, "seats": seats}
    with client:
        a = client.post("/api/matches", headers=A, json={"config": cfg}).json()["id"]
        assert client.put("/api/prompts/system.md", headers=A,
                          json={"text": "custom system"}).status_code == 200
        b = client.post("/api/matches", headers=A, json={"config": cfg}).json()["id"]
    assert a != b
    ta = json.loads((tmp_path / "matches" / a / "prompt_texts.json").read_text(encoding="utf-8"))
    tb = json.loads((tmp_path / "matches" / b / "prompt_texts.json").read_text(encoding="utf-8"))
    assert ta["system.md"] == shipped
    assert tb["system.md"] == "custom system"


def _setup_text(**changes):
    doc = {**BOTS, **changes}
    return yaml.safe_dump(doc)


def test_setups_put_invalid_reference(tmp_path):
    client, _, data = api_client(tmp_path)
    seats = [dict(s) for s in BOTS["seats"]]
    seats[0]["personality"] = "ghost"
    with client:
        before = _files(data)
        for text, word in [(_setup_text(seats=seats), "ghost"),
                           (_setup_text(map="maps/ghost.yaml"), "ghost"),
                           (_setup_text(preset="ghost"), "ghost")]:
            r = client.put("/api/setups/mine.yaml", headers=A, json={"text": text})
            assert r.status_code == 422
            assert word in r.text
        assert _files(data) == before
        r = client.put("/api/setups/mine.yaml", headers=A, json={"text": _setup_text()})
        assert r.status_code == 200


def test_new_kinds_reset(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        shipped = client.get("/api/presets/lean.yaml", headers=A).json()["text"]
        assert client.put("/api/presets/lean.yaml", headers=A,
                          json={"text": "rules: {max_ticks: 50}"}).status_code == 200
        assert client.get("/api/presets/lean.yaml", headers=A).json()["is_custom"] is True
        assert client.delete("/api/presets/lean.yaml", headers=A).status_code == 200
        got = client.get("/api/presets/lean.yaml", headers=A).json()
        assert got["text"] == shipped and got["is_custom"] is False


def test_new_kinds_validate(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        bad = {"presets": "bogus: 1", "endpoints": "temperature: hot", "maps": "rooms: 3"}
        for kind, text in bad.items():
            r = client.put(f"/api/{kind}/x.yaml", headers=A, json={"text": text})
            assert r.status_code == 422, kind
        assert client.put("/api/presets/x.yaml", headers=A,
                          json={"text": "rules: {nope: 1}"}).status_code == 422
        assert client.put("/api/endpoints/x.yaml", headers=A,
                          json={"text": "adapter: cli_subprocess"}).status_code == 200


def test_new_kinds_reject_device_names(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.put("/api/maps/CON", headers=A, json={"text": "x: 1"})
        assert r.status_code in (404, 422)
        r = client.put("/api/maps/CON.yaml", headers=A, json={"text": "x: 1"})
        assert r.status_code in (404, 422)


def test_configs_lists_setups(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert "bots-classic.yaml" in client.get("/api/configs", headers=A).json()


def test_parsed_read_and_write(tmp_path):
    client, _, data = api_client(tmp_path)
    with client:
        got = client.get("/api/personalities/quiet.yaml/parsed", headers=A).json()
        assert got["data"]["name"] == "quiet" and got["is_custom"] is False
        doc = dict(got["data"], traits="Says almost nothing.")
        r = client.put("/api/personalities/quiet.yaml/parsed", headers=A, json={"data": doc})
        assert r.status_code == 200 and r.json()["is_custom"] is True
        text = (data / "personalities" / "custom" / "quiet.yaml").read_text(encoding="utf-8")
        assert list(yaml.safe_load(text)) == list(doc)  # key order kept
        assert client.get("/api/personalities/quiet.yaml/parsed",
                          headers=A).json()["data"]["traits"] == "Says almost nothing."


def test_parsed_write_validates_and_leaves_files(tmp_path):
    client, _, data = api_client(tmp_path)
    with client:
        before = _files(data)
        r = client.put("/api/endpoints/x.yaml/parsed", headers=A,
                       json={"data": {"temperature": "hot"}})
        assert r.status_code == 422 and isinstance(r.json()["detail"], str)
        r = client.put("/api/personalities/x.yaml/parsed", headers=A, json={"data": {"name": 1}})
        assert r.status_code == 400
        assert _files(data) == before


def test_parsed_refuses_text_items_and_unknown(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert client.get("/api/prompts/retry.md/parsed", headers=A).status_code == 400
        assert client.put("/api/prompts/retry.md/parsed", headers=A,
                          json={"data": {}}).status_code == 400
        assert client.get("/api/maps/nope.yaml/parsed", headers=A).status_code == 404
        assert client.get("/api/maps/meridian.yaml/parsed").status_code == 401
