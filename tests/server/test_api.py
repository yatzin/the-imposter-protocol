"""HTTP API: match control and the spectator stream."""
import time

import pytest
import yaml
from starlette.websockets import WebSocketDisconnect

from tests.helpers import ADMIN, DATA_DIR, api_client, auth

BOTS = yaml.safe_load((DATA_DIR / "matches" / "defaults" / "bots-classic.yaml").read_text(encoding="utf-8"))
ID = "20260101-000000-1"


def _poll(client, id, states, secs=60):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        st = client.get(f"/api/matches/{id}", headers=auth(ADMIN)).json()
        if st["state"] in states:
            return st
        time.sleep(0.05)
    raise AssertionError(f"match never reached {states}")


def _stable_events(client, id):
    last = -1
    for _ in range(200):
        n = client.get(f"/api/matches/{id}", headers=auth(ADMIN)).json()["events"]
        if n == last and n > 0:
            return n
        last = n
        time.sleep(0.3)
    raise AssertionError("event count never settled")


def test_health_open_everything_else_401(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert client.get("/api/health").json() == {"ok": True}
        routes = [("GET", "/api/configs"), ("POST", "/api/matches"), ("GET", "/api/matches"),
                  ("GET", f"/api/matches/{ID}"), ("POST", f"/api/matches/{ID}/start"),
                  ("POST", f"/api/matches/{ID}/pause"), ("POST", f"/api/matches/{ID}/resume"),
                  ("POST", f"/api/matches/{ID}/stop"), ("POST", f"/api/matches/{ID}/step"),
                  ("PUT", f"/api/matches/{ID}/mode"), ("GET", f"/api/matches/{ID}/events"),
                  ("POST", f"/api/matches/{ID}/seats/Orange/join"),
                  ("GET", "/api/seat/wait"), ("POST", "/api/seat/act"),
                  ("POST", "/api/seat/talk_now")]
        for method, path in routes:
            for headers in ({}, auth("wrong"), {"Authorization": "Basic abc"}):
                r = client.request(method, path, headers=headers, json={})
                assert r.status_code == 401, (method, path, r.status_code)


def test_create_by_name_and_inline(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.get("/api/configs", headers=auth(ADMIN))
        assert "bots-classic.yaml" in r.json()
        r = client.post("/api/matches", headers=auth(ADMIN), json={"config": "bots-classic"})
        assert r.status_code == 201 and r.json()["state"] == "created"
        assert isinstance(r.json()["warnings"], list)
        r = client.post("/api/matches", headers=auth(ADMIN),
                        json={"config": "bots-classic.yaml", "overrides": {"seed": 5}})
        assert r.status_code == 201
        r = client.post("/api/matches", headers=auth(ADMIN), json={"config": BOTS})
        assert r.status_code == 201
        assert len(client.get("/api/matches", headers=auth(ADMIN)).json()) == 3


def test_create_bad_config_422_lists_errors(tmp_path):
    client, _, _ = api_client(tmp_path)
    bad_map = {**BOTS, "map": "maps/missing.yaml"}
    with client:
        for config in ("nope", "../x", "a/b", {"seats": []}, bad_map):
            r = client.post("/api/matches", headers=auth(ADMIN), json={"config": config})
            assert r.status_code == 422, config
            body = r.json()
            assert body["errors"] and isinstance(body["warnings"], list)


def test_unknown_id_404_and_conflicts_409(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        for method, path in (("GET", f"/api/matches/{ID}"), ("POST", f"/api/matches/{ID}/start"),
                             ("GET", f"/api/matches/{ID}/events"), ("POST", "/api/matches/x/stop")):
            assert client.request(method, path, headers=auth(ADMIN)).status_code == 404
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": "bots-classic"}).json()["id"]
        assert client.post(f"/api/matches/{mid}/pause", headers=auth(ADMIN)).status_code == 409
        assert client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN)).status_code == 200
        assert client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN)).status_code == 409


def test_full_match_over_http(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": "bots-classic"}).json()["id"]
        r = client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        assert r.status_code == 200
        st = _poll(client, mid, {"ended", "failed"})
        assert st["state"] == "ended" and st["winner"]
        events = client.get(f"/api/matches/{mid}/events", headers=auth(ADMIN)).json()
        lines = (tmp_path / "matches" / mid / "events.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(events) == len([ln for ln in lines if ln.strip()])
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        tail = client.get(f"/api/matches/{mid}/events?since={len(events) - 2}",
                          headers=auth(ADMIN)).json()
        assert len(tail) == 2
        only = client.get(f"/api/matches/{mid}/events?type=decision", headers=auth(ADMIN)).json()
        assert only and all(e["type"] == "decision" for e in only)


def test_step_and_mode_routes(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": {**BOTS, "run_mode": "step"}}).json()["id"]
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        assert client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN),
                           json={"n": 0}).status_code == 422
        assert client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN),
                           json={"n": 1}).status_code == 200
        assert client.put(f"/api/matches/{mid}/mode", headers=auth(ADMIN),
                          json={"mode": "bogus"}).status_code == 422
        r = client.put(f"/api/matches/{mid}/mode", headers=auth(ADMIN), json={"mode": "autopilot"})
        assert r.status_code == 200 and r.json()["mode"] == "autopilot"
        assert client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN)).json()["state"] \
            == "stopped"


def test_stream_replays_then_live_then_status(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        st = client.post("/api/matches", headers=auth(ADMIN),
                         json={"config": {**BOTS, "run_mode": "step"}}).json()
        mid = st["id"]
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        setup = _stable_events(client, mid)  # step mode holds after the setup events
        assert setup > 0
        with client.websocket_connect(f"/api/matches/{mid}/stream?since=0&token={ADMIN}") as ws:
            first = [ws.receive_json() for _ in range(setup)]
            assert [e["seq"] for e in first] == list(range(1, setup + 1))
            client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN), json={"n": 1})
            more = ws.receive_json()
            assert more["seq"] == setup + 1
            client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))
            last = more
            while last.get("type") != "_status":
                last = ws.receive_json()
            assert last["state"] == "stopped" and last["id"] == mid
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        # `since` filters the replay; header auth works too
        with client.websocket_connect(f"/api/matches/{mid}/stream?since=1000000",
                                      headers=auth(ADMIN)) as ws:
            assert ws.receive_json()["type"] == "_status"


def test_stream_client_message_does_not_end_it_and_disconnect_unsubscribes(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": {**BOTS, "run_mode": "step"}}).json()["id"]
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        setup = _stable_events(client, mid)
        log = mgr.get(mid).log
        before = len(log._listeners)
        with client.websocket_connect(f"/api/matches/{mid}/stream?token={ADMIN}") as ws:
            assert [ws.receive_json()["seq"] for _ in range(setup)][-1] == setup
            assert len(log._listeners) == before + 1
            ws.send_text("hello")  # any client message is ignored
            ws.send_json({"type": "ping"})
            client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN), json={"n": 1})
            assert ws.receive_json()["seq"] == setup + 1  # still streaming
        end = time.monotonic() + 10
        while len(log._listeners) != before and time.monotonic() < end:
            time.sleep(0.02)
        assert len(log._listeners) == before  # the disconnect unsubscribed
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_negative_since_rejected(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": "bots-classic"}).json()["id"]
        r = client.get(f"/api/matches/{mid}/events?since=-1", headers=auth(ADMIN))
        assert r.status_code == 422
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                    f"/api/matches/{mid}/stream?since=-1&token={ADMIN}") as ws:
                ws.receive_json()


def test_server_shutdown_stops_live_matches(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        running = client.post("/api/matches", headers=auth(ADMIN),
                              json={"config": {**BOTS, "run_mode": "step"}}).json()["id"]
        created = client.post("/api/matches", headers=auth(ADMIN),
                              json={"config": "bots-classic"}).json()["id"]
        client.post(f"/api/matches/{running}/start", headers=auth(ADMIN))
        _stable_events(client, running)
    for mid in (running, created):  # the app's shutdown stopped them and closed their logs
        h = mgr.get(mid)
        assert h.state == "stopped" and h.closed, (mid, h.state)


def test_stream_unknown_and_bad_token(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        for path, code in ((f"/api/matches/{ID}/stream?token={ADMIN}", 4404),
                           (f"/api/matches/{ID}/stream", 4401),
                           (f"/api/matches/{ID}/stream?token=bad", 4401)):
            with client.websocket_connect(path) as ws:
                with pytest.raises(WebSocketDisconnect) as e:
                    ws.receive_json()
                assert e.value.code == code


def test_internal_errors_are_500_not_client_errors(tmp_path):
    client, mgr, _ = api_client(tmp_path, raise_server_exceptions=False)
    with client:
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": "bots-classic"}).json()["id"]

        def boom_key(*a, **kw):
            raise KeyError("internal")

        def boom_value(*a, **kw):
            raise ValueError("internal detail")

        mgr.start = boom_key
        r = client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        assert r.status_code == 500 and "internal" not in r.text
        mgr.step, mgr.join = boom_value, boom_value
        for path, body in ((f"/api/matches/{mid}/step", {"n": 1}),
                           (f"/api/matches/{mid}/seats/Orange/join", None)):
            r = client.post(path, headers=auth(ADMIN), json=body)
            assert r.status_code == 422  # the manager's ValueError is the caller's problem here
        mgr.events = boom_key
        assert client.get(f"/api/matches/{mid}/events", headers=auth(ADMIN)).status_code == 500
        # an unknown id is still a plain 404
        assert client.post(f"/api/matches/{ID}/start", headers=auth(ADMIN)).status_code == 404


def test_events_include_text(tmp_path):
    """Each event from `/events` and the stream carries `text`: the spectator line the CLI's
    watch feed prints, or null when spectators get no line (private events, decisions). The
    world view also reads the private power notices (see test_world_view_reads_power_notices)."""
    client, _, _ = api_client(tmp_path)
    with client:
        mid = client.post("/api/matches", headers=auth(ADMIN),
                          json={"config": "bots-classic"}).json()["id"]
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        _poll(client, mid, {"ended", "failed"})
        events = client.get(f"/api/matches/{mid}/events", headers=auth(ADMIN)).json()
        assert events and all("text" in e for e in events)
        from tip.server.views import POWER_NOTICES
        assert all(e["text"] is None for e in events
                   if not e["public"] and e["type"] not in POWER_NOTICES)
        assert any(e["type"] == "decision" for e in events)
        public = [e for e in events if e["public"]]
        assert public and all(isinstance(e["text"], str) and e["text"] for e in public)
        ended = next(e for e in public if e["type"] == "match_ended")
        assert ended["text"].startswith(f"[tick {ended['tick']}] The match is over")
        # names learned from earlier events still apply to a slice
        names = {e["payload"]["agent"]: e["payload"]["name"] for e in events
                 if e["type"] == "agent_named"}
        renamed = {c: n for c, n in names.items() if n != c}
        later = next((e for e in public if e["seq"] > max(
            (x["seq"] for x in events if x["type"] == "agent_named"), default=0)
            and any(v in renamed for v in e["payload"].values() if isinstance(v, str))), None)
        if later is not None:
            one = client.get(f"/api/matches/{mid}/events?from_seq={later['seq']}"
                             f"&to_seq={later['seq']}", headers=auth(ADMIN)).json()
            assert one == [later]
        # the stream carries the same text
        with client.websocket_connect(f"/api/matches/{mid}/stream?token={ADMIN}") as ws:
            streamed = []
            while (msg := ws.receive_json())["type"] != "_status":
                streamed.append(msg)
        assert streamed == events
