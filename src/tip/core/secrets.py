"""Local API-key store: `secrets.json` in the TIP home folder.

Values are only ever read by `lookup_key`; nothing here logs or echoes a value.
"""
import json
import os
import shutil
from pathlib import Path

SECRETS_FILE = "secrets.json"


class SecretsUnreadable(OSError):
    """secrets.json exists but could not be read, and could not be backed up either, so it is
    left alone instead of being overwritten."""


def tip_home() -> Path:
    """`$TIP_HOME`, else `~/.tip`."""
    env = os.environ.get("TIP_HOME")
    return Path(env) if env else Path.home() / ".tip"


def secrets_path() -> Path:
    return tip_home() / SECRETS_FILE


def _load() -> tuple[dict[str, str], bool]:
    """(keys, unreadable). A missing file is simply empty; a file that exists but cannot be
    read or is not a JSON object is `unreadable` (its keys count as none)."""
    path = secrets_path()
    if not path.exists():
        return {}, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return {}, True
    if not isinstance(data, dict):
        return {}, True
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}, False


def _read() -> dict[str, str]:
    return _load()[0]


def _read_for_write() -> dict[str, str]:
    """The keys, before a change. A damaged file is first copied to `secrets.json.bak` (an
    earlier backup is kept: then `.bak2`, `.bak3`, ...), so a write never destroys it; when
    even the copy fails, SecretsUnreadable and nothing is written."""
    data, unreadable = _load()
    if unreadable:
        path = secrets_path()
        backup, n = path.with_name(f"{SECRETS_FILE}.bak"), 1
        while backup.exists():
            n += 1
            backup = path.with_name(f"{SECRETS_FILE}.bak{n}")
        try:
            shutil.copy2(path, backup)
        except OSError:
            raise SecretsUnreadable(
                f"The saved keys file ({path}) could not be read, and a backup copy could not "
                "be made, so nothing was changed. Move or fix that file, then try again.") from None
    return data


def _write(data: dict[str, str]) -> None:
    """Atomic (temp file in the same folder, then replace), owner-only where supported."""
    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{SECRETS_FILE}.{os.getpid()}.tmp")
    raw = json.dumps(data).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def list_keys() -> list[dict]:
    return [{"name": n, "set": True} for n in sorted(_read())]


def set_key(name: str, value: str) -> None:
    data = _read_for_write()
    data[name] = value
    _write(data)


def delete_key(name: str) -> None:
    """A damaged file holds no readable keys, so there is nothing to delete: it is left as is."""
    data = _read()
    if data.pop(name, None) is not None:
        _write(data)


def lookup_key(name: str) -> str | None:
    """The env var `name` if set and non-empty, else the stored key, else None."""
    env = os.environ.get(name)
    if env:
        return env
    return _read().get(name) or None
