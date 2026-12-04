"""Server tokens and the `server.json` file that tells CLI commands where the server is."""
import json
import os
import secrets
from pathlib import Path

from tip.core.secrets import tip_home  # noqa: F401  (re-exported)

SERVER_FILE = "server.json"


def new_token() -> str:
    return secrets.token_urlsafe(24)


def write_server_info(url: str, token: str) -> Path:
    """Write `server.json` atomically (a temp file, then replace), readable by the owner only
    where the system supports it. Call it once the server holds its port."""
    path = tip_home() / SERVER_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{SERVER_FILE}.{os.getpid()}.tmp")
    data = json.dumps({"url": url, "token": token, "pid": os.getpid()}).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def remove_server_info() -> None:
    """Remove `server.json` if this process wrote it (another server's file stays)."""
    info = read_server_info()
    if info is not None and info.get("pid") == os.getpid():
        try:
            (tip_home() / SERVER_FILE).unlink()
        except OSError:
            pass


def read_server_info() -> dict | None:
    """The parsed `server.json`, or None when missing or unreadable."""
    try:
        data = json.loads((tip_home() / SERVER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
