"""External seats: `cli` (a CLI agent) and `human`. Their `decide()` waits for an answer that
arrives from outside the process (later over HTTP) through `submit()`.

One request is pending at a time. `decide` publishes it (`pending`, `wait_pending`), waits for
`submit`, and clears it again in a `finally` (so a runner timeout or cancel leaves nothing
pending). The runner calls `on_outcome` after validating each answer; `submit` returns that
verdict, and for a rejected first answer the retry request that follows.

Each published request gets this seat's next `request_id` (1, 2, ...). The seat sees that id,
never the runner's prompt id: prompt ids count every seat's prompts, so their gaps would show
what the other seats were asked.

`delegate_to(seat)` hands the seat to an AI or bot mid-match: a parked `decide` and every later
one are answered by that seat, and the mailbox side (`pending`, `wait_pending`, `submit`) goes
quiet for good.
"""
import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

from tip.agents.decision import DecisionRequest
from tip.agents.seats import SeatContext
from tip.core.config import SeatConfig
from tip.core.registry import SEATS
from tip.core.rng import Rng

log = logging.getLogger(__name__)

OUTCOME_WAIT_S = 10.0  # how long submit waits for the runner's verdict
RETRY_WAIT_S = 5.0  # how long submit waits for the retry request after a "retry" verdict


class _HandedOver(Exception):
    """Wakes a parked `decide` after `delegate_to`: the delegate answers it instead."""


class NoPendingDecision(RuntimeError):
    """`submit` was called while no decision is waiting for an answer."""


class StaleRequest(NoPendingDecision):
    """`submit` named a request that is not the pending one (for example a late answer to a
    request that timed out)."""


@dataclass
class SubmitResult:
    status: Literal["accepted", "retry", "fallback"]
    error: str | None
    next: DecisionRequest | None


@SEATS.register("cli")
class ExternalSeat:
    """Waits for `submit(raw)`. options: {timeout_s: float | None (default None: no limit)}."""

    wants_prompt = True
    external = True  # the runner holds no decision slot while this seat waits
    external_context = True  # a human/agent with its own context: see MatchConfig.fairness

    def __init__(self, timeout_s: float | None = None):
        self.timeout_s = timeout_s
        self.closed_reason: str | None = None  # set by the manager on stop/end
        self._pending: DecisionRequest | None = None
        self._pending_rid: int | None = None
        self._last_rid = 0
        self._answer: asyncio.Future[str] | None = None
        self._outcomes: dict[int, asyncio.Future] = {}  # prompt id -> (status, error)
        self._waiters: list[asyncio.Future] = []
        self._delegate = None  # set by delegate_to: the seat that answers from then on

    @classmethod
    def from_config(cls, seat: SeatConfig, rng: Rng, ctx: SeatContext | None = None):
        timeout = seat.options.get("timeout_s")
        return cls(timeout_s=float(timeout) if timeout is not None else None)

    # -- runner side --
    async def decide(self, req: DecisionRequest) -> str:
        if self.closed_reason is not None:  # fail fast: nobody will ever answer a closed seat
            raise RuntimeError(f"seat closed: {self.closed_reason}")
        if self._delegate is not None:
            return await self._delegated(req)
        loop = asyncio.get_running_loop()
        answer: asyncio.Future[str] = loop.create_future()
        self._outcomes[self._key(req)] = loop.create_future()
        self._last_rid += 1
        self._answer, self._pending, self._pending_rid = answer, req, self._last_rid
        self._notify()
        try:
            return await answer
        except _HandedOver:
            return await self._delegated(req)
        finally:
            if self._answer is answer:
                self._answer = self._pending = self._pending_rid = None

    async def _delegated(self, req: DecisionRequest) -> str:
        seat = self._delegate
        if req.needs and not getattr(seat, "wants_prompt", False):
            req = req.model_copy(update={"needs": []})  # a bot is not asked for a character
        return await asyncio.wait_for(seat.decide(req), getattr(seat, "timeout_s", None))

    def delegate_to(self, seat) -> None:
        """Hand this seat over to `seat`. A parked `decide` is answered by `seat.decide(req)`
        (exactly once; an answer already submitted stands), and so is every later `decide`.
        Nothing is pending afterwards; `wait_pending` returns None and `submit` raises
        `NoPendingDecision`. A `submit` still waiting for its verdict gets "fallback"."""
        self._delegate = seat
        answer = self._answer
        self._answer = self._pending = self._pending_rid = None
        if answer is not None and not answer.done():
            answer.set_exception(_HandedOver())
        for fut in self._outcomes.values():
            if not fut.done():
                fut.set_result(("fallback", "seat handed over"))
        self._outcomes.clear()
        self._notify()

    def on_outcome(self, req: DecisionRequest, status: str, error: str | None) -> None:
        try:
            fut = self._outcomes.pop(self._key(req), None)
            if fut is not None and not fut.done():
                fut.set_result((status, error))
        except Exception:  # noqa: BLE001  (the runner swallows hook errors; keep a trace)
            log.exception("external seat on_outcome failed")

    @staticmethod
    def _key(req: DecisionRequest) -> int:
        return req.prompt.id if req.prompt is not None else id(req)

    # -- client side --
    def pending(self) -> DecisionRequest | None:
        return self._pending

    def request_id(self, req: DecisionRequest) -> int | None:
        """This seat's id for `req` while it is pending, else None."""
        return self._pending_rid if req is not None and req is self._pending else None

    async def wait_pending(self, timeout: float) -> DecisionRequest | None:
        """The pending request: at once if there is one, else waits up to `timeout` seconds.
        None on timeout, or at once once the seat is closed or handed over."""
        deadline = time.monotonic() + timeout
        while True:
            if self.closed_reason is not None or self._delegate is not None:
                return None
            if self._pending is not None:
                return self._pending
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            waiter = asyncio.get_running_loop().create_future()
            self._waiters.append(waiter)
            try:
                await asyncio.wait_for(waiter, left)
            except TimeoutError:
                return None
            finally:
                if waiter in self._waiters:
                    self._waiters.remove(waiter)

    async def submit(self, raw: str, request_id: int | None = None) -> SubmitResult:
        """Answer the pending decision. Raises `NoPendingDecision` if none is waiting,
        `StaleRequest` if `request_id` is given and is not the pending request's id, and
        `TimeoutError` if the runner gives no verdict within 10 s. After a "retry" verdict it
        waits up to 5 s for the retry request (`next`); the runner re-asks only after every
        first attempt of its batch is in, so `next` may be None: call `wait_pending`."""
        req, answer = self._pending, self._answer
        if (self.closed_reason is not None or self._delegate is not None or req is None
                or answer is None or answer.done()):
            raise NoPendingDecision("no decision is waiting for an answer")
        if request_id is not None and request_id != self._pending_rid:
            raise StaleRequest(f"request {request_id} is no longer waiting for an answer; "
                               "run `tip seat wait` for the current one")
        outcome = self._outcomes.get(self._key(req))
        if outcome is None:
            raise NoPendingDecision("no decision is waiting for an answer")
        answer.set_result(raw)
        status, error = await asyncio.wait_for(asyncio.shield(outcome), OUTCOME_WAIT_S)
        nxt = await self._wait_next(self._key(req)) if status == "retry" else None
        return SubmitResult(status=status, error=error, next=nxt)

    async def _wait_next(self, old_key: int) -> DecisionRequest | None:
        deadline = time.monotonic() + RETRY_WAIT_S
        while (left := deadline - time.monotonic()) > 0:
            nxt = await self.wait_pending(left)
            if nxt is None or self._key(nxt) != old_key:
                return nxt
            await asyncio.sleep(0.01)  # the answered request is still being cleared
        return None

    def close(self, reason: str) -> None:
        """Stop/end of the match: wakes waiters, frees a `submit` waiting for a verdict and
        unblocks a parked `decide` (it raises, so the runner logs a seat error)."""
        self.closed_reason = reason
        if self._answer is not None and not self._answer.done():
            self._answer.set_exception(RuntimeError(f"seat closed: {reason}"))
        for fut in self._outcomes.values():
            if not fut.done():
                fut.set_result(("fallback", f"closed: {reason}"))
        self._outcomes.clear()
        self._notify()

    def _notify(self) -> None:
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(None)


@SEATS.register("human")
class HumanSeat(ExternalSeat):
    """A person at the keyboard: same mailbox, but no extra-context fairness flag."""

    external_context = False
    wants_to_talk = False  # "talk now" was pressed: the runner asks at the next tick

    def talk_now(self) -> None:
        """Ask for a decision at the next tick (the `wants_to_talk` wake-up reason), to send a
        message while an action is running."""
        self.wants_to_talk = True

    async def decide(self, req: DecisionRequest) -> str:
        raw = await super().decide(req)
        if req.kind == "free_roam":  # only an answered free-roam turn uses up the press
            self.wants_to_talk = False
        return raw
