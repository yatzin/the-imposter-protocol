import pytest

from tests.helpers import engine_with, only_impostors, seq
from tip.agents.schedule import REASONS, should_decide
from tip.core.config import SALIENCE_REASONS, RulesConfig
from tip.core.events import NewEvent, Phase
from tip.core.registry import SALIENCE
from tip.rules.context import Intent


def _ev(type_, visible=("Red",), actor=None, public=False, **payload):
    return seq([NewEvent(tick=0, phase=Phase.FREE_ROAM, type=type_, actor=actor, payload=payload,
                         visible_to=tuple(visible), public=public)])[0]


def _busy():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    for a in s.agents.values():
        a.intent = Intent(action="wait", args={"ticks": 5}, ticks_left=5)
        a.last_decision_tick = 0
    return eng, s


def test_reasons_single_source():
    assert REASONS is SALIENCE_REASONS


def test_no_intent_dead_and_hidden():
    eng, s = _busy()
    rules = eng.cfg.rules
    assert should_decide(s, "Red", [], rules) is None
    s.agents["Red"].intent = None
    assert should_decide(s, "Red", [], rules) == "no_intent"
    s.agents["Red"].hidden = False
    s.agents["Red"].alive = False
    assert should_decide(s, "Red", [], rules) is None


def test_should_decide_reasons_and_salience_filter():
    eng, s = _busy()
    rules = eng.cfg.rules
    cases = {
        "intent_failed": _ev("intent_failed", actor="Red", action="move", reason="blocked"),
        "saw_body": _ev("saw_body", actor="Red"),
        "witnessed_kill": _ev("witnessed_kill", killer="Blue", victim="Green"),
        "room_change_observed": _ev("seen_enter", who="Blue"),
        "alarm": _ev("alarm", visible=(), public=True),
        "addressed": _ev("said", actor="Blue", to="Red", private=False, text="hi"),
        "buddy_proposal": _ev("private_message", actor="Blue", to="Red", kind="buddy_proposal"),
    }
    for reason, ev in cases.items():
        assert should_decide(s, "Red", [ev], rules) == reason, reason
        lean = RulesConfig(salience=[r for r in SALIENCE_REASONS if r != reason])
        assert should_decide(s, "Red", [ev], lean) is None, reason


def test_invisible_events_and_messages_to_others_ignored():
    eng, s = _busy()
    rules = eng.cfg.rules
    assert should_decide(s, "Red", [_ev("saw_body", visible=("Blue",))], rules) is None
    msg = _ev("said", actor="Red", to="Blue", private=False, text="hi")  # Red is the sender
    assert should_decide(s, "Red", [msg], rules) is None
    assert should_decide(s, "Red", [_ev("intent_failed", actor="Blue")], rules) is None


def test_check_order_follows_reasons():
    eng, s = _busy()
    evs = [_ev("alarm", visible=(), public=True), _ev("saw_body", actor="Red")]
    assert should_decide(s, "Red", evs, eng.cfg.rules) == "saw_body"


def test_kill_opportunity_only_when_alone_with_one():
    eng, s = _busy()
    rules = eng.cfg.rules
    for a in s.agents.values():
        a.room = "Cargo Bay"
    s.agents["Red"].room = s.agents["Yellow"].room = "Bridge"
    s.agents["Yellow"].kill_ready_tick = 0
    assert should_decide(s, "Yellow", [], rules) == "kill_opportunity"
    s.agents["Yellow"].kill_ready_tick = 5  # cooldown
    assert should_decide(s, "Yellow", [], rules) is None
    s.agents["Yellow"].kill_ready_tick = 0
    s.agents["Green"].room = "Bridge"  # two non-impostors
    assert should_decide(s, "Yellow", [], rules) is None
    s.agents["Green"].room = "Cargo Bay"
    s.agents["Orange"].room = "Bridge"  # a second impostor: not "exactly one and no one else"
    assert should_decide(s, "Yellow", [], rules) is None
    s.agents["Orange"].room = "Cargo Bay"
    assert should_decide(s, "Red", [], rules) is None  # crew never
    s.agents["Red"].alive = False  # nobody else
    assert should_decide(s, "Yellow", [], rules) is None


def test_max_idle():
    eng, s = _busy()
    rules = eng.cfg.rules
    s.tick = rules.max_idle_ticks - 1
    assert should_decide(s, "Red", [], rules) is None
    s.tick = rules.max_idle_ticks
    assert should_decide(s, "Red", [], rules) == "max_idle"


def test_hidden_without_intent_still_decides():
    eng, s = _busy()
    s.agents["Red"].hidden = True
    assert should_decide(s, "Red", [], eng.cfg.rules) is None  # hidden and busy
    s.agents["Red"].intent = None
    assert should_decide(s, "Red", [], eng.cfg.rules) == "no_intent"


def test_builtin_reasons_registered():
    assert set(SALIENCE_REASONS) <= set(SALIENCE.names())


def test_per_agent_salience_overrides_rules():
    eng, s = _busy()
    s.agents["Red"].intent = None
    s.agents["Red"].last_decision_tick = s.tick
    assert should_decide(s, "Red", [], eng.cfg.rules, salience=["max_idle"]) is None
    assert should_decide(s, "Red", [], eng.cfg.rules) == "no_intent"


@pytest.fixture
def always_test():
    @SALIENCE.register("always_test")
    def check(ctx):
        return True

    yield
    SALIENCE._items.pop("always_test", None)


def test_plugin_reason(always_test):
    eng, s = _busy()
    assert should_decide(s, "Red", [], eng.cfg.rules, salience=["always_test"]) == "always_test"


def test_unknown_reason_ignored_by_should_decide():
    eng, s = _busy()
    s.agents["Red"].intent = None
    assert should_decide(s, "Red", [], eng.cfg.rules, salience=["nope"]) is None
