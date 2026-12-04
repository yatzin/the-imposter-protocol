"""Character keywords: the shipped word lists, the seeded draw, and the naming round."""
import asyncio
from collections import Counter

import pytest
import yaml
from pydantic import ValidationError

from tests.helpers import COLORS, DATA_DIR, make_config
from tests.runner.test_naming_round import _events, _requests, _scripted_runner
from tip.agents.prompt import prompt_store
from tip.core.config import RulesConfig
from tip.core.log import MatchLog
from tip.core.rng import Rng
from tip.core.state import GameState
from tip.runner.match import MatchRunner
from tip.runner.words import MAIN_CATEGORIES, draw_character_words

MINIMUMS = {"temperament": 120, "wants": 100, "fears": 100, "quirks": 120, "hobbies": 100,
            "origins": 100, "curveballs": 60}


def _lists() -> dict[str, list[str]]:
    data = yaml.safe_load((DATA_DIR / "prompts/defaults/character_words.yaml").read_text(
        encoding="utf-8"))
    return {k: v for k, v in data.items() if k != "labels"}


def test_shipped_words_counts_and_no_duplicates():
    lists = _lists()
    for category, minimum in MINIMUMS.items():
        assert len(lists[category]) >= minimum, category
    every = [w for words in lists.values() for w in words]
    assert all(isinstance(w, str) and w.strip() == w and w for w in every)
    assert [w for w, n in Counter(w.lower() for w in every).items() if n > 1] == []
    labels = yaml.safe_load((DATA_DIR / "prompts/defaults/character_words.yaml").read_text(
        encoding="utf-8"))["labels"]
    assert set(labels) == set(MINIMUMS) and all(labels.values())


def test_words_file_is_a_prompt_text():
    store = prompt_store(DATA_DIR)
    assert "character_words.yaml" in store.snapshot()
    assert "character_words.md" in store.snapshot()


def test_settings_defaults_and_validation():
    rules = RulesConfig()
    assert rules.character_words is True and rules.curveball_chance == 35
    for bad in (-1, 101):
        with pytest.raises(ValidationError):
            RulesConfig(curveball_chance=bad)
    RulesConfig(curveball_chance=0)
    RulesConfig(curveball_chance=100)


def _draw(seed, chance=35, agents=COLORS, lists=None):
    lists = lists or _lists()
    used: dict[str, set[str]] = {}
    return {a: draw_character_words(lists, Rng(seed).child(f"words:{a}"), used, chance)
            for a in agents}


def test_draw_is_deterministic_per_seed():
    assert _draw(5) == _draw(5)
    assert _draw(5) != _draw(6)


def test_draw_one_per_category_and_no_repeats_across_players():
    drawn = _draw(3, chance=100)
    for words in drawn.values():
        assert set(MAIN_CATEGORIES) < set(words) and "curveballs" in words
        assert all(words[c] in _lists()[c] for c in words)
    for category in (*MAIN_CATEGORIES, "curveballs"):
        picked = [w[category] for w in drawn.values()]
        assert len(set(picked)) == len(picked), category


def test_curveball_chance_extremes_and_middle():
    assert all("curveballs" not in w for w in _draw(1, chance=0).values())
    assert all("curveballs" in w for w in _draw(1, chance=100).values())
    seen = [("curveballs" in w) for seed in range(40) for w in _draw(seed, chance=50).values()]
    assert 0.25 < sum(seen) / len(seen) < 0.75


def test_draw_repeats_only_when_list_is_too_short():
    lists = {c: ["a", "b"] for c in (*MAIN_CATEGORIES, "curveballs")}
    drawn = _draw(2, chance=100, agents=["Red", "Blue", "Green"], lists=lists)
    assert all(w[c] in ("a", "b") for w in drawn.values() for c in w)
    assert len({w["wants"] for w in list(drawn.values())[:2]}) == 2  # no repeat while possible


def test_runner_seeds_before_naming_private_and_in_state(tmp_path):
    runner, seen = _requests(tmp_path)
    seeded = _events(runner, "character_seeded")
    assert [e.actor for e in seeded] == [c for c in COLORS if c != "Blue"] or \
        [e.actor for e in seeded] == COLORS
    events = runner.log.events()
    for e in seeded:
        assert e.visible_to == (e.actor,) and not e.public
        assert set(MAIN_CATEGORIES) <= set(e.payload["words"])
        assert runner.state.character_words[e.actor] == e.payload["words"]
        i = events.index(e)
        named = next(j for j, x in enumerate(events)
                     if x.type == "agent_named" and x.actor == e.actor)
        assert i < named
    # same seed, same words
    again = _scripted_runner(tmp_path / "again")
    asyncio.run(again.run())
    assert [e.payload for e in _events(again, "character_seeded")] == [e.payload for e in seeded]
    # fold reproduces the state
    assert runner.log.replay(len(events)).character_words == runner.state.character_words


def test_naming_prompt_shows_words_and_other_seats_do_not(tmp_path):
    runner = _scripted_runner(tmp_path)
    asyncio.run(runner.run())
    import json
    prompts = [json.loads(x) for x in (runner.log.path / "prompts.jsonl").read_text(
        encoding="utf-8").splitlines()]
    naming = [p for p in prompts if p["kind"] == "name" and p["attempt"] == 1]
    by = {e.actor: e.payload["words"] for e in _events(runner, "character_seeded")}
    for p in naming:
        words = by[p["agent"]]
        assert words["origins"] in p["user"] and words["temperament"] in p["user"]
        assert words["origins"] not in p["system"]
        for other, ow in by.items():
            if other != p["agent"]:
                assert ow["origins"] not in p["system"] + p["user"]
    roam = next(p for p in prompts if p["kind"] == "free_roam")
    assert by[roam["agent"]]["origins"] not in roam["system"] + roam["user"]


def test_setting_off_or_backstories_off_or_bots_draw_nothing(tmp_path):
    for i, rules in enumerate(({"character_words": False}, {"backstories": False})):
        runner, seen = _requests(tmp_path / str(i), **rules)
        assert not _events(runner, "character_seeded")
        assert all("How you act" not in (r.reason or "") for r in seen)
    from tests.runner.helpers import random_runner
    bots = random_runner(3, tmp_path / "bots", rules={"max_ticks": 5})
    asyncio.run(bots.run())
    assert not _events(bots, "character_seeded")


def test_event_text_shows_own_keywords_but_memory_skips_them(tmp_path):
    from tip.agents.memory import _NOT_REMEMBERED
    from tip.agents.prompt import render_event
    from tip.perception.observe import ObservedEvent
    from tip.core.events import Phase
    ev = ObservedEvent(seq=1, tick=0, phase=Phase.SETUP, type="character_seeded", actor="Red",
                       payload={"agent": "Red", "words": {"origins": "Lisbon", "fears": "the dark"}})
    line = render_event(ev, "Red")
    assert "Your character keywords:" in line and "Lisbon" in line and "the dark" in line
    assert "character_seeded" in _NOT_REMEMBERED
    assert GameState().character_words == {}


def _human_match(tmp_path):
    from tip.agents.seat_external import HumanSeat
    from tip.runner.match import build_seats
    seats = [{"color": c, "adapter": "random"} for c in COLORS]
    seats[COLORS.index("Orange")] = {"color": "Orange", "adapter": "human"}
    cfg = make_config(5, seats=seats, rules={"max_ticks": 1})
    built = build_seats(cfg)
    assert isinstance(built["Orange"], HumanSeat)
    return MatchRunner(cfg, built, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)


def _seeded(runner, agent="Orange"):
    return [e for e in _events(runner, "character_seeded") if e.actor == agent]


def test_human_seat_is_dealt_words_and_asked_for_a_backstory(tmp_path):
    async def main():
        runner = _human_match(tmp_path)
        seat = runner.seats["Orange"]
        task = asyncio.create_task(runner.run())
        try:
            req = await seat.wait_pending(5)
            assert req is not None and req.kind == "name" and "backstory" in req.needs
            seeded = _seeded(runner)
            assert len(seeded) == 1 and seeded[0].visible_to == ("Orange",)
            words = seeded[0].payload["words"]
            assert set(MAIN_CATEGORIES) <= set(words)
            assert words["origins"] in req.prompt.user  # the form's prompt carries them too
            assert [e.actor for e in _events(runner, "character_seeded")] == ["Orange"]  # bots: none
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(main())


def test_seat_handed_to_a_bot_while_naming_keeps_words_and_drops_needs(tmp_path):
    from tip.agents.seats import ScriptedSeat
    asked = []

    def bot(req):
        asked.append(req)
        return {"name": "Zed"}

    async def main():
        runner = _human_match(tmp_path)
        seat = runner.seats["Orange"]
        task = asyncio.create_task(runner.run())
        try:
            assert await seat.wait_pending(5) is not None
            seat.delegate_to(ScriptedSeat(bot))  # a bot: wants_prompt is False
            for _ in range(500):
                if asked:
                    break
                await asyncio.sleep(0.01)
            assert asked and asked[0].kind == "name" and asked[0].needs == []
            assert len(_seeded(runner)) == 1  # the words stay in the log
            for _ in range(500):
                if _events(runner, "agent_named") and runner.state.names.get("Orange"):
                    break
                await asyncio.sleep(0.01)
            assert not [e for e in _events(runner, "character_created") if e.actor == "Orange"]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(main())


def test_curveballs_have_no_near_duplicates_and_origins_hint_at_a_culture():
    lists = _lists()
    assert len(lists["curveballs"]) == 100
    text = " | ".join(lists["curveballs"])
    for gone in ("hopelessly in love", "convinced a rival is following them",
                 "sure they are being watched through the walls"):
        assert gone not in text, gone
    for vague in ("a coral atoll", "an orbital habitat", "a generation ship"):
        assert vague not in lists["origins"], vague
