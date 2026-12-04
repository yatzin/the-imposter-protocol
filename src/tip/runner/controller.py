"""RunController: autopilot or step-by-step pacing of a match at its checkpoints."""
import asyncio
from typing import Literal

Mode = Literal["autopilot", "step"]


class RunController:
    """The runner awaits `checkpoint` after every naming, introduction or final words decision, tick
    and meeting turn.

    autopilot: returns at once (unless paused). step: each checkpoint consumes one credit from
    `release(n)` and waits while none is left. `pause()` holds every checkpoint (both modes,
    credits kept) until `resume()`. `set_mode` switches mode while running.
    """

    def __init__(self, mode: Mode = "autopilot"):
        self.mode: Mode = mode
        self._credits = 0
        self._paused = False
        self._wake = asyncio.Event()

    def _may_pass(self) -> bool:
        return not self._paused and (self.mode == "autopilot" or self._credits > 0)

    async def checkpoint(self, kind: Literal["naming", "introduction", "tick", "meeting_turn",
                                             "final_words"]) -> None:
        while not self._may_pass():
            self._wake.clear()
            await self._wake.wait()
        if self.mode == "step":
            self._credits -= 1

    def set_mode(self, mode: Mode) -> None:
        """Switch mode; switching to autopilot wakes a blocked checkpoint."""
        self.mode = mode
        self._wake.set()

    def release(self, n: int = 1) -> None:
        self._credits += n
        self._wake.set()

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False
        self._wake.set()
