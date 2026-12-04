import pytest

from tests.helpers import COLORS, make_config
from tip.runner.preflight import validate_config


def test_default_config_passes():
    validate_config(make_config(1))


@pytest.mark.parametrize("overrides, needle", [
    ({"mode": "foo"}, "mode 'foo'"),
    ({"roles": {"crew": 6, "imposter": 2}}, "role 'imposter'"),
    ({"roles": {"crew": 5, "impostor": 2, "wildcard": 1},
      "rules": {"wildcard_objectives": ["nope"]}}, "wildcard objective 'nope'"),
    ({"roles": {"crew": 5, "impostor": 2, "wildcard": 1},
      "rules": {"wildcard_objectives": []}}, "wildcard_objectives"),
    ({"rules": {"salience": ["no_intent", "telepathy"]}}, "salience 'telepathy'"),
    ({"seats": [{"color": c, "adapter": "random" if c != "Cyan" else "robot"} for c in COLORS]},
     "Cyan"),
])
def test_unknown_plugin_names_rejected(overrides, needle):
    with pytest.raises(ValueError, match=needle):
        validate_config(make_config(1, **overrides))


def test_unknown_objective_rejected_even_without_wildcards():
    with pytest.raises(ValueError, match="nope"):
        validate_config(make_config(1, rules={"wildcard_objectives": ["nope"]}))


# -- ping_endpoints and the shipped AI match configs --
import asyncio  # noqa: E402

import httpx  # noqa: E402

from tests.helpers import DATA_DIR  # noqa: E402
from tip.agents.seats import SeatContext  # noqa: E402
from tip.core.config import load_match_config  # noqa: E402
from tip.core.stores import load_endpoint  # noqa: E402
from tip.runner.preflight import ping_endpoints  # noqa: E402


def _ping(cfg, handler):
    ctx = SeatContext.build(cfg)
    ctx.transport = httpx.MockTransport(handler)
    return asyncio.run(ping_endpoints(cfg, ctx))


@pytest.mark.parametrize("name", ["local-classic", "claude-vs-local"])
def test_shipped_ai_configs_validate(name):
    cfg = load_match_config(DATA_DIR / "matches" / f"{name}.yaml", data_dir=DATA_DIR)
    validate_config(cfg, DATA_DIR)  # no network involved
    assert len(cfg.seats) == 8
    assert cfg.endpoints["local"].base_url == load_endpoint("local", DATA_DIR).base_url
    if name == "claude-vs-local":
        orange = next(s for s in cfg.seats if s.color == "Orange")
        assert (orange.adapter, orange.endpoint) == ("cli_subprocess", "claude")


def test_ping_skips_bots_and_unused_endpoints():
    seen = []
    cfg = make_config(1, endpoints={"local": {"base_url": "http://x.local/v1", "model": "m"}})
    assert _ping(cfg, lambda r: seen.append(r) or httpx.Response(500)) == []
    assert seen == []


def test_ping_reports_endpoint_error_once_per_endpoint():
    seen = []
    seats = [{"color": c, "adapter": "openai_compat", "endpoint": "local"} for c in COLORS]
    cfg = make_config(1, seats=seats,
                      endpoints={"local": {"base_url": "http://x.local/v1", "model": "m"}})
    errors = _ping(cfg, lambda r: seen.append(r) or httpx.Response(401))
    assert errors == ["endpoint local: HTTP 401"] and len(seen) == 1


def test_ping_checks_command_by_capability():
    seats = [{"color": c, "adapter": "cli_subprocess" if c == "Red" else "random",
              "endpoint": "c" if c == "Red" else None} for c in COLORS]
    cfg = make_config(1, seats=seats, endpoints={
        "c": {"adapter": "cli_subprocess", "command": ["no-such-tool-xyz", "{system_file}"]}})
    assert _ping(cfg, lambda r: httpx.Response(200)) == [
        "endpoint c: command not found: no-such-tool-xyz"]


def _ai_cfg(endpoints, **seat):
    seats = [{"color": c} for c in COLORS]
    seats[0] = {"color": "Red", "adapter": "openai_compat", "endpoint": "local", **seat}
    return make_config(1, endpoints=endpoints, seats=seats)


@pytest.mark.parametrize("ep", [{"model": "m"}, {"base_url": "http://x/v1"}, {}])
def test_chat_seat_needs_base_url_and_model(ep):
    with pytest.raises(ValueError, match="seat Red.*base_url.*model"):
        validate_config(_ai_cfg({"local": ep}))


def test_chat_seat_options_can_supply_model():
    cfg = _ai_cfg({"local": {"base_url": "http://x/v1"}}, options={"model": "m"})
    validate_config(cfg, DATA_DIR)


def test_cli_seat_endpoint_needs_no_base_url():
    seats = [{"color": c} for c in COLORS]
    seats[0] = {"color": "Red", "adapter": "cli_subprocess", "endpoint": "claude"}
    validate_config(make_config(1, endpoints={"claude": {"adapter": "cli_subprocess"}},
                                seats=seats), DATA_DIR)


@pytest.mark.parametrize("opt", ["base_url", "concurrency"])
def test_seat_options_cannot_override_base_url_or_concurrency(opt):
    from tip.runner.match import build_seats
    cfg = _ai_cfg({"local": {"base_url": "http://x/v1", "model": "m"}},
                  options={opt: "http://elsewhere/v1" if opt == "base_url" else 4})
    with pytest.raises(ValueError, match=rf"seat Red.*{opt}"):
        build_seats(cfg, SeatContext.build(cfg))


def test_retry_no_answer_text_is_checked_for_placeholders(tmp_path):
    import shutil
    shutil.copytree(DATA_DIR / "prompts", tmp_path / "prompts")
    (tmp_path / "prompts" / "custom").mkdir(exist_ok=True)
    (tmp_path / "prompts" / "custom" / "retry_no_answer.md").write_text("Again ${oops}", encoding="utf-8")
    warnings = validate_config(make_config(1), data_dir=tmp_path)
    assert any("retry_no_answer.md" in w and "oops" in w for w in warnings)


def test_power_deck_unknown_name_warns(tmp_path):
    from tests.helpers import DATA_DIR, make_config
    from tip.runner.preflight import validate_config
    cfg = make_config(rules={"power_deck": ["nanobots", "warp_drive"]})
    warnings = validate_config(cfg, DATA_DIR)
    assert any("warp_drive" in w for w in warnings)
    assert not any("powers.yaml" in w for w in validate_config(make_config(), DATA_DIR))
