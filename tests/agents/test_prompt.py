import ast
import asyncio
import re
import shutil
from pathlib import Path

import pytest

from tests.helpers import (COLORS, DATA_DIR, call, engine_with, make_config, make_prompt_inputs,
                           only_impostors, start_meeting)
from tip.agents.prompt import (PROMPTS, EventRenderer, PromptInputs, default_renderer,
                               load_event_templates, prompt_store, render_event)
from tip.agents.prompt.template import strip_comments
from tip.core.config import SeatConfig, load_match_config
from tip.core.events import Phase
from tip.core.log import MatchLog
from tip.core.registry import EVENT_TEXT, load_plugins
from tip.perception.observe import ObservedEvent
from tip.runner.match import MatchRunner, build_seats
from tip.runner.preflight import validate_config

PROMPT_DIR = Path(__file__).resolve().parents[2] / "src" / "tip" / "agents" / "prompt"

# Perception/public types emitted in src/tip/rules that a bots match may not exercise. Derived by
# grepping `ctx.event(`, `perceive(ctx, "...")`, `ev("...")` and `_event(` across src/tip/rules
# for events with `visible_to`/`public` set, minus the types bots-classic seeds 1-5 produced.
EXTRA_OBSERVABLE = {"message_received", "sabotage_fixed", "inspection_result", "objective_assigned",
                    "seen_vent_exit", "seen_visual_task", "seen_corridor", "passed_in_corridor"}


def _template(texts=None):
    load_plugins()
    return PROMPTS.get("default")(texts if texts is not None else prompt_store(DATA_DIR).snapshot())


def _render(inp: PromptInputs, texts=None):
    return _template(texts).render(inp, 1)


def _ev(type_: str, payload: dict, actor=None, tick=3) -> ObservedEvent:
    return ObservedEvent(seq=1, tick=tick, phase=Phase.FREE_ROAM, type=type_, actor=actor,
                         payload=payload)


def _known_types() -> set[str]:
    templates = load_event_templates(prompt_store(DATA_DIR).get("event_text.yaml"))
    base = {k for k in templates if re.fullmatch(r"[a-z]\w*", k)}  # not variants / item formats
    return base | set(EVENT_TEXT.names())


def test_every_observable_event_has_renderer(tmp_path):
    load_plugins()
    cfg = load_match_config(DATA_DIR / "matches" / "bots-classic.yaml", data_dir=DATA_DIR)
    runner = MatchRunner(cfg, build_seats(cfg), MatchLog.create(tmp_path, cfg), data_dir=DATA_DIR)
    asyncio.run(runner.run())
    renderer = EventRenderer(load_event_templates(prompt_store(DATA_DIR).get("event_text.yaml")))
    known = _known_types()
    observable = [e for e in runner.log.events() if e.public or e.visible_to]
    assert observable
    for e in observable:
        assert e.type in known, e.type
        ob = ObservedEvent(seq=e.seq, tick=e.tick, phase=e.phase, type=e.type, actor=e.actor,
                           payload=e.payload)
        for viewer in e.visible_to or ("Red",):
            line = renderer.render(ob, viewer)
            assert "${" not in line and "{" not in line, line  # filled, not the JSON fallback
    assert EXTRA_OBSERVABLE <= known


def test_render_uses_perceived_name_under_lights():
    line = render_event(_ev("seen_enter", {"who": "someone", "from": "Bridge"}), "Blue")
    assert "someone" in line and "Bridge" in line
    assert not any(c in line for c in ("Red", "Green", "Yellow", "Orange", "Purple", "Cyan", "White"))


def test_render_viewer_is_you_and_spectator_is_not():
    ev = _ev("meeting_speech", {"who": "Blue", "text": "Blue was in Bridge"})
    mine = render_event(ev, "Blue")
    assert "you" in mine.lower() and mine.count("Blue") == 1  # speaker becomes "you"; speech text kept
    spectator = render_event(ev, "spectator")
    assert spectator.count("Blue") == 2 and "you" not in spectator.lower()


def test_render_variants_lists_and_fallback():
    voted = render_event(_ev("votes_revealed", {"votes": {"Blue": "Green", "Red": "skip"}}), "Red")
    assert "Blue: Green" in voted and "you: skip" in voted
    assert "role" not in render_event(_ev("ejected", {"who": "Red"}), "Blue")
    assert "impostor" in render_event(_ev("ejected", {"who": "Red", "role": "impostor"}), "Blue")
    feed = render_event(_ev("camera_feed", {"room": "Bridge", "moves": [
        {"who": "Red", "from": "Bridge", "to": "Mess Hall"}]}), "Blue")
    assert "Red" in feed and "Mess Hall" in feed
    window = render_event(_ev("inspection_result", {"victim": "Red", "death_window": [2, 5],
                                                    "moved": True}), "Blue")
    assert "2" in window and "5" in window and "moved" in window
    assert render_event(_ev("mystery", {"x": 1}), "Blue") == '[tick 3] mystery: {"x":1}'


def test_empty_template_omits_event_and_code_renderer_wins(monkeypatch):
    r = EventRenderer({"seen_hide": "", "seen_enter": "${who} came in"})
    assert r.render(_ev("seen_hide", {"who": "Red"}), "Blue") == ""
    assert "Red came in" in r.render(_ev("seen_enter", {"who": "Red", "from": "X"}), "Blue")
    # registered for this test only; monkeypatch removes it afterwards
    monkeypatch.setitem(EVENT_TEXT._items, "_test_code", lambda ev, viewer: f"code {viewer}")
    r = EventRenderer({"_test_code": "yaml"})
    assert "code Blue" in r.render(_ev("_test_code", {}), "Blue")


def test_prompt_identical_across_adapters():
    eng, s = engine_with()
    a = make_prompt_inputs(eng, s, "Blue", seat=SeatConfig(color="Blue", adapter="random"))
    b = make_prompt_inputs(eng, s, "Blue", seat=SeatConfig(
        color="Blue", adapter="openai_compat", endpoint="local", options={"model": "Qwen"}))
    assert _render(a) == _render(b)


@pytest.mark.parametrize("kind", ["free_roam", "speak", "reply", "hand", "vote"])
def test_prompt_never_mentions_seat_type(kind):
    if kind == "free_roam":
        eng, s = engine_with()
    else:
        eng, s, _ = start_meeting()
    inp = make_prompt_inputs(eng, s, "Blue", kind=kind, seat=SeatConfig(
        color="Blue", adapter="cli_subprocess", traits="Calm.", vote_evidence_threshold=60))
    p = _render(inp)
    text = p.system + "\n" + p.user
    for word in ("openai", "claude", "human", "cli", "scripted", "random", "Qwen"):
        assert not re.search(rf"\b{word}\b", text, re.IGNORECASE), word


def test_prompt_has_no_world_truth():
    eng, s = engine_with(roles=only_impostors("Red", "Orange"), positions={"Red": "Bridge"})
    inp = make_prompt_inputs(eng, s, "Blue")
    p = _render(inp)
    text = p.system + "\n" + p.user
    assert "Red" not in text
    rest = (text.replace(inp.rules_text, "").replace(inp.observation.briefing, "")
            .replace("The Impostor Protocol", ""))  # the game's title
    assert "impostor" not in rest.lower()


def test_prompt_sections_and_kinds():
    eng, s, _ = start_meeting()
    inp = make_prompt_inputs(eng, s, "Blue", kind="vote", reason="meeting_vote",
                             memory_text="[tick 1] Red said hi")
    p = _render(inp)
    assert "## What you remember" in p.user and "Red said hi" in p.user
    assert "## Meeting" in p.user and "Allowed actions" not in p.user
    assert '"vote"' in p.system and "Your notes on players" not in p.user
    eng, s = engine_with()
    s.beliefs["Blue"] = {"Red": {"suspicion": 40, "trust": 10, "note": "near the body"}}
    free = _render(make_prompt_inputs(eng, s, "Blue"))
    assert "## Allowed actions" in free.user and "do_task" in free.user
    assert "near the body" in free.user and "## Meeting" not in free.user
    assert "## What you remember" not in free.user  # empty section dropped with its heading
    assert free.id == 1


def test_vote_threshold_line():
    eng, s = engine_with()
    seat = SeatConfig(color="Blue", vote_evidence_threshold=70)
    assert "at least 70/100" in _render(make_prompt_inputs(eng, s, "Blue", seat=seat)).system
    assert "/100; otherwise" not in _render(make_prompt_inputs(eng, s, "Blue")).system


def test_error_line():
    eng, s = engine_with()
    p = _render(make_prompt_inputs(eng, s, "Blue", error="free roam needs an `action`"))
    assert "Your previous answer was rejected: free roam needs an `action`. Answer again." in p.user


def test_preflight_unknown_template():
    with pytest.raises(ValueError, match="template 'nope'"):
        validate_config(make_config(1, prompt={"template": "nope"}))
    assert validate_config(make_config(1), data_dir=DATA_DIR) == []


def _copy_prompts(tmp_path):
    shutil.copytree(DATA_DIR / "prompts", tmp_path / "prompts")
    shutil.rmtree(tmp_path / "prompts" / "custom")
    return prompt_store(tmp_path)


def test_custom_prompt_text_used_and_reset(tmp_path):
    store = _copy_prompts(tmp_path)
    eng, s = engine_with()
    inp = make_prompt_inputs(eng, s, "Blue")
    store.set("system.md", "CUSTOM ${rules}")
    assert _render(inp, store.snapshot()).system.startswith("CUSTOM")
    store.reset("system.md")
    assert _render(inp, store.snapshot()) == _render(inp)


def test_custom_event_text(tmp_path):
    store = _copy_prompts(tmp_path)
    ev = _ev("seen_enter", {"who": "Red", "from": "Bridge"})
    text = store.get("event_text.yaml")
    assert "\nseen_enter:" in text
    store.set("event_text.yaml", text.replace("\nseen_enter:", "\nold_seen_enter:", 1)
              + '\nseen_enter: "${who} burst in from ${from}"\n')
    custom = EventRenderer(load_event_templates(store.get("event_text.yaml")))
    assert "Red burst in from Bridge" in custom.render(ev, "Blue")
    assert "burst" not in render_event(ev, "Blue")


def test_unknown_placeholder_kept(tmp_path):
    store = _copy_prompts(tmp_path)
    store.set("user.md", store.get("user.md") + "\nExtra: ${nope}\n")
    eng, s = engine_with()
    p = _render(make_prompt_inputs(eng, s, "Blue", data_dir=tmp_path), store.snapshot())
    assert "Extra: ${nope}" in p.user
    warnings = validate_config(make_config(1), data_dir=tmp_path)
    assert any("nope" in w and "user.md" in w for w in warnings)


def _docstrings(tree) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


@pytest.mark.parametrize("name", ["template.py", "render.py"])
def test_no_wording_in_python(name):
    tree = ast.parse((PROMPT_DIR / name).read_text(encoding="utf-8"))
    skip = _docstrings(tree)
    sentence = re.compile(r"[A-Za-z]+[ ,]+[A-Za-z]+ [A-Za-z]+")
    bad = [n.value for n in ast.walk(tree)
           if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip
           and len(n.value) > 40 and sentence.search(n.value)]
    assert bad == []


# -- review fixes --

def test_tasks_show_step_and_next_room():
    from tests.helpers import call
    eng, s = engine_with(positions={"Blue": "Comms Array"}, tasks={"Blue": ["telemetry", "harvest"]})
    user = _render(make_prompt_inputs(eng, s, "Blue")).user
    assert "telemetry (step 1 of 2, Comms Array)" in user
    assert "harvest (step 1 of 1, Hydroponics)" in user
    for _ in range(5):  # telemetry needs 2 ticks per step
        if s.agents["Blue"].tasks[0].step == 1:
            break
        _, s = eng.resolve_tick(s, {"Blue": call("do_task", station="comms_download")}
                                if s.agents["Blue"].intent is None else {})
    assert s.agents["Blue"].tasks[0].step == 1
    assert "telemetry (step 2 of 2, Bridge)" in _render(make_prompt_inputs(eng, s, "Blue")).user


def test_task_format_is_data(tmp_path):
    store = _copy_prompts(tmp_path)
    store.set("formats.yaml", store.get("formats.yaml").replace(
        'task: "${task} (step ${step} of ${steps}, ${room})"', 'task: "${task} @ ${station}"'))
    eng, s = engine_with(tasks={"Blue": ["telemetry"]})
    user = _render(make_prompt_inputs(eng, s, "Blue", data_dir=tmp_path), store.snapshot()).user
    assert "telemetry @ comms_download" in user


@pytest.mark.parametrize("templates, ev, viewer, expected", [
    ({"t[a=1,b]": "both ${a}", "t[a=1]": "only a", "t": "base"},
     _ev("t", {"a": 1, "b": "x"}), "Blue", "[tick 3] both 1"),
    ({"t[a=1,b]": "both", "t[a=1]": "only a", "t": "base"}, _ev("t", {"a": 1}), "Blue", "only a"),
    ({"t[a=1,b]": "both", "t[a=1]": "only a", "t": "base"}, _ev("t", {"a": 2, "b": 1}), "Blue",
     "base"),
    ({"t[flag=true]": "on", "t": "off"}, _ev("t", {"flag": True}), "Blue", "on"),
    ({"t[actor=_you]": "mine", "t": "theirs"}, _ev("t", {}, actor="Blue"), "Blue", "mine"),
    ({"t[actor=_you]": "mine", "t": "theirs"}, _ev("t", {}, actor="Red"), "Blue", "theirs"),
    ({"_line": "T${tick}| ${line}", "_you": "YOU", "t": "${who} left"},
     _ev("t", {"who": "Blue"}), "Blue", "T3| YOU left"),
    ({"t": "map: ${payload}"}, _ev("t", {"Mess Hall": 5, "Bridge": 1}), "Blue",
     "map: Mess Hall: 5, Bridge: 1"),
])
def test_event_variants_overrides_and_payload(templates, ev, viewer, expected):
    templates = {"_line": "[tick ${tick}] ${line}", **templates}
    line = EventRenderer(templates).render(ev, viewer)
    assert line.endswith(expected), line


def test_own_role_and_tasks_read_as_yours():
    role = render_event(_ev("role_assigned", {"role": "crew"}, actor="Blue"), "Blue")
    assert "Your role: crew." in role
    team = render_event(_ev("role_assigned", {"role": "impostor", "partners": ["Blue"]},
                            actor="Red"), "Blue")
    assert "Role of Red: impostor" in team and "you" in team
    tasks = render_event(_ev("tasks_assigned", {"tasks": [
        {"task_id": "harvest", "fake": False, "steps": 1}]}, actor="Blue"), "Blue")
    assert "Your tasks: harvest" in tasks


def test_phase_wording_matches_right_now():
    eng, s = engine_with()
    line = render_event(_ev("phase_changed", {"phase": "free_roam"}), "Blue")
    user = _render(make_prompt_inputs(eng, s, "Blue")).user
    assert "free roam" in line and "Phase: free roam." in user and "free_roam" not in user


def test_reason_text_from_data():
    eng, s = engine_with()
    assert "You have no action in progress; choose one." in _render(
        make_prompt_inputs(eng, s, "Blue", reason="no_intent")).user
    assert "brand new reason" in _render(
        make_prompt_inputs(eng, s, "Blue", reason="brand_new_reason")).user


def test_rules_reveal_sentence_and_limits():
    eng, s = engine_with()
    inp = make_prompt_inputs(eng, s, "Blue")
    assert "their role stays secret" in inp.rules_text and ": false" not in inp.rules_text
    eng2, s2 = engine_with(reveal_role_on_eject=True)
    assert "their role is announced" in make_prompt_inputs(eng2, s2, "Blue").rules_text
    system = _render(inp).system
    assert "400 characters" in system and "<!--" not in system  # TEXT_MAX; comments not sent


def test_response_examples_use_no_real_ids():
    texts = prompt_store(DATA_DIR).snapshot()
    eng, _ = engine_with()
    real = set(COLORS) | {st.id for sts in eng.map.rooms.values() for st in sts} | set(eng.map.rooms)
    for name, text in texts.items():
        if name.startswith("response_"):
            assert not [r for r in real if re.search(rf"\b{re.escape(r)}\b", text)], name


def test_vote_prompt_lists_alive_players():
    eng, s, _ = start_meeting()
    user = _render(make_prompt_inputs(eng, s, "Blue", kind="vote", reason="meeting_vote")).user
    line = next(ln for ln in user.splitlines() if ln.startswith("Alive players"))
    assert all(c in line for c in s.alive_ids())


def test_preflight_event_text_bad_yaml_and_warnings(tmp_path):
    store = _copy_prompts(tmp_path)
    good = store.get("event_text.yaml")
    store.set("event_text.yaml", "seen_enter: [unclosed")
    with pytest.raises(ValueError, match="event_text.yaml"):
        validate_config(make_config(1), data_dir=tmp_path)
    store.set("event_text.yaml", good + '\n"nosuch[x]": "a"\nnosuch.items: "b"\n'
              'seen_hide: "${who} hid ${bogus}"\npassed_in_corridor: "${who} ${between_2} ${tick}"\n')
    warnings = validate_config(make_config(1), data_dir=tmp_path)
    assert any("nosuch[x]" in w for w in warnings) and any("nosuch.items" in w for w in warnings)
    assert any("seen_hide" in w and "${bogus}" in w for w in warnings)
    assert not any("passed_in_corridor" in w for w in warnings)
    store.set("formats.yaml", "task: [unclosed")
    with pytest.raises(ValueError, match="formats.yaml"):
        validate_config(make_config(1), data_dir=tmp_path)


def test_preflight_tolerates_bare_template_plugin(monkeypatch):
    class Bare:
        def __init__(self, texts):
            pass

    monkeypatch.setitem(PROMPTS._items, "bare", Bare)
    assert validate_config(make_config(1, prompt={"template": "bare"}), data_dir=DATA_DIR) == []


def test_default_renderer_for_data_dir(tmp_path):
    store = _copy_prompts(tmp_path)
    store.set("event_text.yaml", store.get("event_text.yaml") + '\nseen_hide: "${who} ducked"\n')
    ev = _ev("seen_hide", {"who": "Red"})
    assert "Red ducked" in default_renderer(tmp_path).render(ev, "Blue")
    assert default_renderer(tmp_path) is default_renderer(tmp_path)
    assert "ducked" not in default_renderer().render(ev, "Blue")


def test_system_prefix_shared_across_agents():
    eng, s = engine_with(roles=only_impostors("Yellow", "Orange"))
    a = _render(make_prompt_inputs(eng, s, "Blue", seat=SeatConfig(
        color="Blue", traits="Calm and careful.", vote_evidence_threshold=70))).system
    b = _render(make_prompt_inputs(eng, s, "Yellow", seat=SeatConfig(
        color="Yellow", traits="Loud and bold."))).system
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    common = a[:n]
    inp = make_prompt_inputs(eng, s, "Blue")
    assert inp.rules_text in common and inp.map_text in common
    assert "## How to answer" in common
    assert "Calm" not in common and "You are the player Blue" not in common
    for needle in ("You are the player Blue", "Calm and careful.", "at least 70/100"):
        assert a.index(needle) >= a.index(inp.map_text)


def test_rules_text_strips_editing_comments(tmp_path):
    store = _copy_prompts(tmp_path)
    store.set("rules_classic.md", "<!-- secret note -->\nRules for ${players} players.\n")
    eng, s = engine_with()
    inp = make_prompt_inputs(eng, s, "Blue", data_dir=tmp_path)
    assert inp.rules_text == "Rules for 8 players."
    assert "secret note" not in _render(inp, store.snapshot()).system


# -- self-naming (Task 7) --

def _named_inputs(kind="free_roam", reason="no_intent", names=None):
    eng, s = engine_with()
    inp = make_prompt_inputs(eng, s, "Blue", kind=kind, reason=reason)
    return inp.model_copy(update={"players": list(COLORS),
                                  "names": {"Red": "Vex"} if names is None else names})


def test_roster_shows_names_and_you():
    p = _render(_named_inputs(names={"Red": "Vex", "Blue": "Ash", "Green": "Green"}))
    roster = next(line for line in p.user.splitlines() if "Vex (Red)" in line)
    assert "you" in roster and "Ash" not in roster and "(Green)" not in roster
    assert "Green" in roster and "White" in roster
    assert "Ash" in p.system  # the viewer's own public name


def test_roster_absent_without_players():
    eng, s = engine_with()
    assert "(Red)" not in _render(make_prompt_inputs(eng, s, "Blue")).user


def test_event_lines_use_names():
    r = EventRenderer(load_event_templates(prompt_store(DATA_DIR).get("event_text.yaml")),
                      names={"Red": "Vex", "Blue": "Ash"})
    assert "Vex entered" in r.render(_ev("seen_enter", {"who": "Red", "from": "Bridge"}), "Green")
    assert "You" in r.render(_ev("seen_enter", {"who": "Blue", "from": "Bridge"}), "Blue")
    speech = r.render(_ev("meeting_speech", {"who": "Red", "text": "Red was here"}), "Green")
    assert "Vex" in speech and "Red was here" in speech
    named = r.render(_ev("agent_named", {"agent": "Red", "name": "Vex", "fallback": False},
                         actor="Red"), "Green")
    assert "Red" in named and "Vex" in named
    mine = r.render(_ev("agent_named", {"agent": "Blue", "name": "Ash", "fallback": False},
                        actor="Blue"), "Blue")
    assert "Ash" in mine and "Blue" not in mine


def test_name_prompt_wording():
    inp = _named_inputs(kind="name", reason="naming").model_copy(
        update={"reserved_names": ["crew", "impostor", "skip", "nobody"]})
    p = _render(inp)
    assert '"name"' in p.system and "public" in p.system.lower()
    assert "20" in p.system
    assert "crew, impostor, skip, nobody" in p.system  # ${reserved_names}
    assert "Vex" not in p.system  # taken names are per player: user text only (P3-O)
    taken = [line for line in p.user.splitlines() if "Vex" in line and "(Red)" not in line]
    assert taken, p.user
    assert "Allowed actions" not in p.user
    other = _render(inp.model_copy(update={"names": {"Red": "Vex", "Green": "Tamsin"}}))
    assert other.system == p.system
    roam = _render(_named_inputs())
    assert not [line for line in roam.user.splitlines() if "Vex" in line and "(Red)" not in line]


def test_lists_show_names(tmp_path):
    from tests.helpers import call
    eng, s, _ = start_meeting()
    s.beliefs["Blue"] = {"Red": {"suspicion": 40}}
    inp = make_prompt_inputs(eng, s, "Blue", kind="speak", reason="meeting_speak")
    inp = inp.model_copy(update={"players": list(COLORS), "names": {"Red": "Vex"}})
    user = _render(inp).user
    for label in ("Called by", "Alive players", "Speaking order"):
        line = next(ln for ln in user.splitlines() if ln.startswith(label))
        assert "Vex (Red)" in line, line
    rotation = next(ln for ln in user.splitlines() if ln.startswith("Speaking order"))
    assert "you" in rotation and "Blue" not in rotation
    assert "- Vex (Red):" in user  # beliefs section
    eng, s = engine_with()
    inp = make_prompt_inputs(eng, s, "Blue").model_copy(
        update={"players": list(COLORS), "names": {"Red": "Vex"}})
    user = _render(inp).user
    here = next(ln for ln in user.splitlines() if ln.startswith("Also here"))
    assert "Vex (Red)" in here
    say = next(ln for ln in user.splitlines() if ln.startswith("- say"))
    assert "Vex (Red)" in say


def _session_inp(kind="free_roam", **kw):
    eng, s = engine_with()
    inp = make_prompt_inputs(eng, s, "Blue", kind=kind)
    return inp.model_copy(update=kw)


def test_session_texts_rendered_when_asked():
    p = _render(_session_inp(session=True, new_events="[tick 3] X saw Y",
                             memory_text="[tick 1] Red said hi"))
    assert p.session is not None
    assert "## How to answer" not in p.session.system
    vote = _render(_session_inp(kind="vote", session=True))
    assert p.session.system == vote.session.system
    for text in (p.session.start, vote.session.turn):
        assert "Reply with exactly one JSON object" in text
    assert "## What you remember" in p.session.start
    assert "[tick 1] Red said hi" in p.session.start
    assert "## What you remember" not in p.session.turn
    assert "[tick 3] X saw Y" in p.session.turn
    assert "## Right now" in p.session.turn


def test_session_turn_matches_user_prompt_body():
    def body(name):
        text = (DATA_DIR / "prompts" / "defaults" / name).read_text(encoding="utf-8")
        span = text[text.index("## Right now"):]
        return span[:span.index("${actions}") + len("${actions}")]

    assert "## Allowed actions" in body("session_turn.md")
    assert body("session_turn.md") == body("user.md")


def test_no_session_texts_by_default():
    plain = _render(_session_inp())
    asked = _render(_session_inp(session=True))
    assert plain.session is None
    assert (plain.system, plain.user) == (asked.system, asked.user)


def test_session_turn_on_retry():
    p = _render(_session_inp(session=True, error="bad json", new_events=""))
    assert "Your previous answer was rejected: bad json" in p.session.turn
    assert "## Since your last turn" not in p.session.turn


def test_missing_session_texts_render_empty():
    texts = {k: v for k, v in prompt_store(DATA_DIR).snapshot().items()
             if not k.startswith("session_")}
    p = _render(_session_inp(session=True, new_events="x"), texts)
    assert p.session.start == "" and p.session.turn == ""


def test_walked_into_renders_for_the_walker():
    from tip.agents.prompt.render import render_event
    from tip.perception.observe import ObservedEvent
    ev = ObservedEvent(seq=1, tick=7, phase="free_roam", type="walked_into", actor=None,
                       payload={"room": "Bridge", "from": "Mess Hall"})
    assert render_event(ev, "Red") == "[tick 7] You walked into Bridge from Mess Hall."


# -- characters and introductions --

def _default_text(name):
    return strip_comments(prompt_store(DATA_DIR).get(name)).strip()


def test_name_prompt_asks_backstory_only_when_needed():
    base = _named_inputs(kind="name", reason="naming")
    backstory, secret = _default_text("character_backstory.md"), _default_text("character_secret.md")
    none = _render(base).system
    assert backstory not in none and secret not in none and '"backstory"' not in none
    one = _render(base.model_copy(update={"needs": ["backstory"]})).system
    assert backstory in one and secret not in one
    both = _render(base.model_copy(update={"needs": ["backstory", "secret"]})).system
    assert backstory in both and secret in both
    other = _render(_named_inputs().model_copy(update={"needs": ["backstory"]})).system
    assert backstory not in other  # only the naming step asks


def test_backstory_prompt_has_no_examples():
    for name in ("character_backstory.md", "character_secret.md"):
        text = _default_text(name).lower()
        for banned in ("e.g.", "for example", "such as", "like a"):
            assert banned not in text, (name, banned)
        assert re.findall(r'"\w+": "([^"]*)"', text) in (["<your backstory>"], ["<your secret>"])


def test_character_in_system_text():
    inp = _named_inputs().model_copy(update={"character": "I came aboard to start over.",
                                             "secret": "I want the crew gone."})
    system = _render(inp).system
    section = system.split("## Your character")[1]
    assert "I came aboard to start over." in section
    assert "Your secret, known only to you: I want the crew gone." in section
    assert _default_text("character_rules.md") in section
    assert "## Your character" not in _render(_named_inputs()).system
    only = _render(_named_inputs().model_copy(update={"character": "Story."})).system
    assert "known only to you" not in only and "Story." in only


def test_introductions_in_system_text():
    inp = _named_inputs(names={"Red": "Vex", "Blue": "Ash"}).model_copy(
        update={"introductions": [("Red", "Hello all."), ("Blue", "I am new."), ("Green", "")]})
    section = _render(inp).system.split("## Introductions")[1]
    lines = [line for line in section.splitlines() if line.startswith("- ")]
    assert lines == ["- Vex (Red): “Hello all.”", "- you: “I am new.”"]
    assert "Every player introduced themselves to everyone:" in section
    assert "## Introductions" not in _render(_named_inputs()).system
    passed = inp.model_copy(update={"introductions": [("Red", "")]})
    assert "## Introductions" not in _render(passed).system


def test_introduce_response_format():
    p = _render(_named_inputs(kind="introduce", reason="introductions"))
    assert "600" in p.system and "${speech_cap}" not in p.system and '"speech"' in p.system


def test_character_reaches_session_system():
    inp = _named_inputs().model_copy(update={"character": "Story.", "session": True,
                                             "introductions": [("Red", "Hi.")]})
    p = _render(inp)
    assert "Story." in p.session.system and "Hi." in p.session.system


def test_preflight_warns_unknown_placeholder_in_character_text(tmp_path):
    store = _copy_prompts(tmp_path)
    store.set("character_backstory.md",
              store.get("character_backstory.md") + chr(10) + "Extra: ${nope}" + chr(10))
    warnings = validate_config(make_config(1), data_dir=tmp_path)
    assert any("nope" in w and "character_backstory.md" in w for w in warnings)


HINT = "Finishing real task work can sometimes bring unexpected benefits."


def test_rules_text_power_hint_only_when_powers_on_and_no_power_named():
    eng, s = engine_with()
    on = make_prompt_inputs(eng, s, "Blue").rules_text
    assert HINT in on
    eng, s = engine_with(powers=False)
    off = make_prompt_inputs(eng, s, "Blue").rules_text
    assert HINT not in off and "\n\n\n" not in off and "${" not in off
    for text in (on, off):
        for name in ("tracking", "bug", "camera hack", "cloak", "nanobot", "last words", "power"):
            assert name not in text.lower()


def test_rules_text_impostor_task_sentence_follows_setting():
    eng, s = engine_with()
    assert "for real" in make_prompt_inputs(eng, s, "Blue").rules_text
    eng, s = engine_with(impostor_real_tasks=False)
    text = make_prompt_inputs(eng, s, "Blue").rules_text
    assert "for real" not in text and "count for nothing" in text


def test_rules_text_no_benefit_wording_when_powers_off():
    eng, s = engine_with(powers=False, impostor_real_tasks=True)
    assert "benefit" not in make_prompt_inputs(eng, s, "Blue").rules_text


# -- room talk --

def _talk_lines(viewer, calls, setup=None, positions=None, **kw):
    """The event lines `viewer` reads after `calls` resolve in one tick (everyone in the Bridge)."""
    from tests.helpers import seq
    from tip.perception.observe import build_observation
    room = {c: "Bridge" for c in COLORS}
    eng, s = engine_with(positions=positions or room, **kw)
    if setup:
        setup(s)
    evs, s = eng.resolve_tick(s, calls)
    log = seq(evs)
    obs = build_observation(s, log, viewer)
    renderer = default_renderer()
    return [render_event(e, viewer, renderer) for e in obs.events if e.type in ("said", "seen_talking")]


def test_free_messages_line_shows_pool_and_next_refill():
    eng, s = engine_with(chatter_pool=5, chatter_refill_ticks=2)
    me = s.agents["Blue"]
    me.chatter_left, me.chatter_clock = 3, s.tick
    assert "Free messages left: 3 (next one in 2 tick(s))" in _render(
        make_prompt_inputs(eng, s, "Blue")).user
    me.chatter_clock = s.tick - 1  # the refill lands at the end of this tick
    assert "Free messages left: 3 (next one in 1 tick(s))" in _render(
        make_prompt_inputs(eng, s, "Blue")).user
    me.chatter_left, me.chatter_clock = 0, s.tick
    assert "Free messages left: 0 (next one in 2 tick(s))" in _render(
        make_prompt_inputs(eng, s, "Blue")).user


def test_free_messages_line_when_pool_is_full():
    eng, s = engine_with()
    user = _render(make_prompt_inputs(eng, s, "Blue")).user
    assert "Free messages left: 3 (the most you can hold)" in user
    assert "next one in" not in user


def test_free_messages_line_is_not_full_without_refill_info():
    """A caller that gives no refill ticks must not make a part-empty pool read as full."""
    from tip.perception.observe import build_observation
    eng, s = engine_with(chatter_pool=3)
    s.agents["Blue"].chatter_left, s.agents["Blue"].chatter_clock = 1, s.tick
    inp = make_prompt_inputs(eng, s, "Blue")
    inp = inp.model_copy(update={"observation": build_observation(
        s, [], "Blue", chatter_pool=eng.cfg.rules.chatter_pool)})
    assert inp.observation.self_view.chatter_next is None
    assert "the most you can hold" not in _render(inp).user
    s.agents["Blue"].chatter_left, s.agents["Blue"].chatter_clock = 3, None
    inp = inp.model_copy(update={"observation": build_observation(
        s, [], "Blue", chatter_pool=eng.cfg.rules.chatter_pool)})
    assert "Free messages left: 3 (the most you can hold)" in _render(inp).user


def test_rules_text_has_the_talking_paragraph_with_numbers():
    eng, s = engine_with(chatter_pool=4, chatter_refill_ticks=3)
    rules = make_prompt_inputs(eng, s, "Blue").rules_text
    assert ("Talking: in free roam you may add one message to any turn without using your action: "
            "to everyone in your room, or to one person, openly or privately (others see that you "
            "whispered, not what). You have 4 free messages; one comes back every 3 ticks. With "
            "none left, talking uses your action. Someone spoken to directly may answer once "
            "right away.") in rules
    assert "${" not in rules and "private messages" not in rules


def test_quick_reply_prompt_renders():
    eng, s = engine_with()
    p = _render(make_prompt_inputs(eng, s, "Blue", kind="quick_reply", reason="spoken_to"))
    assert "Someone spoke to you directly. You may answer once now." in p.user
    assert "${" not in p.user + p.system
    assert '"say"' in p.system and "Allowed actions" in p.user
    assert "do_task" in p.user or "wait" in p.user  # an optional new action is possible


def test_free_roam_prompt_explains_say_not_old_message_types():
    eng, s = engine_with()
    system = _render(make_prompt_inputs(eng, s, "Blue")).system
    assert '"say"' in system and "accuse_privately" not in system


def test_wants_to_talk_reason_text():
    eng, s = engine_with()
    user = _render(make_prompt_inputs(eng, s, "Blue", reason="wants_to_talk")).user
    assert "You asked to talk; you may add a message now." in user


def test_said_event_lines():
    assert _talk_lines("Green", {"Red": call("say", text="Anyone here?")}) == [
        "[tick 0] Red (to everyone): “Anyone here?”"]
    assert _talk_lines("Green", {"Red": call("say", to="Blue", text="Seen it?")}) == [
        "[tick 0] Red (to Blue): “Seen it?”"]


def test_said_whisper_and_onlooker_lines():
    lines = _talk_lines("Blue", {"Red": call("say", to="Blue", private=True, text="psst")})
    assert lines == ["[tick 0] Red whispered to you: “psst”"]
    assert _talk_lines("Green", {"Red": call("say", to="Blue", private=True, text="psst")}) == [
        "[tick 0] Red whispered something to Blue."]
    mine = _talk_lines("Red", {"Red": call("say", to="Blue", private=True, text="psst")})
    assert mine == ["[tick 0] You whispered to Blue: “psst”"]


def test_said_lines_in_the_dark_and_cloaked():
    from tests.helpers import only_impostors
    dark = _talk_lines("Green", {"Red": call("say", text="who?")}, roles=only_impostors("Red"),
                       sabotages={"lights": {}})
    assert dark == ["[tick 0] someone (to everyone): “who?”"]
    cloaked = _talk_lines("Green", {"Red": call("say", to="Blue", text="boo")},
                          setup=lambda s: s.effects.__setitem__("cloak", {"Red": {"until": 9}}))
    assert cloaked == ["[tick 0] a cloaked figure (to Blue): “boo”"]


def test_shipped_texts_have_no_unknown_placeholders():
    assert validate_config(make_config(1), data_dir=DATA_DIR) == []


def test_free_action_line_is_marked():
    eng, s = engine_with()
    s.agents["Blue"].powers = ["dossier"]
    lines = _render(make_prompt_inputs(eng, s, "Blue")).user
    free = next(ln for ln in lines.splitlines() if ln.startswith("- dossier"))
    assert "(free: does not use your turn)" in free
    plain = next(ln for ln in lines.splitlines() if ln.startswith("- do_task"))
    assert "free: does not use your turn" not in plain


def test_vote_prompt_offers_the_held_vote_power_only_to_its_holder():
    eng, s = engine_with()
    s.agents["Blue"].powers = ["double_vote"]
    mine = _render(make_prompt_inputs(eng, s, "Blue", kind="vote")).system
    assert '- "vote_power"' in mine and "double_vote" in mine.split('- "vote_power"')[-1]
    other = _render(make_prompt_inputs(eng, s, "Green", kind="vote")).system
    assert '- "vote_power"' not in other
    s.agents["Blue"].powers = ["emergency_veto"]
    veto = _render(make_prompt_inputs(eng, s, "Blue", kind="vote")).system
    assert '- "vote_power"' in veto and "emergency_veto" in veto.split('- "vote_power"')[-1]


def test_speak_prompt_offers_show_proof_only_with_an_unshown_record():
    eng, s = engine_with()
    assert "show_proof" not in _render(make_prompt_inputs(eng, s, "Blue", kind="speak")).system
    s.effects["proof"] = {"Blue": {"tick": 2, "room": "Bridge", "with": [], "shown": False}}
    assert '- "show_proof"' in _render(make_prompt_inputs(eng, s, "Blue", kind="speak")).system
    assert "show_proof" not in _render(make_prompt_inputs(eng, s, "Green", kind="speak")).system
    s.effects["proof"]["Blue"]["shown"] = True
    assert "show_proof" not in _render(make_prompt_inputs(eng, s, "Blue", kind="speak")).system


def test_default_deck_holds_every_registered_power():
    from tip.core.registry import POWERS
    load_plugins()
    assert len(POWERS.names()) == 17
    assert sorted(make_config(1).rules.power_deck) == sorted(POWERS.names())


def test_every_power_text_renders_without_leftover_placeholders():
    from tip.core.registry import POWERS
    load_plugins()
    eng, s = engine_with()
    s.agents["Blue"].powers = list(POWERS.names())
    s.effects["proof"] = {"Blue": {"tick": 2, "room": "Bridge", "with": [], "shown": False}}
    for kind in ("free_roam", "vote", "speak"):
        p = _render(make_prompt_inputs(eng, s, "Blue", kind=kind))
        assert "${" not in p.user and "${" not in p.system


def test_powers_yaml_has_found_and_how_for_every_registered_power():
    from tip.core.registry import POWERS
    load_plugins()
    texts = load_event_templates(prompt_store(DATA_DIR).get("powers.yaml"))
    assert len(POWERS.names()) == 17
    for name in POWERS.names():
        for key in (f"{name}_found", f"{name}_how"):
            assert str(texts.get(key, "")).strip(), key
    assert set(make_config(1).rules.power_deck) == set(POWERS.names())


def test_name_prompt_shows_character_words_only_when_given_and_asked():
    words = {"temperament": "gentle", "origins": "Lisbon", "curveballs": "kleptomaniac"}
    base = _named_inputs(kind="name", reason="naming").model_copy(
        update={"needs": ["backstory"], "character_words": words})
    system = _render(base).user
    assert "How you act: gentle" in system and "Where you come from: Lisbon" in system
    assert "Something unusual about you: kleptomaniac" in system
    assert _default_text("character_words.md").split("${")[0].strip()[:30] in system
    assert "${" not in system
    none = _render(base.model_copy(update={"character_words": {}})).user
    assert "How you act" not in none and "keywords" not in none.lower()
    no_backstory = _render(base.model_copy(update={"needs": []})).user
    assert "Lisbon" not in no_backstory
    other = _render(_named_inputs().model_copy(update={"needs": ["backstory"],
                                                       "character_words": words})).user
    assert "Lisbon" not in other


def test_character_words_texts_have_no_examples_and_preflight_clean(tmp_path):
    text = _default_text("character_words.md").lower()
    for banned in ("e.g.", "for example", "such as"):
        assert banned not in text
    cfg = load_match_config(DATA_DIR / "matches" / "bots-classic.yaml", data_dir=DATA_DIR)
    assert validate_config(cfg, DATA_DIR) == []
    store = _copy_prompts(tmp_path)
    store.set("character_words.md", store.get("character_words.md") + "\nExtra: ${nope}\n")
    warnings = validate_config(cfg, tmp_path)
    assert any("nope" in w and "character_words.md" in w for w in warnings)
    store.reset("character_words.md")
    store.set("character_words.yaml", store.get("character_words.yaml") + "\nextra:\n  - a ${nope}\n")
    assert any("nope" in w and "character_words.yaml" in w for w in validate_config(cfg, tmp_path))


def test_meeting_round_line_is_one_based_with_the_total_and_marks_the_last_round():
    def line(rounds_done, total=3, kind="speak"):
        eng, s, _ = start_meeting(meeting_rounds=total)
        s.meeting.round = rounds_done
        if kind == "vote":
            s.phase = Phase.VOTING
        inp = make_prompt_inputs(eng, s, "Blue", kind=kind)
        inp.observation.meeting["rounds"] = total
        return next((ln for ln in _render(inp).user.splitlines()
                     if ln.startswith("Discussion round")), None)

    assert line(0) == "Discussion round: 1 of 3"
    assert line(1) == "Discussion round: 2 of 3"
    assert line(2) == "Discussion round: 3 of 3 (the last round: voting is next)"
    assert line(3, kind="vote") == "Discussion round: Voting"


def test_observation_and_live_view_carry_the_total_rounds():
    from tip.perception.observe import build_observation
    from tip.server.views import _meeting
    eng, s, _ = start_meeting(meeting_rounds=2)
    assert build_observation(s, [], "Blue", meeting_rounds=2).meeting["rounds"] == 2
    assert _meeting(s, 2) == {"caller": "Red", "round": 0, "rounds": 2, "phase": "meeting",
                              "speaking": s.meeting.rotation[0]}


def test_round_line_for_reply_and_hand_turns_after_a_round_ends_never_exceeds_the_total():
    from tip.agents.prompt.template import _round_text
    formats = {"round": "${round} of ${rounds}",
               "round_last": "${round} of ${rounds} (the last round: voting is next)",
               "round_voting": "voting"}
    last = "3 of 3 (the last round: voting is next)"
    # the last speaker of the last round has spoken: round counter is 3, phase still meeting
    assert _round_text(formats, {"round": 3, "rounds": 3, "phase": "meeting"}) == last
    assert _round_text(formats, {"round": 2, "rounds": 3, "phase": "meeting"}) == last
    assert _round_text(formats, {"round": 1, "rounds": 3, "phase": "meeting"}) == "2 of 3"
    assert _round_text(formats, {"round": 3, "rounds": 3, "phase": "voting"}) == "voting"
    assert _round_text({}, {"round": 3, "rounds": 3, "phase": "voting"}) == "Voting"


def test_ai_prompt_says_voting_during_the_vote():
    eng, s, _ = start_meeting(meeting_rounds=2)
    s.phase = Phase.VOTING
    s.meeting.round = 2
    inp = make_prompt_inputs(eng, s, "Blue", kind="vote")
    inp.observation.meeting["rounds"] = 2
    line = next(ln for ln in _render(inp).user.splitlines() if ln.startswith("Discussion round"))
    assert line == "Discussion round: Voting"
