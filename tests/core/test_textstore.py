import pytest

from tip.core.textstore import TextStore


def make(tmp_path):
    (tmp_path / "defaults").mkdir()
    (tmp_path / "defaults" / "a.md").write_text("default A", encoding="utf-8")
    return TextStore(tmp_path, (".md",))


def test_textstore_layers_and_reset(tmp_path):
    s = make(tmp_path)
    assert s.get("a.md") == "default A" and not s.is_custom("a.md")
    s.set("a.md", "mine\nline")
    assert s.get("a.md") == "mine\nline" and s.is_custom("a.md")
    assert s.default("a.md") == "default A"
    assert s.snapshot() == {"a.md": "mine\nline"}
    s.reset("a.md")
    assert s.get("a.md") == "default A" and not s.is_custom("a.md")
    s.reset("a.md")  # no error when absent


def test_textstore_rejects_bad_names(tmp_path):
    s = make(tmp_path)
    for bad in ("../x.md", "a/b.md", "x.exe", "C:x.yaml", "/abs.yaml", "x.yaml:s.yaml", "a" + chr(92) + "b.md"):
        with pytest.raises(ValueError):
            s.set(bad, "x")
        with pytest.raises(ValueError):
            s.get(bad)


def test_textstore_rejects_device_names(tmp_path):
    s = TextStore(tmp_path, (".md", ".yaml"))  # suffix must be valid so only the stem is tested
    for bad in ("CON.yaml", "nul.md", "Com1.md", "lpt9.yaml", "PRN.md", "aux.tar.md"):
        with pytest.raises(ValueError):
            s.set(bad, "x")
        with pytest.raises(ValueError):
            s.get(bad)
    s.set("console.md", "ok")
    assert s.get("console.md") == "ok"


def test_textstore_custom_only_name(tmp_path):
    s = make(tmp_path)
    s.set("new.md", "hi")
    assert s.names() == ["a.md", "new.md"] and s.default("new.md") is None
    with pytest.raises(KeyError):
        s.get("missing.md")
