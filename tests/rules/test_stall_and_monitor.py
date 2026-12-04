"""Stall meetings, reporting a death from the life monitor, and who a player knows is out."""
from tests.helpers import call, engine_with, make_prompt_inputs, only_impostors, seq
from tip.agents.prompt.template import DefaultTemplate as PromptTemplate
from tip.core.events import Phase
from tip.core.registry import MODES
from tip.perception.observe import known_out

ROLES = only_impostors("Yellow", "Orange")


def _idle(eng, s, n):
    """Resolve `n` ticks with no calls; returns (all events, state)."""
    out = []
    for _ in range(n):
        evs, s = eng.resolve_tick(s, {})
        out += evs
        if s.phase != Phase.FREE_ROAM:
            break
    return out, s


def _end_meeting(s):
    """Test-only: back to free roam as if the meeting ended with nobody ejected."""
    s.meeting = None
    s.phase = Phase.FREE_ROAM
    return s


# -- stall --

def test_stall_calls_computer_meeting_then_ends_match():
    eng, s = engine_with(roles=ROLES, stall_ticks=3)
    evs, s = _idle(eng, s, 2)
    assert s.idle_ticks == 2 and s.phase == Phase.FREE_ROAM
    evs, s = _idle(eng, s, 1)
    started = [e for e in evs if e.type == "meeting_started"]
    assert len(started) == 1 and started[0].payload["reason"] == "stall"
    assert started[0].payload["caller"] == "" and started[0].payload["idle"] == 3
    assert s.phase == Phase.MEETING and s.stall_meeting and s.idle_ticks == 0
    assert all(a.emergency_left == 1 for a in s.agents.values())  # nobody's button was used

    s = _end_meeting(s)
    evs, s = _idle(eng, s, 3)
    ended = [e for e in evs if e.type == "match_ended"]
    assert ended and ended[0].payload["outcome"]["winner"] == "timeout"
    assert ended[0].payload["outcome"]["reason"] == "stalled"


def test_activity_resets_the_stall_count():
    eng, s = engine_with(roles=ROLES, stall_ticks=3)
    _, s = _idle(eng, s, 2)
    evs, s = eng.resolve_tick(s, {"Red": call("move", to="Bridge")})
    assert s.idle_ticks == 0
    _, s = _idle(eng, s, 2)
    assert s.phase == Phase.FREE_ROAM and s.idle_ticks == 2


def test_waiting_and_talking_still_stall():
    eng, s = engine_with(roles=ROLES, stall_ticks=3)
    evs = []
    for _ in range(3):
        evs, s = eng.resolve_tick(s, {a: call("wait") for a in s.alive_ids()}
                                  | {"Red": call("say", text="hello")})
        s.agents["Red"].chatter_left = 3  # keep the pool full: this is about the stall rule
    assert [e.payload["reason"] for e in evs if e.type == "meeting_started"] == ["stall"]


def test_waiting_counts_as_idle():
    eng, s = engine_with(roles=ROLES, stall_ticks=2)
    evs, s = eng.resolve_tick(s, {a: call("wait", ticks=1) for a in s.agents})
    assert s.idle_ticks == 1


def test_activity_after_stall_meeting_gives_a_fresh_start():
    eng, s = engine_with(roles=ROLES, stall_ticks=2)
    _, s = _idle(eng, s, 2)
    s = _end_meeting(s)
    _, s = eng.resolve_tick(s, {"Red": call("move", to="Bridge")})
    assert not s.stall_meeting
    evs, s = _idle(eng, s, 2)
    assert s.outcome is None
    assert [e.payload["reason"] for e in evs if e.type == "meeting_started"] == ["stall"]


def test_stall_off_when_zero():
    eng, s = engine_with(roles=ROLES, stall_ticks=0)
    evs, s = _idle(eng, s, 30)
    assert s.phase == Phase.FREE_ROAM and s.idle_ticks == 0
    assert not any(e.type in ("idle_tick", "meeting_started") for e in evs)


# -- report a death from the life monitor --

def test_report_death_at_life_monitor():
    eng, s = engine_with(positions={"Red": "Infirmary"}, roles=ROLES, bodies={"Cyan": "Bridge"})
    types = [o.type for o in eng.allowed_actions(s, "Red")]
    assert "report_death" in types
    assert "report_death" not in [o.type for o in eng.allowed_actions(s, "Blue")]  # not at a monitor
    evs, s = eng.resolve_tick(s, {"Red": call("report_death")})
    started = next(e for e in evs if e.type == "meeting_started")
    assert started.payload["reason"] == "monitor" and started.payload["body"] == "Cyan"
    assert started.payload["caller"] == "Red"
    assert s.agents["Red"].emergency_left == 1  # not the emergency button
    assert s.announced_out == ["Cyan"]
    s = _end_meeting(s)
    assert "report_death" not in [o.type for o in eng.allowed_actions(s, "Red")]  # already announced


def test_report_death_needs_an_unannounced_death():
    eng, s = engine_with(positions={"Red": "Infirmary"}, roles=ROLES)
    assert "report_death" not in [o.type for o in eng.allowed_actions(s, "Red")]


def test_report_death_off_while_comms_down():
    eng, s = engine_with(positions={"Red": "Infirmary"}, roles=ROLES, bodies={"Cyan": "Bridge"},
                         sabotages={"comms": {}})
    assert "report_death" not in [o.type for o in eng.allowed_actions(s, "Red")]


# -- who a player knows is out --

def _events(eng, s, new):
    from tip.core.events import Event
    out = []
    for i, ne in enumerate(new):
        ev = Event(seq=1000 + i, **ne.model_dump())
        out.append(ev)
    return out


def test_known_out_from_meeting_ejection_and_body():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles=ROLES,
                         bodies={"Cyan": "Bridge", "Green": "Engine Room"})
    log = list(seq(eng.setup()))
    evs, s = eng.resolve_tick(s, {})  # Red sees Cyan's body
    log += _events(eng, s, evs)
    assert known_out(s, log, "Red") == {"Cyan": "dead"}
    assert known_out(s, log, "Blue") == {}  # Blue saw nothing: Green's death is unknown
    log += _events(eng, s, [eng_event(s, "ejected", {"who": "Purple"}, public=True)])
    assert known_out(s, log, "Blue") == {"Purple": "ejected"}
    alive = [a for a in s.agents if a not in ("Cyan", "Green", "Purple")]
    log += _events(eng, s, [eng_event(s, "meeting_started", {
        "caller": "Red", "reason": "report", "body": "Cyan", "alive": alive}, public=True)])
    assert known_out(s, log, "Blue") == {"Purple": "ejected", "Cyan": "dead", "Green": "dead"}


def test_known_out_ignores_redacted_names():
    eng, s = engine_with(roles=ROLES)
    log = _events(eng, s, [eng_event(s, "collapsed", {"who": "someone"}, visible_to=("Red",))])
    assert known_out(s, log, "Red") == {}


def eng_event(s, type_, payload, public=False, visible_to=()):
    from tip.core.events import NewEvent
    return NewEvent(tick=s.tick, phase=s.phase, type=type_, payload=payload, public=public,
                    visible_to=visible_to)


def test_roster_marks_players_known_out():
    eng, s = engine_with(roles=ROLES, bodies={"Cyan": "Bridge"})
    log = _events(eng, s, [eng_event(s, "ejected", {"who": "Purple"}, public=True)])
    inp = make_prompt_inputs(eng, s, "Red", events=log)
    inp = inp.model_copy(update={"players": list(s.agents)})
    user = PromptTemplate(_texts()).render(inp, 1).user
    line = next(ln for ln in user.splitlines() if ln.startswith("Players:"))
    assert "Purple: voted out" in line
    assert "Cyan:" not in line  # Red has not learned of Cyan's death


def _texts():
    from tests.helpers import DATA_DIR
    from tip.agents.prompt import prompt_store
    return prompt_store(DATA_DIR).snapshot()


# -- rules text --

def test_rules_text_stall_line_and_never_assume():
    eng, s = engine_with(roles=ROLES, stall_ticks=15)
    text = MODES.get("classic")().rules_text(eng.cfg, _texts())
    assert "If nobody does anything for 15 ticks in a row" in text
    assert "Never assume it has ended" in text
    eng, s = engine_with(roles=ROLES, stall_ticks=0)
    text = MODES.get("classic")().rules_text(eng.cfg, _texts())
    assert "ticks in a row" not in text and "${stall_rule}" not in text
