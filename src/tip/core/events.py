from enum import StrEnum

from pydantic import BaseModel


class Phase(StrEnum):
    SETUP = "setup"
    FREE_ROAM = "free_roam"
    MEETING = "meeting"
    VOTING = "voting"
    ENDED = "ended"


class NewEvent(BaseModel, frozen=True):
    """An event before it is sequenced into the log."""

    tick: int
    phase: Phase
    type: str
    actor: str | None = None
    payload: dict = {}
    visible_to: tuple[str, ...] = ()
    public: bool = False


class Event(NewEvent, frozen=True):
    """Sequenced event. visible_to=() and public=False means world-only (spectator)."""

    seq: int


def can_see(event: Event, agent_id: str) -> bool:
    return event.public or agent_id in event.visible_to
