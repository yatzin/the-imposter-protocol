from pathlib import Path

import pytest

from tip.agents.personality import apply_personality, load_personality, personality_store
from tip.core.config import RulesConfig, SeatConfig, load_match_config

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
NAMES = ["detective", "opportunist", "social", "quiet", "aggressive", "truth_seeker",
         "manipulator", "loyalist"]


def test_all_personalities_load():
    for n in NAMES:
        assert load_personality(n, DATA_DIR).traits.strip()


def test_custom_personality_overrides_default(tmp_path):
    (tmp_path / "personalities" / "defaults").mkdir(parents=True)
    (tmp_path / "personalities" / "defaults" / "quiet.yaml").write_text(
        "name: quiet\ntraits: t\nmessage_budget_multiplier: 0.5\n", encoding="utf-8")
    personality_store(tmp_path).set("quiet.yaml", "name: quiet\ntraits: t\n"
                                    "message_budget_multiplier: 0.2\n")
    assert load_personality("quiet", tmp_path).message_budget_multiplier == 0.2


def test_inline_personality():
    p = load_personality({"name": "x", "traits": "t", "message_budget_multiplier": 2}, DATA_DIR)
    seat = apply_personality(SeatConfig(color="Red"), p, RulesConfig())
    assert seat.budget_multiplier == 2 and seat.traits == "t"


def test_apply_fills_unset_only():
    q = load_personality("quiet", DATA_DIR)
    seat = apply_personality(SeatConfig(color="Red"), q, RulesConfig())
    assert seat.budget_multiplier == 0.5 and seat.hand_raise_limit == 0
    assert seat.vote_evidence_threshold == 65 and seat.temperature_offset == -0.1
    assert "room_change_observed" not in seat.salience and "alarm" in seat.salience
    kept = apply_personality(SeatConfig(color="Red", budget_multiplier=2.0), q, RulesConfig())
    assert kept.budget_multiplier == 2.0
    own = apply_personality(SeatConfig(color="Red", salience=["alarm"]), q, RulesConfig())
    assert own.salience == ["alarm"]


def test_no_salience_change_leaves_none():
    d = load_personality("detective", DATA_DIR)
    assert apply_personality(SeatConfig(color="Red"), d, RulesConfig()).salience is None


def test_unknown_personality_error():
    with pytest.raises(ValueError, match="known:"):
        load_personality("nope", DATA_DIR)


def test_load_match_config_applies_personality(tmp_path):
    import yaml
    colors = ["Red", "Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"]
    seats = [{"color": c} for c in colors]
    seats[0].update(personality="quiet", hand_raise_limit=1)
    seats[1].update(personality={"name": "x", "traits": "t", "hand_raise_limit": 3})
    p = tmp_path / "m.yaml"
    p.write_text(yaml.safe_dump({"map": "maps/meridian.yaml", "seed": 1, "seats": seats}))
    cfg = load_match_config(p, data_dir=DATA_DIR)
    assert cfg.seats[0].budget_multiplier == 0.5 and cfg.seats[0].hand_raise_limit == 1
    assert cfg.seats[1].hand_raise_limit == 3 and cfg.seats[2].traits == ""


def test_malformed_custom_yaml_is_value_error(tmp_path):
    (tmp_path / "personalities" / "defaults").mkdir(parents=True)
    personality_store(tmp_path).set("bad.yaml", "name: [unclosed")
    with pytest.raises(ValueError, match="bad"):
        load_personality("bad", tmp_path)
