from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from tip.core.config import SALIENCE_REASONS, RulesConfig, load_match_config

COLORS = ["Red", "Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"]
DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def write_match(tmp_path, n_seats=8, **kw):
    doc = {"map": "maps/meridian.yaml", "seed": 1, "seats": [
        {"color": COLORS[i], "adapter": "random"} for i in range(n_seats)]}
    doc.update(kw)
    p = tmp_path / "match.yaml"
    p.write_text(yaml.safe_dump(doc))
    return p


def load(p, overrides=None):
    return load_match_config(p, overrides, data_dir=DATA_DIR)


def test_defaults_rich(tmp_path):
    c = load(write_match(tmp_path))
    assert c.preset == "rich" and c.rules.meeting_rounds == 3 and c.rules.kill_cooldown == 8
    assert c.rules.salience == SALIENCE_REASONS


def test_lean_preset(tmp_path):
    c = load(write_match(tmp_path, preset="lean"))
    assert c.rules.meeting_rounds == 3 and "room_change_observed" not in c.rules.salience
    assert c.rules.message_budget == 3 and c.rules.talk_cap_per_target == 1


def test_match_beats_preset_and_override_beats_match(tmp_path):
    p = write_match(tmp_path, preset="lean", rules={"meeting_rounds": 4})
    assert load(p).rules.meeting_rounds == 4
    assert load(p, {"rules.meeting_rounds": 1}).rules.meeting_rounds == 1


def test_unknown_rule_key_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load(write_match(tmp_path, rules={"nope": 1}))


def test_seat_count_must_match_roles(tmp_path):
    with pytest.raises(ValueError, match="seats"):
        load(write_match(tmp_path, n_seats=7))


def test_duplicate_colors_rejected(tmp_path):
    p = write_match(tmp_path)
    doc = yaml.safe_load(p.read_text())
    doc["seats"][1]["color"] = "Red"
    p.write_text(yaml.safe_dump(doc))
    with pytest.raises(ValueError, match="unique"):
        load(p)


def test_constraint_defaults():
    r = RulesConfig()
    assert (r.tasks_per_crew, r.reactor_countdown, r.max_idle_ticks) == (4, 12, 5)
    assert (r.sabotage_cooldown, r.oxygen_countdown, r.doors_lock_ticks) == (10, 12, 3)
    assert (r.message_budget, r.hand_raise_limit, r.reply_cap, r.talk_cap_per_target) == (3, 2, 1, 2)
    assert (r.access_log_window, r.access_log_reliability) == (10, 0.8)
    assert (r.max_intent_ticks, r.max_ticks, r.max_concurrent_decisions) == (5, 400, 1)
    assert r.emergency_meetings_per_agent == 1
    assert r.reveal_role_on_eject is False
    assert r.visual_tasks_prove_innocence and r.body_drag and r.hide_human


def test_preset_override_selects_the_preset_file(tmp_path):
    c = load(write_match(tmp_path), {"preset": "lean"})
    assert c.preset == "lean" and c.rules.meeting_rounds == 3 and c.rules.talk_cap_per_target == 1
    assert load(write_match(tmp_path, preset="lean"), {"preset": "rich"}).rules.meeting_rounds == 3
    with pytest.raises(OSError):
        load(write_match(tmp_path), {"preset": "nonexistent"})


def test_endpoint_config_rejects_unknown_key():
    from tip.core.config import EndpointConfig
    with pytest.raises(ValidationError):
        EndpointConfig.model_validate({"base_url": "x", "bogus": 1})


def _cfg(**kw):
    from tests.helpers import make_config
    return make_config(**kw)


def test_preflight_missing_endpoint():
    from tip.runner.preflight import validate_config
    cfg = _cfg(seats=[{"color": c, "endpoint": "nope"} for c in COLORS])
    with pytest.raises(ValueError, match="nope"):
        validate_config(cfg)


def test_preflight_unknown_salience():
    from tip.runner.preflight import validate_config
    seats = [{"color": c} for c in COLORS]
    seats[0]["salience"] = ["nope"]
    with pytest.raises(ValueError, match="nope"):
        validate_config(_cfg(seats=seats))


def test_api_key_never_in_dump(monkeypatch):
    from tip.core.config import EndpointConfig
    assert "api_key" not in EndpointConfig.model_fields
    monkeypatch.setenv("MY_KEY", "sentinel-secret-123")
    cfg = _cfg(endpoints={"x": {"base_url": "u", "api_key_env": "MY_KEY"}})
    assert "MY_KEY" in str(cfg.model_dump())
    assert "sentinel-secret-123" not in str(cfg.model_dump())
    assert "sentinel-secret-123" not in cfg.model_dump_json()


def test_config_hash_ignores_default_valued_fields():
    import hashlib
    import json
    def h(cfg):
        return hashlib.sha256(json.dumps(cfg.model_dump(mode="json", exclude_defaults=True),
                                         sort_keys=True).encode()).hexdigest()
    plain = _cfg()
    explicit = _cfg(memory={"budget_tokens": 24000}, prompt={"template": "default"})
    assert h(plain) == h(explicit)
    assert h(plain) != h(_cfg(memory={"budget_tokens": 1000}))


@pytest.mark.parametrize("field,value", [("concurrency", 0), ("concurrency", -1),
                                         ("max_tokens", 0), ("timeout_s", 0),
                                         ("timeout_s", -5)])
def test_endpoint_ranges_rejected(field, value):
    from tip.core.config import EndpointConfig
    with pytest.raises(ValidationError):
        EndpointConfig.model_validate({field: value})


def test_endpoint_ranges_accept_valid():
    from tip.core.config import EndpointConfig
    ep = EndpointConfig.model_validate({"concurrency": 2, "max_tokens": 1, "timeout_s": None})
    assert ep.timeout_s is None and ep.concurrency == 2
    assert EndpointConfig(timeout_s=0.5).timeout_s == 0.5


def test_seed_random_draws_an_int(tmp_path, monkeypatch):
    import secrets
    draws = iter([123456, 98765])
    calls = []

    def fake(n):
        calls.append(n)
        return next(draws)

    monkeypatch.setattr(secrets, "randbelow", fake)
    p = write_match(tmp_path, seed="random")
    assert load(p).seed == 123456
    assert load(p).seed == 98765  # a new draw for every load
    assert calls == [2**31, 2**31]
    assert load(p, {"seed": 5}).seed == 5  # a fixed override wins; no draw
    assert len(calls) == 2
    fixed = write_match(tmp_path, seed=3)
    monkeypatch.setattr(secrets, "randbelow", lambda n: 77)
    assert load(fixed, {"seed": "random"}).seed == 77  # an override may ask for random too


def test_seed_random_real_draw_in_range(tmp_path):
    seed = load(write_match(tmp_path, seed="random")).seed
    assert isinstance(seed, int) and 0 <= seed < 2**31


def test_seed_other_strings_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load(write_match(tmp_path, seed="sometimes"))


@pytest.mark.parametrize("name, fixed", [("bots-classic", True), ("local-classic", True),
                                         ("claude-seat-classic", False),
                                         ("claude-vs-local", False)])
def test_shipped_match_seeds(name, fixed):
    doc = yaml.safe_load((DATA_DIR / "matches" / "defaults" / f"{name}.yaml").read_text(encoding="utf-8"))
    assert isinstance(doc["seed"], int) if fixed else doc["seed"] == "random"


@pytest.mark.parametrize("bad", ["sk-abc123", "openai_api_key", "MY KEY", "1KEY", "",
                                 "A" * 65, "OPENAI_API_KEY\n"])
def test_api_key_env_must_be_a_key_name(bad):
    """api_key_env names a key; a pasted key value (or anything else) is refused plainly."""
    from tip.core.config import EndpointConfig
    with pytest.raises(ValidationError) as e:
        EndpointConfig.model_validate({"api_key_env": bad})
    assert "like OPENAI_API_KEY" in str(e.value) and "Settings → API keys" in str(e.value)


def test_api_key_env_accepts_key_names_and_shipped_endpoints_load():
    from tip.core.config import EndpointConfig
    from tip.core.stores import load_endpoint
    for good in ("K", "OPENAI_API_KEY", "X_1", "A" * 64, None):
        assert EndpointConfig.model_validate({"api_key_env": good}).api_key_env == good
    names = [p.name for p in (DATA_DIR / "endpoints" / "defaults").glob("*.yaml")]
    assert names
    for name in names:
        assert load_endpoint(name, DATA_DIR) is not None, name


def test_percent_settings_bounded_0_to_100():
    from tip.core.config import RulesConfig
    for name in ("power_chance", "fake_task_time", "fake_notice_chance"):
        RulesConfig(**{name: 0}), RulesConfig(**{name: 100})
        for bad in (-1, 101):
            with pytest.raises(ValidationError):
                RulesConfig(**{name: bad})
