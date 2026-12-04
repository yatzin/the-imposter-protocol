"""The browser side of the server: one-time sign-in codes, the session cookie, the Host guard
and the static files under `src/tip/web/`.

Sign-in: the launcher (holding the admin token) asks for a short-lived code and opens
`/login?code=...`; the server trades the code for a `tip_session` cookie. Sessions live in
memory only, so a server restart ends them.
"""
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

WEB_DIR = (Path(__file__).resolve().parent.parent / "web").resolve()
COOKIE = "tip_session"
CODE_TTL_S = 120.0
SESSION_ENDED = "Session ended — start again from the launcher"
EXPIRED_TEXT = "This sign-in link has expired. Start the game again from the launcher."
EXPIRED_PAGE = (
    '<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8">'
    "<title>Impostor Protocol</title></head>\n"
    f"<body><p>{EXPIRED_TEXT}</p></body>\n</html>\n")
# Set explicitly: some Windows setups map .js to text/plain, which browsers refuse for modules.
MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".txt": "text/plain; charset=utf-8",
}

_now = time.monotonic  # tests replace this


def local_hosts(port: int) -> set[str]:
    """The Host values a browser sends for this server on this machine."""
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


class WebSessions:
    """One-time sign-in codes and the browser sessions they became."""

    def __init__(self) -> None:
        self._codes: dict[str, float] = {}  # code -> expiry (clock time)
        self._sessions: set[str] = set()

    def mint_code(self) -> str:
        now = _now()
        self._codes = {c: exp for c, exp in self._codes.items() if exp > now}
        code = secrets.token_urlsafe(24)
        self._codes[code] = now + CODE_TTL_S
        return code

    def redeem(self, code: str) -> str | None:
        """A new session id for a fresh code; None when unknown, used or expired. A code is
        spent by its first use, even a late one."""
        expires = self._codes.pop(code, None)
        if expires is None or _now() >= expires:
            return None
        session = secrets.token_urlsafe(32)
        self._sessions.add(session)
        return session

    def valid(self, session: str) -> bool:
        return session in self._sessions

    def clear(self) -> None:
        self._codes.clear()
        self._sessions.clear()


class HostGuard:
    """ASGI middleware: refuse any request whose Host is not one of ours (DNS rebinding)."""

    def __init__(self, app, allowed: set[str]) -> None:
        self.app = app
        self.allowed = {h.lower() for h in allowed}

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in ("http", "websocket"):
            host = dict(scope.get("headers") or []).get(b"host", b"").decode("latin-1").lower()
            if host not in self.allowed:
                if scope["type"] == "http":
                    response = JSONResponse({"detail": "this address is not allowed"},
                                            status_code=400)
                    await response(scope, receive, send)
                else:
                    await send({"type": "websocket.close", "code": 1008})
                return
        await self.app(scope, receive, send)


def _file(path: Path) -> FileResponse:
    """`no-cache`: the browser may keep a copy but re-checks it each time, so after an update
    it never mixes old and new scripts."""
    return FileResponse(path, media_type=MEDIA_TYPES.get(path.suffix.lower()),
                        headers={"Cache-Control": "no-cache"})


def web_router(sessions: WebSessions) -> APIRouter:
    """`/`, `/static/...` and `/login`: no auth needed (the data is all under `/api`)."""
    router = APIRouter()

    @router.get("/")
    async def index() -> FileResponse:
        return _file(WEB_DIR / "index.html")

    @router.get("/static/{path:path}")
    async def static(path: str) -> FileResponse:
        target = (WEB_DIR / path).resolve()
        if not target.is_relative_to(WEB_DIR) or not target.is_file():
            raise HTTPException(404, "not found")
        return _file(target)

    @router.get("/login")
    async def login(code: str = ""):
        session = sessions.redeem(code)
        if session is None:
            return HTMLResponse(EXPIRED_PAGE)
        response = RedirectResponse("/", status_code=303)
        # No `Secure`: the server is plain http on 127.0.0.1.
        response.set_cookie(COOKIE, session, httponly=True, samesite="strict", path="/")
        return response

    return router
