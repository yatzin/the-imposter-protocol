"""Match view routes: state at any seq, prompts, map, history, trash."""
import asyncio
import shutil

import pytest

from tests.helpers import ADMIN, COLORS, DATA_DIR, api_client, auth, make_config
from tip.agents.seats import ScriptedSeat
from tip.core.log import MatchLog
from tip.runner.match import MatchRunner, build_seats

A = auth(ADMIN)


def _run_into(root, seats=None, seed=1, **cfg):
    cfg = make_config(seed, seats=[{"color": c, "adapter": "random"} for c in COLORS], **cfg)
    log = MatchLog.create(root, cfg)
    runner = MatchRunner(cfg, seats or build_seats(cfg), log, data_dir=DATA_DIR)
    asyncio.run(runner.run())
    log.close()
    return log.path.name


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    """A finished bots match: (matches root, id)."""
    root = tmp_path_factory.mktemp("views") / "matches"
    return root, _run_into(root)


def _client(tmp_path, finished):
    client, mgr, _ = api_client(tmp_path)
    shutil.copytree(finished[0], mgr.matches_root, dirs_exist_ok=True)
    return client, mgr, finished[1]


def _roles(client, mid):
    world = client.get(f"/api/matches/{mid}/state", headers=A).json()
    return {p["color"]: p["role"] for p in world["players"]}


def test_state_world_shows_roles(tmp_path, finished):
    client, _, mid = _client(tmp_path, finished)
    with client:
        v = client.get(f"/api/matches/{mid}/state", headers=A).json()
        assert len(v["players"]) == 8 and all(p["role"] for p in v["players"])
        assert v["winner"] and v["rooms"][0]["x"] is not None
        assert {"seq", "tick", "phase", "rooms", "corridors", "vents", "cameras", "players",
                "bodies", "sabotage", "task_bar", "meeting", "winner", "reason"} <= set(v)


def test_state_agent_hides_roles(tmp_path, finished):
    client, _, mid = _client(tmp_path, finished)
    with client:
        roles = _roles(client, mid)
        crew = next(c for c, r in roles.items() if r == "crew")
        imp = [c for c, r in roles.items() if r == "impostor"]
        v = client.get(f"/api/matches/{mid}/state?agent={crew}", headers=A).json()
        assert {p["color"] for p in v["players"] if p["role"]} == {crew}
        assert v["vents"] == []
        v = client.get(f"/api/matches/{mid}/state?agent={imp[0]}", headers=A).json()
        assert {p["color"] for p in v["players"] if p["role"]} == set(imp)


def test_state_at_seq_matches_replay(tmp_path, finished):
    client, mgr, mid = _client(tmp_path, finished)
    with client:
        log = mgr.get(mid).log
        last = len(log.events())
        for seq in (1, last // 2, last):
            v = client.get(f"/api/matches/{mid}/state?seq={seq}", headers=A).json()
            assert v["seq"] == seq and v["tick"] == log.replay(seq).tick


def test_state_seq_out_of_range_422(tmp_path, finished):
    client, mgr, mid = _client(tmp_path, finished)
    with client:
        last = len(mgr.get(mid).log.events())
        assert client.get(f"/api/matches/{mid}/state?seq={last + 1}", headers=A).status_code == 422
        assert client.get(f"/api/matches/{mid}/state?seq=-1", headers=A).status_code == 422
        assert client.get(f"/api/matches/{mid}/state?agent=Nobody", headers=A).status_code == 422
        assert client.get(f"/api/matches/{mid}/state?agent=Red&seq=0", headers=A).status_code == 422
        r = client.get(f"/api/matches/{mid}/state?agent=Red&seq=2", headers=A)  # roles not dealt yet
        assert r.status_code == 200 and not [p for p in r.json()["players"] if p["role"]]
        assert client.get(f"/api/matches/{mid}/state").status_code == 401


def test_events_range(tmp_path, finished):
    client, _, mid = _client(tmp_path, finished)
    with client:
        out = client.get(f"/api/matches/{mid}/events?from_seq=3&to_seq=6", headers=A).json()
        assert [e["seq"] for e in out] == [3, 4, 5, 6]


def test_map_route(tmp_path, finished):
    client, _, mid = _client(tmp_path, finished)
    with client:
        m = client.get(f"/api/matches/{mid}/map", headers=A).json()
        assert m["name"] == "Meridian" and set(m["layout"]) == set(m["rooms"])
        assert client.get("/api/matches/20990101-000000-1/map", headers=A).status_code == 404


def test_prompt_route_roundtrip(tmp_path):
    def answer(req):
        if req.kind == "free_roam":
            return {"action": {"type": "wait", "args": {"ticks": 1}}}
        return {"vote": "skip"} if req.kind == "vote" else {"speech": "hi"}

    cfg = make_config(5, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      rules={"max_ticks": 3, "self_naming": False})
    seats = {c: ScriptedSeat(answer, wants_prompt=True) for c in COLORS}
    client, mgr, _ = api_client(tmp_path)
    log = MatchLog.create(mgr.matches_root, cfg)
    asyncio.run(MatchRunner(cfg, seats, log, data_dir=DATA_DIR).run())
    log.close()
    mid = log.path.name
    with client:
        evs = client.get(f"/api/matches/{mid}/events?type=decision", headers=A).json()
        pid = next(e["payload"]["prompt_id"] for e in evs if "prompt_id" in e["payload"])
        r = client.get(f"/api/matches/{mid}/prompts/{pid}", headers=A)
        assert r.status_code == 200
        rec = r.json()
        assert rec["id"] == pid and rec["system"] and rec["user"]
        assert client.get(f"/api/matches/{mid}/prompts/99999", headers=A).status_code == 404


def test_history_rows(tmp_path, finished):
    client, _, mid = _client(tmp_path, finished)
    with client:
        row = next(r for r in client.get("/api/matches", headers=A).json() if r["id"] == mid)
        assert row["created"].startswith("20") and "T" in row["created"]
        assert row["seed"] == 1 and row["ticks"] > 0 and row["winner"]
        assert row["setup"] is None
        assert [s["color"] for s in row["seats"]] == COLORS
        assert row["seats"][0]["adapter"] == "random"


def test_history_unreadable_folder(tmp_path, finished):
    client, mgr, mid = _client(tmp_path, finished)
    root = mgr.matches_root
    trunc = root / "20260101-000000-2"
    shutil.copytree(root / mid, trunc)
    ev = trunc / "events.jsonl"
    ev.write_text(ev.read_text(encoding="utf-8")[:-40], encoding="utf-8")
    noconf = root / "20260101-000000-3"
    shutil.copytree(root / mid, noconf)
    (noconf / "config.yaml").unlink()
    with client:
        r = client.get("/api/matches", headers=A)
        assert r.status_code == 200
        rows = {x["id"]: x for x in r.json()}
        assert set(rows) == {mid, trunc.name, noconf.name}
        assert rows[trunc.name] == {"id": trunc.name, "state": "archived", "unreadable": True}
        assert rows[noconf.name]["unreadable"] is True
        assert "unreadable" not in rows[mid]
        assert client.delete(f"/api/matches/{noconf.name}", headers=A).status_code == 204


def test_delete_moves_to_trash(tmp_path, finished):
    client, mgr, mid = _client(tmp_path, finished)
    with client:
        assert client.delete(f"/api/matches/{mid}", headers=A).status_code == 204
        assert (mgr.matches_root / ".trash" / mid).is_dir() and not (mgr.matches_root / mid).exists()
        assert client.get("/api/matches", headers=A).json() == []
        assert client.delete(f"/api/matches/{mid}", headers=A).status_code == 404
        assert client.delete(f"/api/matches/{mid}").status_code == 401
        created = client.post("/api/matches", headers=A, json={"config": "bots-classic"}).json()["id"]
        assert client.delete(f"/api/matches/{created}", headers=A).status_code == 409
        client.post(f"/api/matches/{created}/start", headers=A)
        assert client.delete(f"/api/matches/{created}", headers=A).status_code == 409
        client.post(f"/api/matches/{created}/stop", headers=A)
        assert client.delete(f"/api/matches/{created}", headers=A).status_code == 204


def test_crew_view_mid_match_hides_unseen(tmp_path):
    """A crew seat mid-match: players it has not seen have room/alive null, bodies it has not
    found are absent, and it gets no vents and no sabotage details."""
    from tip.core.state import GameState, apply
    from tip.core.stores import resolve_map_path
    from tip.server.views import state_view
    from tip.world.map import load_map

    root = tmp_path / "matches"
    mid = _run_into(root, seed=3)  # a match with a kill
    log = MatchLog.load(root / mid)
    events = log.events()
    game_map = load_map(resolve_map_path(log.cfg.map, DATA_DIR))
    final = log.replay()
    crews = [a.id for a in final.agents.values() if a.role == "crew"]
    checked_player = checked_body = False
    state = GameState()
    for seq in range(1, len(events) + 1):
        state = apply(state, events[seq - 1])  # the fold up to seq, one event at a time
        if not state.agents:
            continue
        for crew in crews[:3]:
            me = state.agents[crew]
            if not me.alive:
                continue  # out of the game: sees the whole map (test_dead_seat_sees_the_whole_map)
            view = state_view(state, log.cfg, game_map, agent=crew, events=events[:seq], seq=seq)
            assert view["vents"] == []
            assert all(s["deadline_tick"] is None and s["fixed_stations"] == []
                       for s in view["sabotage"])  # what the alarms told it, no details
            players = {p["color"]: p for p in view["players"]}
            seen_dead = set(state.seen_bodies.get(crew, []))
            ejected = {e.payload["who"] for e in events[:seq] if e.type == "ejected"}
            for a in state.agents.values():
                if a.id != crew and a.alive and a.room != me.room:
                    assert players[a.id]["room"] is None and players[a.id]["alive"] is None
                    checked_player = True
            shown = {b["color"] for b in view["bodies"]}
            for b in state.bodies.values():
                if b.victim not in seen_dead | ejected and b.room != me.room:
                    assert b.victim not in shown
                    checked_body = True
    assert checked_player and checked_body


def test_dead_seat_sees_the_whole_map(tmp_path):
    """Once out (killed or ejected), a seat sees every player's room, every body and every
    sabotage; roles stay hidden until the match is over, except the ones it already knew."""
    from tip.core.state import GameState, apply
    from tip.core.stores import resolve_map_path
    from tip.server.views import state_view
    from tip.world.map import load_map

    root = tmp_path / "matches"
    mid = _run_into(root, seed=3)  # a match with a kill
    log = MatchLog.load(root / mid)
    events = log.events()
    game_map = load_map(resolve_map_path(log.cfg.map, DATA_DIR))
    state, checked = GameState(), 0
    for seq in range(1, len(events) + 1):
        state = apply(state, events[seq - 1])
        if state.outcome is not None:
            break
        if not state.agents or not all(a.role for a in state.agents.values()):
            continue  # roles not all dealt yet
        for a in [a for a in state.agents.values() if not a.alive]:
            view = state_view(state, log.cfg, game_map, agent=a.id, events=events[:seq], seq=seq)
            players = {p["color"]: p for p in view["players"]}
            assert view["ghost"] is True
            for other in state.agents.values():
                assert players[other.id]["room"] == other.room
                assert players[other.id]["alive"] == other.alive
                if other.id != a.id and not (a.role == "impostor" and other.role == "impostor"):
                    assert players[other.id]["role"] is None
            assert {b["color"] for b in view["bodies"]} == set(state.bodies)
            assert players[a.id]["role"] == a.role
            checked += 1
        living = [a for a in state.agents.values() if a.alive]
        for a in living[:2]:
            assert "ghost" not in state_view(state, log.cfg, game_map, agent=a.id,
                                             events=events[:seq], seq=seq)
    assert checked


@pytest.fixture(scope="module")
def with_kill(tmp_path_factory):
    """A finished bots match that has a kill: (matches root, id)."""
    root = tmp_path_factory.mktemp("views-kill") / "matches"
    return root, _run_into(root, seed=3)


def test_state_spectator_hides_roles_until_the_end(tmp_path, with_kill):
    client, mgr, mid = _client(tmp_path, with_kill)
    with client:
        events = mgr.get(mid).log.events()
        end_seq = next(e.seq for e in events if e.type == "match_ended")
        world = client.get(f"/api/matches/{mid}/state?seq={end_seq - 1}", headers=A).json()
        spec = client.get(f"/api/matches/{mid}/state?seq={end_seq - 1}&view=spectator",
                          headers=A).json()
        assert all(p["role"] for p in world["players"])
        assert not [p for p in spec["players"] if p["role"]]
        strip = lambda v: {**v, "players": [{**p, "role": None, "character": None}  # noqa: E731
                                            for p in v["players"]]}
        assert strip(spec) == strip(world)  # only the roles differ
        # the match is over: the game reveals every role
        spec_end = client.get(f"/api/matches/{mid}/state?view=spectator", headers=A).json()
        world_end = client.get(f"/api/matches/{mid}/state?view=world", headers=A).json()
        # once over, the spectator view is the world view minus the characters
        world_end["players"] = [{k: v for k, v in p.items() if k != "character"}
                                for p in world_end["players"]]
        assert spec_end["winner"] and spec_end == world_end
        r = client.get(f"/api/matches/{mid}/state?view=spectator&agent=Red", headers=A)
        assert r.status_code == 422
        assert client.get(f"/api/matches/{mid}/state?view=other", headers=A).status_code == 422


def test_events_spectator_public_only_and_bare_kills(tmp_path, with_kill):
    client, _, mid = _client(tmp_path, with_kill)
    with client:
        world = client.get(f"/api/matches/{mid}/events", headers=A).json()
        spec = client.get(f"/api/matches/{mid}/events?view=spectator", headers=A).json()
        kills = [e for e in world if e["type"] == "killed"]
        assert kills and any(not e["public"] for e in world if e["type"] != "killed")
        bare = [e for e in spec if e["type"] == "killed"]
        assert [e["seq"] for e in bare] == [e["seq"] for e in kills]
        for e in bare:
            assert e["actor"] is None and set(e["payload"]) == {"victim", "room"}
            assert "killer" not in str(e)
        others = [e for e in spec if e["type"] != "killed"]
        assert others == [e for e in world if e["public"]]
        assert not {"decision", "vote_cast", "private_message", "role_assigned"} & {
            e["type"] for e in spec}
        part = client.get(f"/api/matches/{mid}/events?view=spectator&from_seq=1&to_seq=40",
                          headers=A).json()
        assert part == [e for e in spec if e["seq"] <= 40]
        r = client.get(f"/api/matches/{mid}/events?view=spectator&agent=Red", headers=A)
        assert r.status_code == 422


def test_crew_seat_sees_active_sabotage_after_alarm(tmp_path):
    """A crew seat learns of a sabotage from the public alarm (no deadline or fix details: it
    does not know them) and forgets it once it is fixed, over, or a meeting starts."""
    from tip.core.events import Event, Phase
    from tip.core.stores import resolve_map_path
    from tip.server.views import state_view
    from tip.world.map import load_map

    root = tmp_path / "matches"
    mid = _run_into(root, seed=3)
    log = MatchLog.load(root / mid)
    events = [e for e in log.events() if not e.type.startswith("sabotage") and e.type != "alarm"]
    events = [e.model_copy(update={"seq": i}) for i, e in enumerate(events, 1)]
    game_map = load_map(resolve_map_path(log.cfg.map, DATA_DIR))
    first_roam = next(i for i, e in enumerate(events) if e.phase == Phase.FREE_ROAM)
    base = events[:first_roam + 1]
    state = log.replay(len(log.events()))
    crew = next(a.id for a in state.agents.values() if a.role == "crew")
    tick = base[-1].tick

    def ev(type_, payload, public=True, **kw):
        return Event(seq=len(base) + 1 + len(extra), tick=tick, phase=Phase.FREE_ROAM,
                     type=type_, payload=payload, public=public, **kw)

    def crew_view():
        evs = base + extra
        return state_view(state, log.cfg, game_map, agent=crew, events=evs, seq=evs[-1].seq)

    extra: list = []
    extra.append(ev("sabotage_started", {"kind": "lights", "started_tick": tick,
                                         "deadline_tick": tick + 9, "params": {},
                                         "ready_tick": tick + 5}, public=False))
    assert crew_view()["sabotage"] == []  # the start itself is world truth only
    extra.append(ev("alarm", {"kind": "lights"}))
    extra.append(ev("alarm", {"kind": "reactor"}))
    assert crew_view()["sabotage"] == [
        {"name": "lights", "deadline_tick": None, "fixed_stations": []},
        {"name": "reactor", "deadline_tick": None, "fixed_stations": []}]
    extra.append(ev("sabotage_fixed", {"kind": "lights"}))
    assert [s["name"] for s in crew_view()["sabotage"]] == ["reactor"]
    extra.append(ev("sabotage_expired", {"kind": "reactor"}))
    assert crew_view()["sabotage"] == []
    extra.append(ev("alarm", {"kind": "comms"}))
    extra.append(ev("meeting_started", {"caller": crew}))
    assert crew_view()["sabotage"] == []


def test_setup_name_recorded_and_listed(tmp_path):
    """The setup a match was started from is written next to it and shows in history rows,
    also after a restart (the config, and so its hash, stays unchanged)."""
    client, mgr, _ = api_client(tmp_path)
    with client:
        r = client.post("/api/matches", headers=A, json={"config": "bots-classic"})
        mid = r.json()["id"]
        assert r.json()["setup"] == "bots-classic"
        doc = client.get("/api/setups/bots-classic.yaml/parsed", headers=A).json()["data"]
        r2 = client.post("/api/matches", headers=A, json={"config": doc, "setup": "bots-classic.yaml"})
        assert r2.status_code == 201, r2.text
        assert r2.json()["setup"] == "bots-classic"
        r3 = client.post("/api/matches", headers=A, json={"config": doc})
        assert r3.json()["setup"] is None
        rows = {x["id"]: x for x in client.get("/api/matches", headers=A).json()}
        assert rows[mid]["setup"] == "bots-classic"
        assert "setup" not in (mgr.matches_root / mid / "config.yaml").read_text(encoding="utf-8")
    client2, mgr2, _ = api_client(tmp_path / "second")
    shutil.copytree(mgr.matches_root, mgr2.matches_root)
    with client2:
        rows = {x["id"]: x for x in client2.get("/api/matches", headers=A).json()}
        assert rows[mid]["setup"] == "bots-classic"
        assert rows[r3.json()["id"]]["setup"] is None
        assert client2.get(f"/api/matches/{mid}", headers=A).json()["setup"] == "bots-classic"


def test_state_view_characters_world_and_seat_only(tmp_path, finished):
    """The world view carries each player's character; a seat sees only its own; the
    spectator view never has one, not even after the end."""
    from tip.server.views import state_view
    client, mgr, mid = _client(tmp_path, finished)
    with client:
        h = mgr.get(mid)
        game_map = mgr.game_map(mid)
        events = h.log.events()
    seq = len(events)
    state = h.log.replay(seq)
    assert state.outcome is not None
    chef = {"backstory": "A retired chef.", "secret": "Owes money."}
    state.characters["Red"] = chef
    state.characters["Blue"] = {"backstory": "A lost sailor."}
    view = lambda **kw: state_view(state, h.cfg, game_map, events=events, seq=seq, **kw)  # noqa: E731
    by = {p["color"]: p["character"] for p in view(agent=None)["players"]}
    assert by["Red"] == chef and by["Blue"] == {"backstory": "A lost sailor."}
    assert by["Green"] is None
    spec = view(agent=None, spectator=True)
    assert all("character" not in p for p in spec["players"])
    assert "retired chef" not in str(spec) and "lost sailor" not in str(spec)
    seat = view(agent="Red")
    assert {p["color"]: p["character"] for p in seat["players"] if p["character"]} == {"Red": chef}
    assert "lost sailor" not in str(view(agent="Green"))
    assert "retired chef" not in str(view(agent="Blue"))


def test_state_view_character_words_world_and_seat_only(tmp_path, finished):
    from tip.server.views import state_view
    client, mgr, mid = _client(tmp_path, finished)
    with client:
        h = mgr.get(mid)
        game_map = mgr.game_map(mid)
        events = h.log.events()
    seq = len(events)
    state = h.log.replay(seq)
    state.characters["Red"] = {"backstory": "A retired chef."}
    state.character_words["Red"] = {"origins": "Lisbon"}
    state.character_words["Blue"] = {"origins": "Kyoto"}
    view = lambda **kw: state_view(state, h.cfg, game_map, events=events, seq=seq, **kw)  # noqa: E731
    by = {p["color"]: p["character"] for p in view(agent=None)["players"]}
    assert by["Red"] == {"backstory": "A retired chef.", "words": {"origins": "Lisbon"}}
    assert by["Blue"] == {"words": {"origins": "Kyoto"}} and by["Green"] is None
    assert "Lisbon" not in str(view(agent=None, spectator=True))
    assert "Kyoto" not in str(view(agent="Red")) and "Lisbon" in str(view(agent="Red"))
    assert "Lisbon" not in str(view(agent="Blue"))


def test_character_log_has_the_kill_for_victim_and_killer():
    from tip.core.events import Event, Phase
    from tip.server.views import EventTexts, character_log

    def ev(seq, type_, payload, actor=None, public=False, visible_to=()):
        return Event(seq=seq, tick=3, phase=Phase.FREE_ROAM, type=type_, payload=payload,
                     actor=actor, public=public, visible_to=visible_to)
    log = [ev(1, "agent_named", {"agent": "Red", "name": "Rex"}, public=True),
           ev(2, "agent_named", {"agent": "Blue", "name": "Bea"}, public=True),
           ev(3, "killed", {"victim": "Blue", "killer": "Red", "room": "Bridge",
                            "kill_ready_tick": 9}, actor="Red")]
    texter = lambda: EventTexts({})  # noqa: E731
    victim = [e for e in character_log(log, "Blue", texter()) if e["type"] == "killed"]
    assert victim[0]["text"] == "[tick 3] You were killed by Rex in Bridge."
    killer = [e for e in character_log(log, "Red", texter()) if e["type"] == "killed"]
    assert killer[0]["text"] == "[tick 3] You killed Bea in Bridge."
    assert not [e for e in character_log(log, "Green", texter()) if e["type"] == "killed"]
    assert [e["seq"] for e in character_log(log, "Red", texter(), upto=2)] == [1, 2]
