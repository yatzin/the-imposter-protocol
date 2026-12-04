from tests.helpers import call, engine_with

CREW = {"Red": "crew", "Blue": "crew", "Green": "crew"}


def _run(eng, s, calls, ticks):
    """Resolve `ticks` ticks; `calls` are submitted on the first tick only."""
    allevs = []
    for i in range(ticks):
        evs, s = eng.resolve_tick(s, calls if i == 0 else {})
        allevs += evs
    return allevs, s


def test_long_task_takes_ticks_and_counts():
    eng, s = engine_with(positions={"Red": "Research Lab"}, roles={"Red": "crew"},
                         tasks={"Red": ["analyze_samples"]})
    for _ in range(5):
        evs, s = eng.resolve_tick(s, {} if s.agents["Red"].intent else {"Red": call("do_task", station="lab_analyze")})
        if _ < 4:
            assert s.task_done == 0
    assert s.agents["Red"].tasks[0].done and s.task_done == 1
    assert s.agents["Red"].intent is None


def test_short_task_one_tick_and_wrong_room_rejected():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles={"Red": "crew"}, tasks={"Red": ["chart_course"]})
    assert eng.validate(s, "Red", call("do_task", station="lab_analyze")) is not None
    assert eng.validate(s, "Red", call("do_task", station="bridge_chart")) is None
    _, s = eng.resolve_tick(s, {"Red": call("do_task", station="bridge_chart")})
    assert s.task_done == 1 and s.agents["Red"].tasks[0].done


def test_multistep_requires_order():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles={"Red": "crew"}, tasks={"Red": ["telemetry"]})
    assert eng.validate(s, "Red", call("do_task", station="bridge_upload")) is not None
    s.agents["Red"].room = "Comms Array"
    assert eng.validate(s, "Red", call("do_task", station="comms_download")) is None
    _, s = _run(eng, s, {"Red": call("do_task", station="comms_download")}, 2)
    tp = s.agents["Red"].tasks[0]
    assert tp.step == 1 and not tp.done and s.task_done == 1
    s.agents["Red"].room = "Bridge"
    assert eng.validate(s, "Red", call("do_task", station="bridge_upload")) is None
    _, s = _run(eng, s, {"Red": call("do_task", station="bridge_upload")}, 2)
    assert s.agents["Red"].tasks[0].done and s.task_done == 2


def test_shared_task_needs_partner():
    eng, s = engine_with(positions={"Red": "Research Lab", "Blue": "Research Lab"}, roles=CREW,
                         tasks={"Red": ["centrifuge"], "Blue": ["centrifuge"]})
    _, alone = _run(eng, s, {"Red": call("do_task", station="lab_centrifuge")}, 3)
    assert alone.agents["Red"].tasks[0].ticks_done == 0 and alone.task_done == 0
    assert alone.agents["Red"].intent is not None
    both = {"Red": call("do_task", station="lab_centrifuge"), "Blue": call("do_task", station="lab_centrifuge")}
    evs, s2 = _run(eng, s, both, 1)
    assert s2.agents["Red"].tasks[0].ticks_done == 1 and s2.agents["Blue"].tasks[0].ticks_done == 1
    _, s2 = eng.resolve_tick(s2, {})
    assert s2.task_done == 2 and all(a.tasks[0].done for a in (s2.agents["Red"], s2.agents["Blue"]))
    assert s2.agents["Red"].intent is None and s2.agents["Blue"].intent is None


def test_shared_task_fake_partner_counts_but_gets_no_credit():
    eng, s = engine_with(positions={"Red": "Research Lab", "Yellow": "Research Lab"},
                         roles={"Red": "crew", "Yellow": "impostor"},
                         tasks={"Red": ["centrifuge"], "Yellow": ["centrifuge"]}, fake_task_time=100)
    _, s = _run(eng, s, {"Red": call("do_task", station="lab_centrifuge"),
                         "Yellow": call("fake_task", station="lab_centrifuge")}, 2)
    assert s.agents["Red"].tasks[0].done and s.task_done == 1
    assert not s.agents["Yellow"].tasks[0].done and s.agents["Yellow"].tasks[0].ticks_done == 0


def test_shared_partner_independent_of_tick_order():
    for seed in range(1, 6):
        eng, s = engine_with(positions={"Red": "Research Lab", "Blue": "Research Lab"}, roles=CREW,
                             tasks={"Red": ["centrifuge"], "Blue": ["centrifuge"]}, seed=seed)
        both = {"Red": call("do_task", station="lab_centrifuge"), "Blue": call("do_task", station="lab_centrifuge")}
        _, s = _run(eng, s, both, 2)
        assert s.task_done == 2


def test_fake_task_looks_identical_but_never_counts():
    eng, s = engine_with(positions={"Red": "Research Lab", "Yellow": "Research Lab", "Green": "Research Lab"},
                         roles={"Red": "crew", "Yellow": "impostor", "Green": "crew"},
                         tasks={"Red": ["analyze_samples"], "Yellow": ["analyze_samples"]})
    evs, s = eng.resolve_tick(s, {"Red": call("do_task", station="lab_analyze"),
                                  "Yellow": call("fake_task", station="lab_analyze")})
    seen = {e.payload["who"]: e.payload for e in evs if e.type == "seen_working" and "Green" in e.visible_to}
    assert set(seen) == {"Red", "Yellow"}
    assert {k: v for k, v in seen["Red"].items() if k != "who"} == {k: v for k, v in seen["Yellow"].items() if k != "who"}
    assert s.task_done == 0 and s.agents["Red"].tasks[0].ticks_done == 1
    _, s = _run(eng, s, {}, 4)
    assert s.task_done == 1 and s.agents["Red"].tasks[0].done
    assert not s.agents["Yellow"].tasks[0].done and s.agents["Yellow"].tasks[0].ticks_done == 0
    assert s.agents["Yellow"].intent is None  # fake work also ends after the task's ticks


def test_fake_task_at_visual_station_rejected_and_crew_cannot_fake():
    eng, s = engine_with(positions={"Yellow": "Infirmary", "Red": "Research Lab"},
                         roles={"Yellow": "impostor", "Red": "crew"},
                         tasks={"Yellow": ["body_scan"], "Red": ["analyze_samples"]},
                         impostor_real_tasks=False)
    assert eng.validate(s, "Yellow", call("fake_task", station="infirmary_scan")) is not None
    assert eng.validate(s, "Yellow", call("do_task", station="infirmary_scan")) is not None
    assert eng.validate(s, "Red", call("fake_task", station="lab_analyze")) is not None


def test_visual_task_proves_innocence_to_observers():
    eng, s = engine_with(positions={"Red": "Infirmary", "Blue": "Infirmary"}, roles=CREW,
                         tasks={"Red": ["body_scan"]})
    evs, s = eng.resolve_tick(s, {"Red": call("do_task", station="infirmary_scan")})
    vis = [e for e in evs if e.type == "seen_visual_task"]
    assert len(vis) == 1 and vis[0].visible_to == ("Blue",) and vis[0].payload == {"who": "Red", "task": "body_scan"}

    eng, s = engine_with(positions={"Red": "Infirmary", "Blue": "Infirmary"}, roles=CREW,
                         tasks={"Red": ["body_scan"]}, visual_tasks_prove_innocence=False)
    evs, _ = eng.resolve_tick(s, {"Red": call("do_task", station="infirmary_scan")})
    assert not any(e.type == "seen_visual_task" for e in evs)


def test_task_bar_public_on_change_only():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles={"Red": "crew"},
                         tasks={"Red": ["chart_course", "telemetry"]})
    total = s.task_total
    evs, s = eng.resolve_tick(s, {"Red": call("do_task", station="bridge_chart")})
    bars = [e for e in evs if e.type == "task_bar"]
    assert len(bars) == 1 and bars[0].public and bars[0].payload == {"done": 1, "total": total}
    evs, s = eng.resolve_tick(s, {})
    assert not any(e.type == "task_bar" for e in evs)


def test_task_bar_hidden_during_comms():
    eng, s = engine_with(positions={"Red": "Bridge"}, roles={"Red": "crew"},
                         tasks={"Red": ["chart_course"]}, sabotages={"comms": {}})
    evs, s = eng.resolve_tick(s, {"Red": call("do_task", station="bridge_chart")})
    assert s.task_done == 1
    assert not any(e.type == "task_bar" for e in evs)


# -- fake work and impostor real work (secret powers, task 1) --

ROOM3 = {"Red": "Research Lab", "Yellow": "Research Lab", "Green": "Research Lab"}
IMP = {"Red": "crew", "Yellow": "impostor", "Green": "crew"}


def _fake_ticks_needed(eng, s):
    """Ticks until an impostor's fake of analyze_samples (5 real ticks) ends."""
    _, s = eng.resolve_tick(s, {"Yellow": call("fake_task", station="lab_analyze")})
    n = 1
    while s.agents["Yellow"].intent is not None:
        _, s = eng.resolve_tick(s, {})
        n += 1
    return n


def test_fake_task_time_is_a_share_of_real_time():
    import math
    for pct in (0, 20, 50, 100):
        eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]},
                             fake_task_time=pct)
        assert _fake_ticks_needed(eng, s) == max(1, math.ceil(5 * pct / 100))


def test_seen_faking_chance_100_and_0():
    for chance, expect in ((100, {"Red", "Green"}), (0, set())):
        eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]},
                             fake_notice_chance=chance, impostor_real_tasks=False)
        evs, s = eng.resolve_tick(s, {"Yellow": call("fake_task", station="lab_analyze")})
        seen = [e for e in evs if e.type == "seen_faking"]
        assert {o for e in seen for o in e.visible_to} == expect
        assert all(e.payload == {"who": "Yellow", "station": "lab_analyze"} for e in seen)
        evs, s = eng.resolve_tick(s, {})
        assert len([e for e in evs if e.type == "seen_faking"]) == len(expect)  # every faking tick


def test_seen_faking_is_deterministic_and_never_for_real_work():
    def run():
        eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]},
                             fake_notice_chance=50, fake_task_time=100)
        out = []
        evs, s = eng.resolve_tick(s, {"Yellow": call("fake_task", station="lab_analyze")})
        out += [(e.type, e.visible_to) for e in evs if e.type == "seen_faking"]
        for _ in range(4):
            evs, s = eng.resolve_tick(s, {})
            out += [(e.type, e.visible_to) for e in evs if e.type == "seen_faking"]
        return out
    assert run() == run() and run()
    eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]},
                         fake_notice_chance=100)
    evs, _ = eng.resolve_tick(s, {"Yellow": call("do_task", station="lab_analyze")})
    assert not any(e.type == "seen_faking" for e in evs)


def test_visual_task_still_cannot_be_faked_with_new_settings():
    eng, s = engine_with(positions={"Yellow": "Infirmary"}, roles={"Yellow": "impostor"},
                         tasks={"Yellow": ["body_scan"]}, fake_task_time=10)
    assert eng.validate(s, "Yellow", call("fake_task", station="infirmary_scan")) is not None


def test_impostor_real_work_offered_only_when_setting_on():
    eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]})
    assert eng.validate(s, "Yellow", call("do_task", station="lab_analyze")) is None
    eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]},
                         impostor_real_tasks=False)
    assert eng.validate(s, "Yellow", call("do_task", station="lab_analyze")) is not None
    assert eng.validate(s, "Yellow", call("fake_task", station="lab_analyze")) is None


def test_impostor_real_work_takes_full_time_and_counts():
    eng, s = engine_with(positions=ROOM3, roles=IMP,
                         tasks={"Red": ["analyze_samples"], "Yellow": ["analyze_samples"]})
    total = s.task_total  # the impostor's own task is not part of the bar's total
    for i in range(5):
        assert s.task_done == 0
        _, s = eng.resolve_tick(s, {"Yellow": call("do_task", station="lab_analyze")} if i == 0 else {})
    assert s.agents["Yellow"].tasks[0].done and s.task_done == 1 and s.task_total == total
    assert s.agents["Yellow"].intent is None
    # a finished task can no longer be faked
    assert eng.validate(s, "Yellow", call("fake_task", station="lab_analyze")) is not None


def test_impostor_real_visual_work_gives_no_proof_of_innocence():
    eng, s = engine_with(positions={"Yellow": "Infirmary", "Red": "Infirmary"},
                         roles={"Yellow": "impostor", "Red": "crew"}, tasks={"Yellow": ["body_scan"]})
    evs, _ = eng.resolve_tick(s, {"Yellow": call("do_task", station="infirmary_scan")})
    assert not any(e.type == "seen_visual_task" for e in evs)
    assert any(e.type == "seen_working" for e in evs)


def test_seen_faking_redacted_in_the_dark():
    eng, s = engine_with(positions=ROOM3, roles=IMP, tasks={"Yellow": ["analyze_samples"]},
                         fake_notice_chance=100, sabotages={"lights": {}})
    evs, _ = eng.resolve_tick(s, {"Yellow": call("fake_task", station="lab_analyze")})
    seen = [e for e in evs if e.type == "seen_faking"]
    assert seen and all(e.payload["who"] == "someone" for e in seen)


def test_public_task_bar_never_shows_more_done_than_total():
    eng, s = engine_with(positions={"Yellow": "Bridge", "Red": "Bridge"},
                         roles={"Yellow": "impostor", "Red": "crew"},
                         tasks={"Yellow": ["chart_course", "chart_course"], "Red": ["chart_course"]})
    s.task_total, s.task_done = 5, 5  # as if impostor work pushed the count past the total
    for a in s.agents.values():
        if a.id not in ("Yellow", "Red"):
            a.tasks = []
    s.task_total = 1
    evs, s = eng.resolve_tick(s, {"Yellow": call("do_task", station="bridge_chart")})
    bars = [e for e in evs if e.type == "task_bar"]
    assert s.task_done > s.task_total and bars
    assert bars[0].payload == {"done": 1, "total": 1}
