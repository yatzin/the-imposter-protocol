"""The final words round: after the outcome, every prompted seat speaks once (dead first)."""
import asyncio
import json

from tests.helpers import COLORS, DATA_DIR, make_config
from tip.agents.seats import ScriptedSeat
from tip.core.log import MatchLog
from tip.core.registry import ROLES
from tip.runner.match import MatchRunner

BOT = "White"  # a seat without prompts (a bot): never asked for final words


def _runner(tmp_path, asked: list, vote=None, **rules) -> MatchRunner:
    """Scripted seats (all but BOT prompted): they wait in free roam, say "hi" in meetings, vote
    `vote(runner)` (default skip) and answer final words with a line naming themselves."""
    holder: dict = {}

    def answer_for(color):
        def answer(req):
            asked.append((color, req.kind))
            if req.kind == "free_roam":
                return {"action": {"type": "wait", "args": {"ticks": 1}}}
            if req.kind == "vote":
                return {"vote": vote(holder["runner"]) if vote else "skip"}
            if req.kind == "final_words":
                return {"speech": f"{color} signing off."}
            if req.kind == "name":
                return {"name": f"{color}x"}
            return {"speech": "hi"}
        return answer

    cfg = make_config(5, rules=rules, seats=[{"color": c, "adapter": "scripted"} for c in COLORS])
    seats = {c: ScriptedSeat(answer_for(c), wants_prompt=c != BOT) for c in COLORS}
    runner = MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR,
                         summarizers={})
    holder["runner"] = runner
    return runner


def _prompts(runner) -> list[dict]:
    text = (runner.log.path / "prompts.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _first_crew(runner) -> str:
    state = runner.state
    return next(c for c in COLORS if state.agents[c].alive
                and ROLES.get(state.agents[c].role)().team != "impostor")


def test_every_prompted_seat_speaks_dead_first(tmp_path):
    asked: list = []
    runner = _runner(tmp_path, asked, vote=_first_crew, stall_ticks=2, max_ticks=200,
                     self_naming=False, introductions=False)
    outcome = asyncio.run(runner.run())
    assert outcome is not None
    state = runner.state
    dead = [c for c in COLORS if not state.agents[c].alive and c != BOT]
    living = [c for c in COLORS if state.agents[c].alive and c != BOT]
    assert dead, "the votes should have ejected someone"
    final = [c for c, kind in asked if kind == "final_words"]
    assert final == dead + living  # seat order inside each group; the bot is not asked
    events = runner.log.events()
    fw = [e for e in events if e.type == "final_words"]
    assert [e.payload["who"] for e in fw] == dead + living
    assert all(e.payload["dead"] == (e.payload["who"] in dead) for e in fw)
    assert all(e.payload["text"] == f"{e.payload['who']} signing off." for e in fw)
    # all of it after the match ended
    end = next(i for i, e in enumerate(events) if e.type == "match_ended")
    assert min(i for i, e in enumerate(events) if e.type == "final_words") > end
    assert runner.state.outcome == outcome  # never changes the outcome
    assert set(runner.state.final_words) == set(dead + living)
    # each file line ends in the right place: events.jsonl has one final_words line per speaker
    lines = (runner.log.path / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert sum(json.loads(line)["type"] == "final_words" for line in lines) == len(dead + living)
    # the prompt of a dead seat tells it about the neural link, a living one's does not
    prompts = {p["agent"]: p for p in _prompts(runner) if p["kind"] == "final_words"}
    link = "A neural link lets you send one last message"  # formats.yaml final_dead
    assert link in prompts[dead[0]]["system"]
    assert link not in prompts[living[0]]["system"] + prompts[living[0]]["user"]
    # living speakers see the earlier final words, the dead ones' marked
    assert f"{dead[0]} (neural link): “{dead[0]} signing off.”" in prompts[living[0]]["user"]


def test_stall_timeout_still_asks_and_says_nobody_won(tmp_path):
    asked: list = []
    runner = _runner(tmp_path, asked, stall_ticks=2, max_ticks=200, self_naming=False,
                     introductions=False)
    outcome = asyncio.run(runner.run())
    assert outcome.winner == "timeout" and outcome.reason == "stalled"
    final = [c for c, kind in asked if kind == "final_words"]
    assert final == [c for c in COLORS if c != BOT]
    prompt = next(p for p in _prompts(runner) if p["kind"] == "final_words")
    assert "Nobody won" in prompt["system"]
    assert "The impostors were: " in prompt["system"]  # the roles are told once it is over
    fw = [e for e in runner.log.events() if e.type == "final_words"]
    assert len(fw) == len(COLORS) - 1 and not any(e.payload["dead"] for e in fw)


def test_final_words_drop_the_act_by_real_role(tmp_path):
    """Each speaker is told how to speak by its real role and whether its side won: impostors
    own what they did (no cover story), the crew reflects (formats.yaml final_stance_*)."""
    asked: list = []
    runner = _runner(tmp_path, asked, vote=_first_crew, stall_ticks=2, max_ticks=200,
                     self_naming=False, introductions=False)
    outcome = asyncio.run(runner.run())
    prompts = {p["agent"]: p["system"] + p["user"] for p in _prompts(runner) if p["kind"] == "final_words"}
    for color, text in prompts.items():
        role = runner.state.agents[color].role
        team = "impostors" if role == "impostor" else role
        result = "won" if outcome.winner == team else "lost"
        if role == "impostor":
            assert "You were an impostor" in text and "Do not pretend you were crew" in text
            assert ("your side won" if result == "won" else "you were caught") in text
        elif role == "crew":
            assert "You were crew" in text
            assert ("the crew won" if result == "won" else "the impostors won") in text
    assert any(runner.state.agents[c].role == "impostor" for c in prompts)


def test_living_prompts_carry_no_roles_before_the_end(tmp_path):
    asked: list = []
    runner = _runner(tmp_path, asked, max_ticks=1, self_naming=False, introductions=False)
    asyncio.run(runner.run())
    impostors = [c for c in COLORS
                 if ROLES.get(runner.state.agents[c].role)().team == "impostor"]
    crew = next(c for c in COLORS if c not in impostors and c != BOT)
    roam = [p for p in _prompts(runner) if p["kind"] == "free_roam" and p["agent"] == crew]
    final = next(p for p in _prompts(runner) if p["kind"] == "final_words" and p["agent"] == crew)
    other = next(c for c in impostors if c != crew)
    assert all(f"{other}: impostor" not in p["user"] + p["system"] for p in roam)
    assert f"{other}: impostor" in final["system"]


def test_final_words_off_asks_nobody(tmp_path):
    asked: list = []
    runner = _runner(tmp_path, asked, max_ticks=1, final_words=False, self_naming=False,
                     introductions=False)
    asyncio.run(runner.run())
    assert not any(kind == "final_words" for _, kind in asked)
    assert not any(e.type == "final_words" for e in runner.log.events())
    assert runner.state.final_words == {}


def test_step_mode_checkpoint_after_each_message(tmp_path):
    asked: list = []
    runner = _runner(tmp_path, asked, max_ticks=1, self_naming=False, introductions=False)
    kinds: list = []
    original = runner.controller.checkpoint

    async def checkpoint(kind):
        kinds.append(kind)
        await original(kind)

    runner.controller.checkpoint = checkpoint
    asyncio.run(runner.run())
    assert kinds.count("final_words") == len(COLORS) - 1
    assert kinds[-(len(COLORS) - 1):] == ["final_words"] * (len(COLORS) - 1)
