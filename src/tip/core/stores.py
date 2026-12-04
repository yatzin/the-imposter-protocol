"""Layered stores for match setups, presets, maps, model-server endpoints and UI help texts.

Each lives under `data/<kind>/defaults/` (shipped) and `data/<kind>/custom/` (edits), like the
prompt and personality stores. The helpers here also keep the old file paths working
(`maps/meridian.yaml`, `data/matches/bots-classic.yaml`).
"""
from pathlib import Path

import yaml

from tip.core.textstore import TextStore


def setup_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "matches", (".yaml",))


def preset_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "presets", (".yaml",))


def map_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "maps", (".yaml",))


def endpoint_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "endpoints", (".yaml",))


def ui_help_store(data_dir: Path) -> TextStore:
    return TextStore(Path(data_dir) / "ui", (".yaml",))


def _file_for(store: TextStore, name: str) -> Path | None:
    """The file that `store.get(name)` would read, or None if the name is unknown."""
    try:
        if name not in store.names():
            return None
        folder = "custom" if store.is_custom(name) else "defaults"
    except ValueError:
        return None
    return store.root / folder / name


def _yaml_name(ref: str) -> str:
    name = ref.replace("\\", "/").rsplit("/", 1)[-1]
    return name if name.endswith(".yaml") else name + ".yaml"


def resolve_map_path(ref: str, data_dir: Path) -> Path:
    """`maps/meridian.yaml`, `meridian.yaml` or `meridian`: the custom file if there is one,
    else the default. Raises FileNotFoundError naming the map."""
    found = _file_for(map_store(data_dir), _yaml_name(ref))
    if found is not None:
        return found
    old = Path(data_dir) / ref  # a path outside the store that still exists keeps working
    if old.is_file():
        return old
    raise FileNotFoundError(f"unknown map {ref!r}")


def resolve_setup_path(path: Path, data_dir: Path) -> Path:
    """`path` itself if it exists; else, for `data/matches/<name>.yaml` or a bare name, the store
    file for that name. Anything else is returned unchanged (the caller's read then fails)."""
    path = Path(path)
    if path.exists():
        return path
    if path.parent.name in ("", "matches"):
        found = _file_for(setup_store(data_dir), _yaml_name(path.name))
        if found is not None:
            return found
    return path


def load_endpoint(name: str, data_dir: Path):
    """The library endpoint `name`, or None if there is none (or the name is not a valid one)."""
    from tip.core.config import EndpointConfig  # config imports this module

    store = endpoint_store(data_dir)
    try:
        text = store.get(_yaml_name(name))
    except (KeyError, ValueError):
        return None
    return EndpointConfig.model_validate(yaml.safe_load(text) or {})
