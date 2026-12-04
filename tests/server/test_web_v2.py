"""The modern interface (src/tip/web/v2/): it is chosen per browser and loaded only then, the
classic interface stays as it was, the seat screens talk to the server only through the seat
routes (no world state), its styles never reach the classic screens, and the station
intelligence helpers read the map correctly and keep vents to those who know them."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WEB = Path(__file__).resolve().parents[2] / "src" / "tip" / "web"
V2 = WEB / "v2"
DATA = Path(__file__).resolve().parents[2] / "data"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is not installed")


def _api_strings(path: Path) -> list[str]:
    return re.findall(r"""["'`](/api/[^"'`]*)["'`]""", path.read_text(encoding="utf-8"))


def _js(module: Path, body: str):
    script = f"import * as M from {json.dumps(module.as_uri())};\n" + body
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_app_loads_the_modern_interface_only_when_chosen():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'import("./v2/main.js")' in app and 'uiVersion() === "modern"' in app
    # a failed load falls back to the classic interface instead of a blank page
    assert 'setUiVersion("classic")' in app
    ui = (WEB / "uiVersion.js").read_text(encoding="utf-8")
    assert 'UI_KEY = "tip.ui"' in ui and 'DEFAULT_UI = "modern"' in ui
    assert "location.reload()" in ui  # a switch reloads on the same route; no match is touched


def test_both_settings_screens_offer_the_switch():
    assert "<${UiVersionPicker}" in (WEB / "views" / "Settings.js").read_text(encoding="utf-8")
    assert "switchUiVersion" in (V2 / "screens" / "Settings.js").read_text(encoding="utf-8")


JOIN = "/api/matches/${encodeURIComponent(id)}/seats/${encodeURIComponent(color)}/join"
STATUS = "/api/matches/${encodeURIComponent(id)}"


def test_modern_seat_screen_uses_only_seat_routes():
    """Like the classic Play screen: the seat token routes, plus the join and the match status."""
    for rel in ("game/useSeat.js", "screens/Play.js", "match/Comms.js", "match/ActionDock.js",
                "match/MeetingStage.js", "match/Identity.js", "match/RoomPanel.js", "match/Directory.js",
                "match/StationMap.js", "match/EventLog.js", "match/Roster.js"):
        for s in _api_strings(V2 / rel):
            assert s.startswith("/api/seat/") or s in (JOIN, STATUS), f"{rel}: {s}"
    seat = _api_strings(V2 / "game" / "useSeat.js")
    assert {"/api/seat/state", "/api/seat/act", "/api/seat/map", "/api/seat/talk_now", "/api/seat/handover"} <= set(seat)


def test_modern_after_handover_reads_only_the_seat_perspective():
    found = _api_strings(V2 / "game" / "useSeatWatch.js")
    allowed = re.compile(r"^/api/matches/\$\{(id|encodeURIComponent\(matchId\))\}"
                         r"(/state\?agent=\$\{agent\}|/events\?since=\$\{[a-zA-Z.]+\}&agent=\$\{agent\}|/map)?$")
    assert found and all(allowed.match(s) for s in found), found
    assert any("/state?agent=" in s for s in found)


def test_modern_comms_show_introductions_and_meeting_speeches():
    """What everyone heard aloud (introductions, meeting speeches, last words) joins the chat."""
    text = (V2 / "match" / "Comms.js").read_text(encoding="utf-8")
    assert 'introduction: "intro", meeting_speech: "meeting", final_words: "final"' in text
    assert "...publicSpeech(events, you)" in text


def test_modern_map_draws_bodies_in_the_room_grid():
    """Bodies take the first places in the room's token grid, so living tokens never cover them."""
    text = (V2 / "match" / "StationMap.js").read_text(encoding="utf-8")
    assert "slot(room, skip + i)" in text and "dead=${true}" in text


def test_modern_controls_reuse_the_classic_control_calls():
    text = (V2 / "game" / "useMatchStatus.js").read_text(encoding="utf-8")
    assert 'from "../../components/ControlBar.js"' in text and "controlAction(" in text


def test_modern_styles_stay_out_of_the_classic_screens():
    sheets = re.findall(r'"(\w+)"', re.search(r"SHEETS = \[(.*?)\]", (V2 / "main.js").read_text(encoding="utf-8")).group(1))
    assert sorted(sheets) == sorted(p.stem for p in (V2 / "css").glob("*.css"))
    for css in (V2 / "css").glob("*.css"):
        text = re.sub(r"/\*.*?\*/", "", css.read_text(encoding="utf-8"), flags=re.S)
        depth, frames = 0, 0
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("@keyframes"):
                frames = depth + 1
            if stripped.endswith("{") and not stripped.startswith("@") and not frames:
                assert "ui-modern" in stripped, f"{css.name}: unscoped rule {stripped}"
            depth += line.count("{") - line.count("}")
            if frames and depth < frames:
                frames = 0


@needs_node
def test_station_intel_reads_the_map():
    mapdef = yaml.safe_load((DATA / "maps" / "defaults" / "meridian.yaml").read_text(encoding="utf-8"))
    out = _js(V2 / "game" / "station.js", f"""const map = {json.dumps(mapdef)};
const mess = M.roomIntel(map, "Mess Hall");
const comms = M.roomIntel(map, "Comms Array");
const commsKnown = M.roomIntel(map, "Comms Array", {{ ventsKnown: true }});
console.log(JSON.stringify({{
  messCaps: mess.caps.map((c) => c.key), messWatched: mess.watched, messTasks: mess.tasks.map((t) => t.task),
  commsCaps: comms.caps.map((c) => c.key), commsKnownCaps: commsKnown.caps.map((c) => c.key),
  known: M.capsKnown(map), knownVents: M.capsKnown(map, {{ ventsKnown: true }}),
  hops: M.hops(map, "Mess Hall")["Core Chamber"], route: M.route(map, "Bridge", "Infirmary"),
  neighbors: M.neighbors(map, "Mess Hall"),
  monitor: M.roomIntel(map, "Infirmary").caps.map((c) => c.key),
}}));""")
    assert out["messCaps"] == ["task", "emergency_button", "cameras"]
    assert out["messWatched"] == ["Bridge", "Cargo Bay"]
    assert out["messTasks"] == ["restock_rations", "clean_filters"]
    assert "vent" not in out["commsCaps"] and "vent" in out["commsKnownCaps"]  # vents: impostor knowledge
    assert "vent" not in out["known"] and "vent" in out["knownVents"]
    assert out["hops"] == 3 and out["route"] == ["Bridge", "Mess Hall", "Infirmary"]
    assert out["neighbors"] == ["Bridge", "Cargo Bay", "Hydroponics", "Infirmary"]
    assert out["monitor"] == ["task", "life_monitor"]


@needs_node
def test_task_status_follows_the_steps_of_a_multistep_task():
    mapdef = yaml.safe_load((DATA / "maps" / "defaults" / "meridian.yaml").read_text(encoding="utf-8"))
    out = _js(V2 / "game" / "station.js", f"""const map = {json.dumps(mapdef)};
const you = {{ tasks: [{{ task_id: "telemetry", step: 1, done: false, fake: false }},
                        {{ task_id: "chart_course", step: 0, done: true, fake: false }}] }};
const at = (room, task) => M.roomIntel(map, room).tasks.find((t) => t.task === task);
console.log(JSON.stringify({{
  download: M.taskStatus(at("Comms Array", "telemetry"), you).state,
  upload: M.taskStatus(at("Bridge", "telemetry"), you).state,
  chart: M.taskStatus(at("Bridge", "chart_course"), you).state,
  other: M.taskStatus(at("Infirmary", "sort_meds"), you),
  mine: M.myTasks(map, you).map((t) => [t.task_id, t.rooms, t.steps]),
}}));""")
    assert out["download"] == "earlier" and out["upload"] == "now" and out["chart"] == "done"
    assert out["other"] is None
    assert out["mine"] == [["telemetry", ["Bridge"], 2], ["chart_course", ["Bridge"], 0]]


@needs_node
def test_your_trail_follows_your_own_events():
    events = [
        {"seq": 1, "tick": 0, "type": "spawned", "payload": {"room": "Mess Hall", "agents": []}},
        {"seq": 2, "tick": 0, "type": "seen_leave", "payload": {"who": "Purple", "toward": "Bridge"}},
        {"seq": 3, "tick": 0, "type": "walked_into", "payload": {"room": "Hydroponics", "from": "Mess Hall"}},
        {"seq": 4, "tick": 1, "type": "walked_into", "payload": {"room": "Life Support", "from": "Hydroponics"}},
        {"seq": 5, "tick": 3, "type": "task_completed", "payload": {"task": "pressure_check", "step": 0}},
        {"seq": 6, "tick": 9, "type": "walked_into", "payload": {"room": "Comms Array", "from": "Research Lab"}},
        {"seq": 7, "tick": 9, "type": "shield_blocked", "payload": {"attacker": "Purple"}},
        {"seq": 8, "tick": 9, "type": "saw_body", "payload": {"victim": "Cyan", "room": "Comms Array"}},
        {"seq": 9, "tick": 10, "type": "meeting_started", "payload": {"room": "Mess Hall", "caller": "Green"}},
    ]
    out = _js(V2 / "game" / "trail.js", f"""const t = M.trail({json.dumps(events)}, "White");
console.log(JSON.stringify(t.map((s) => [s.room, s.from, s.to, s.meeting, s.people, s.notes.map((n) => n.kind)])));""")
    assert out == [["Mess Hall", 0, 0, False, ["Purple"], []],
                   ["Hydroponics", 0, 1, False, [], []],
                   ["Life Support", 1, 9, False, [], ["task"]],
                   ["Comms Array", 9, 10, False, ["Purple"], ["danger", "body"]],
                   ["Mess Hall", 10, None, True, [], ["meeting"]]]


@needs_node
def test_event_categories():
    out = _js(V2 / "game" / "feed.js", """console.log(JSON.stringify(
  ["moved", "killed", "meeting_started", "votes_revealed", "task_completed", "alarm", "camera_feed", "said",
   "bug_planted", "something_new"].map((t) => { const c = M.classify({ type: t }); return [c.cat, c.filter, c.major]; })));""")
    assert out == [["movement", "movement", False], ["danger", "danger", True], ["meeting", "meeting", True],
                   ["vote", "meeting", True], ["task", "task", False], ["sabotage", "sabotage", True],
                   ["intel", "intel", False], ["chat", "chat", False], ["power", "intel", False],
                   ["system", "system", False]]
