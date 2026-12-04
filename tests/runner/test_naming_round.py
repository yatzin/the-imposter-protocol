"""The naming round: after setup, each agent names itself (seat order, one at a time)."""
import asyncio
import json
import re

import pytest

from tests.helpers import COLORS, DATA_DIR, make_config
from tests.runner.helpers import random_runner
from tip.agents.prompt import prompt_store
from tip.agents.prompt.template import strip_comments
from tip.agents.seats import RandomSeat, ScriptedSeat
from tip.core.log import MatchLog
from tip.core.registry import ROLES
from tip.runner.controller import RunController
from tip.runner.match import MatchRunner, build_seats

NAMES = {"Red": "Vex", "Green": "Tamsin", "Yellow": "Oro", "Orange": "Pell", "Purple": "Ivo",
         "Cyan": "Juno", "White": "Lark"}


def _answer(color: str):
    def answer(req):
        if req.kind == "name":
            return {"reasoning": "fits me", "name": "vex" if color == "Blue" else NAMES[color],
                    "backstory": f"{color} grew up far away.", "secret": f"{color} has a grudge."}
        if req.kind == "free_roam":
            return {"action": {"type": "wait", "args": {"ticks": 1}}}
        return {"vote": "skip"} if req.kind == "vote" else {"speech": "hi"}
    return answer


def _scripted_runner(tmp_path, controller=None, **rules) -> MatchRunner:
    cfg = make_config(5, rules={"max_ticks": 1, **rules},
                      seats=[{"color": c, "adapter": "scripted"} for c in COLORS])
    seats = {c: ScriptedSeat(_answer(c), wants_prompt=True) for c in COLORS}
    return MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), controller,
                       data_dir=DATA_DIR, summarizers={})


def _prompts(runner) -> list[dict]:
    text = (runner.log.path / "prompts.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


@pytest.fixture(scope="module")
def named(tmp_path_factory):
    runner = _scripted_runner(tmp_path_factory.mktemp("naming"))
    asyncio.run(runner.run())
    return runner


def test_naming_round_order_and_taken_names(named):
    naming = [p for p in _prompts(named) if p["kind"] == "name"]
    assert [p["agent"] for p in naming] == ["Red", "Blue", "Blue", *COLORS[2:]]
    assert [p["id"] for p in naming] == list(range(1, len(naming) + 1))
    assert "Vex" in naming[1]["user"]  # Blue sees the name Red took
    assert naming[2]["attempt"] == 2 and "taken" in naming[2]["user"]
    events = named.log.events()
    named_events = [e for e in events if e.type == "agent_named"]
    assert [e.payload["agent"] for e in named_events] == COLORS
    blue = named_events[1].payload
    assert blue == {"agent": "Blue", "name": "Blue", "fallback": True}
    blue_decision = next(e for e in events if e.type == "decision" and e.actor == "Blue")
    assert blue_decision.payload["fallback"] and "taken" in blue_decision.payload["error"]
    assert named.state.names == {**{c: NAMES.get(c) for c in COLORS}, "Blue": "Blue"}
    # naming comes before the first free-roam tick, at tick 0
    first_roam = next(i for i, e in enumerate(events)
                      if e.type == "decision" and e.payload["kind"] == "free_roam")
    assert max(i for i, e in enumerate(events) if e.type == "agent_named") < first_roam
    assert all(e.tick == 0 for e in named_events)


def test_names_in_prompts(named):
    roam = next(p for p in _prompts(named) if p["kind"] == "free_roam" and p["agent"] == "Blue")
    assert "Vex (Red)" in roam["user"]
    spawned = next(line for line in roam["user"].splitlines() if "Everyone starts" in line)
    assert "Vex" in spawned and "Red" not in spawned
    green = next(p for p in _prompts(named) if p["kind"] == "free_roam" and p["agent"] == "Green")
    assert "Tamsin" in green["system"]  # its own public name


def test_naming_checkpoints(tmp_path):
    kinds = []

    class Recorder(RunController):
        async def checkpoint(self, kind):
            kinds.append(kind)
            await super().checkpoint(kind)

    asyncio.run(_scripted_runner(tmp_path, Recorder()).run())
    assert kinds[:8] == ["naming"] * 8 and kinds[8:16] == ["introduction"] * 8
    assert kinds[16] == "tick"


def test_self_naming_off(tmp_path):
    runner = random_runner(3, tmp_path, rules={"self_naming": False, "max_ticks": 5})
    asyncio.run(runner.run())
    events = runner.log.events()
    assert not [e for e in events if e.type == "agent_named"]
    assert not [e for e in events if e.type == "decision" and e.payload["kind"] == "name"]
    assert runner.state.names == {}


def test_random_seats_name_themselves(tmp_path):
    runner = random_runner(3, tmp_path, rules={"max_ticks": 2})
    asyncio.run(runner.run())
    names = [e.payload for e in runner.log.events() if e.type == "agent_named"]
    assert len(names) == 8 and not any(n["fallback"] for n in names)
    assert len({n["name"].casefold() for n in names}) == 8


def test_no_name_event_leaks_role(tmp_path):
    role_words = ROLES.names()
    for seed in range(50):
        cfg = make_config(seed, rules={"max_ticks": 1},
                          seats=[{"color": c, "adapter": "random"} for c in COLORS])
        seats = build_seats(cfg)
        for seat in seats.values():
            assert isinstance(seat, RandomSeat)
            seat.wants_prompt = True
        runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path / str(seed), cfg),
                             data_dir=DATA_DIR, summarizers={})
        asyncio.run(runner.run())
        roles = {e.actor: e.payload["role"] for e in runner.log.events()
                 if e.type == "role_assigned"}
        for e in runner.log.events():
            if e.type == "agent_named":
                assert not any(re.search(rf"\b{w}\b", e.payload["name"], re.I)
                               for w in role_words)
        for p in _prompts(runner):
            if roles[p["agent"]] != "crew":
                continue  # impostors know their partners
            others = {roles[a] for a in roles if a != p["agent"]} - {"crew"}
            for role in others:
                assert not re.search(rf"\b{role}\b", p["user"], re.I), (seed, p["id"], role)


def test_naming_prompt_shared_prefix(named):
    naming = [p for p in _prompts(named) if p["kind"] == "name" and p["attempt"] == 1]
    secret = strip_comments(prompt_store(DATA_DIR).get("character_secret.md")).strip()
    roles = {e.actor: e.payload["role"] for e in _events(named, "role_assigned")}
    impostor = {c for c in COLORS if ROLES.get(roles[c])().team == "impostor"}
    prefix = {p["agent"]: p["system"].split("## You")[0] for p in naming}
    crew = {pre for a, pre in prefix.items() if a not in impostor}
    # the system text above "## You" is the same for every crew player; the impostor team is
    # also asked for a secret
    assert len(crew) == 1 and secret not in next(iter(crew))
    assert impostor and all(secret in pre for a, pre in prefix.items() if a in impostor)
    assert "Vex" in naming[1]["user"] and "Vex" not in naming[1]["system"]
    assert "skip" in naming[0]["system"] and "impostor" in naming[0]["system"]
    roam = next(p for p in _prompts(named) if p["kind"] == "free_roam" and p["agent"] == "Blue")
    assert "Also here: Vex (Red)" in roam["user"]


def _events(runner, type_):
    return [e for e in runner.log.events() if e.type == type_]


def _requests(tmp_path, **rules):
    runner = _scripted_runner(tmp_path, **rules)
    seen = []
    for color, seat in runner.seats.items():
        orig = seat.decide

        async def decide(req, orig=orig):
            seen.append(req)
            return await orig(req)
        seat.decide = decide
    asyncio.run(runner.run())
    return runner, seen


def test_characters_and_introductions(tmp_path):
    runner, seen = _requests(tmp_path)
    roles = {e.actor: e.payload["role"] for e in _events(runner, "role_assigned")}
    names = [r for r in seen if r.kind == "name" and not r.error]
    for r in names:
        team = ROLES.get(roles[r.agent_id])().team
        assert r.needs == (["backstory", "secret"] if team == "impostor" else ["backstory"])
    chars = _events(runner, "character_created")
    # Blue's name was taken twice: fallback, so no character
    assert [e.actor for e in chars] == [c for c in COLORS if c != "Blue"]
    for e in chars:
        assert e.visible_to == (e.actor,)
        team = ROLES.get(roles[e.actor])().team
        assert ("secret" in e.payload) == (team == "impostor")
    intro_reqs = [r for r in seen if r.kind == "introduce"]
    assert [r.agent_id for r in intro_reqs] == COLORS
    assert all(r.reason == "introductions" and r.needs == [] for r in intro_reqs)
    events = runner.log.events()
    intros = [i for i, e in enumerate(events) if e.type == "introduction"]
    assert [events[i].payload["who"] for i in intros] == COLORS
    first_roam = next(i for i, e in enumerate(events)
                      if e.type == "decision" and e.payload["kind"] == "free_roam")
    assert max(intros) < first_roam
    named_i = max(i for i, e in enumerate(events) if e.type == "agent_named")
    assert min(intros) > named_i


def test_backstories_off(tmp_path):
    runner, seen = _requests(tmp_path, backstories=False)
    assert all(r.needs == [] for r in seen)
    assert not _events(runner, "character_created")


def test_introductions_off(tmp_path):
    runner, seen = _requests(tmp_path, introductions=False)
    assert not [r for r in seen if r.kind == "introduce"]
    assert not _events(runner, "introduction")


def test_self_naming_off_still_introduces(tmp_path):
    runner, seen = _requests(tmp_path, self_naming=False)
    assert not [r for r in seen if r.kind == "name"]
    assert not _events(runner, "character_created")
    assert [r.agent_id for r in seen if r.kind == "introduce"] == COLORS


def test_bots_never_get_needs(tmp_path):
    runner = random_runner(3, tmp_path, rules={"max_ticks": 2})
    asyncio.run(runner.run())
    assert not _events(runner, "character_created")
    assert not _events(runner, "introduction")


def test_free_roam_prompt_carries_character_and_introductions(tmp_path):
    runner = _scripted_runner(tmp_path)
    asyncio.run(runner.run())
    prompts = _prompts(runner)
    names = [p for p in prompts if p["kind"] == "name"]
    assert all('"backstory"' in p["system"] for p in names)
    roam = next(p for p in prompts if p["kind"] == "free_roam" and p["agent"] == "Red")
    assert "## Your character" in roam["system"] and "Red grew up far away." in roam["system"]
    roles = {e.actor: e.payload["role"] for e in _events(runner, "role_assigned")}
    for color in COLORS:
        system = next(p for p in prompts
                      if p["kind"] == "free_roam" and p["agent"] == color)["system"]
        if ROLES.get(roles[color])().team == "impostor":
            assert f"Your secret, known only to you: {color} has a grudge." in system
        else:
            assert "known only to you" not in system
    section = roam["system"].split("## Introductions")[1]
    assert section.count("\n- ") == len(COLORS)
    assert "hi" in section


def test_seat_handed_to_a_bot_while_naming_is_not_asked_for_a_character(tmp_path):
    from tip.agents.seat_external import ExternalSeat
    from tip.core.config import SeatConfig

    async def go():
        runner = _scripted_runner(tmp_path)
        runner.seats["Red"] = ExternalSeat()
        task = asyncio.create_task(runner.run())
        pending = await runner.seats["Red"].wait_pending(5)
        assert pending is not None and pending.kind == "name" and pending.needs
        runner.replace_seat("Red", SeatConfig(color="Red", adapter="random"))
        await task
        return runner

    runner = asyncio.run(go())
    red = next(e for e in _events(runner, "agent_named") if e.payload["agent"] == "Red")
    assert red.payload["name"] != "Red" and not red.payload.get("fallback")
    assert "Red" not in [e.actor for e in _events(runner, "character_created")]


def test_name_without_a_backstory_twice_keeps_the_color(tmp_path):
    runner = _scripted_runner(tmp_path)
    seen = []

    def answer(req):
        if req.kind == "name":
            seen.append(req)
            return {"name": "Vex"}
        return _answer("Red")(req)

    runner.seats["Red"] = ScriptedSeat(answer, wants_prompt=True)
    asyncio.run(runner.run())
    assert len(seen) == 2 and seen[0].error is None and "backstory" in seen[1].error
    red = next(e for e in _events(runner, "agent_named") if e.payload["agent"] == "Red")
    assert red.payload == {"agent": "Red", "name": "Red", "fallback": True}
    assert "Red" not in [e.actor for e in _events(runner, "character_created")]
