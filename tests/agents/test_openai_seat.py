import asyncio
import json

import httpx
import pytest

from tests.agents.fake_openai import chat_body, make_fake
from tests.helpers import COLORS, DATA_DIR, engine_with, make_config, make_request
from tip.agents.llm import LLMError, ModelIOLog, strip_think
from tip.agents.prompt.template import RenderedPrompt
from tip.agents.seats import SeatContext
from tip.core.config import EndpointConfig, SeatConfig
from tip.core.log import MatchLog
from tip.core.registry import SEATS, load_plugins
from tip.core.rng import Rng
from tip.runner.match import MatchRunner, build_seats

ENDPOINT = {"base_url": "http://fake.local/v1", "model": "m1"}


def _ctx(server, io_log=None, **ep):
    endpoints = {"local": EndpointConfig(**{**ENDPOINT, **ep})}
    return SeatContext(endpoints=endpoints, io_log=io_log,
                       pools={"local": asyncio.Semaphore(endpoints["local"].concurrency)},
                       transport=server.transport)


def _seat(ctx, **kw):
    load_plugins()
    sc = SeatConfig(color="Red", adapter="openai_compat", endpoint="local", **kw)
    return SEATS.get("openai_compat").from_config(sc, Rng(1), ctx)


def _req(prompt: bool = True):
    eng, s = engine_with()
    req = make_request(eng, s, "Red")
    if prompt:
        req = req.model_copy(update={"prompt": RenderedPrompt(id=7, system="SYS", user="USR")})
    return req


def test_sends_prompt_and_json_mode():
    server = make_fake(['{"a":1}'])
    seat = _seat(_ctx(server), temperature_offset=0.2)
    assert seat.wants_prompt is True and seat.timeout_s == 120
    assert asyncio.run(seat.decide(_req())) == '{"a":1}'
    body = server.bodies[0]
    assert body["model"] == "m1"
    assert body["messages"] == [{"role": "system", "content": "SYS"},
                                {"role": "user", "content": "USR"}]
    assert body["response_format"]["type"] == "json_object"
    assert body["temperature"] == pytest.approx(0.9)
    assert body["max_tokens"] == 800
    assert str(server.requests[0].url) == "http://fake.local/v1/chat/completions"
    assert "authorization" not in server.requests[0].headers


def test_options_override_endpoint_fields():
    server = make_fake()
    seat = _seat(_ctx(server), options={"max_tokens": 50, "json_mode": False, "bogus": 1})
    asyncio.run(seat.decide(_req()))
    assert server.bodies[0]["max_tokens"] == 50
    assert "response_format" not in server.bodies[0]


def test_strips_think():
    assert strip_think('<think>hmm</think>{"vote":"skip"}') == '{"vote":"skip"}'
    assert strip_think('<think>unclosed rambling {"vote":"skip"}') == '{"vote":"skip"}'
    server = make_fake(['<think>hmm</think>{"vote":"skip"}'])
    assert asyncio.run(_seat(_ctx(server)).decide(_req())) == '{"vote":"skip"}'


def test_no_prompt_raises():
    seat = _seat(_ctx(make_fake()))
    with pytest.raises(ValueError, match="no prompt"):
        asyncio.run(seat.decide(_req(prompt=False)))


def test_length_finish_raises():
    server = make_fake([chat_body("{", finish_reason="length")])
    with pytest.raises(LLMError, match="truncated"):
        asyncio.run(_seat(_ctx(server)).decide(_req()))


def test_http_500_raises_llmerror():
    server = make_fake(status=500)
    with pytest.raises(LLMError, match="HTTP 500"):
        asyncio.run(_seat(_ctx(server)).decide(_req()))


def test_no_choices_raises():
    server = make_fake([{"choices": []}])
    with pytest.raises(LLMError, match="no choices"):
        asyncio.run(_seat(_ctx(server)).decide(_req()))


def test_timeout_raises():
    server = make_fake(raise_exc=httpx.ReadTimeout("slow"))
    with pytest.raises(LLMError, match="timed out"):
        asyncio.run(_seat(_ctx(server)).decide(_req()))


def test_connect_error_message_names_host():
    server = make_fake(raise_exc=httpx.ConnectError("refused"))
    ctx = _ctx(server, base_url="http://user:pw@ai.local:8080/v1")
    with pytest.raises(LLMError) as ei:
        asyncio.run(_seat(ctx).decide(_req()))
    assert str(ei.value) == "connect failed: ai.local"


def test_ping():
    server = make_fake()
    seat = _seat(_ctx(server))
    asyncio.run(seat.client.ping())
    assert str(server.requests[0].url) == "http://fake.local/v1/models"
    bad = _seat(_ctx(make_fake(raise_exc=httpx.ConnectError("x"))))
    with pytest.raises(LLMError):
        asyncio.run(bad.client.ping())


def test_semaphore_serializes():
    server = make_fake(delay=0.02)
    seat = _seat(_ctx(server, concurrency=1))

    async def go(s):
        await asyncio.gather(s.decide(_req()), s.decide(_req()))

    asyncio.run(go(seat))
    assert len(server.bodies) == 2 and server.max_in_flight == 1
    server2 = make_fake(delay=0.02)
    asyncio.run(go(_seat(_ctx(server2, concurrency=2))))
    assert server2.max_in_flight == 2


def test_model_io_record_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("TIP_TEST_KEY", "sk-secret-123")
    server = make_fake(['{"ok":1}'])
    log = ModelIOLog(tmp_path / "model_io.jsonl")
    seat = _seat(_ctx(server, io_log=log, api_key_env="TIP_TEST_KEY"))
    asyncio.run(seat.decide(_req()))
    failing = _seat(_ctx(make_fake(status=500), io_log=log))
    with pytest.raises(LLMError):
        asyncio.run(failing.decide(_req()))
    log.close()
    assert server.requests[0].headers["authorization"] == "Bearer sk-secret-123"
    text = (tmp_path / "model_io.jsonl").read_text(encoding="utf-8")
    assert "sk-secret-123" not in text and "authorization" not in text.lower()
    ok, err = [json.loads(line) for line in text.splitlines()]
    assert ok["seat"] == "Red" and ok["purpose"] == "decision" and ok["prompt_id"] == 7
    assert ok["response"] == '{"ok":1}' and ok["error"] is None and ok["finish_reason"] == "stop"
    assert ok["params"]["model"] == "m1" and ok["params"]["json_mode"] is True
    assert err["error"] == "HTTP 500"


def test_runner_with_fake_openai_seat(tmp_path):
    reply = json.dumps({"action": {"type": "wait", "args": {"ticks": 1}}, "vote": "skip",
                        "speech": ""})
    server = make_fake([json.dumps({"name": f"Agent {c}", "backstory": "A traveler.", "secret": "A grudge."}) for c in COLORS],  # naming round
                       default=reply)
    cfg = make_config(3, rules={"max_ticks": 30}, endpoints={"local": dict(ENDPOINT)},
                      seats=[{"color": c, "adapter": "openai_compat", "endpoint": "local"}
                             for c in COLORS])
    ctx = SeatContext.build(cfg, None)
    ctx.transport = server.transport
    runner = MatchRunner(cfg, build_seats(cfg, ctx), MatchLog.create(tmp_path, cfg),
                         data_dir=DATA_DIR)
    asyncio.run(runner.run())
    decisions = [e for e in runner.log.events() if e.type == "decision"]
    assert decisions and all(e.payload["fallback"] is False for e in decisions)


@pytest.mark.parametrize("status, raises", [(401, True), (403, True), (500, True), (503, True),
                                            (404, False), (405, False), (200, False)])
def test_ping_status(status, raises):
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    seat = _seat(SeatContext(endpoints={"local": EndpointConfig(**ENDPOINT)},
                             pools={"local": asyncio.Semaphore(1)}, transport=transport))
    if raises:
        with pytest.raises(LLMError) as ei:
            asyncio.run(seat.client.ping())
        assert str(ei.value) == f"HTTP {status}"
    else:
        asyncio.run(seat.client.ping())


def test_reasoning_chars_logged_not_text(tmp_path):
    body = chat_body('{"a":1}')
    body["choices"][0]["message"]["reasoning_content"] = "thinking hard" * 10
    server = make_fake([body])
    log = ModelIOLog(tmp_path / "io.jsonl")
    seat = _seat(_ctx(server, io_log=log))
    asyncio.run(seat.decide(_req()))
    log.close()
    raw = (tmp_path / "io.jsonl").read_text(encoding="utf-8")
    rec = json.loads(raw)
    assert rec["reasoning_chars"] == 130 and "thinking hard" not in raw


def test_no_reasoning_key_when_absent(tmp_path):
    server = make_fake(['{"a":1}'])
    log = ModelIOLog(tmp_path / "io.jsonl")
    asyncio.run(_seat(_ctx(server, io_log=log)).decide(_req()))
    log.close()
    assert "reasoning_chars" not in json.loads((tmp_path / "io.jsonl").read_text(encoding="utf-8"))


def test_http_error_body_snippet_in_log_not_message(tmp_path, monkeypatch):
    monkeypatch.setenv("TIP_TEST_KEY", "sk-secret-123")

    async def handler(request):
        return httpx.Response(500, text="boom sk-secret-123 " + "x" * 1000)

    server = make_fake()
    server.transport = httpx.MockTransport(handler)
    log = ModelIOLog(tmp_path / "io.jsonl")
    seat = _seat(_ctx(server, io_log=log, api_key_env="TIP_TEST_KEY"))
    with pytest.raises(LLMError) as ei:
        asyncio.run(seat.decide(_req()))
    log.close()
    assert str(ei.value) == "HTTP 500"
    rec = json.loads((tmp_path / "io.jsonl").read_text(encoding="utf-8"))
    assert rec["error"] == "HTTP 500" and len(rec["error_body"]) <= 300
    assert rec["error_body"].startswith("boom ***") and "sk-secret" not in json.dumps(rec)
