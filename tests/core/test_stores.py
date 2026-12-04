"""Layered stores for setups, presets, maps and endpoints, and the old paths still working."""
import shutil
from pathlib import Path

import pytest
import yaml

from tests.helpers import COLORS, DATA_DIR
from tip.core.config import load_match_config, load_match_config_doc
from tip.core.stores import load_endpoint, resolve_map_path


def test_old_references_resolve(tmp_path):
    assert resolve_map_path("maps/meridian.yaml", DATA_DIR).as_posix().endswith(
        "maps/defaults/meridian.yaml")
    assert resolve_map_path("meridian", DATA_DIR).name == "meridian.yaml"
    data = tmp_path / "data"
    shutil.copytree(DATA_DIR, data)
    custom = data / "maps" / "custom"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "meridian.yaml").write_text("x: 1", encoding="utf-8")
    assert resolve_map_path("maps/meridian.yaml", data) == custom / "meridian.yaml"
    with pytest.raises(FileNotFoundError, match="ghost"):
        resolve_map_path("maps/ghost.yaml", data)


def test_old_setup_path_resolves():
    cfg = load_match_config(Path("data/matches/bots-classic.yaml"), data_dir=DATA_DIR)
    assert cfg.map == "maps/meridian.yaml"


def _doc(endpoint):
    return {"map": "maps/meridian.yaml", "seed": 1, "preset": "lean",
            "seats": [{"color": c, "adapter": "openai_compat", "endpoint": endpoint}
                      for c in COLORS]}


def test_library_endpoint_filled_in():
    cfg = load_match_config_doc(_doc("local"), data_dir=DATA_DIR)
    # the library value (your own data/endpoints/custom/local.yaml wins over the shipped default)
    assert cfg.endpoints["local"].base_url == load_endpoint("local", DATA_DIR).base_url
    assert load_endpoint("local", DATA_DIR).concurrency == 1
    assert load_endpoint("nope", DATA_DIR) is None


def test_unknown_endpoint_named():
    with pytest.raises(ValueError, match="nope") as e:
        load_match_config_doc(_doc("nope"), data_dir=DATA_DIR)
    assert "Red" in str(e.value)


def test_unknown_preset_named():
    doc = {**_doc("local"), "preset": "ghost"}
    with pytest.raises(FileNotFoundError, match="ghost"):
        load_match_config_doc(doc, data_dir=DATA_DIR)


def test_shipped_files_name_no_private_server():
    # The shipped defaults point at this computer only; a real server lives in the git-ignored
    # custom layer (data/endpoints/custom/).
    import yaml
    for f in sorted((DATA_DIR / "endpoints" / "defaults").glob("*.yaml")):
        url = (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("base_url")
        assert url is None or url.startswith(("http://localhost", "http://127.0.0.1")), f
    for f in sorted((DATA_DIR / "matches" / "defaults").glob("*.yaml")):
        assert "base_url" not in f.read_text(encoding="utf-8"), f


def test_inline_endpoint_override_keeps_library_fields():
    # e.g. `--set endpoints.local.base_url=...` changes the address and keeps the library model
    doc = {**_doc("local"), "endpoints": {"local": {"base_url": "http://127.0.0.1:9/v1"}}}
    cfg = load_match_config_doc(doc, data_dir=DATA_DIR)
    lib = load_endpoint("local", DATA_DIR)
    assert cfg.endpoints["local"].base_url == "http://127.0.0.1:9/v1"
    assert cfg.endpoints["local"].model == lib.model and lib.model
