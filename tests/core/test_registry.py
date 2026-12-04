import pytest

from tip.core.registry import PluginConflict, PluginNotFound, Registry


def test_registry_register_get_conflict_missing():
    r = Registry[type]("thing")
    r.register("a")(int)
    assert r.get("a") is int and r.names() == ["a"]
    with pytest.raises(PluginConflict):
        r.register("a")(str)
    with pytest.raises(PluginNotFound):
        r.get("zzz")


def test_names_sorted():
    r = Registry[type]("t")
    r.register("b")(int)
    r.register("a")(str)
    assert r.names() == ["a", "b"]
