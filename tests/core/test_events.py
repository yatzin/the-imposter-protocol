from tip.core.events import Event, Phase, can_see


def test_event_json_roundtrip():
    e = Event(seq=1, tick=0, phase=Phase.SETUP, type="x", payload={"a": 1}, visible_to=("Red",))
    assert Event.model_validate_json(e.model_dump_json()) == e


def test_can_see():
    world = Event(seq=1, tick=0, phase=Phase.SETUP, type="x")
    assert not can_see(world, "Red")
    assert can_see(world.model_copy(update={"public": True}), "Red")
