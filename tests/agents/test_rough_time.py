"""An AI player's memory says roughly when things happened, the way a person remembers, anchored
on the meetings so a line never changes as the match goes on (event_text.yaml _line_memory and
_time_*). The spectator and seat screens keep the exact tick (_line)."""
from tests.helpers import DATA_DIR
from tip.agents.prompt.render import EventRenderer, load_event_templates
from tip.core.events import Phase
from tip.perception.observe import ObservedEvent

TEMPLATES = load_event_templates((DATA_DIR / "prompts" / "defaults" / "event_text.yaml").read_text(encoding="utf-8"))


def _ev(tick, phase=Phase.FREE_ROAM):
    return ObservedEvent(seq=tick + 1, tick=tick, phase=phase, type="moved",
                         actor="Red", payload={"from": "Bridge", "to": "Mess Hall"})


def _renderer(rough=True):
    r = EventRenderer(TEMPLATES)
    r.rough_time = rough
    return r


def test_lines_say_roughly_when_not_the_tick():
    r = _renderer()
    line = r.render(_ev(2), "Blue")
    assert line.startswith("[at the very start] ") and "tick" not in line
    assert r.render(_ev(7), "Blue").startswith("[early in the game] ")
    assert r.render(_ev(14), "Blue").startswith("[well into the game, before any meeting] ")


def test_times_are_anchored_on_the_meetings():
    r = _renderer()
    r.note("meeting_started", 10)
    assert r.render(_ev(10, Phase.MEETING), "Blue").startswith("[during the first meeting] ")
    r.note("meeting_ended", 11)
    assert r.render(_ev(12), "Blue").startswith("[right after the first meeting] ")
    assert r.render(_ev(17), "Blue").startswith("[a while after the first meeting] ")
    assert r.render(_ev(30), "Blue").startswith("[long after the first meeting] ")
    assert r.render(_ev(5), "Blue").startswith("[early in the game] ")  # earlier lines unchanged
    r.note("meeting_started", 40)
    r.note("meeting_ended", 41)
    assert r.render(_ev(42), "Blue").startswith("[right after the second meeting] ")
    assert r.render(_ev(17), "Blue").startswith("[a while after the first meeting] ")


def test_screens_keep_the_exact_tick():
    assert _renderer(rough=False).render(_ev(7), "Blue").startswith("[tick 7] ")


def test_exact_ticks_can_be_restored_in_the_texts():
    r = EventRenderer({**TEMPLATES, "_line_memory": "[tick ${tick}] ${line}"})
    r.rough_time = True
    assert r.render(_ev(7), "Blue").startswith("[tick 7] ")
