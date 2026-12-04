"""HTTP routes for the API-key store. A key's value is never returned."""
import re

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from tip.core.secrets import SecretsUnreadable, delete_key, list_keys, set_key

NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


class KeyBody(BaseModel):
    value: str


def secrets_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/secrets")
    async def get_keys() -> list[dict]:
        return list_keys()

    @router.put("/api/secrets/{name}")
    async def put_key(name: str, body: KeyBody) -> dict:
        if not NAME_RE.fullmatch(name):
            raise HTTPException(422, "Key names use capital letters, digits and underscores, "
                                     "and start with a letter.")
        value = body.value.strip()
        if not value:
            raise HTTPException(422, "The key is empty.")
        try:
            set_key(name, value)
        except SecretsUnreadable as e:
            raise HTTPException(500, str(e)) from None
        return {"name": name, "set": True}

    @router.delete("/api/secrets/{name}", status_code=204)
    async def remove_key(name: str) -> Response:
        if not NAME_RE.fullmatch(name):
            raise HTTPException(422, "Not a valid key name.")
        delete_key(name)
        return Response(status_code=204)

    return router
