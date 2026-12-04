"""Seat views (own events and state), re-join keeping the pending turn, and handover of a seat
to an AI or bot mid-match."""
import re
import shutil
import time
from pathlib import Path

import yaml

from tests.helpers import ADMIN, COLORS, DATA_DIR, api_client, auth
from tip.core.events import Event, can_see
from tip.core.log import MatchLog

A = auth(ADMIN)
BOTS = yaml.safe_load((DATA_DIR / "matches" / "defaults" / "bots-classic.yaml").read_text(encoding="utf-8"))
HIDDEN = {"decision", "memory_summary", "seat_knobs", "match_started"}
STEP = 20  # seconds: generous bound


def _doc(adapter="human", **top):
    doc = {**BOTS, "seed": 4242, "seats": [dict(s) for s in BOTS["seats"]], **top}
    doc["seats"][COLORS.index("Orange")]["adapter"] = adapter
    return doc


def _new(client, **top):
    """Create a match with Orange as a human seat; (match id, Orange token)."""
    r = client.post("/api/matches", headers=A, json={"config": _doc(**top)})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    return mid, _join(client, mid)


def _join(client, mid):
    r = client.post(f"/api/matches/{mid}/seats/Orange/join", headers=A)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _valid(request) -> dict:
    kind = request["kind"]
    if kind == "free_roam":
        return {"action": {"type": "wait", "args": {"ticks": 1}}}
    if kind == "vote":
        return {"vote": "skip"}
    if kind == "name":
        return {"name": "Quill", "backstory": "A traveler.", "secret": "A grudge."}
    return {"speech": ""}


def _pending(client, token) -> dict:
    end = time.monotonic() + STEP
    while time.monotonic() < end:
        body = client.get("/api/seat/wait?timeout=5", headers=auth(token)).json()
        if body["state"] == "decide":
            return body["request"]
        assert body["state"] == "waiting", body
    raise AssertionError("no decision became pending")


def _play_to_end(client, token) -> None:
    end = time.monotonic() + STEP * 3
    while time.monotonic() < end:
        body = client.get("/api/seat/wait?timeout=5", headers=auth(token)).json()
        if body["state"] == "decide":
            client.post("/api/seat/act", headers=auth(token),
                        json={"response": _valid(body["request"])})
        elif body["state"] == "ended":
            return
    raise AssertionError("match did not end")


def _status(client, mid) -> dict:
    return client.get(f"/api/matches/{mid}", headers=A).json()


def _wait_state(client, mid, state) -> dict:
    end = time.monotonic() + STEP * 3
    while time.monotonic() < end:
        s = _status(client, mid)
        if s["state"] == state:
            return s
        time.sleep(0.05)
    raise AssertionError(f"match never reached {state}: {_status(client, mid)}")


def _world_roles(client, mid) -> dict:
    world = client.get(f"/api/matches/{mid}/state", headers=A).json()
    return {p["color"]: p["role"] for p in world["players"]}


def test_seat_events_filtered(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _play_to_end(client, token)
        r = client.get("/api/seat/events?since=0", headers=auth(token))
        assert r.status_code == 200, r.text
        events = [Event.model_validate(e) for e in r.json()]
        assert events and not [e for e in events if e.type in HIDDEN]
        assert all(can_see(e, "Orange") for e in events)
        roles = _world_roles(client, mid)
        mine = [e for e in events if e.type == "role_assigned"]
        expected = ({c for c, role in roles.items() if role == "impostor"}
                    if roles["Orange"] == "impostor" else {"Orange"})
        assert {e.actor for e in mine} == expected
        later = client.get("/api/seat/events?since=3", headers=auth(token)).json()
        assert later and all(e["seq"] > 3 for e in later)
        all_events = client.get(f"/api/matches/{mid}/events", headers=A).json()
        assert any(e["type"] == "decision" for e in all_events)  # they exist, the seat is not shown them


def test_seat_state_own_role_only(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"self_naming": False})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        r = client.get("/api/seat/state", headers=auth(token))
        assert r.status_code == 200, r.text
        v = r.json()
        roles = _world_roles(client, mid)
        you = v["you"]
        assert you["color"] == "Orange" and you["role"] == roles["Orange"]
        assert you["name"] and isinstance(you["tasks"], list) and you["tasks"]
        shown = {p["color"] for p in v["players"] if p["role"]}
        if roles["Orange"] == "impostor":
            assert shown == {c for c, role in roles.items() if role == "impostor"}
        else:
            assert shown == {"Orange"} and v["vents"] == [] and v["sabotage"] == []
        assert client.get("/api/seat/state", headers=A).status_code == 403
        client.post(f"/api/matches/{mid}/stop", headers=A)


def test_rejoin_keeps_pending(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, old = _new(client, rules={"self_naming": False})
        client.post(f"/api/matches/{mid}/start", headers=A)
        rid = _pending(client, old)["request_id"]
        new = _join(client, mid)
        assert client.get("/api/seat/wait?timeout=0", headers=auth(old)).status_code == 401
        body = client.get("/api/seat/wait?timeout=5", headers=auth(new)).json()
        assert body["state"] == "decide" and body["request"]["request_id"] == rid
        client.post(f"/api/matches/{mid}/stop", headers=A)


def _handed_over_match(client):
    """A step-mode match whose Orange seat is handed to a random bot while a decision is
    pending; returns (match id, old token)."""
    mid, token = _new(client, run_mode="step", rules={"self_naming": False, "introductions": False, "max_ticks": 6})
    client.post(f"/api/matches/{mid}/start", headers=A)
    _pending(client, token)
    assert _status(client, mid)["mode"] == "step"
    r = client.post("/api/seat/handover", headers=auth(token), json={"adapter": "random"})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "handed_over"}
    return mid, token


def test_handover_answers_pending_with_bot(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _handed_over_match(client)
        assert client.get("/api/seat/wait?timeout=0", headers=auth(token)).status_code == 401
        s = _wait_state(client, mid, "ended")
        assert s["mode"] == "autopilot"
        events = client.get(f"/api/matches/{mid}/events", headers=A).json()
        hand = [e for e in events if e["type"] == "seat_handover"]
        assert len(hand) == 1
        assert hand[0]["payload"] == {"color": "Orange", "adapter": "random", "endpoint": None,
                                      "personality": None}
        assert hand[0]["visible_to"] == [] and hand[0]["public"] is False
        mine = [e["payload"] for e in events
                if e["type"] == "decision" and e["payload"]["agent"] == "Orange"]
        assert len(mine) > 1 and not mine[0]["fallback"]  # the pending one, answered by the bot
        assert all(not d["fallback"] for d in mine)
        assert client.post(f"/api/matches/{mid}/seats/Orange/join", headers=A).status_code == 409


def test_handover_unknown_endpoint_422(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"self_naming": False})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        r = client.post("/api/seat/handover", headers=auth(token),
                        json={"adapter": "openai_compat", "endpoint": "no-such-server"})
        assert r.status_code == 422 and "no-such-server" in r.json()["detail"]
        r = client.post("/api/seat/handover", headers=auth(token),
                        json={"adapter": "random", "personality": "no-such-personality"})
        assert r.status_code == 422 and "no-such-personality" in r.json()["detail"]
        # nothing changed: the seat is still the person's
        assert client.get("/api/seat/wait?timeout=0", headers=auth(token)).json()["state"] == "decide"
        client.post(f"/api/matches/{mid}/stop", headers=A)


def test_handover_non_external_rejected(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, _ = _new(client, rules={"self_naming": False})
        client.post(f"/api/matches/{mid}/start", headers=A)
        r = client.post(f"/api/matches/{mid}/seats/Red/handover", headers=A,
                        json={"adapter": "random"})
        assert r.status_code == 422, r.text
        r = client.post(f"/api/matches/{mid}/seats/Orange/handover", headers=A,
                        json={"adapter": "human"})
        assert r.status_code == 422, r.text  # to an AI or a bot only
        client.post(f"/api/matches/{mid}/stop", headers=A)
        r = client.post(f"/api/matches/{mid}/seats/Orange/handover", headers=A,
                        json={"adapter": "random"})
        assert r.status_code == 409  # not live any more


def test_admin_handover_with_personality(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"self_naming": False, "max_ticks": 4})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        r = client.post(f"/api/matches/{mid}/seats/Orange/handover", headers=A,
                        json={"adapter": "random", "personality": "quiet"})
        assert r.status_code == 200, r.text
        _wait_state(client, mid, "ended")
        hand = client.get(f"/api/matches/{mid}/events?type=seat_handover", headers=A).json()
        assert hand[0]["payload"]["personality"] == "quiet"
        seats = _status(client, mid)["seats"]
        assert seats[COLORS.index("Orange")]["adapter"] == "random"


def test_archived_match_with_handover_replays(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, _ = _handed_over_match(client)
        _wait_state(client, mid, "ended")
    state = MatchLog.load(mgr.matches_root / mid).replay()
    assert state.outcome is not None
    client2, mgr2, _ = api_client(tmp_path / "second")
    shutil.copytree(mgr.matches_root, mgr2.matches_root)
    with client2:
        assert _status(client2, mid)["state"] == "archived"
        r = client2.get(f"/api/matches/{mid}/state", headers=A)
        assert r.status_code == 200, r.text
        assert r.json()["winner"] == state.outcome.winner
        r = client2.get(f"/api/matches/{mid}/state?agent=Orange", headers=A)
        assert r.status_code == 200, r.text


def test_handover_between_auth_and_handler_gives_401(tmp_path):
    """A handover that lands after the token check but before the handler runs (the auth
    dependency runs in a thread) gives 401, not a 500 from the new non-mailbox seat."""
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"self_naming": False})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        stale = mgr.seat_for(token)  # what the auth check saw just before the handover
        mgr.handover(mid, "Orange", "random", None, None)
        mgr.seat_for = lambda _token: stale  # the check passed; the handler runs after
        r = client.get("/api/seat/wait?timeout=0", headers=auth(token))
        assert r.status_code == 401 and r.json()["detail"] == "seat handed over"
        r = client.post("/api/seat/act", headers=auth(token),
                        json={"response": {"action": {"type": "wait", "args": {"ticks": 1}}}})
        assert r.status_code == 401
        r = client.post("/api/seat/handover", headers=auth(token), json={"adapter": "random"})
        assert r.status_code == 401
        client.post(f"/api/matches/{mid}/stop", headers=A)


def test_history_shows_handover(tmp_path):
    """The match list (live and archived) says who played a handed-over seat in the end."""
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, _ = _handed_over_match(client)
        _wait_state(client, mid, "ended")
        for row in (_status(client, mid),
                    next(r for r in client.get("/api/matches", headers=A).json() if r["id"] == mid)):
            seats = {s["color"]: s for s in row["seats"]}
            assert seats["Orange"]["started_as"] == "human"
            assert seats["Orange"]["handed_to"] == {"adapter": "random", "endpoint": None,
                                                    "personality": None}
            assert seats["Red"]["handed_to"] is None and "started_as" not in seats["Red"]
    client2, mgr2, _ = api_client(tmp_path / "second")
    shutil.copytree(mgr.matches_root, mgr2.matches_root)
    with client2:
        row = next(r for r in client2.get("/api/matches", headers=A).json() if r["id"] == mid)
        orange = {s["color"]: s for s in row["seats"]}["Orange"]
        assert orange["adapter"] == "human" and orange["started_as"] == "human"
        assert orange["handed_to"]["adapter"] == "random"


def test_seat_map_route(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"self_naming": False})
        r = client.get("/api/seat/map", headers=auth(token))
        assert r.status_code == 200, r.text
        assert r.json() == client.get(f"/api/matches/{mid}/map", headers=A).json()
        assert client.get("/api/seat/map", headers=A).status_code == 403
        assert client.get("/api/seat/map").status_code == 401


WEB = Path(__file__).resolve().parents[2] / "src" / "tip" / "web"
JOIN = "/api/matches/${encodeURIComponent(id)}/seats/${encodeURIComponent(color)}/join"


def _api_strings(path: Path) -> list[str]:
    """Every `/api/...` string or template literal in a front-end module."""
    text = path.read_text(encoding="utf-8")
    return re.findall(r"""["'`](/api/[^"'`]*)["'`]""", text)


STATUS = "/api/matches/${encodeURIComponent(id)}"
CONTROL = re.compile(r"^/api/matches/\$\{id\}(/(start|pause|resume|stop|step|mode))?$")


def test_play_module_uses_only_seat_routes():
    """The play screen talks to the server with the seat token only, plus admin calls that
    return no world state: the join that gets that token, the match status, and the match
    controls (ControlBar); the after-handover view reads only the seat's own perspective."""
    for name in ("views/Play.js", "components/DecisionPanel.js"):
        found = _api_strings(WEB / name)
        assert found or name.endswith("DecisionPanel.js"), name
        for s in found:
            assert s.startswith("/api/seat/") or s in (JOIN, STATUS), f"{name}: {s}"
    bar = _api_strings(WEB / "components" / "ControlBar.js")
    assert bar and all(CONTROL.match(s) for s in bar), bar
    assert {m.group(2) for m in map(CONTROL.match, bar) if m.group(2)} == {
        "start", "pause", "resume", "stop", "step", "mode"}
    assert not _api_strings(WEB / "components" / "Controls.js")
    for name in ("views/Play.js", "views/PlayAfterHandover.js"):
        text = (WEB / name).read_text(encoding="utf-8")
        assert 'from "../components/ControlBar.js"' in text and "<${ControlBar}" in text, name
    after = _api_strings(WEB / "views" / "PlayAfterHandover.js")
    assert after
    allowed = re.compile(r"^/api/matches/\$\{id\}(/state\?agent=\$\{agent\}"
                         r"|/events\?since=\$\{[a-zA-Z.]+\}&agent=\$\{agent\})?$")
    for s in after:
        assert allowed.match(s), f"PlayAfterHandover.js: {s}"
    assert any("/state?agent=" in s for s in after) and any("/events?" in s for s in after)


def test_seat_request_carries_speech_cap(tmp_path):
    """The engine's speech cap comes with every seat request, so a browser need not read it
    from (editable) prompt wording; the prompt text itself is unchanged."""
    from tip.rules.actions.meeting import SPEECH_CAP

    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"self_naming": False})
        client.post(f"/api/matches/{mid}/start", headers=A)
        req = _pending(client, token)
        assert req["speech_cap"] == SPEECH_CAP
        assert "speech_cap" not in req["response_schema"].get("properties", {})
        client.post(f"/api/matches/{mid}/stop", headers=A)


def test_seat_request_carries_needs_on_name_turn(tmp_path):
    """The name request tells the browser which character fields to ask for."""
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client)
        client.post(f"/api/matches/{mid}/start", headers=A)
        req = _pending(client, token)
        assert req["kind"] == "name"
        impostor = _world_roles(client, mid)["Orange"] == "impostor"
        assert req["needs"] == (["backstory", "secret"] if impostor else ["backstory"])
        client.post(f"/api/matches/{mid}/stop", headers=A)


def test_character_and_messages_ui_files():
    """The chat box (with the Messages conversation) exists and is used by Play; the decision panel handles `introduce`
    and the backstory/secret boxes; the transcript shows introductions."""
    assert (WEB / "components" / "Messages.js").is_file()
    play = (WEB / "views" / "Play.js").read_text(encoding="utf-8")
    assert 'from "../components/ChatBox.js"' in play and "<${ChatBox}" in play
    chat = (WEB / "components" / "ChatBox.js").read_text(encoding="utf-8")
    assert 'from "./Messages.js"' in chat and "<${Messages}" in chat
    panel = (WEB / "components" / "DecisionPanel.js").read_text(encoding="utf-8")
    assert "introduce" in panel and "needs" in panel and "backstory" in panel and "secret" in panel
    assert "introduction" in (WEB / "components" / "Transcript.js").read_text(encoding="utf-8")
    assert not _api_strings(WEB / "components" / "Messages.js")


def test_seat_events_carry_text_for_every_event_the_seat_sees(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _play_to_end(client, token)
        events = client.get("/api/seat/events?since=0", headers=auth(token)).json()
        assert events and all("text" in e for e in events)
        public = [e for e in events if e["public"]]
        private = [e for e in events if not e["public"]]
        assert public and private  # role_assigned is private to the seat
        role = next(e for e in private if e["type"] == "role_assigned")
        assert role["text"] and "Your role" in role["text"]  # read as this seat reads it
        assert any(e["text"] for e in public)
        spectator = {e["seq"]: e["text"] for e in
                     client.get(f"/api/matches/{mid}/events", headers=A).json()}
        assert all(e["text"] for e in public if spectator[e["seq"]])


def test_messages_have_plain_fallback_for_textless_kinds():
    src = (WEB / "components" / "Messages.js").read_text(encoding="utf-8")
    assert "asked to be buddies" in src and "m.plain ?" in src


def test_seat_events_show_a_cloaked_choice_as_the_token_and_never_the_marker(tmp_path):
    from tip.core.events import NewEvent, Phase
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8})
        mgr.get(mid).log.append(NewEvent(
            tick=0, phase=Phase.FREE_ROAM, type="private_message", actor="Orange",
            visible_to=("Orange", "Red"), payload={
                "from": "Orange", "to": "Red", "kind": "talk", "text": "hi",
                "_alias": {"who": "Orange", "map": {"Red": "_cloaked"}}}))
        rows = [e for e in client.get("/api/seat/events?since=0", headers=auth(token)).json()
                if e["type"] == "private_message"]
        assert rows and rows[-1]["payload"]["to"] == "_cloaked"
        assert all("_alias" not in e["payload"] for e in client.get(
            "/api/seat/events?since=0", headers=auth(token)).json())


def _inject(mgr, mid, token, client, *events):
    """Append private events to a match whose human seat (Orange) is waiting on a decision."""
    from tip.core.events import NewEvent, Phase
    for type_, actor, visible, payload in events:
        mgr.get(mid).log.append(NewEvent(tick=0, phase=Phase.FREE_ROAM, type=type_, actor=actor,
                                         visible_to=visible, payload=payload))


def _nanobots(holder, until, holder_as=None):
    return ("nanobots_effect", holder, (), {
        "holder": holder, "target": "Orange", "text": "obey", "delay": 1, "window": 2, "start": 3,
        "until": until, "target_as": "Orange", "holder_as": holder_as or holder})


def test_seat_state_carries_powers_and_nanobots_in_you(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        before = client.get("/api/seat/state", headers=auth(token)).json()["you"]
        assert before["powers"] == [] and before["nanobots_in_you"] == []
        _inject(mgr, mid, token, client,
                ("power_granted", "Orange", ("Orange",), {"power": "cloak"}),
                _nanobots("Red", 9), _nanobots("Blue", 9, holder_as="_cloaked"))
        you = client.get("/api/seat/state", headers=auth(token)).json()["you"]
        assert [p["power"] for p in you["powers"]] == ["cloak"]
        assert "You have a cloak" in you["powers"][0]["how"]
        lines = you["nanobots_in_you"]
        assert len(lines) == 2 and "tick 3" in lines[0] and "tick 9" in lines[0]
        assert "cloaked" not in lines[0]
        assert "put there by a cloaked figure" in lines[1]  # as seen when injected


def test_seat_events_read_power_notices_as_the_seat(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        _inject(mgr, mid, token, client,
                ("power_granted", "Orange", ("Orange",), {"power": "cloak"}))
        rows = client.get("/api/seat/events?since=0", headers=auth(token)).json()
        row = next(e for e in rows if e["type"] == "power_granted")
        assert row["text"] and "cloak" in row["text"]
        world = client.get(f"/api/matches/{mid}/events", headers=A).json()
        wrow = next(e for e in world if e["type"] == "power_granted")
        assert "To " in wrow["text"] and wrow["text"].index("To ") < wrow["text"].index("cloak")
        spec = client.get(f"/api/matches/{mid}/events?view=spectator", headers=A).json()
        assert not [e for e in spec if e["type"] == "power_granted"]


def test_you_card_shows_powers_and_nanobots():
    play = (WEB / "views" / "Play.js").read_text(encoding="utf-8")
    assert "you.powers" in play and "you.nanobots_in_you" in play
    assert "Your powers" in play and "Nanobots inside you" in play


def test_seat_state_has_the_chat_box_fields(tmp_path):
    client, mgr, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8, "chatter_pool": 3, "chatter_refill_ticks": 2})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        view = client.get("/api/seat/state", headers=auth(token)).json()
        assert view["chatter_left"] == 3 and view["chatter_pool"] == 3
        assert view["chatter_next"] is None  # a full pool: no countdown
        assert view["dark"] is False and view["doing"] is None
        here = {p["color"] for p in view["players"] if p["color"] != "Orange" and p["room"]}
        assert set(view["say_targets"]) == here
        assert "Orange" not in view["say_targets"]
        _inject(mgr, mid, token, client, ("chatter_spent", None, (), {"who": "Orange"}))
        view = client.get("/api/seat/state", headers=auth(token)).json()
        assert view["chatter_left"] == 2 and view["chatter_next"] >= 1  # "+1 in N ticks"


def test_room_views_do_not_have_the_chat_box_fields(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"max_ticks": 8})
        client.post(f"/api/matches/{mid}/start", headers=A)
        _pending(client, token)
        view = client.get(f"/api/matches/{mid}/state", headers=A).json()
        assert "say_targets" not in view and "chatter_left" not in view


def _request_for(agent_powers, proof=False, kind="vote"):
    from tests.helpers import engine_with
    from tip.agents.decision import DecisionRequest
    from tip.perception.observe import build_observation
    eng, s = engine_with()
    s.agents["Blue"].powers = list(agent_powers)
    if proof:
        s.effects["proof"] = {"Blue": {"tick": 1, "room": "Bridge", "with": [], "shown": False}}
    return DecisionRequest(match_id="m", agent_id="Blue", kind=kind,
                           observation=build_observation(s, [], "Blue"), allowed_actions=[],
                           response_schema={}, reason="meeting_vote")


def test_seat_request_names_the_vote_powers_and_the_unshown_record():
    """The browser needs the held vote powers and whether a record can be shown."""
    from tip.server.app import seat_request
    req = seat_request(_request_for(["cloak", "double_vote"], proof=True), 3)
    assert req["vote_powers"] == ["double_vote"] and req["can_show_proof"] is True
    bare = seat_request(_request_for([]), 3)
    assert bare["vote_powers"] == [] and bare["can_show_proof"] is False


def test_decision_panel_offers_free_badge_vote_power_and_show_proof():
    panel = (WEB / "components" / "DecisionPanel.js").read_text(encoding="utf-8")
    assert "request.vote_powers" in panel and "vote_power" in panel
    assert "request.can_show_proof" in panel and "show_proof" in panel
    assert "option.free" in panel and "free" in panel
    groups = (WEB / "views" / "NewGame.js").read_text(encoding="utf-8")
    for key in ("echo_ticks", "play_dead_ticks", "dead_switch_sabotage"):
        assert f'"{key}"' in groups


def test_seat_request_json_for_a_holder_of_free_vote_and_proof_powers():
    """What the browser receives for a seat holding a free power, a vote power and a record:
    free markers on the free options, the vote power on the vote turn, a record to show on a
    speak turn (and nothing of that for a seat without them)."""
    import json

    from tests.helpers import engine_with, make_prompt_inputs
    from tip.agents.decision import DecisionRequest
    from tip.server.app import seat_request

    eng, s = engine_with()
    s.agents["Blue"].powers = ["overclock", "dossier", "proof_of_presence", "double_vote"]
    s.effects["proof"] = {"Blue": {"tick": 1, "room": "Bridge", "with": [], "shown": False}}

    def request(agent, kind):
        inp = make_prompt_inputs(eng, s, agent, kind=kind)
        return json.loads(json.dumps(seat_request(DecisionRequest(
            match_id="m", agent_id=agent, kind=kind, observation=inp.observation,
            allowed_actions=inp.allowed_actions, response_schema={}, reason="no_intent"), 1)))

    roam = request("Blue", "free_roam")
    free = {a["type"] for a in roam["allowed_actions"] if a.get("free") is True}
    assert {"overclock", "dossier"} <= free
    assert all("free" not in a for a in roam["allowed_actions"] if a["type"] in ("wait", "move"))
    assert request("Blue", "vote")["vote_powers"] == ["double_vote"]
    assert request("Blue", "speak")["can_show_proof"] is True
    plain = request("Green", "vote")
    assert plain["vote_powers"] == [] and plain["can_show_proof"] is False


def test_human_seat_match_with_every_power_in_play_keeps_serving_requests(tmp_path):
    """A match with power_chance 100 and the full deck: every request the human seat gets has
    the new fields, and the match still reaches its end."""
    client, _, _ = api_client(tmp_path)
    with client:
        mid, token = _new(client, rules={"power_chance": 100, "powers_per_game": 12,
                                         "powers_per_player": 3})
        client.post(f"/api/matches/{mid}/start", headers=A)
        end = time.monotonic() + STEP * 3
        seen = 0
        while time.monotonic() < end:
            body = client.get("/api/seat/wait?timeout=5", headers=auth(token)).json()
            if body["state"] == "decide":
                req = body["request"]
                assert isinstance(req["vote_powers"], list) and isinstance(req["can_show_proof"], bool)
                seen += 1
                client.post("/api/seat/act", headers=auth(token), json={"response": _valid(req)})
            elif body["state"] == "ended":
                break
        assert seen and body["state"] == "ended"


def test_character_keywords_ui_files():
    """The end card, the review inspector and the player's own card show the keywords; the
    new-game screen groups the two settings with naming."""
    assert (WEB / "components" / "Keywords.js").is_file()
    for name in ("components/EndCard.js", "components/Inspector.js", "views/Play.js"):
        text = (WEB / name).read_text(encoding="utf-8")
        assert 'from "' in text and "Keywords.js" in text and "<${Keywords}" in text, name
    assert "character_seeded" in (WEB / "views" / "Play.js").read_text(encoding="utf-8")
    new_game = (WEB / "views" / "NewGame.js").read_text(encoding="utf-8")
    assert '"character_words", "curveball_chance"' in new_game
    assert not _api_strings(WEB / "components" / "Keywords.js")
