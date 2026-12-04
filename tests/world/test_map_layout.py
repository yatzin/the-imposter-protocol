"""Map layout: display-only room positions."""
import pytest

from tests.helpers import DATA_DIR
from tip.core.stores import resolve_map_path
from tip.world.map import MapError, RoomPos, load_map, validate_map


def _meridian():
    return load_map(resolve_map_path("maps/meridian.yaml", DATA_DIR))


def test_meridian_layout_complete():
    m = _meridian()
    assert m.layout is not None and set(m.layout) == set(m.rooms)
    assert len({(p.x, p.y) for p in m.layout.values()}) == len(m.rooms)


def test_layout_unknown_room_rejected():
    m = _meridian()
    bad = m.model_copy(update={"layout": {**m.layout, "Nowhere": RoomPos(x=1, y=1)}})
    with pytest.raises(MapError, match="Nowhere"):
        validate_map(bad)


def test_layout_out_of_range_rejected():
    with pytest.raises(ValueError):
        RoomPos(x=101, y=0)
