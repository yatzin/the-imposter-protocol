"""MatchRunner with prompt-taking seats: prompts.jsonl, memory summaries, timeouts, salience."""
import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from tests.agents.fake_openai import make_fake
from tests.helpers import COLORS, DATA_DIR, make_config
from tip.agents.prompt.render import EventRenderer, load_event_templates
from tip.agents.seats import ScriptedSeat, SeatContext
from tip.core.config import load_match_config
from tip.core.log import MatchLog
from tip.perception.observe import ObservedEvent
from tip.core.events import can_see
from tip.runner.match import MatchRunner, build_seats

BOTS_CLASSIC_SHA = "c130af056c3e1f411e0cc6969af96fe31ba74312dd9614669b10435ac3962233"
SEED = 2  # a seed where Red wakes for a room change under the default salience
ENDPOINT = {"base_url": "http://fake.local/v1", "model": "m1"}
REPLY = json.dumps({"action": {"type": "wait", "args": {"ticks": 1}}, "vote": "skip",
                    "speech": ""})
SELF_PREFIXES = ("You chose: ", "You said: ", "You voted: ", "You raised your hand",
                 "(no valid answer; you ")


class FakeSummarizer:
    name = "neutral"

    def __init__(self):
        self.inputs = []

    async def summarize(self, text):
        self.inputs.append(text)
        return "SUM"


def _answer(req):
    if req.kind == "name":
        return {"name": f"Agent {req.agent_id}", "backstory": "A traveler.", "secret": "A grudge."}
    if req.kind == "free_roam":
        return {"action": {"type": "wait", "args": {"ticks": 1}}}
    return {"vote": "skip"} if req.kind == "vote" else {"speech": "hi"}


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _run(runner: MatchRunner) -> MatchRunner:
    asyncio.run(runner.run())
    return runner


@pytest.fixture(scope="module")
def openai_match(tmp_path_factory):
    server = make_fake([json.dumps({"name": f"Agent {c}", "backstory": "A traveler.", "secret": "A grudge."}) for c in COLORS],  # naming round
                       default=REPLY)
    cfg = make_config(3, rules={"max_ticks": 30}, endpoints={"local": dict(ENDPOINT)},
                      seats=[{"color": c, "adapter": "openai_compat", "endpoint": "local"}
                             for c in COLORS])
    ctx = SeatContext.build(cfg, None)
    ctx.transport = server.transport
    log = MatchLog.create(tmp_path_factory.mktemp("ai"), cfg)
    return _run(MatchRunner(cfg, build_seats(cfg, ctx), log, data_dir=DATA_DIR, seat_ctx=ctx))


def _mixed_runner(tmp_path, red: ScriptedSeat, **cfg_overrides) -> MatchRunner:
    cfg = make_config(5, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      **cfg_overrides)
    seats = build_seats(cfg)
    seats["Red"] = red
    return MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR,
                       summarizers={"Red": FakeSummarizer()})


def test_fake_openai_full_match(openai_match):
    runner = openai_match
    decisions = [e for e in runner.log.events() if e.type == "decision"]
    assert decisions and all(e.payload["fallback"] is False for e in decisions)
    prompts = _read_jsonl(runner.log.path / "prompts.jsonl")
    assert len(prompts) == len(decisions)
    assert [p["id"] for p in prompts] == list(range(1, len(prompts) + 1))
    by_id = {p["id"]: p for p in prompts}
    for e in decisions:
        line = by_id[e.payload["prompt_id"]]
        assert line["agent"] == e.payload["agent"] and line["kind"] == e.payload["kind"]
        assert set(line) == {"id", "agent", "tick", "kind", "attempt", "system", "user"}
    texts = json.loads((runner.log.path / "prompt_texts.json").read_text(encoding="utf-8"))
    assert "system.md" in texts and "event_text.yaml" in texts
    people = json.loads((runner.log.path / "personalities.json").read_text(encoding="utf-8"))
    assert set(people) == set(COLORS)
    assert set(people["Red"]) == {"traits", "budget_multiplier", "hand_raise_limit",
                                  "vote_evidence_threshold", "temperature_offset", "salience"}
    rules = runner.cfg.rules  # unset seat knobs show the rules' effective values
    assert people["Red"]["salience"] == rules.salience
    assert people["Red"]["hand_raise_limit"] == rules.hand_raise_limit


def _remembered(user: str) -> list[str]:
    lines = user.splitlines()
    if "## What you remember" not in lines:
        return []
    out = []
    for line in lines[lines.index("## What you remember") + 1:]:
        if line.startswith("## "):
            break
        if line.strip():
            out.append(line)
    return out


def test_prompt_matches_observation(openai_match):
    runner = openai_match
    texts = json.loads((runner.log.path / "prompt_texts.json").read_text(encoding="utf-8"))
    templates = load_event_templates(texts["event_text.yaml"])
    events = runner.log.events()
    # a line is rendered when its agent observes it, with the public names known by then
    names: dict[str, str] = {}
    renderers = [EventRenderer(templates)]
    for e in events:
        if e.type == "agent_named":
            names[e.payload["agent"]] = e.payload["name"]
            renderers.append(EventRenderer(templates, names=names))
    for renderer in renderers:  # memory lines say roughly when, anchored on the meetings
        renderer.rough_time = True
        for e in events:
            renderer.note(e.type, e.tick)
    allowed: dict[str, set[str]] = {}
    for agent in COLORS:
        seen = allowed.setdefault(agent, set())
        for e in events:
            if can_see(e, agent):
                oe = ObservedEvent(seq=e.seq, tick=e.tick, phase=e.phase, type=e.type,
                                   actor=e.actor, payload=dict(e.payload))
                for renderer in renderers:
                    seen.update(renderer.render(oe, agent).split("\n"))
    checked = 0
    for p in _read_jsonl(runner.log.path / "prompts.jsonl"):
        for line in _remembered(p["user"]):
            checked += 1
            assert line in allowed[p["agent"]] or line.startswith(SELF_PREFIXES), line
    assert checked > 0


def test_timeout_falls_back(tmp_path):
    calls = []

    async def slow(req):  # the first decision's two attempts hang; later ones answer
        calls.append(req.kind)
        if len(calls) <= 2:
            await asyncio.sleep(5)
        return _answer(req)

    red = ScriptedSeat(slow, wants_prompt=True, timeout_s=0.2)
    runner = _run(_mixed_runner(tmp_path, red, rules={"max_ticks": 3}))
    red_decisions = [e for e in runner.log.events()
                     if e.type == "decision" and e.payload["agent"] == "Red"]
    assert red_decisions
    first = red_decisions[0].payload
    assert first["retries"] == 1 and first["fallback"] is True
    assert "timed out after 0.2s" in first["error"]
    assert runner.state.outcome is not None
    assert any(e.payload["fallback"] is False for e in red_decisions[1:])  # match went on
    prompts = _read_jsonl(runner.log.path / "prompts.jsonl")
    assert [p["attempt"] for p in prompts[:2]] == [1, 2]
    assert first["prompt_id"] == prompts[1]["id"]  # the retry's prompt


def test_summary_logged_before_decision(tmp_path):
    red = ScriptedSeat(_answer, wants_prompt=True)
    runner = _run(_mixed_runner(tmp_path, red, rules={"max_ticks": 12},
                                memory={"budget_tokens": 50}))
    events = runner.log.events()
    summaries = [e for e in events if e.type == "memory_summary"]
    assert summaries
    red_decisions = [e.seq for e in events
                     if e.type == "decision" and e.payload["agent"] == "Red"]
    for s in summaries:
        assert s.actor == "Red" and s.visible_to == () and s.public is False
        assert s.payload["method"] == "neutral" and s.payload["text"] == "SUM"
        nxt = min(seq for seq in red_decisions if seq > s.seq)
        assert nxt == s.seq + 1  # logged right before the decision it belongs to
    assert runner.summarizers["Red"].inputs


def _free_roam_reasons(tmp_path, seats) -> set[tuple[str, str]]:
    cfg = make_config(SEED, seats=seats, rules={"max_ticks": 40, "self_naming": False})
    runner = _run(MatchRunner(cfg, build_seats(cfg), MatchLog.create(tmp_path, cfg),
                              data_dir=DATA_DIR))
    return {(e.payload["agent"], e.payload["reason"]) for e in runner.log.events()
            if e.type == "decision" and e.payload["kind"] == "free_roam"}


def test_per_seat_salience_used(tmp_path):
    seats = [{"color": c, "adapter": "random"} for c in COLORS]
    control = _free_roam_reasons(tmp_path / "control", seats)
    assert ("Red", "room_change_observed") in control  # default salience, same seed
    seats[0]["salience"] = ["no_intent"]
    reasons = _free_roam_reasons(tmp_path / "own", seats)
    assert any(r == "room_change_observed" for a, r in reasons if a != "Red")
    assert {r for a, r in reasons if a == "Red"} == {"no_intent"}


def test_meeting_timeout_retries_then_falls_back(tmp_path):
    calls = []

    async def slow_in_meeting(req):  # the first meeting decision's two attempts hang
        if req.kind != "free_roam":
            calls.append(req.kind)
            if len(calls) <= 2:
                await asyncio.sleep(5)
        return _answer(req)

    red = ScriptedSeat(slow_in_meeting, wants_prompt=True, timeout_s=0.2)
    runner = _run(_mixed_runner(tmp_path, red, rules={"max_ticks": 3}))
    meeting = [e.payload for e in runner.log.events() if e.type == "decision"
               and e.payload["agent"] == "Red" and e.payload["kind"] != "free_roam"]
    assert meeting, "no meeting turn for Red"
    first = meeting[0]
    assert first["retries"] == 1 and first["fallback"] is True
    assert "timed out after 0.2s" in first["error"]
    prompts = {p["id"]: p for p in _read_jsonl(runner.log.path / "prompts.jsonl")}
    retry = prompts[first["prompt_id"]]
    assert retry["attempt"] == 2 and retry["kind"] == first["kind"]
    assert prompts[retry["id"] - 1]["attempt"] == 1  # its first attempt, just before


def test_retry_ids_follow_all_first_attempts(tmp_path):
    def flaky():
        seen = []

        def answer(req):
            seen.append(req.kind)
            return "not json" if len(seen) == 1 else _answer(req)
        return answer

    cfg = make_config(5, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      rules={"max_ticks": 2, "self_naming": False,
                             "introductions": False})  # one free-roam tick
    seats = build_seats(cfg)
    seats["Red"] = ScriptedSeat(flaky(), wants_prompt=True)
    seats["Blue"] = ScriptedSeat(flaky(), wants_prompt=True)
    runner = _run(MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR))
    prompts = _read_jsonl(runner.log.path / "prompts.jsonl")[:4]
    assert [p["id"] for p in prompts] == [1, 2, 3, 4]
    assert [p["attempt"] for p in prompts] == [1, 1, 2, 2]
    assert [p["agent"] for p in prompts[2:]] == [p["agent"] for p in prompts[:2]]
    assert {p["agent"] for p in prompts} == {"Red", "Blue"}
    decisions = [e.payload for e in runner.log.events() if e.type == "decision"
                 and e.payload["agent"] in ("Red", "Blue")][:2]
    assert [d["prompt_id"] for d in decisions] == [3, 4]  # logged in tick order too


def test_timeout_error_without_limit_is_generic(tmp_path):
    def boom(req):
        raise TimeoutError("socket")

    red = ScriptedSeat(boom, wants_prompt=True)  # timeout_s None
    runner = _run(_mixed_runner(tmp_path, red, rules={"max_ticks": 1}))
    first = next(e.payload for e in runner.log.events()
                 if e.type == "decision" and e.payload["agent"] == "Red")
    assert first["error"] == "seat error: TimeoutError: socket"


def _summarizer_runner(tmp_path, summarizer: str, red_client=None):
    eps = {"local": dict(ENDPOINT), "bare": {"adapter": "cli_subprocess", "command": ["x"]}}
    cfg = make_config(1, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      endpoints=eps, memory={"summarizer": summarizer})
    ctx = SeatContext.build(cfg, None)
    seats = build_seats(cfg)
    for color in ("Red", "Blue"):
        seats[color] = ScriptedSeat(_answer, wants_prompt=True)
    if red_client is not None:
        seats["Red"].has_chat_client = True
        seats["Red"].client = red_client
    return MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR,
                       seat_ctx=ctx), ctx


def test_build_summarizers(tmp_path):
    runner, ctx = _summarizer_runner(tmp_path / "a", "local")
    assert set(runner.summarizers) == {"Red", "Blue"}
    red = runner.summarizers["Red"]
    assert red.name == "neutral" and red.client.sem is ctx.pools["local"]
    assert red.client is runner.summarizers["Blue"].client
    assert red.system and "<!--" not in red.system

    marker = object()
    runner, _ = _summarizer_runner(tmp_path / "b", "self", red_client=marker)
    assert set(runner.summarizers) == {"Red"}  # Blue has no chat client: truncate
    assert runner.summarizers["Red"].name == "self"
    assert runner.summarizers["Red"].client is marker

    runner, _ = _summarizer_runner(tmp_path / "c", "bare")  # no base_url/model
    assert runner.summarizers == {}


def test_bots_byte_identical(tmp_path):
    cfg = load_match_config(DATA_DIR / "matches" / "bots-classic.yaml", data_dir=DATA_DIR)
    runner = _run(MatchRunner(cfg, build_seats(cfg), MatchLog.create(tmp_path, cfg),
                              data_dir=DATA_DIR))
    data = (runner.log.path / "events.jsonl").read_bytes()
    assert hashlib.sha256(data).hexdigest() == BOTS_CLASSIC_SHA
    assert sorted(p.name for p in runner.log.path.iterdir()) == ["config.yaml", "events.jsonl"]
    assert not any("prompt_id" in e.payload for e in runner.log.events() if e.type == "decision")


def test_seat_error_retry_prompt_is_neutral(tmp_path):
    calls = []

    def flaky(req):  # first call fails like a dead host; later ones answer
        calls.append(req.kind)
        if len(calls) == 1:
            raise RuntimeError("LLMError: connect failed: models.example")
        return _answer(req)

    red = ScriptedSeat(flaky, wants_prompt=True)
    runner = _run(_mixed_runner(tmp_path, red, rules={"max_ticks": 2}))
    first = next(e.payload for e in runner.log.events()
                 if e.type == "decision" and e.payload["agent"] == "Red")
    assert first["retries"] == 1 and first["fallback"] is False
    prompts = _read_jsonl(runner.log.path / "prompts.jsonl")
    retry = prompts[1]
    assert retry["attempt"] == 2
    assert "Your previous answer did not arrive. Answer again." in retry["user"]
    for bad in ("models.example", "LLMError", "seat error", "connect failed", "scripted"):
        assert bad not in retry["user"] and bad not in retry["system"]


def test_parse_error_retry_keeps_error_text(tmp_path):
    calls = []

    def bad_then_good(req):
        calls.append(req.kind)
        return "not json" if len(calls) == 1 else _answer(req)

    runner = _run(_mixed_runner(tmp_path, ScriptedSeat(bad_then_good, wants_prompt=True),
                                rules={"max_ticks": 2}))
    retry = _read_jsonl(runner.log.path / "prompts.jsonl")[1]
    assert "Your previous answer was rejected:" in retry["user"]


def test_slow_summarizer_times_out_then_truncates(tmp_path):
    from types import SimpleNamespace

    class Slow:
        name = "neutral"
        client = SimpleNamespace(endpoint=SimpleNamespace(timeout_s=0.1))

        async def summarize(self, text):
            await asyncio.sleep(5)
            return "never"

    cfg = make_config(5, seats=[{"color": c, "adapter": "random"} for c in COLORS],
                      rules={"max_ticks": 12}, memory={"budget_tokens": 50})
    seats = build_seats(cfg)
    seats["Red"] = ScriptedSeat(_answer, wants_prompt=True)
    runner = _run(MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR,
                              summarizers={"Red": Slow()}))
    sums = [e.payload for e in runner.log.events() if e.type == "memory_summary"]
    assert sums and all(p["method"] == "truncate" and p["error"] for p in sums)
    assert runner.state.outcome is not None


class _SessionSeat(ScriptedSeat):
    wants_session = True


def test_session_seat_logs_session_texts(tmp_path):
    seen = []

    def answer(req):
        seen.append(req)
        return _answer(req)

    runner = _run(_mixed_runner(tmp_path, _SessionSeat(answer, wants_prompt=True),
                                rules={"max_ticks": 4}))
    red = [r for r in seen if r.prompt is not None]
    assert red and all(r.prompt.session is not None for r in red)
    assert any("## Since your last turn" in r.prompt.session.turn for r in red)
    assert any("Everyone starts in" in r.prompt.session.start + r.prompt.session.turn
               for r in red)
    lines = [p for p in _read_jsonl(runner.log.path / "prompts.jsonl") if p["agent"] == "Red"]
    assert lines and all(set(p["session"]) == {"system", "start", "turn"} for p in lines)


def test_session_seat_is_told_about_its_fallback_once(tmp_path):
    bad = []
    seen = []

    def answer(req):
        seen.append(req)
        if req.kind not in ("name", "introduce") and len(bad) < 2:
            bad.append(req.kind)
            return "not json"
        return _answer(req)

    _run(_mixed_runner(tmp_path, _SessionSeat(answer, wants_prompt=True),
                       rules={"max_ticks": 6}))
    turns = [r.prompt.session.turn for r in seen if r.prompt is not None]
    told = [i for i, t in enumerate(turns) if "(no valid answer" in t]
    assert len(told) == 1 and told[0] > 0
    assert turns[told[0]].split("## Since your last turn")[1].lstrip().startswith("(no valid")


def test_plain_prompted_seat_has_no_session_key(tmp_path):
    runner = _run(_mixed_runner(tmp_path, ScriptedSeat(_answer, wants_prompt=True),
                                rules={"max_ticks": 2}))
    lines = _read_jsonl(runner.log.path / "prompts.jsonl")
    assert lines and all("session" not in p for p in lines)
