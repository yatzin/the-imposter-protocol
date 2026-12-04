"""Routes for the browser UI: form schemas, help texts, server info, the model-server
connection test and the New game preview (admin only)."""
import asyncio
import importlib.metadata
import re
import shutil
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from tip.agents.llm import ChatClient, LLMError
from tip.agents.personality import Personality
from tip.agents.seat_cli import DEFAULT_COMMAND
from tip.core.config import (EndpointConfig, MatchConfig, RulesConfig, SeatConfig,
                             load_match_config_doc)
from tip.core.stores import load_endpoint, resolve_map_path, ui_help_store
from tip.runner.preflight import validate_config
from tip.server.schema_choices import with_choices
from tip.world.map import ShipMap, load_map

TEST_TIMEOUT_S = 10

SCHEMAS = {"setups": MatchConfig, "presets": MatchConfig, "maps": ShipMap,
           "endpoints": EndpointConfig, "personalities": Personality, "rules": RulesConfig,
           "seat": SeatConfig}
BOTS = ("random", "scripted")
ESTIMATE = re.compile(r"\d[\d\s–—+-]*\s*(?:minutes|hours?)")


class PreviewBody(BaseModel):
    doc: dict


def _plain_errors(e: Exception) -> list[str]:
    """One plain line per problem: `field: message` (no Pydantic boilerplate)."""
    if isinstance(e, ValidationError):
        out = []
        for err in e.errors():
            msg = str(err.get("msg", "")).removeprefix("Value error, ")
            where = ".".join(str(p) for p in err.get("loc", ()))
            out.append(f"{where}: {msg}" if where else msg)
        return out
    return [str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 or word == "crew" else f"{n} {word}s"


def _estimate(preset: str, help_: dict) -> str:
    """The preset's rough length, taken from its help text (never computed)."""
    entry = help_.get(f"preset_{preset}")
    intro = entry.get("intro") if isinstance(entry, dict) else None
    if not isinstance(intro, str) or not intro.strip():
        return f"Preset {preset} (no time estimate yet)."
    found = ESTIMATE.search(intro)
    if found is None:
        return f"Preset {preset}: {intro.strip()}"
    return f"Preset {preset} — rough estimate {found.group(0).strip()}."


def preview_summary(cfg: MatchConfig, help_: dict) -> str:
    """E.g. "8 players: 6 crew, 2 impostors. 7 local AI, 1 played by you (Orange). Preset lean —
    rough estimate 10–15 minutes." """
    roles = ", ".join(_plural(n, role) for role, n in cfg.roles.items() if n)
    groups: dict[str, list[str]] = {}
    for seat in cfg.seats:
        if seat.adapter == "human":
            key = "you"
        elif seat.adapter in BOTS:
            key = "bot"
        elif seat.adapter == "cli":
            key = "agent"
        elif seat.endpoint:
            key = f"ep:{seat.endpoint}"
        else:
            key = f"other:{seat.adapter}"
        groups.setdefault(key, []).append(seat.color)
    parts = []
    for key, colors in groups.items():
        n = len(colors)
        if key == "you":
            parts.append(f"{n} played by you ({', '.join(colors)})")
        elif key == "bot":
            parts.append(_plural(n, "bot"))
        elif key == "agent":
            parts.append(f"{n} played by an outside agent ({', '.join(colors)})")
        elif key.startswith("ep:"):
            parts.append(f"{n} {key[3:]} AI")
        else:
            parts.append(f"{n} {key[6:]}")
    return (f"{len(cfg.seats)} players: {roles}. {', '.join(parts)}. "
            f"{_estimate(cfg.preset, help_)}")


def ui_router(data_dir: Path, matches_dir: Path) -> APIRouter:
    router = APIRouter()
    data_dir = Path(data_dir)

    def help_doc() -> dict:
        doc = yaml.safe_load(ui_help_store(data_dir).get("help.yaml"))
        return doc if isinstance(doc, dict) else {}

    @router.get("/api/ui-help")
    async def ui_help() -> dict:
        """The effective help texts (`help.yaml`), keyed by screen, as JSON."""
        return help_doc()

    @router.post("/api/setups/preview")
    async def preview(body: PreviewBody) -> dict:
        """Resolve and check a setup without pinging servers or making a match folder."""
        try:
            cfg = load_match_config_doc(body.doc, data_dir=data_dir)
            warnings = validate_config(cfg, data_dir=data_dir)
            load_map(resolve_map_path(cfg.map, data_dir))
        except (ValueError, OSError, KeyError, yaml.YAMLError) as e:  # ValidationError, MapError
            return {"ok": False, "errors": _plain_errors(e), "warnings": [], "summary": ""}
        return {"ok": True, "errors": [], "warnings": warnings,
                "summary": preview_summary(cfg, help_doc())}

    @router.get("/api/ui-info")
    async def ui_info() -> dict:
        return {"data_dir": str(data_dir.resolve()),
                "matches_dir": str(Path(matches_dir).resolve()),
                "version": importlib.metadata.version("tip")}

    @router.get("/api/schema/{kind}")
    async def schema(kind: str) -> dict:
        model = SCHEMAS.get(kind)
        if model is None:
            raise HTTPException(404, f"no such schema {kind!r}")
        return with_choices(model.model_json_schema())

    @router.post("/api/endpoints/{name}/test")
    async def test_endpoint(name: str) -> dict:
        ep = load_endpoint(name, data_dir)
        if ep is None:
            raise HTTPException(404, f"no such endpoint {name!r}")
        if ep.adapter == "cli_subprocess":
            program = (ep.command or DEFAULT_COMMAND)[0]  # no command: the adapter's default
            if program and shutil.which(program):
                return {"ok": True, "message": f"Found {program}"}
            return {"ok": False, "message": f"Could not find the program {program or '(none set)'}"}
        where = ep.base_url or "(no address set)"
        client = ChatClient(ep.model_copy(update={"timeout_s": TEST_TIMEOUT_S}),
                            asyncio.Semaphore(1))
        try:
            await asyncio.wait_for(client.ping(), TEST_TIMEOUT_S)
        except LLMError as e:
            if "HTTP 401" in str(e) or "HTTP 403" in str(e):
                return {"ok": False,
                        "message": "The server refused the key (check Settings → API keys)"}
            return {"ok": False, "message": f"Could not reach the server at {where}"}
        except asyncio.TimeoutError:
            return {"ok": False, "message": f"Could not reach the server at {where}"}
        return {"ok": True, "message": f"The server at {where} is reachable"}

    return router
