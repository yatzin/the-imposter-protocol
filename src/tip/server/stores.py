"""Store routes: list, read, edit and reset the prompt texts, personalities, match setups,
presets, maps, endpoints and UI help texts (admin only).

Writes are validated first and a bad write leaves the files untouched. Edits apply to matches
created afterwards (a match snapshots its texts at creation).
"""
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from tip.agents.personality import Personality, personality_store
from tip.agents.prompt import load_yaml_text, prompt_store
from tip.core.config import EndpointConfig, MatchConfig, RulesConfig, load_match_config_doc
from tip.core.registry import MODES, PROMPTS, load_plugins
from tip.core.stores import (endpoint_store, map_store, preset_store, resolve_map_path,
                             setup_store, ui_help_store)
from tip.core.textstore import TextStore
from tip.runner.preflight import text_warnings, validate_config
from tip.world.map import MapError, ShipMap, validate_map

MAX_TEXT_CHARS = 200_000
DEFAULT_TEMPLATE = "default"  # the prompt template and mode a new match config uses
DEFAULT_MODE = "classic"


class TextBody(BaseModel):
    text: str = Field(max_length=MAX_TEXT_CHARS)


class DataBody(BaseModel):
    data: dict


def _check_personality(name: str, text: str) -> list[str]:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ValueError(f"{name}: not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{name}: expected a mapping")
    try:
        Personality.model_validate(data)
    except ValidationError as e:
        raise ValueError(f"{name}: {e}") from e
    return []


def _check_prompt(store: TextStore):
    def check(name: str, text: str) -> list[str]:
        if name.endswith(".yaml"):
            load_yaml_text(name, text)  # ValueError on bad YAML or a non-mapping
            raw = yaml.safe_load(text) or {}
            if not all(isinstance(k, str) and isinstance(v, str) for k, v in raw.items()):
                raise ValueError(f"{name}: expected a mapping of text to text")
        load_plugins()
        return text_warnings(name, text, PROMPTS.get(DEFAULT_TEMPLATE), MODES.get(DEFAULT_MODE),
                             store)
    return check


def _yaml_mapping(text: str) -> tuple[dict | None, list[str]]:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return None, [f"not valid YAML: {e}"]
    if not isinstance(data, dict):
        return None, ["expected a mapping"]
    return data, []


def _check_setup(data_dir: Path):
    def check(name: str, text: str) -> list[str]:
        doc, errors = _yaml_mapping(text)
        if doc is None:
            return errors
        try:
            cfg = load_match_config_doc(doc, data_dir=data_dir)
            validate_config(cfg, data_dir=data_dir)
            if "map" in doc:
                resolve_map_path(cfg.map, data_dir)
        except (ValueError, FileNotFoundError, KeyError) as e:  # ValidationError is a ValueError
            return [str(e)]
        return []
    return check


def _check_preset(name: str, text: str) -> list[str]:
    doc, errors = _yaml_mapping(text)
    if doc is None:
        return errors
    unknown = sorted(set(doc) - set(MatchConfig.model_fields))
    if unknown:
        return [f"unknown setting(s): {', '.join(map(str, unknown))}"]
    try:
        RulesConfig.model_validate(doc.get("rules") or {})
    except ValidationError as e:
        return [f"rules: {e}"]
    return []


def _check_map(name: str, text: str) -> list[str]:
    doc, errors = _yaml_mapping(text)
    if doc is None:
        return errors
    try:
        validate_map(ShipMap.model_validate(doc))
    except (ValidationError, MapError) as e:
        return [str(e)]
    return []


def _check_endpoint(name: str, text: str) -> list[str]:
    doc, errors = _yaml_mapping(text)
    if doc is None:
        return errors
    try:
        EndpointConfig.model_validate(doc)
    except ValidationError as e:
        return [str(e)]
    return []


def _check_help(name: str, text: str) -> list[str]:
    doc, errors = _yaml_mapping(text)
    if doc is None:
        return errors
    for screen, entry in doc.items():
        if not (isinstance(entry, dict) and all(isinstance(entry.get(k), str) and entry[k].strip()
                                                for k in ("title", "intro"))):
            return [f"{screen}: needs a title and an intro, both text"]
    return []


def store_router(data_dir: Path) -> APIRouter:
    router = APIRouter()
    data_dir = Path(data_dir)
    # kind -> (store, check, strict). A strict check returns errors: any error is a 422 and
    # nothing is written. The others return warnings, and raise ValueError for a 400.
    stores = {"prompts": (prompt_store(data_dir), _check_prompt(prompt_store(data_dir)), False),
              "personalities": (personality_store(data_dir), _check_personality, False),
              "setups": (setup_store(data_dir), _check_setup(data_dir), True),
              "presets": (preset_store(data_dir), _check_preset, True),
              "maps": (map_store(data_dir), _check_map, True),
              "endpoints": (endpoint_store(data_dir), _check_endpoint, True),
              "ui": (ui_help_store(data_dir), _check_help, True)}

    def known(store: TextStore, name: str) -> None:
        """404 unless `name` exists; 400 for a bad name."""
        try:
            store.get(name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        except KeyError:
            raise HTTPException(404, f"no such text {name!r}") from None

    def yaml_only(name: str) -> None:
        if not name.endswith(".yaml"):
            raise HTTPException(400, f"{name!r} is plain text, not a form")

    for kind in stores:
        store, check, strict = stores[kind]

        def add(kind=kind, store=store, check=check, strict=strict) -> None:
            @router.get(f"/api/{kind}")
            async def list_names() -> list[dict]:
                return [{"name": n, "is_custom": store.is_custom(n),
                         "has_default": store.default(n) is not None} for n in store.names()]

            @router.get(f"/api/{kind}/{{name}}")
            async def read(name: str) -> dict:
                known(store, name)
                return {"name": name, "text": store.get(name), "default": store.default(name),
                        "is_custom": store.is_custom(name)}

            def save(name: str, text: str) -> dict:
                try:
                    store._check(name)
                    result = check(name, text)
                except ValueError as e:
                    raise HTTPException(422 if strict else 400, str(e)) from None
                if strict and result:
                    raise HTTPException(422, "; ".join(f"{name}: {m}" for m in result))
                store.set(name, text)
                return {"name": name, "is_custom": True, "warnings": [] if strict else result}

            @router.put(f"/api/{kind}/{{name}}")
            async def write(name: str, body: TextBody) -> dict:
                return save(name, body.text)

            # The structured view of a YAML item, for the browser's forms.
            @router.get(f"/api/{kind}/{{name}}/parsed")
            async def read_parsed(name: str) -> dict:
                yaml_only(name)
                known(store, name)
                data, errors = _yaml_mapping(store.get(name))
                if data is None:
                    raise HTTPException(422, f"{name}: {errors[0]}")
                return {"name": name, "data": data, "is_custom": store.is_custom(name)}

            @router.put(f"/api/{kind}/{{name}}/parsed")
            async def write_parsed(name: str, body: DataBody) -> dict:
                yaml_only(name)
                text = yaml.safe_dump(body.data, sort_keys=False, allow_unicode=True)
                if len(text) > MAX_TEXT_CHARS:
                    raise HTTPException(422, f"{name}: too long")
                return save(name, text)

            @router.delete(f"/api/{kind}/{{name}}")
            async def reset(name: str) -> dict:
                known(store, name)
                store.reset(name)
                default = store.default(name)
                return {"name": name, "text": default, "is_custom": False}
        add()
    return router
