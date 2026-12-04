from pathlib import Path

import pytest

from tip.world.map import MapError, ShipMap, StationDef, load_map, validate_map

MERIDIAN = Path("data/maps/defaults/meridian.yaml")


def corridor_to(room):
    def mutate(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        m.corridors.append(("Bridge", room))
        return m
    return mutate


def vent_group_of_one(room):
    def mutate(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        m.rooms[room].append(StationDef(id=f"{room}_solo_vent", kind="vent", params={"group": "Z"}))
        return m
    return mutate


def set_station_count(room, n):
    def mutate(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        stations = m.rooms[room]
        del stations[n:]
        while len(stations) < n:
            stations.append(StationDef(id=f"{room}_pad{len(stations)}", kind="hiding_spot"))
        return m
    return mutate


def remove_kind(kind):
    def mutate(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        for room, stations in m.rooms.items():
            m.rooms[room] = [s for s in stations if s.kind != kind]
        return m
    return mutate


def test_meridian_loads_and_is_valid():
    m = load_map(MERIDIAN)
    assert len(m.rooms) == 12 and all(3 <= len(s) <= 5 for s in m.rooms.values())
    assert m.shortest_path("Mess Hall", "Core Chamber") == ["Cargo Bay", "Engine Room", "Core Chamber"]
    assert m.vent_links("Comms Array") == ["Hydroponics"]


def test_meridian_details():
    m = load_map(MERIDIAN)
    assert m.spawn_room == "Mess Hall"
    assert m.neighbors("Mess Hall") == ["Bridge", "Cargo Bay", "Hydroponics", "Infirmary"]
    assert m.room_of_station("messhall_button") == "Mess Hall"
    assert [s.id for s in m.stations("Bridge", "task")] == ["bridge_chart", "bridge_upload"]
    assert m.tasks["telemetry"].steps == ["comms_download", "bridge_upload"]
    assert m.shortest_path("Bridge", "Bridge") == []
    assert sum(t.kind == "visual" for t in m.tasks.values()) == 2


def test_shortest_path_respects_blocked():
    m = load_map(MERIDIAN)
    assert "Cargo Bay" not in m.shortest_path("Mess Hall", "Engine Room", blocked={"Cargo Bay"})
    assert m.shortest_path("Mess Hall", "Engine Room", blocked={"Cargo Bay", "Hydroponics", "Crew Quarters"}) is not None
    assert m.shortest_path("Mess Hall", "Life Support", blocked={"Hydroponics", "Engine Room"}) is None


@pytest.mark.parametrize("mutation, needle", [
    (corridor_to("Nowhere"), "Nowhere"),
    (vent_group_of_one("Mess Hall"), "vent"),
    (set_station_count("Infirmary", 2), "Infirmary"),
    (set_station_count("Infirmary", 6), "Infirmary"),
    (remove_kind("emergency_button"), "emergency_button"),
])
def test_bad_maps_raise_named_errors(mutation, needle):
    with pytest.raises(MapError, match=needle):
        validate_map(mutation(load_map(MERIDIAN)))


def set_steps(task, steps):
    def mutate(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        m.tasks[task].steps = steps
        return m
    return mutate


def add_station(room, station):
    def mutate(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        m.rooms[room] = [s for s in m.rooms[room] if s.kind not in ("hiding_spot", "sabotage_fix")]
        m.rooms[room].append(station)
        return m
    return mutate


@pytest.mark.parametrize("mutation, needle", [
    (set_steps("telemetry", ["comms_download", "no_such_station"]), "no_such_station"),
    (set_steps("telemetry", ["comms_download", "bridge_chart"]), "bridge_chart"),   # other task
    (set_steps("telemetry", ["comms_download", "bridge_map"]), "bridge_map"),       # not a task
    (add_station("Cargo Bay", StationDef(id="cargo_pad", kind="hiding_spot")), "sabotage_fix"),
    (add_station("Bridge", StationDef(id="bridge_fix", kind="sabotage_fix",
                                      params={"sabotage": "gravity"})), "gravity"),
])
def test_bad_steps_and_fix_stations_raise_named_errors(mutation, needle):
    with pytest.raises(MapError, match=needle):
        validate_map(mutation(load_map(MERIDIAN)))


def test_reactor_needs_two_fix_rooms():
    def one_reactor_fix(m: ShipMap) -> ShipMap:
        m = m.model_copy(deep=True)
        m.rooms["Core Chamber"] = [s for s in m.rooms["Core Chamber"] if s.kind != "sabotage_fix"]
        m.rooms["Core Chamber"].append(StationDef(id="core_pad", kind="hiding_spot"))
        return m
    with pytest.raises(MapError, match="reactor"):
        validate_map(one_reactor_fix(load_map(MERIDIAN)))


def test_load_map_wraps_yaml_io_and_schema_errors(tmp_path):
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("rooms: [unclosed", encoding="utf-8")
    bad_schema = tmp_path / "schema.yaml"
    bad_schema.write_text("name: x\n", encoding="utf-8")
    for path in (bad_yaml, bad_schema, tmp_path / "missing.yaml"):
        with pytest.raises(MapError, match=path.name):
            load_map(path)


def test_map_module_has_no_sabotage_literals():
    text = Path("src/tip/world/map.py").read_text(encoding="utf-8")
    for name in ("lights", "comms", "reactor", "oxygen", "doors"):
        assert f'"{name}"' not in text and f"'{name}'" not in text
