"""Self-naming rules: `validate_name` and `Engine.name_agent`."""
import pytest

from tests.helpers import engine_with, seq
from tip.core.state import apply, display_name
from tip.rules.engine import validate_name


def _named(eng, s, agent: str, name: str):
    new, error = eng.name_agent(s, agent, name)
    assert error is None
    for e in seq(new):
        apply(s, e)
    return s


@pytest.mark.parametrize("name, ok, needle", [
    ("Vex", True, None),
    ("  Vex  ", True, None),
    ("Ré", True, None),
    ("Mae O'Neil-2", True, None),
    ("V", False, "2"),
    ("A" * 21, False, "20"),
    ("9lives", False, "letter"),
    ("Vex!", False, "!"),
    ("Blue", False, "color"),
    ("Red", True, None),  # its own color is allowed
    ("Captain Impostor", False, "impostor"),  # a ROLES registry name
    ("The Wildcard", False, "wildcard"),
    ("Skip", False, "skip"),
    ("CREWMATE", False, "crewmate"),
    ("Skipper", True, None),  # whole words only
])
def test_validate_name_rules(name, ok, needle):
    eng, s = engine_with()
    error = validate_name(name, s, eng.cfg, "Red")
    if ok:
        assert error is None, error
    else:
        assert error is not None and needle in error.lower(), error


def test_validate_name_duplicate_ignores_case():
    eng, s = engine_with()
    _named(eng, s, "Red", "Vex")
    assert "taken" in validate_name("vex", s, eng.cfg, "Blue")
    assert validate_name("Vexa", s, eng.cfg, "Blue") is None


def test_reserved_names_from_rules():
    eng, s = engine_with(reserved_names=["admiral"])
    assert "admiral" in validate_name("Admiral Ray", s, eng.cfg, "Red")
    assert validate_name("Nobody", s, eng.cfg, "Red") is None  # the list replaces the default


def test_name_agent_events():
    eng, s = engine_with()
    new, error = eng.name_agent(s, "Red", "  Vex ")
    assert error is None and len(new) == 1
    ev = new[0]
    assert ev.type == "agent_named" and ev.public and ev.actor == "Red"
    assert ev.payload == {"agent": "Red", "name": "Vex", "fallback": False}
    for e in seq(new):
        apply(s, e)
    assert s.names == {"Red": "Vex"} and display_name(s, "Red") == "Vex"
    assert display_name(s, "Blue") == "Blue"

    new, error = eng.name_agent(s, "Blue", "vex")
    assert new == [] and "taken" in error

    new, error = eng.name_agent(s, "Blue", None)
    assert error is None
    assert new[0].payload == {"agent": "Blue", "name": "Blue", "fallback": True}
    assert new[0].public


def test_vote_by_name():
    from tests.helpers import make_request, start_meeting
    from tip.agents.decision import parse_and_validate
    from tip.core.events import Phase

    eng, s, _ = start_meeting()
    for agent, name in (("Red", "Vex"), ("Green", "Tamsin")):
        _named(eng, s, agent, name)
    s.phase = Phase.VOTING
    req = make_request(eng, s, "Blue", kind="vote", reason="meeting_vote")
    resp, error = parse_and_validate('{"vote": " vex "}', req, eng, s)
    assert error is None and resp.vote == "Red"
    resp, _ = parse_and_validate(
        '{"vote": "skip", "beliefs": {"TAMSIN": {"suspicion": 10}, "Vex": {"trust": 5}}}',
        req, eng, s)
    assert set(resp.beliefs) == {"Green", "Red"}
    req = make_request(eng, s, "Blue", kind="speak", reason="meeting_speak")
    resp, _ = parse_and_validate(
        '{"speech": "hi", "address": "tamsin", "raise_hand": {"target": "vex"}}', req, eng, s)
    assert resp.address == "Green" and resp.raise_hand == {"target": "Red"}


def test_action_arg_by_name():
    from tests.helpers import make_request
    from tip.agents.decision import parse_and_validate

    eng, s = engine_with()
    _named(eng, s, "Red", "Vex")
    _named(eng, s, "Green", "Tamsin")
    req = make_request(eng, s, "Blue")
    raw = ('{"action": {"type": "say", '
           '"args": {"to": "vex", "private": true, "text": "Vex did it"}}}')
    resp, error = parse_and_validate(raw, req, eng, s)
    assert error is None, error
    assert resp.action.args == {"to": "Red", "private": True, "text": "Vex did it"}


# -- review fixes (Important #1, P3-P) --

@pytest.mark.parametrize("name", ["None", "No One", "no one here", "Skip"])
def test_skip_words_always_reserved(name):
    eng, s = engine_with(reserved_names=[])
    error = validate_name(name, s, eng.cfg, "Red")
    assert error is not None and "reserved" in error, error


def test_other_colors_as_words():
    eng, s = engine_with()
    assert "color" in validate_name("Red Fox", s, eng.cfg, "Yellow")
    assert "color" in validate_name("Big-blue", s, eng.cfg, "Yellow")
    assert validate_name("Red Fox", s, eng.cfg, "Red") is None  # its own color
    assert validate_name("Redwood", s, eng.cfg, "Yellow") is None  # whole words only


def test_name_is_nfkc_normalized():
    eng, s = engine_with()
    full = "\uff36\uff45\uff58"  # fullwidth "Vex"
    assert validate_name(full, s, eng.cfg, "Red") is None
    _named(eng, s, "Red", full)
    assert s.names["Red"] == "Vex"
    assert "taken" in validate_name("vex", s, eng.cfg, "Blue")
    assert "color" in validate_name("\uff22\uff4c\uff55\uff45", s, eng.cfg, "Red")  # "Blue"


@pytest.mark.parametrize("name", ["Impostors", "The Crews", "Wildcards Inc"])
def test_role_plurals_reserved(name):
    eng, s = engine_with()
    assert "reserved" in validate_name(name, s, eng.cfg, "Red")


@pytest.mark.parametrize("name", ["Imposters", "The Narrators", "Skips", "Admirals"])
def test_every_reserved_word_plural_reserved(name):
    eng, s = engine_with(reserved_names=["admiral", "imposter", "narrator"])
    assert "reserved" in validate_name(name, s, eng.cfg, "Red")


@pytest.mark.parametrize("name", ["Someone", "Anyone Else", "Imposter"])
def test_new_default_reserved(name):
    eng, s = engine_with()
    assert "reserved" in validate_name(name, s, eng.cfg, "Red")


def test_reserved_words_list():
    eng, _ = engine_with(reserved_names=["admiral"])
    words = eng.reserved_words()
    assert {"crew", "impostor", "wildcard", "skip", "none", "no one", "admiral"} <= set(words)
    assert len(words) == len(set(words))


def test_display_form_resolves():
    from tests.helpers import make_request, start_meeting
    from tip.agents.decision import parse_and_validate
    from tip.core.events import Phase

    eng, s, _ = start_meeting()
    _named(eng, s, "Red", "Vex")
    s.phase = Phase.VOTING
    req = make_request(eng, s, "Blue", kind="vote", reason="meeting_vote")
    resp, error = parse_and_validate('{"vote": "Vex (Red)"}', req, eng, s)
    assert error is None and resp.vote == "Red"
    resp, error = parse_and_validate('{"vote": "Vex (Green)"}', req, eng, s)
    assert error is not None  # name and color disagree: no guess


def test_create_character_event():
    eng, s = engine_with()
    (ev,) = eng.create_character(s, "Red", "A pilot.", "Owes a debt.")
    assert ev.type == "character_created" and ev.visible_to == ("Red",) and not ev.public
    assert ev.payload == {"agent": "Red", "backstory": "A pilot.", "secret": "Owes a debt."}
    (ev2,) = eng.create_character(s, "Red", "A pilot.", None)
    assert ev2.payload == {"agent": "Red", "backstory": "A pilot."}
    for e in seq([ev]):
        apply(s, e)
    assert s.characters == {"Red": {"backstory": "A pilot.", "secret": "Owes a debt."}}


def test_introduce_event_and_pass():
    eng, s = engine_with()
    assert eng.introduce(s, "Red", None) == [] and eng.introduce(s, "Red", "  \n") == []
    for who in ("Blue", "Red"):
        (ev,) = eng.introduce(s, who, f"I am {who}")
        assert ev.type == "introduction" and ev.public and ev.payload == {
            "who": who, "text": f"I am {who}"}
        for e in seq([ev]):
            apply(s, e)
    assert list(s.introductions) == ["Blue", "Red"]
