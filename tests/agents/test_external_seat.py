"""External seats (`cli`, `human`) driven by a real MatchRunner next to bots."""
import asyncio
import json
from pathlib import Path

import pytest

from tests.helpers import COLORS, DATA_DIR, engine_with, make_config, make_request
from tip.agents.prompt.template import RenderedPrompt
from tip.agents.seat_external import ExternalSeat, HumanSeat, NoPendingDecision
from tip.agents.seats import ScriptedSeat
from tip.core.log import MatchLog
from tip.runner.match import MatchRunner, build_seats
from tip.runner.preflight import validate_config

WAIT = {"action": {"type": "wait", "args": {"ticks": 1}}}
STEP = 5  # seconds: generous bound for anything that should take milliseconds


def _answer(req):
    if req.kind == "free_roam":
        return WAIT
    return {"vote": "skip"} if req.kind == "vote" else {"speech": "hi"}


def _config(adapter="cli", options=None, max_ticks=3):
    seats = [{"color": c, "adapter": "random"} for c in COLORS]
    seats[COLORS.index("Orange")] = {"color": "Orange", "adapter": adapter,
                                     "options": options or {}}
    # no naming round: the first pending decision is a free-roam one
    return make_config(5, seats=seats, rules={"max_ticks": max_ticks, "self_naming": False})


def _runner(tmp_path, cfg=None, orange=None, prompted_bots=False):
    cfg = cfg or _config()
    seats = build_seats(cfg)
    if prompted_bots:  # the other seats also take prompts, so their prompts can be compared
        for color in COLORS:
            seats[color] = ScriptedSeat(_answer, wants_prompt=True)
        del seats["Orange"]
        seats["Orange"] = build_seats(cfg)["Orange"]
    if orange is not None:
        seats["Orange"] = orange
    return MatchRunner(cfg, seats, MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)


def _decisions(runner, agent="Orange"):
    return [e.payload for e in runner.log.events()
            if e.type == "decision" and e.payload["agent"] == agent]


async def _until(cond, what="condition"):
    for _ in range(int(STEP / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


async def _stop(task):
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def _with_match(tmp_path, body, **kw):
    """Run `body(runner, seat)` while the match runs on a task; always stop the match."""
    async def main():
        runner = _runner(tmp_path, **kw)
        seat = runner.seats["Orange"]
        task = asyncio.create_task(runner.run())
        try:
            await body(runner, seat)
        finally:
            await _stop(task)
    asyncio.run(main())


def test_external_seat_gets_rendered_prompt(tmp_path):
    async def body(runner, seat):
        req = await seat.wait_pending(STEP)
        assert req is not None and req.agent_id == "Orange"
        lines = [json.loads(x) for x in
                 (runner.log.path / "prompts.jsonl").read_text(encoding="utf-8").splitlines()]
        line = next(x for x in lines if x["id"] == req.prompt.id)
        assert (req.prompt.system, req.prompt.user) == (line["system"], line["user"])
        assert seat.pending() is req
    _with_match(tmp_path, body)


def test_submit_valid_accepted(tmp_path):
    async def body(runner, seat):
        await seat.wait_pending(STEP)
        res = await seat.submit(json.dumps(WAIT))
        assert (res.status, res.error, res.next) == ("accepted", None, None)
        await _until(lambda: _decisions(runner), "decision event")
        assert _decisions(runner)[0]["fallback"] is False
    _with_match(tmp_path, body)


def test_submit_garbage_then_valid(tmp_path):
    async def body(runner, seat):
        first = await seat.wait_pending(STEP)
        res = await seat.submit("nope")
        assert res.status == "retry" and res.error
        assert res.next is not None and res.next.error
        assert res.next.prompt.id != first.prompt.id
        res = await seat.submit(json.dumps(WAIT))
        assert res.status == "accepted"
        await _until(lambda: _decisions(runner), "decision event")
        assert _decisions(runner)[0]["retries"] == 1
    _with_match(tmp_path, body)


def test_submit_garbage_twice_falls_back(tmp_path):
    async def body(runner, seat):
        await seat.wait_pending(STEP)
        assert (await seat.submit("nope")).status == "retry"
        res = await seat.submit("still nope")
        assert res.status == "fallback" and res.error and res.next is None
        await _until(lambda: _decisions(runner), "decision event")
        assert _decisions(runner)[0]["fallback"] is True
        assert await seat.wait_pending(STEP) is not None  # the match continues
    _with_match(tmp_path, body)


def test_submit_without_pending_raises():
    seat = ExternalSeat()
    assert seat.pending() is None
    with pytest.raises(NoPendingDecision):
        asyncio.run(seat.submit("{}"))
    assert issubclass(NoPendingDecision, RuntimeError)


def test_external_timeout_falls_back(tmp_path):
    cfg = _config(options={"timeout_s": 0.02}, max_ticks=2)

    async def main():
        runner = _runner(tmp_path, cfg=cfg)
        assert runner.seats["Orange"].timeout_s == 0.02
        await asyncio.wait_for(runner.run(), STEP * 4)  # never answered; the match still ends
        first = _decisions(runner)[0]
        assert first["fallback"] is True and first["retries"] == 1
        assert first["error"].startswith("seat error: timed out after 0.02s")
        assert runner.seats["Orange"].pending() is None  # cleared on timeout
        assert len(_decisions(runner)) >= 2  # reached the next decision
    asyncio.run(main())


def test_wait_pending_times_out_and_close_wakes():
    async def main():
        seat = ExternalSeat()
        assert await seat.wait_pending(0.05) is None
        waiter = asyncio.create_task(seat.wait_pending(STEP))
        await asyncio.sleep(0.05)
        seat.close("stopped")
        assert await asyncio.wait_for(waiter, 1) is None
        assert await seat.wait_pending(STEP) is None  # closed: returns at once
    asyncio.run(main())


def test_submit_after_close_raises_no_pending(tmp_path):
    async def body(runner, seat):
        await seat.wait_pending(STEP)
        seat.close("stopped")
        with pytest.raises(NoPendingDecision):
            await seat.submit(json.dumps(WAIT))
    _with_match(tmp_path, body)


def _request():
    eng, state = engine_with()
    req = make_request(eng, state, "Orange")
    return req.model_copy(update={"prompt": RenderedPrompt(id=1, system="s", user="u")})


def test_close_unblocks_parked_decide():
    async def main():
        seat = ExternalSeat()
        decide = asyncio.create_task(seat.decide(_request()))
        await seat.wait_pending(STEP)
        seat.close("stopped")
        with pytest.raises(RuntimeError, match="seat closed"):
            await asyncio.wait_for(decide, 1)
        assert seat.pending() is None
    asyncio.run(main())


def test_close_releases_submit_waiting_for_verdict():
    async def main():
        seat = ExternalSeat()
        decide = asyncio.create_task(seat.decide(_request()))  # no runner: no verdict comes
        await seat.wait_pending(STEP)
        submit = asyncio.create_task(seat.submit("{}"))
        await asyncio.sleep(0.05)
        seat.close("stopped")
        res = await asyncio.wait_for(submit, 1)  # promptly, not after the 10 s verdict wait
        assert res.status == "fallback"
        assert await decide == "{}"
    asyncio.run(main())


def test_class_flags():
    assert ExternalSeat.external and ExternalSeat.wants_prompt and ExternalSeat.external_context
    assert HumanSeat.external and HumanSeat.wants_prompt and not HumanSeat.external_context


def test_fairness_flag_warned():
    warnings = validate_config(_config(), data_dir=DATA_DIR)
    assert any("external_context" in w for w in warnings)
    assert not any("external_context" in w
                   for w in validate_config(_config("human"), data_dir=DATA_DIR))
    assert _config().fairness == "equal"


def _prompts(path: Path) -> list[dict]:
    text = (path / "prompts.jsonl").read_text(encoding="utf-8")
    return [json.loads(x) for x in text.splitlines()]


def test_prompt_has_no_seat_type(tmp_path):
    """Same seed, Orange as human vs a scripted prompt seat with identical answers: every other
    agent's prompts are byte-identical, so nothing in a prompt reveals a seat's type."""
    async def human_run():
        runner = _runner(tmp_path / "human", cfg=_config("human", max_ticks=4),
                         prompted_bots=True)
        seat = runner.seats["Orange"]
        task = asyncio.create_task(runner.run())
        while not task.done():
            req = await seat.wait_pending(0.05)
            if req is not None:
                await seat.submit(json.dumps(_answer(req)))
        await task
        return runner

    human = asyncio.run(human_run())
    scripted = _runner(tmp_path / "scripted", cfg=_config("random", max_ticks=4),
                       orange=ScriptedSeat(_answer, wants_prompt=True), prompted_bots=True)
    asyncio.run(scripted.run())

    h, s = _prompts(human.log.path), _prompts(scripted.log.path)
    assert any(x["agent"] == "Orange" for x in h)  # Orange was asked
    others = [[json.dumps(x, sort_keys=True) for x in ps if x["agent"] != "Orange"]
              for ps in (h, s)]
    assert others[0] and others[0] == others[1]


def test_decide_on_closed_seat_fails_fast():
    seat = ExternalSeat()
    seat.close("stopped")
    eng, s = engine_with()
    with pytest.raises(RuntimeError, match="seat closed: stopped"):
        asyncio.run(asyncio.wait_for(seat.decide(make_request(eng, s, "Red")), 2))
    assert seat.pending() is None


def test_request_ids_count_per_seat_and_stale_id_raises():
    """Each published request gets this seat's next id (1, 2, ...), not the runner's global
    prompt id. An answer naming another request is refused and leaves the pending one alone."""
    from tip.agents.seat_external import StaleRequest

    async def main():
        seat = ExternalSeat()
        first = _request().model_copy(update={"prompt": RenderedPrompt(id=41, system="s",
                                                                       user="u")})
        decide = asyncio.create_task(seat.decide(first))
        req = await seat.wait_pending(STEP)
        assert seat.request_id(req) == 1 and seat.request_id(first) == 1
        with pytest.raises(StaleRequest):
            await seat.submit("{}", request_id=7)
        assert issubclass(StaleRequest, NoPendingDecision)
        assert seat.pending() is first and not decide.done()
        submit = asyncio.create_task(seat.submit("{}", request_id=1))
        assert await decide == "{}"
        seat.on_outcome(first, "accepted", None)
        assert (await asyncio.wait_for(submit, 1)).status == "accepted"
        assert seat.request_id(first) is None  # no longer pending
        second = _request().model_copy(update={"prompt": RenderedPrompt(id=99, system="s",
                                                                        user="u")})
        decide = asyncio.create_task(seat.decide(second))
        req = await seat.wait_pending(STEP)
        assert seat.request_id(req) == 2  # no gap, whatever the prompt ids were
        with pytest.raises(StaleRequest):
            await seat.submit("{}", request_id=1)  # a late answer to the old request
        seat.close("stopped")
        with pytest.raises(RuntimeError):
            await decide
    asyncio.run(main())


def test_delegate_to_answers_parked_decide():
    async def main():
        seat = ExternalSeat()
        bot = ScriptedSeat([WAIT, {"vote": "skip"}])
        req = _request()
        decide = asyncio.create_task(seat.decide(req))
        assert await seat.wait_pending(STEP) is req
        seat.delegate_to(bot)
        assert seat.pending() is None
        assert seat.request_id(req) is None
        assert await asyncio.wait_for(decide, 1) == json.dumps(WAIT)  # answered once, by the bot
        assert await seat.wait_pending(0.05) is None
        with pytest.raises(NoPendingDecision):
            await seat.submit(json.dumps(WAIT))
        assert await seat.decide(req) == json.dumps({"vote": "skip"})  # later decides go to the bot
        assert seat.pending() is None and seat._outcomes == {}
    asyncio.run(main())


def test_delegate_to_frees_submit_waiting_for_verdict():
    async def main():
        seat = ExternalSeat()
        decide = asyncio.create_task(seat.decide(_request()))
        await seat.wait_pending(STEP)
        submit = asyncio.create_task(seat.submit("{}"))
        await asyncio.sleep(0.05)
        seat.delegate_to(ScriptedSeat([WAIT]))
        res = await asyncio.wait_for(submit, 1)
        assert res.status == "fallback" and "handed over" in res.error
        assert await decide == "{}"  # the answer already given stands
    asyncio.run(main())


def test_replace_seat_hands_pending_to_ai_with_added_endpoint(tmp_path):
    """The parked human decision is answered by an AI seat over an endpoint the match config
    did not have; the seat context gains that endpoint and its pool."""
    from tests.agents.fake_openai import make_fake
    from tip.core.config import EndpointConfig, SeatConfig

    server = make_fake(default=json.dumps(WAIT))

    async def body(runner, seat):
        await seat.wait_pending(STEP)
        runner.seat_ctx.transport = server.transport
        ep = EndpointConfig(base_url="http://fake.test/v1", model="m", concurrency=1)
        runner.replace_seat("Orange", SeatConfig(color="Orange", adapter="openai_compat",
                                                 endpoint="added"), ("added", ep))
        assert "added" in runner.seat_ctx.endpoints and "added" in runner.seat_ctx.pools
        assert seat.pending() is None
        await _until(lambda: len(_decisions(runner)) >= 1, "the handed-over decision")
        assert not _decisions(runner)[0]["fallback"] and server.bodies
        hand = [e for e in runner.log.events() if e.type == "seat_handover"]
        assert [e.payload for e in hand] == [{"color": "Orange", "adapter": "openai_compat",
                                              "endpoint": "added", "personality": None}]
        assert hand[0].visible_to == () and not hand[0].public
    _with_match(tmp_path, body)


def test_talk_now_press_is_used_up_only_by_a_free_roam_decision():
    eng, s = engine_with()

    async def answer(seat, req):
        task = asyncio.create_task(seat.decide(req))
        await seat.wait_pending(1)
        seat._answer.set_result("{}")
        await task

    async def go():
        seat = HumanSeat(timeout_s=1)
        seat.talk_now()
        for kind in ("quick_reply", "speak", "vote"):
            await answer(seat, make_request(eng, s, "Blue", kind=kind))
            assert seat.wants_to_talk, kind  # still waiting for a free-roam turn
        await answer(seat, make_request(eng, s, "Blue"))
        assert not seat.wants_to_talk

    asyncio.run(go())


def test_talk_now_press_survives_an_unanswered_request():
    eng, s = engine_with()

    async def go():
        seat = HumanSeat(timeout_s=0.05)
        seat.talk_now()
        req = make_request(eng, s, "Blue")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(seat.decide(req), 0.05)
        assert seat.wants_to_talk  # never answered: the press stands
        task = asyncio.create_task(seat.decide(req))
        await seat.wait_pending(1)
        seat._answer.set_result("{}")  # the answer arrives (no runner here to give a verdict)
        await task
        assert not seat.wants_to_talk

    asyncio.run(go())
