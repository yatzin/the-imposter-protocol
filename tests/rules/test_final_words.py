"""Final words rules: `Engine.final_words` and the `final_words` reducer."""
from tests.helpers import engine_with, seq
from tip.core.state import apply
from tip.rules.actions.meeting import SPEECH_CAP


def test_final_words_event_dead_and_alive():
    eng, s = engine_with()
    s.agents["Blue"].alive = False
    (dead,) = eng.final_words(s, "Blue", "Find my killer.")
    assert dead.type == "final_words" and dead.public and dead.actor == "Blue"
    assert dead.payload == {"who": "Blue", "text": "Find my killer.", "dead": True}
    (alive,) = eng.final_words(s, "Red", "We made it.")
    assert alive.payload == {"who": "Red", "text": "We made it.", "dead": False}
    for e in seq([dead, alive]):
        apply(s, e)
    assert s.final_words == {"Blue": "Find my killer.", "Red": "We made it."}
    assert list(s.final_words) == ["Blue", "Red"]


def test_final_words_pass_gives_no_event():
    eng, s = engine_with()
    assert eng.final_words(s, "Red", None) == []
    assert eng.final_words(s, "Red", "  ") == []
    assert eng.final_words(s, "Red", "") == []
    assert s.final_words == {}


def test_final_words_cut_to_speech_cap():
    eng, s = engine_with()
    (ev,) = eng.final_words(s, "Red", "x" * (SPEECH_CAP + 50))
    assert ev.payload["text"] == "x" * SPEECH_CAP
