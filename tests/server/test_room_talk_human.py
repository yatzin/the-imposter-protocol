"""A human seat uses the chat box's calls against bots: a free message with the action, the talk
now route, and the empty pool."""
from tests.helpers import ADMIN, api_client, auth
from tests.server.test_seat_views import A, _join, _new, _pending

WAIT = {"type": "wait", "args": {"ticks": 1}}


def _act(client, token, response, **extra):
    r = client.post("/api/seat/act", headers=auth(token), json={"response": response, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _said(client, mid, **match):
    return [e for e in client.get(f"/api/matches/{mid}/events", headers=A).json()
            if e["type"] == "said" and e["actor"] == "Orange"
            and all(e["payload"].get(k) == v for k, v in match.items())]


def _free_roam(client, token):
    """Answer name/introduction turns until a free-roam decision is pending."""
    for _ in range(40):
        req = _pending(client, token)
        if req["kind"] == "free_roam":
            return req
        body = ({"name": "Quill", "backstory": "A traveler.", "secret": "A grudge."}
                if req["kind"] == "name" else {"speech": ""})
        _act(client, token, body)
    raise AssertionError("no free-roam turn")


def test_free_message_with_the_action_then_talk_now_then_empty_pool(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 12, "chatter_pool": 1,
                                         "chatter_refill_ticks": 9})
        client.post(f"/api/matches/{mid}/start", headers=A)
        req = _free_roam(client, token)
        assert any(o["type"] == "say" for o in req["allowed_actions"])
        # 1. a held message goes out with the chosen action (the UI puts `say` in the answer)
        out = _act(client, token, {"action": {"type": "wait", "args": {"ticks": 4}},
                                   "say": {"to": None, "private": False, "text": "hello room"}},
                   request_id=req["request_id"])
        assert out["status"] == "accepted"
        assert _said(client, mid, text="hello room", to=None, private=False)
        view = client.get("/api/seat/state", headers=auth(token)).json()
        assert view["chatter_left"] == 0 and view["chatter_next"] is not None
        # 2. talk now between turns: the route answers (that the seat is then asked at the next
        # tick is covered by the runner tests; here the match runs on by itself, so it is a race)
        r = client.post("/api/seat/talk_now", headers=auth(token))
        assert r.status_code == 200 and r.json() == {"status": "ok"}
        req = _free_roam(client, token)
        # 3. empty pool: the free message is refused, the action still runs; `say` is the action
        out = _act(client, token, {"action": WAIT, "say": {"text": "too many"}})
        assert out["status"] == "accepted" and not _said(client, mid, text="too many")
        rejected = [e for e in client.get(f"/api/matches/{mid}/events", headers=A).json()
                    if e["type"] == "action_rejected"
                    and e["payload"].get("reason") == "no free messages left"]
        assert rejected
        req = _free_roam(client, token)
        out = _act(client, token, {"action": {"type": "say", "args": {
            "to": None, "private": False, "text": "as my action"}}})
        assert out["status"] == "accepted" and _said(client, mid, text="as my action")
        client.post(f"/api/matches/{mid}/stop", headers=A)


def test_quick_reply_from_a_human_seat(tmp_path):
    """Bots talk to the human now and then; the human answers a `quick_reply` turn with only a
    `say`, and it goes out as a quick message to the speaker."""
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 60}, seed=3)
        client.post(f"/api/matches/{mid}/start", headers=A)
        for _ in range(200):
            req = _pending(client, token)
            if req["kind"] == "quick_reply":
                break
            if req["kind"] == "free_roam":
                _act(client, token, {"action": WAIT})
            else:
                body = ({"name": "Quill", "backstory": "A traveler.", "secret": "A grudge."}
                        if req["kind"] == "name" else {"speech": ""} if req["kind"] != "vote"
                        else {"vote": "skip"})
                _act(client, token, body)
        else:
            raise AssertionError("no quick reply was asked")
        assert "spoke to you directly" in req["user"]
        out = _act(client, token, {"say": {"to": None, "private": False, "text": "I hear you"}})
        assert out["status"] == "accepted"
        assert _said(client, mid, text="I hear you", quick=True)
        client.post(f"/api/matches/{mid}/stop", headers=A)
