import asyncio
import json

import pytest

from tests.agents.fake_openai import make_fake
from tests.helpers import call, make_config
from tests.runner.helpers import play_random_match
from tip.agents.decision import DecisionResponse
from tip.agents.llm import ChatClient, ModelIOLog
from tip.agents.memory import ChatSummarizer, summary_event
from tip.agents.prompt.render import render_event
from tip.core.config import EndpointConfig
from tip.core.events import Event, Phase, can_see
from tip.core.registry import MEMORIES, load_plugins
from tip.core.state import GameState, apply
from tip.perception.observe import Observation, ObservedEvent, SelfView, build_observation
from tip.runner.preflight import validate_config


def obs_of(events, agent="Blue", tick=1):
    me = SelfView(id=agent, role="crew", alive=True, room="Lab")
    return Observation(agent_id=agent, tick=tick, phase=Phase.FREE_ROAM, briefing="",
                       self_view=me, events=events)


def ev(seq, text, phase=Phase.FREE_ROAM):
    return ObservedEvent(seq=seq, tick=seq, phase=phase, type="custom_note", actor="Red",
                         payload={"text": text})


class FakeSummarizer:
    def __init__(self, name="neutral", out="SUM", exc=None):
        self.name, self.out, self.exc, self.inputs = name, out, exc, []

    async def summarize(self, text):
        self.inputs.append(text)
        if self.exc:
            raise self.exc
        return self.out


def run(coro):
    return asyncio.run(coro)


def mem(budget):
    load_plugins()
    return MEMORIES.get("full_then_summarize")("Blue", budget)


def test_under_budget_no_compact():
    m = mem(1000)
    m.observe(obs_of([ev(1, "a")]))
    s = FakeSummarizer()
    assert run(m.compact(s)) is None and s.inputs == []


def test_observe_kinds_and_decisions():
    m = mem(1000)
    m.observe(obs_of([ev(1, "a"), ev(2, "b", Phase.MEETING), ev(3, "c", Phase.VOTING)]))
    assert [e.kind for e in m.entries] == ["obs", "meeting", "meeting"]
    m.record_decision("free_roam", DecisionResponse(action=call("move", to="Lab"), plan="scan"),
                      False)
    m.record_decision("speak", DecisionResponse(speech="hi"), False)
    m.record_decision("vote", DecisionResponse(vote=None), False)
    m.record_decision("free_roam", DecisionResponse(), True)
    assert [e.text for e in m.entries[3:]] == [
        "You chose: move to=Lab (plan: scan)", "You said: hi", "You voted: skip",
        "(no valid answer; you waited)"]
    assert all(e.kind == "self" for e in m.entries[3:])


def test_fallback_line_per_kind():
    m = mem(1000)
    for kind in ("free_roam", "speak", "reply", "hand", "vote"):
        m.record_decision(kind, DecisionResponse(), True)
    assert [e.text for e in m.entries] == [
        "(no valid answer; you waited)", "(no valid answer; you stayed silent)",
        "(no valid answer; you stayed silent)", "(no valid answer; you stayed silent)",
        "(no valid answer; you skipped the vote)"]


def test_compact_neutral_shrinks():
    m = mem(200)
    m.observe(obs_of([ev(i, f"note number {i} " + "x" * 30) for i in range(1, 101)]))
    before = [e.text for e in m.entries]
    assert m.tokens() > 200
    s = FakeSummarizer()
    res = run(m.compact(s))
    assert res.method == "neutral" and res.error is None and res.text == "SUM"
    assert m.tokens() <= 200 and m.entries[0].kind == "summary"
    assert s.inputs == [res.input] and res.entries == len(res.input.split("\n"))
    assert res.input.split("\n") == before[:res.entries]  # the oldest, in order
    assert res.first_tick == 1 and res.last_tick == res.entries


def test_summarizer_input_only_own_observations():
    _, runner = play_random_match(seed=1)
    events = runner.log.events()
    obs = build_observation(runner.state, events, "Blue")
    assert obs.events and any(not can_see(e, "Blue") for e in events)  # something to hide
    allowed = set()
    for e in events:
        if can_see(e, "Blue"):
            oe = ObservedEvent(seq=e.seq, tick=e.tick, phase=e.phase, type=e.type, actor=e.actor,
                               payload=dict(e.payload))
            allowed.update(render_event(oe, "Blue").split("\n"))
    m = mem(50)
    m.observe(obs)
    m.record_decision("speak", DecisionResponse(speech="my own words"), False)
    m.record_decision("vote", DecisionResponse(vote="Red"), False)
    own = {"You said: my own words", "You voted: Red"}
    res = run(m.compact(FakeSummarizer()))
    assert res is not None and res.input
    for text in res.input.split("\n"):
        assert text in allowed or text in own, text


def test_meeting_kept_until_forced():
    m = mem(100)  # target 60 tokens, about 240 chars
    m.observe(obs_of([ev(i, "o" * 20) for i in range(1, 21)]
                     + [ev(30 + i, "m" * 20, Phase.MEETING) for i in range(2)]))
    res = run(m.compact(FakeSummarizer()))
    assert "m" * 20 not in res.input
    assert sum(e.kind == "meeting" for e in m.entries) == 2
    m2 = mem(100)  # one obs entry cannot cover the shortfall
    m2.observe(obs_of([ev(1, "o" * 20)] + [ev(10 + i, "m" * 20, Phase.MEETING)
                                           for i in range(40)]))
    res2 = run(m2.compact(FakeSummarizer()))
    assert "o" * 20 in res2.input and "m" * 20 in res2.input
    assert m2.tokens() <= 100


def test_truncate_when_no_summarizer():
    m = mem(50)
    m.observe(obs_of([ev(i, "z" * 20) for i in range(1, 30)]))
    res = run(m.compact(None))
    assert res.method == "truncate" and res.error
    assert res.text == f"({res.entries} older notes dropped)" and m.tokens() <= 50


def test_truncate_when_summarizer_raises():
    m = mem(50)
    m.observe(obs_of([ev(i, "z" * 20) for i in range(1, 30)]))
    res = run(m.compact(FakeSummarizer(exc=RuntimeError("boom"))))
    assert res.method == "truncate" and res.error == "boom"
    assert m.entries[0].kind == "summary" and m.tokens() <= 50


def test_summary_event_world_only():
    m = mem(50)
    m.observe(obs_of([ev(i, "z" * 20) for i in range(1, 30)]))
    res = run(m.compact(None))
    e = summary_event(res, 9, Phase.FREE_ROAM)
    assert e.type == "memory_summary" and e.actor == "Blue"
    assert e.visible_to == () and e.public is False and e.payload == res.model_dump()
    state = GameState()
    assert apply(state, Event(seq=1, **e.model_dump())) == state  # registered no-op


def test_chat_summarizer_calls_and_logs(tmp_path):
    fake = make_fake(["<think>x</think>They met in Lab."])
    ep = EndpointConfig(base_url="http://fake.local/v1", model="m1", json_mode=True)
    client = ChatClient(ep, asyncio.Semaphore(1), fake.transport)
    log = ModelIOLog(tmp_path / "model_io.jsonl")
    s = ChatSummarizer(client, "neutral", log, "Blue", system="SYSTEM TEXT")
    assert run(s.summarize("line1\nline2")) == "They met in Lab."
    log.close()
    body = fake.bodies[0]
    assert body["temperature"] == 0.0 and "response_format" not in body
    assert body["messages"][0]["content"] == "SYSTEM TEXT"
    assert body["messages"][1]["content"] == "line1\nline2"
    rec = json.loads((tmp_path / "model_io.jsonl").read_text(encoding="utf-8"))
    assert rec["purpose"] == "summary" and rec["seat"] == "Blue" and rec["error"] is None


def test_chat_summarizer_error_logged_and_falls_back(tmp_path):
    fake = make_fake(status=500)
    ep = EndpointConfig(base_url="http://fake.local/v1", model="m1")
    log = ModelIOLog(tmp_path / "io.jsonl")
    s = ChatSummarizer(ChatClient(ep, asyncio.Semaphore(1), fake.transport), "neutral", log,
                       "Blue", system="S")
    m = mem(50)
    m.observe(obs_of([ev(i, "z" * 20) for i in range(1, 30)]))
    res = run(m.compact(s))
    log.close()
    assert res.method == "truncate" and "500" in res.error
    rec = json.loads((tmp_path / "io.jsonl").read_text(encoding="utf-8"))
    assert rec["error"]


def test_chat_json_mode_override():
    fake = make_fake()
    ep = EndpointConfig(base_url="http://fake.local/v1", model="m1", json_mode=True)
    c = ChatClient(ep, asyncio.Semaphore(1), fake.transport)
    run(c.chat("s", "u", temperature=0.0))
    run(c.chat("s", "u", temperature=0.0, json_mode=False))
    assert "response_format" in fake.bodies[0] and "response_format" not in fake.bodies[1]


def test_preflight_memory_checks():
    with pytest.raises(ValueError, match="memory strategy 'nope'"):
        validate_config(make_config(1, memory={"strategy": "nope"}))
    others = ["Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"]
    seats = [{"color": "Red", "adapter": "openai_compat", "endpoint": "local"}] + [
        {"color": c, "adapter": "random"} for c in others]
    ep = {"local": {"base_url": "http://fake.local/v1", "model": "m"}}
    ok = validate_config(make_config(1, seats=seats, endpoints=ep))
    assert not [w for w in ok if "summarizer" in w]
    warns = validate_config(make_config(1, seats=seats, endpoints=ep,
                                        memory={"summarizer": "ghost"}))
    assert any("memory.summarizer 'ghost'" in w for w in warns)
    assert validate_config(make_config(1, memory={"summarizer": "ghost"})) == []  # bots only


def test_preflight_uses_wants_prompt_not_adapter_names(monkeypatch):
    from tip.core.registry import SEATS

    class StubAI:
        wants_prompt = True

    load_plugins()
    monkeypatch.setitem(SEATS._items, "stub_ai", StubAI)
    others = ["Blue", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"]
    seats = [{"color": "Red", "adapter": "stub_ai"}] + [
        {"color": c, "adapter": "scripted"} for c in others]
    warns = validate_config(make_config(1, seats=seats, memory={"summarizer": "ghost"}))
    assert any("memory.summarizer 'ghost'" in w for w in warns)
    bots = [{"color": c, "adapter": "scripted"} for c in ["Red"] + others]
    assert validate_config(make_config(1, seats=bots, memory={"summarizer": "ghost"})) == []


def test_old_summary_not_counted_as_note():
    m = mem(20)
    m.observe(obs_of([ev(i, "z" * 20) for i in range(1, 4)]))
    first = run(m.compact(None))
    assert first.entries == 3
    m.observe(obs_of([ev(i, "y" * 20) for i in range(10, 13)]))
    second = run(m.compact(None))
    assert second.entries == 3 and second.text == "(3 older notes dropped)"


def test_oversized_summary_is_cut_to_budget():
    m = mem(10)
    m.observe(obs_of([ev(i, "z" * 20) for i in range(1, 30)]))
    res = run(m.compact(FakeSummarizer(out="long reply " * 50)))
    assert res.method == "neutral" and m.tokens() <= 10
    assert run(m.compact(FakeSummarizer())) is None  # stays under budget


def test_json_mode_true_overrides_endpoint_off():
    fake = make_fake()
    ep = EndpointConfig(base_url="http://fake.local/v1", model="m1", json_mode=False)
    run(ChatClient(ep, asyncio.Semaphore(1), fake.transport).chat(
        "s", "u", temperature=0.0, json_mode=True))
    assert fake.bodies[0]["response_format"] == {"type": "json_object"}


def test_preflight_summarizer_capability_warnings(monkeypatch):
    from tip.core.registry import SEATS

    class StubAI:  # takes prompts, has no chat client
        wants_prompt = True

    load_plugins()
    monkeypatch.setitem(SEATS._items, "stub_ai", StubAI)
    others = ["Green", "Yellow", "Orange", "Purple", "Cyan", "White"]
    seats = [{"color": "Red", "adapter": "openai_compat", "endpoint": "local"},
             {"color": "Blue", "adapter": "stub_ai"}] + [
        {"color": c, "adapter": "random"} for c in others]
    ep = {"local": {"base_url": "http://fake.local/v1", "model": "m"},
          "bare": {"adapter": "cli_subprocess", "command": ["x"]}}
    warns = validate_config(make_config(1, seats=seats, endpoints=ep,
                                        memory={"summarizer": "self"}))
    assert [w for w in warns if "summarizer" in w] == [
        "memory.summarizer 'self': seats Blue have no chat client; their old notes will be "
        "truncated instead of summarized"]
    warns = validate_config(make_config(1, seats=seats, endpoints=ep,
                                        memory={"summarizer": "bare"}))
    assert any("memory.summarizer 'bare': endpoint has no base_url/model" in w for w in warns)


def test_self_lines_show_names():
    from tip.agents.prompt.render import EventRenderer
    r = EventRenderer({}, names={"Red": "Vex"})
    r.player_format = "${name} (${color})"
    mem = MEMORIES.get("full_then_summarize")("Blue", 10000, r)
    mem.record_decision("vote", DecisionResponse(vote="Red"), False)
    mem.record_decision("free_roam", DecisionResponse(action=call("say", to="Red", text="hi")),
                        False)
    text = mem.text()
    assert "You voted: Vex (Red)" in text and "to=Vex (Red)" in text and "text=hi" in text


def test_character_and_introduction_events_not_remembered():
    m = mem(1000)
    events = [ObservedEvent(seq=1, tick=0, phase=Phase.FREE_ROAM, type="character_created",
                            actor="Blue", payload={"agent": "Blue", "backstory": "x"}),
              ObservedEvent(seq=2, tick=0, phase=Phase.FREE_ROAM, type="introduction",
                            actor="Red", payload={"who": "Red", "text": "hi"})]
    m.observe(obs_of(events))
    assert m.entries == []


def test_record_decision_introduce_stores_nothing():
    m = mem(1000)
    assert m.record_decision("introduce", DecisionResponse(speech="hi"), False) is None
    assert m.record_decision("introduce", DecisionResponse(), True) is None
    assert m.entries == []
