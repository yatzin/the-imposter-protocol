"""HTTP seat routes: wait / act for an external (cli) seat."""
import json
import threading
import time

import pytest
import yaml
from starlette.websockets import WebSocketDisconnect

from tests.helpers import ADMIN, COLORS, DATA_DIR, api_client, auth

BOTS = yaml.safe_load((DATA_DIR / "matches" / "defaults" / "bots-classic.yaml").read_text(encoding="utf-8"))
SEED = 987654


def _doc(**top):
    doc = {**BOTS, "seed": SEED, "seats": [dict(s) for s in BOTS["seats"]], **top}
    doc["seats"][COLORS.index("Orange")]["adapter"] = "cli"
    return doc


def _new(client, **top):
    """Create a match with Orange as a cli seat; (match id, orange token)."""
    mid = client.post("/api/matches", headers=auth(ADMIN), json={"config": _doc(**top)}).json()["id"]
    r = client.post(f"/api/matches/{mid}/seats/Orange/join", headers=auth(ADMIN))
    assert r.status_code == 200
    body = r.json()
    assert body["seat"] == "Orange" and body["token"] and body["server"].startswith("http")
    return mid, body["token"]


def _valid(request) -> dict:
    kind = request["kind"]
    if kind == "free_roam":
        return {"action": {"type": "wait", "args": {"ticks": 1}}}
    if kind == "vote":
        return {"vote": "skip"}
    if kind == "name":
        return {"name": "Quill", "backstory": "A traveler.", "secret": "A grudge."}
    return {"speech": ""}


def _ended(client, mid) -> bool:
    return client.get(f"/api/matches/{mid}", headers=auth(ADMIN)).json()["state"] == "ended"


def test_seat_loop_over_http(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 6})
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        answered = 0
        while True:
            r = client.get("/api/seat/wait?timeout=5", headers=auth(token))
            assert r.status_code == 200, r.text
            body = r.json()
            if body["state"] == "waiting":
                continue
            if body["state"] == "ended":
                assert body["winner"] and body["reason"]
                break
            assert body["state"] == "decide"
            req = body["request"]
            assert req["system"] and req["user"] and req["attempt"] == 1
            a = client.post("/api/seat/act", headers=auth(token),
                            json={"response": _valid(req)})
            assert a.status_code == 200, a.text
            assert a.json()["status"] == "accepted" and a.json()["error"] is None
            answered += 1
        assert answered > 0
        end = time.monotonic() + 20
        while not _ended(client, mid) and time.monotonic() < end:
            time.sleep(0.05)
        assert _ended(client, mid)
        seats = client.get(f"/api/matches/{mid}", headers=auth(ADMIN)).json()["seats"]
        assert seats[COLORS.index("Orange")]["name"] == "Quill"
        assert all(s["name"] for s in seats)


def test_wait_after_end_returns_ended_and_act_409(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 3})
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        end = time.monotonic() + 30
        while time.monotonic() < end:
            r = client.get("/api/seat/wait?timeout=5", headers=auth(token)).json()
            if r["state"] == "decide":
                client.post("/api/seat/act", headers=auth(token),
                            json={"response": _valid(r["request"])})
            elif r["state"] == "ended":
                break
        assert _ended(client, mid)
        for _ in range(2):  # a wait sent after the end answers at once, every time
            r = client.get("/api/seat/wait?timeout=5", headers=auth(token))
            assert r.status_code == 200 and r.json()["state"] == "ended"
            assert r.json()["winner"] and r.json()["reason"]
        assert client.post("/api/seat/act", headers=auth(token),
                           json={"response": "{}"}).status_code == 409
        assert client.post(f"/api/matches/{mid}/seats/Orange/join",
                           headers=auth(ADMIN)).status_code == 409


def test_wait_after_stop_returns_stopped(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))
        r = client.get("/api/seat/wait?timeout=5", headers=auth(token))
        assert r.status_code == 200 and r.json() == {"state": "stopped"}


def test_act_accepts_string_response(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        req = client.get("/api/seat/wait?timeout=10", headers=auth(token)).json()["request"]
        raw = json.dumps(_valid(req))
        r = client.post("/api/seat/act", headers=auth(token), json={"response": raw})
        assert r.json()["status"] == "accepted"
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_act_retry_returns_next(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        first = client.get("/api/seat/wait?timeout=10", headers=auth(token)).json()["request"]
        r = client.post("/api/seat/act", headers=auth(token), json={"response": "garbage"})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "retry" and body["error"]
        assert body["next"]["attempt"] == 2 and body["next"]["error"]
        assert body["next"]["kind"] == first["kind"]
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_wait_is_repeatable(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        a = client.get("/api/seat/wait?timeout=10", headers=auth(token)).json()
        b = client.get("/api/seat/wait?timeout=10", headers=auth(token)).json()
        assert a["state"] == b["state"] == "decide"
        assert a["request"]["request_id"] == b["request"]["request_id"] == 1
        assert "prompt_id" not in a["request"]
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_request_id_counts_per_seat_and_stale_answer_409(tmp_path):
    """request_id is this seat's own counter (1, 2, 3 ... with no gaps, whatever the other
    seats were asked). An answer naming another request gets 409 and changes nothing."""
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 6})
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        ids = []
        for _ in range(3):
            body = client.get("/api/seat/wait?timeout=10", headers=auth(token)).json()
            assert body["state"] == "decide", body
            req = body["request"]
            ids.append(req["request_id"])
            stale = client.post("/api/seat/act", headers=auth(token),
                                json={"response": _valid(req), "request_id": req["request_id"] + 5})
            assert stale.status_code == 409 and "tip seat wait" in stale.json()["detail"]
            again = client.get("/api/seat/wait?timeout=0", headers=auth(token)).json()
            assert again["request"]["request_id"] == req["request_id"]  # still pending
            a = client.post("/api/seat/act", headers=auth(token),
                            json={"response": _valid(req), "request_id": req["request_id"]})
            assert a.status_code == 200 and a.json()["status"] == "accepted", a.text
        assert ids == [1, 2, 3]
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_wait_times_out_waiting_and_caps(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)  # not started: nothing pending
        r = client.get("/api/seat/wait?timeout=0.2", headers=auth(token))
        assert r.json() == {"state": "waiting"}
        assert client.get("/api/seat/wait?timeout=-1", headers=auth(token)).status_code == 422


def test_wait_returns_stopped_when_match_stops(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)  # not started: the wait blocks
        got = {}
        t = threading.Thread(target=lambda: got.update(
            client.get("/api/seat/wait?timeout=30", headers=auth(token)).json()))
        t.start()
        time.sleep(0.3)
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))
        t.join(15)
        assert got == {"state": "stopped"}


def test_act_without_pending_409(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)  # not started: nothing pending
        r = client.post("/api/seat/act", headers=auth(token), json={"response": "{}"})
        assert r.status_code == 409 and r.json()["detail"]


def test_act_timeout_is_504(tmp_path, monkeypatch):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        client.get("/api/seat/wait?timeout=10", headers=auth(token))

        async def slow(raw, request_id=None):
            raise TimeoutError

        monkeypatch.setattr(mgr.get(mid).seats["Orange"], "submit", slow)
        r = client.post("/api/seat/act", headers=auth(token), json={"response": "{}"})
        assert r.status_code == 504 and r.json()["detail"]
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_seat_token_cannot_spectate(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        routes = [("GET", "/api/configs"), ("POST", "/api/matches"), ("GET", "/api/matches"),
                  ("GET", f"/api/matches/{mid}"), ("POST", f"/api/matches/{mid}/start"),
                  ("POST", f"/api/matches/{mid}/pause"), ("POST", f"/api/matches/{mid}/resume"),
                  ("POST", f"/api/matches/{mid}/stop"), ("POST", f"/api/matches/{mid}/step"),
                  ("PUT", f"/api/matches/{mid}/mode"), ("GET", f"/api/matches/{mid}/events"),
                  ("POST", f"/api/matches/{mid}/seats/Orange/join")]
        for method, path in routes:
            r = client.request(method, path, headers=auth(token), json={})
            assert r.status_code == 403, (method, path, r.status_code)
            assert "events" not in r.text and "Orange" not in r.text
        for path in (f"/api/matches/{mid}/stream?token={token}",):
            with client.websocket_connect(path) as ws:
                with pytest.raises(WebSocketDisconnect) as e:
                    ws.receive_json()
                assert e.value.code == 4403
        # admin token is not a seat token
        assert client.get("/api/seat/wait?timeout=0", headers=auth(ADMIN)).status_code == 403
        assert client.post("/api/seat/act", headers=auth(ADMIN),
                           json={"response": "{}"}).status_code == 403
        # re-join: the old token is dead (401), the new one works
        new = client.post(f"/api/matches/{mid}/seats/Orange/join", headers=auth(ADMIN)).json()
        assert client.get("/api/seat/wait?timeout=0", headers=auth(token)).status_code == 401
        assert client.get("/api/seat/wait?timeout=0",
                          headers=auth(new["token"])).status_code == 200


def test_join_errors(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, _ = _new(client)
        assert client.post(f"/api/matches/{mid}/seats/Red/join",
                           headers=auth(ADMIN)).status_code == 422
        assert client.post("/api/matches/20260101-000000-1/seats/Orange/join",
                           headers=auth(ADMIN)).status_code == 404
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))
        assert client.post(f"/api/matches/{mid}/seats/Orange/join",
                           headers=auth(ADMIN)).status_code == 409


def test_seat_payload_has_no_folder_id(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 4})
        assert str(SEED) in mid  # the folder id carries the seed
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        bodies = []
        for _ in range(40):
            r = client.get("/api/seat/wait?timeout=5", headers=auth(token))
            assert r.status_code == 200, r.text
            bodies.append(r.text)
            body = r.json()
            if body["state"] in ("ended", "stopped", "failed"):
                break
            if body["state"] == "decide":
                a = client.post("/api/seat/act", headers=auth(token),
                                json={"response": "garbage" if len(bodies) == 1
                                      else _valid(body["request"])})
                bodies.append(a.text)
        assert len(bodies) > 3
        for text in bodies:
            assert mid not in text and str(SEED) not in text
            assert tmp_path.name not in text


def _human_match(client, **rules):
    """A match with Orange as a human seat, stepped by hand, no naming or introductions."""
    doc = {**BOTS, "seed": SEED, "seats": [dict(s) for s in BOTS["seats"]], "run_mode": "step",
           "rules": {**BOTS.get("rules", {}), "self_naming": False, "introductions": False,
                     "backstories": False, **rules}}
    doc["seats"][COLORS.index("Orange")]["adapter"] = "human"
    mid = client.post("/api/matches", headers=auth(ADMIN), json={"config": doc}).json()["id"]
    token = client.post(f"/api/matches/{mid}/seats/Orange/join", headers=auth(ADMIN)).json()["token"]
    client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
    return mid, token


def _request(client, token, timeout=10) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        body = client.get("/api/seat/wait?timeout=1", headers=auth(token)).json()
        if body["state"] == "decide":
            return body["request"]
    raise AssertionError("no decision became pending")


def _decisions(client, mid) -> list[dict]:
    rows = client.get(f"/api/matches/{mid}/events?type=decision", headers=auth(ADMIN)).json()
    return [r["payload"] for r in rows if r["payload"]["agent"] == "Orange"]


def test_act_with_say(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _human_match(client, emergency_meetings_per_agent=0)
        req = _request(client, token)
        assert req["kind"] == "free_roam"
        r = client.post("/api/seat/act", headers=auth(token), json={
            "response": {"action": {"type": "wait", "args": {"ticks": 1}}},
            "say": {"text": "hello room"}})
        assert r.status_code == 200 and r.json()["status"] == "accepted", r.text
        client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN), json={"n": 1})
        end = time.monotonic() + 10
        said = []
        while not said and time.monotonic() < end:
            events = client.get("/api/seat/events?since=0", headers=auth(token)).json()
            said = [e for e in events if e["type"] == "said" and e["payload"]["from"] == "Orange"]
            time.sleep(0.05)
        assert said and said[0]["payload"]["text"] == "hello room"
        assert _decisions(client, mid)[0]["parsed"]["say"]["text"] == "hello room"
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_talk_now_wakes_human(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _human_match(client, salience=["no_intent"], max_idle_ticks=50,
                                emergency_meetings_per_agent=0)
        _request(client, token)
        r = client.post("/api/seat/act", headers=auth(token),
                        json={"response": {"action": {"type": "wait", "args": {"ticks": 5}}}})
        assert r.json()["status"] == "accepted"
        # mid-task: not asked again by itself
        client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN), json={"n": 2})
        time.sleep(0.5)
        assert client.get("/api/seat/wait?timeout=0.3", headers=auth(token)).json()["state"] == "waiting"
        assert client.post("/api/seat/talk_now", headers=auth(token)).json() == {"status": "ok"}
        client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN), json={"n": 1})
        req = _request(client, token)
        assert req["kind"] == "free_roam"
        a = client.post("/api/seat/act", headers=auth(token),
                        json={"response": {"say": {"text": "got a minute?"}}})
        assert a.json()["status"] == "accepted", a.text
        assert _decisions(client, mid)[-1]["reason"] == "wants_to_talk"
        client.post(f"/api/matches/{mid}/step", headers=auth(ADMIN), json={"n": 1})
        end = time.monotonic() + 10
        sent = []
        while not sent and time.monotonic() < end:
            events = client.get("/api/seat/events?since=0", headers=auth(token)).json()
            sent = [e for e in events if e["type"] == "said" and e["payload"]["from"] == "Orange"]
            time.sleep(0.05)
        assert sent and sent[0]["payload"]["text"] == "got a minute?"
        # the wait keeps running: nothing replaced or cleared it
        rows = client.get(f"/api/matches/{mid}/events", headers=auth(ADMIN)).json()
        assert not [e for e in rows if e["type"] == "intent_cleared" and e["actor"] == "Orange"]
        assert [d["kind"] for d in _decisions(client, mid)].count("free_roam") == 2
        state = client.get("/api/seat/state", headers=auth(token)).json()
        assert state["you"]["color"] == "Orange"
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))


def test_talk_now_needs_a_human_seat(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=auth(ADMIN))
        assert client.post("/api/seat/talk_now", headers=auth(token)).status_code == 409
        assert client.post("/api/seat/talk_now", headers=auth("wrong")).status_code == 401
        client.post(f"/api/matches/{mid}/stop", headers=auth(ADMIN))
