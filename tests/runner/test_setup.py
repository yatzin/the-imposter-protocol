"""prepare_match: the shared create path."""
import asyncio

import pytest
import yaml
from typer.testing import CliRunner

from tests.helpers import COLORS, DATA_DIR
from tip.cli import app
from tip.core.config import load_match_config
from tip.runner.setup import PreparedMatch, SetupError, prepare_match

BOTS = DATA_DIR / "matches" / "defaults" / "bots-classic.yaml"


def _seats(**adapters):
    return [{"color": c, "adapter": adapters.get(c, "random")} for c in COLORS]


def _prepare(tmp_path, overrides=None, **kw):
    cfg = load_match_config(BOTS, overrides, data_dir=DATA_DIR)
    return asyncio.run(prepare_match(cfg, data_dir=DATA_DIR, out=tmp_path / "out", ping=False,
                                     **kw))


def test_prepare_match_no_folder_on_error(tmp_path):
    cfg = load_match_config(BOTS, {"map": "maps/nope.yaml"}, data_dir=DATA_DIR)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(SetupError) as e:
        asyncio.run(prepare_match(cfg, data_dir=DATA_DIR, out=out, ping=False))
    assert e.value.messages
    assert list(out.iterdir()) == []


def test_prepare_match_returns_parts(tmp_path):
    p = _prepare(tmp_path)
    assert isinstance(p, PreparedMatch)
    assert p.log.path.parent == tmp_path / "out"
    assert set(p.seats) == {s.color for s in p.cfg.seats}
    assert p.warnings == [] and p.cfg.fairness == "equal"


def test_prepare_match_sets_fairness_before_config_written(tmp_path):
    p = _prepare(tmp_path, {"seats": _seats(Orange="cli")})
    assert p.cfg.fairness == "external_context" and p.warnings
    written = yaml.safe_load((p.log.path / "config.yaml").read_text(encoding="utf-8"))
    assert written["fairness"] == "external_context"


def test_prepare_match_human_seat_stays_equal(tmp_path):
    p = _prepare(tmp_path, {"seats": _seats(Red="human")})
    assert p.cfg.fairness == "equal"


def test_run_rejects_external_seat(tmp_path):
    doc = yaml.safe_load(BOTS.read_text(encoding="utf-8"))
    doc["seats"][4]["adapter"] = "cli"
    cfg_file = tmp_path / "ext.yaml"
    cfg_file.write_text(yaml.safe_dump(doc), encoding="utf-8")
    out = tmp_path / "out"
    r = CliRunner().invoke(app, ["match", "run", str(cfg_file), "--out", str(out), "--data",
                                 str(DATA_DIR)])
    assert r.exit_code == 1
    assert "error: seat Orange (cli) needs the match server: tip server start" in r.output
    assert not out.exists()


def test_prepare_match_runner_failure_removes_folder(tmp_path, monkeypatch):
    """The runner fails after the log folder exists: the log is closed, the folder removed and
    the error is a SetupError (the server answers 422)."""
    import tip.runner.setup as setup
    from tests.helpers import ADMIN, api_client, auth
    created = []
    real_create = setup.MatchLog.create

    def tracking_create(out, cfg):
        log = real_create(out, cfg)
        created.append(log)
        return log

    def boom(*a, **kw):
        raise RuntimeError("runner exploded")

    monkeypatch.setattr(setup.MatchLog, "create", staticmethod(tracking_create))
    monkeypatch.setattr(setup, "MatchRunner", boom)
    with pytest.raises(SetupError) as e:
        _prepare(tmp_path)
    assert "runner exploded" in e.value.messages[0]
    assert created and created[0]._file is None  # closed
    assert list((tmp_path / "out").iterdir()) == []
    client, _, _ = api_client(tmp_path / "api")
    with client:
        r = client.post("/api/matches", headers=auth(ADMIN), json={"config": "bots-classic"})
    assert r.status_code == 422 and "runner exploded" in r.text
    assert not (tmp_path / "api" / "matches").exists() or \
        list((tmp_path / "api" / "matches").iterdir()) == []
