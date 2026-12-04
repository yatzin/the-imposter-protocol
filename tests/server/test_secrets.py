"""API key store: routes, file handling and key lookup."""
import asyncio
import json
import sys

import pytest

from tests.helpers import ADMIN, api_client, auth
from tip.agents.llm import ChatClient
from tip.core.config import EndpointConfig
from tip.core.secrets import (SecretsUnreadable, delete_key, list_keys, lookup_key,
                              secrets_path, set_key)
from tip.server.auth import tip_home

A = auth(ADMIN)


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("TIP_HOME", str(tmp_path / "home"))


def test_set_list_never_returns_value(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.put("/api/secrets/OPENAI_API_KEY", headers=A, json={"value": "sk-abc"})
        assert r.status_code == 200 and r.json() == {"name": "OPENAI_API_KEY", "set": True}
        g = client.get("/api/secrets", headers=A)
        assert g.json() == [{"name": "OPENAI_API_KEY", "set": True}]
        assert "sk-abc" not in r.text and "sk-abc" not in g.text
        d = client.delete("/api/secrets/OPENAI_API_KEY", headers=A)
        assert d.status_code == 204
        assert client.get("/api/secrets", headers=A).json() == []


def test_key_stripped_and_empty_rejected(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.put("/api/secrets/X_KEY", headers=A, json={"value": "  sk-abc\n"})
        assert r.status_code == 200
        assert json.loads(secrets_path().read_text(encoding="utf-8")) == {"X_KEY": "sk-abc"}
        r = client.put("/api/secrets/X_KEY", headers=A, json={"value": "  \n"})
        assert r.status_code == 422
        assert "sk-abc" not in r.text


def test_bad_name_rejected(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert client.put("/api/secrets/lower", headers=A, json={"value": "v"}).status_code == 422
        r = client.put("/api/secrets/A%2F..%2FB", headers=A, json={"value": "v"})
        assert r.status_code in (404, 422)
        assert client.put("/api/secrets/" + "A" * 65, headers=A,
                          json={"value": "v"}).status_code == 422


def test_env_wins_over_file(monkeypatch):
    set_key("X_KEY", "file")
    monkeypatch.setenv("X_KEY", "env")
    assert lookup_key("X_KEY") == "env"
    monkeypatch.delenv("X_KEY")
    assert lookup_key("X_KEY") == "file"
    monkeypatch.setenv("X_KEY", "")
    assert lookup_key("X_KEY") == "file"
    assert lookup_key("NOPE_KEY") is None


def test_chatclient_uses_file_key(monkeypatch):
    monkeypatch.delenv("X_KEY", raising=False)
    set_key("X_KEY", "k1")
    ep = EndpointConfig(base_url="http://x", model="m", api_key_env="X_KEY")
    client = ChatClient(ep, asyncio.Semaphore(1))
    assert client._headers() == {"Authorization": "Bearer k1"}


def test_file_atomic_and_private():
    set_key("X_KEY", "k1")
    set_key("Y_KEY", "k2")
    assert not list(tip_home().glob("*.tmp"))
    if sys.platform != "win32":
        assert secrets_path().stat().st_mode & 0o777 == 0o600


def test_requires_admin(tmp_path):
    client, _, _ = api_client(tmp_path)
    with client:
        assert client.get("/api/secrets").status_code == 401
        assert client.get("/api/secrets", headers=auth("bogus-seat")).status_code in (401, 403)
        assert client.put("/api/secrets/X_KEY", json={"value": "v"}).status_code == 401
        assert client.delete("/api/secrets/X_KEY").status_code == 401


def test_missing_file_is_empty_and_written_fresh():
    assert not secrets_path().exists()
    assert list_keys() == []
    set_key("A_KEY", "v")
    assert json.loads(secrets_path().read_text(encoding="utf-8")) == {"A_KEY": "v"}
    assert not list(tip_home().glob("secrets.json.bak*"))


@pytest.mark.parametrize("broken", [b'{"A_KEY": "v1", ', b"[1, 2]", b"\xff\xfe garbage"])
def test_unreadable_file_backed_up_before_any_write(broken):
    """A damaged secrets.json is copied to secrets.json.bak before it is overwritten."""
    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(broken)
    original = path.read_bytes()
    assert list_keys() == [] and lookup_key("A_KEY") is None
    set_key("B_KEY", "v2")
    assert (tip_home() / "secrets.json.bak").read_bytes() == original
    assert json.loads(path.read_text(encoding="utf-8")) == {"B_KEY": "v2"}
    # deleting from a damaged file changes nothing (no readable key to delete)
    path.write_bytes(b"{oops")
    delete_key("B_KEY")
    assert path.read_bytes() == b"{oops"
    # a second damage does not overwrite the first backup
    set_key("C_KEY", "v3")
    assert (tip_home() / "secrets.json.bak").read_bytes() == original
    assert (tip_home() / "secrets.json.bak2").read_bytes() == b"{oops"
    assert sorted(p.name for p in tip_home().glob("secrets.json.bak*")) == [
        "secrets.json.bak", "secrets.json.bak2"]


def test_unreadable_file_refused_when_backup_fails(tmp_path, monkeypatch):
    """When the damaged file cannot even be backed up, nothing is written and the route says
    so plainly."""
    import shutil as _shutil

    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")

    def fail(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(_shutil, "copy2", fail)
    with pytest.raises(SecretsUnreadable):
        set_key("A_KEY", "v")
    assert path.read_text(encoding="utf-8") == "{broken"
    client, _, _ = api_client(tmp_path)
    with client:
        r = client.put("/api/secrets/A_KEY", headers=A, json={"value": "v"})
        assert r.status_code == 500 and "could not be read" in r.json()["detail"]
        assert path.read_text(encoding="utf-8") == "{broken"
