"""Browser sign-in: one-time codes, the session cookie, the Host / Origin guards and the
static web files."""
import pytest
import yaml
from starlette.websockets import WebSocketDisconnect

import tip.server.web as web

from tests.helpers import ADMIN, DATA_DIR, api_client, auth

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
BOTS = yaml.safe_load((DATA_DIR / "matches" / "defaults" / "bots-classic.yaml").read_text(encoding="utf-8"))
EXPIRED = "This sign-in link has expired. Start the game again from the launcher."


def _client(tmp_path):
    client, _, _ = api_client(tmp_path, base_url=BASE, allowed_hosts=HOSTS)
    return client


def _mint(client) -> str:
    r = client.post("/api/login-codes", headers=auth(ADMIN))
    assert r.status_code == 200, r.text
    return r.json()["code"]


def _sign_in(client) -> str:
    r = client.get("/login", params={"code": _mint(client)}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    return r.cookies["tip_session"]


def _cookie(sid: str) -> dict:
    return {"Cookie": f"tip_session={sid}"}


def test_login_code_single_use(tmp_path):
    with _client(tmp_path) as client:
        code = _mint(client)
        assert len(code) >= 32
        r = client.get("/login", params={"code": code}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        set_cookie = r.headers["set-cookie"]
        assert set_cookie.startswith("tip_session=")
        lowered = set_cookie.lower()
        assert "httponly" in lowered and "samesite=strict" in lowered and "path=/" in lowered
        assert "secure" not in lowered.replace("samesite", "")
        client.cookies.clear()
        r = client.get("/login", params={"code": code}, follow_redirects=False)
        assert r.status_code == 200 and EXPIRED in r.text
        assert "set-cookie" not in r.headers
        r = client.get("/login", params={"code": "made-up"}, follow_redirects=False)
        assert r.status_code == 200 and EXPIRED in r.text


def test_login_code_expires(tmp_path, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(web, "_now", lambda: now[0])
    with _client(tmp_path) as client:
        code = _mint(client)
        now[0] += 121
        r = client.get("/login", params={"code": code}, follow_redirects=False)
        assert r.status_code == 200 and EXPIRED in r.text
        assert "set-cookie" not in r.headers


def test_cookie_grants_admin_get(tmp_path):
    with _client(tmp_path) as client:
        sid = _sign_in(client)
        client.cookies.clear()
        assert client.get("/api/matches").status_code == 401  # no cookie, no token
        r = client.get("/api/matches", headers=_cookie(sid))
        assert r.status_code == 200 and r.json() == []
        assert client.get("/api/configs", headers=_cookie(sid)).status_code == 200


def test_cookie_post_needs_header_and_origin(tmp_path):
    with _client(tmp_path) as client:
        sid = _sign_in(client)
        client.cookies.clear()
        body = {"config": "bots-classic"}
        r = client.post("/api/matches", json=body, headers={**_cookie(sid), "Origin": BASE})
        assert r.status_code == 403  # no X-TIP
        r = client.post("/api/matches", json=body,
                        headers={**_cookie(sid), "X-TIP": "1", "Origin": "http://evil.example"})
        assert r.status_code == 403
        r = client.post("/api/matches", json=body, headers={**_cookie(sid), "X-TIP": "1"})
        assert r.status_code == 403  # no Origin
        r = client.post("/api/matches", json=body,
                        headers={**_cookie(sid), "X-TIP": "1", "Origin": BASE})
        assert r.status_code == 201
        r = client.post("/api/matches", json=body,
                        headers={**_cookie(sid), "X-TIP": "1", "Origin": f"http://localhost:{PORT}"})
        assert r.status_code == 201
        # Bearer still works without either header
        assert client.post("/api/matches", json=body, headers=auth(ADMIN)).status_code == 201


def test_bad_host_rejected(tmp_path):
    with _client(tmp_path) as client:
        for host in (f"evil.example:{PORT}", "127.0.0.1:9999", "127.0.0.1"):
            r = client.get("/api/health", headers={"Host": host})
            assert r.status_code == 400, host
            assert client.get("/", headers={"Host": host}).status_code == 400
        assert client.get("/api/health", headers={"Host": f"localhost:{PORT}"}).status_code == 200
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/api/matches/x/stream?token={ADMIN}",
                                          headers={"Host": f"evil.example:{PORT}"}) as ws:
                ws.receive_json()


def test_stale_cookie_401(tmp_path):
    """Server restarted while a tab is open: the old cookie gets 401 JSON, not 500."""
    with _client(tmp_path / "a") as first:
        sid = _sign_in(first)
    with _client(tmp_path / "b") as fresh:
        fresh.cookies.clear()
        r = fresh.get("/api/matches", headers=_cookie(sid))
        assert r.status_code == 401
        assert r.json() == {"detail": "Session ended — start again from the launcher"}
        r = fresh.post("/api/matches", json={"config": "bots-classic"},
                       headers={**_cookie(sid), "X-TIP": "1", "Origin": BASE})
        assert r.status_code == 401


def test_static_no_escape(tmp_path):
    with _client(tmp_path) as client:
        for path in ("/static/../server/app.py", "/static/..%2fserver%2fapp.py",
                     "/static/%2e%2e/server/app.py", "/static/", "/static/nope.js"):
            assert client.get(path).status_code == 404, path
        r = client.get("/static/index.html")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")


def test_index_served_without_auth(tmp_path):
    with _client(tmp_path) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/html")
        assert "Impostor Protocol" in r.text


def test_login_codes_bearer_only(tmp_path):
    with _client(tmp_path) as client:
        sid = _sign_in(client)
        client.cookies.clear()
        r = client.post("/api/login-codes",
                        headers={**_cookie(sid), "X-TIP": "1", "Origin": BASE})
        assert r.status_code == 403
        assert client.post("/api/login-codes").status_code == 401
        assert client.post("/api/login-codes", headers=auth("wrong")).status_code == 401


def test_no_guard_when_hosts_not_given(tmp_path):
    """Direct construction (no allowed hosts) keeps the old behavior: any Host."""
    client, _, _ = api_client(tmp_path)
    with client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code == 200



def _stream_close_code(client, path: str, headers: dict) -> int | None:
    """The close code of a stream connection, or None when it was accepted (it sent data).
    The Host header is set from `base_url` (the test client does not do it for WebSockets)."""
    host = client.base_url.netloc.decode()
    with client.websocket_connect(path, headers={**headers, "Host": host}) as ws:
        try:
            ws.receive_json()
        except WebSocketDisconnect as e:
            return e.code
        return None


def _stopped_match(client) -> str:
    """A stopped match: an accepted stream sends its status and closes at once."""
    mid = client.post("/api/matches", json={"config": "bots-classic"},
                      headers=auth(ADMIN)).json()["id"]
    assert client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN)).json()["state"] == "stopped"
    return mid


def test_stream_accepts_cookie_same_origin_only(tmp_path):
    """A signed-in browser may open the live stream with its cookie, but only from our own
    page (WebSockets have no CORS, so the Origin is checked). Tokens work as before."""
    with _client(tmp_path) as client:
        sid = _sign_in(client)
        client.cookies.clear()
        path = f"/api/matches/{_stopped_match(client)}/stream"
        assert _stream_close_code(client, path, {**_cookie(sid), "Origin": BASE}) is None
        assert _stream_close_code(
            client, path, {**_cookie(sid), "Origin": f"http://localhost:{PORT}"}) is None
        assert _stream_close_code(client, path, _cookie(sid)) == 4403  # no Origin
        assert _stream_close_code(
            client, path, {**_cookie(sid), "Origin": "http://evil.example"}) == 4403
        assert _stream_close_code(
            client, path, {**_cookie(sid), "Origin": f"http://127.0.0.1:{PORT + 1}"}) == 4403
        assert _stream_close_code(client, path, {"Cookie": "tip_session=made-up",
                                                 "Origin": BASE}) == 4401
        assert _stream_close_code(client, path, {"Origin": BASE}) == 4401  # nothing at all
        assert _stream_close_code(client, f"{path}?token={ADMIN}", {}) is None  # unchanged
        # a seat token never gets the stream, cookie or not
        doc = {**BOTS, "seats": [dict(s) for s in BOTS["seats"]]}
        doc["seats"][0]["adapter"] = "cli"
        mid = client.post("/api/matches", json={"config": doc}, headers=auth(ADMIN)).json()["id"]
        color = doc["seats"][0]["color"]
        token = client.post(f"/api/matches/{mid}/seats/{color}/join",
                            headers=auth(ADMIN)).json()["token"]
        assert _stream_close_code(client, f"/api/matches/{mid}/stream?token={token}",
                                  {**_cookie(sid), "Origin": BASE}) == 4403


def test_stream_cookie_without_allowed_hosts_needs_same_host_origin(tmp_path):
    """Direct construction (no allowed hosts): the Origin must name the request's own Host."""
    client, _, _ = api_client(tmp_path)
    with client:
        sid = _sign_in(client)
        client.cookies.clear()
        path = f"/api/matches/{_stopped_match(client)}/stream"
        assert _stream_close_code(client, path,
                                  {**_cookie(sid), "Origin": "http://testserver"}) is None
        assert _stream_close_code(client, path, _cookie(sid)) == 4403
        assert _stream_close_code(client, path,
                                  {**_cookie(sid), "Origin": "http://evil.example"}) == 4403
