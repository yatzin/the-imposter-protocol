"""Ship map model, loader and validator.

Sabotage fix stations are checked against the SABOTAGES registry: every `sabotage_fix` station
must name a registered sabotage, and each registered kind needs `fix_stations_needed` rooms
with a fix station for it (a SabotageSpec class attribute), so this module names no sabotage.
"""
from collections import deque
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError

from tip.core.registry import SABOTAGES, load_plugins


class MapError(ValueError):
    pass


class StationDef(BaseModel):
    id: str = Field(..., title="Station ID", description="The station's unique name.")
    kind: str = Field(..., title="Station type", description="What the station is, such as a "
                      "camera, vent or sabotage fix point.")
    params: dict = Field({}, title="Station settings", description="Extra settings for this kind "
                         "of station.")


class TaskDef(BaseModel):
    id: str = Field(..., title="Task ID", description="The task's unique name.")
    name: str = Field(..., title="Task name", description="The task's name as players see it.")
    kind: Literal["short", "long", "multistep", "shared", "visual"] = Field(
        ..., title="Task type", description="The kind of task, which decides how it is done and "
        "whether others can see it.")
    ticks: int = Field(..., title="Time needed", description="How many ticks the task takes to "
                       "finish.")
    steps: list[str] = Field([], title="Steps", description="The stations to visit, in order, "
                             "for a multi-step task.")


class RoomPos(BaseModel):
    x: float = Field(..., ge=0, le=100, title="Across", description="How far across the picture "
                     "the room sits, from 0 (left edge) to 100 (right edge).")
    y: float = Field(..., ge=0, le=100, title="Down", description="How far down the picture the "
                     "room sits, from 0 (top edge) to 100 (bottom edge).")


class ShipMap(BaseModel):
    name: str = Field(..., title="Map name", description="The map's name, as shown in lists.")
    rooms: dict[str, list[StationDef]] = Field(..., title="Rooms", description="Every room on "
                                               "the ship and the stations inside it.")
    corridors: list[tuple[str, str]] = Field(..., title="Corridors", description="Pairs of rooms "
                                             "that are joined by a corridor.")
    tasks: dict[str, TaskDef] = Field(..., title="Tasks", description="The tasks crewmates can "
                                      "be given.")
    cameras: list[tuple[str, str]] = Field(..., title="Cameras", description="The corridors that have a "
                                           "camera, each given as the two rooms it joins.")
    spawn_room: str = Field(..., title="Starting room", description="The room every player "
                            "starts in.")
    layout: dict[str, RoomPos] | None = Field(None, title="Room positions", description="Where "
                                              "each room is drawn on the map picture. Only used "
                                              "for display; it does not change how the game "
                                              "plays.")

    def neighbors(self, room: str) -> list[str]:
        out = {b for a, b in self.corridors if a == room} | {a for a, b in self.corridors if b == room}
        return sorted(out)

    def shortest_path(self, a: str, b: str, blocked: set[str] = frozenset()) -> list[str] | None:
        """BFS path from a to b, excluding a. None if unreachable or b is blocked."""
        if a == b:
            return []
        if b in blocked:
            return None
        prev: dict[str, str] = {}
        seen = {a}
        queue = deque([a])
        while queue:
            cur = queue.popleft()
            for nxt in self.neighbors(cur):
                if nxt in seen or nxt in blocked:
                    continue
                seen.add(nxt)
                prev[nxt] = cur
                if nxt == b:
                    path = [b]
                    while prev[path[-1]] != a:
                        path.append(prev[path[-1]])
                    return path[::-1]
                queue.append(nxt)
        return None

    def stations(self, room: str, kind: str | None = None) -> list[StationDef]:
        return [s for s in self.rooms[room] if kind is None or s.kind == kind]

    def vent_links(self, room: str) -> list[str]:
        groups = {s.params.get("group") for s in self.stations(room, "vent")}
        return sorted(
            r for r in self.rooms
            if r != room and any(s.params.get("group") in groups for s in self.stations(r, "vent"))
        )

    def room_of_station(self, station_id: str) -> str:
        for room, stations in self.rooms.items():
            if any(s.id == station_id for s in stations):
                return room
        raise KeyError(station_id)


def load_map(path: Path) -> ShipMap:
    """Load and validate a map file; any read, YAML, schema or validation error is a MapError
    naming the file."""
    try:
        m = ShipMap.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
        validate_map(m)
    except MapError as e:
        raise MapError(f"{path}: {e}") from None
    except (OSError, yaml.YAMLError, ValidationError) as e:
        raise MapError(f"{path}: cannot load map: {e}") from None
    return m


def _reachable(m: ShipMap) -> set[str]:
    start = next(iter(m.rooms))
    seen = {start}
    queue = deque([start])
    while queue:
        for nxt in m.neighbors(queue.popleft()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def validate_map(m: ShipMap) -> None:
    rooms = m.rooms
    if m.spawn_room not in rooms:
        raise MapError(f"spawn_room '{m.spawn_room}' is not a known room")
    for a, b in m.corridors:
        for r in (a, b):
            if r not in rooms:
                raise MapError(f"corridor {a}-{b} references unknown room '{r}'")
    for r in m.layout or {}:
        if r not in rooms:
            raise MapError(f"layout references unknown room '{r}'")
    unreachable = sorted(set(rooms) - _reachable(m))
    if unreachable:
        raise MapError(f"map is not connected; unreachable rooms: {', '.join(unreachable)}")

    seen_ids: set[str] = set()
    for room, stations in rooms.items():
        for s in stations:
            if s.id in seen_ids:
                raise MapError(f"duplicate station id '{s.id}' in room '{room}'")
            seen_ids.add(s.id)

    buttons = [r for r, ss in rooms.items() for s in ss if s.kind == "emergency_button"]
    if len(buttons) != 1:
        raise MapError(f"expected exactly one emergency_button, found {len(buttons)} (rooms: {buttons})")

    for room, stations in rooms.items():
        if not 3 <= len(stations) <= 5:
            raise MapError(f"room '{room}' has {len(stations)} stations; must have 3-5")

    vent_rooms: dict[str, set[str]] = {}
    for room, stations in rooms.items():
        for s in stations:
            if s.kind == "vent":
                vent_rooms.setdefault(str(s.params.get("group")), set()).add(room)
    for group, in_rooms in sorted(vent_rooms.items()):
        if len(in_rooms) < 2:
            raise MapError(f"vent group '{group}' has only room(s) {sorted(in_rooms)}; needs at least 2 rooms")

    for room, stations in rooms.items():
        for s in stations:
            if s.kind == "task" and s.params.get("task") not in m.tasks:
                raise MapError(f"station '{s.id}' in room '{room}' references unknown task '{s.params.get('task')}'")

    task_of = {s.id: s.params.get("task") for ss in rooms.values() for s in ss if s.kind == "task"}
    for t in m.tasks.values():
        for step in t.steps:
            if task_of.get(step) != t.id:
                raise MapError(f"task '{t.id}' step '{step}' is not a task station of '{t.id}'")

    visual = [t.id for t in m.tasks.values() if t.kind == "visual"]
    if len(visual) > 2:
        raise MapError(f"at most 2 visual tasks allowed, found {len(visual)}: {visual}")

    load_plugins()  # the SABOTAGES registry decides which fix stations a map needs
    fixes: dict[str, set[str]] = {}
    for room, stations in rooms.items():
        for s in stations:
            if s.kind == "sabotage_fix":
                if s.params.get("sabotage") not in SABOTAGES.names():
                    raise MapError(f"station '{s.id}' in room '{room}' fixes unknown sabotage "
                                   f"'{s.params.get('sabotage')}'")
                fixes.setdefault(s.params["sabotage"], set()).add(room)
    for sabotage in SABOTAGES.names():
        needed = SABOTAGES.get(sabotage).fix_stations_needed
        have = len(fixes.get(sabotage, ()))
        if have < needed:
            raise MapError(f"sabotage_fix for '{sabotage}' needs {needed} room(s), found {have}")

    edges = {frozenset(c) for c in m.corridors}
    for a, b in m.cameras:
        if frozenset((a, b)) not in edges:
            raise MapError(f"camera {a}-{b} does not watch a corridor")
