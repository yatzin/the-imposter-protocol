"""The player who called a meeting speaks first; the others follow in the seeded shuffle."""
from tests.helpers import call, engine_with, only_impostors
from tip.core.events import Phase

ROLES = only_impostors("Yellow", "Orange")


def _rotation(evs):
    started = next(e for e in evs if e.type == "meeting_started")
    return started.payload["rotation"], started.payload["caller"]


def _plain(eng, s, held=0, skip=None):
    """The seeded shuffle of everyone alive (minus `skip`), as the rotation was made before."""
    ids = [a for a in s.alive_ids() if a != skip]
    return eng.rng.child(f"meeting{held}").shuffle(ids)


def test_report_caller_speaks_first():
    for seed in range(1, 8):
        eng, s = engine_with(positions={"Cyan": "Infirmary"}, roles=ROLES, seed=seed,
                             bodies={"Blue": "Infirmary"})
        evs, s = eng.resolve_tick(s, {"Cyan": call("report")})
        rotation, caller = _rotation(evs)
        assert caller == "Cyan" and rotation[0] == "Cyan"
        assert rotation[1:] == _plain(eng, s, skip="Cyan")
        assert s.meeting.rotation == rotation
        assert sorted(rotation) == sorted(s.alive_ids())


def test_emergency_caller_speaks_first():
    for seed in range(1, 8):
        eng, s = engine_with(roles=ROLES, seed=seed)  # everyone starts at spawn, by the button
        evs, s = eng.resolve_tick(s, {"Green": call("emergency_meeting")})
        rotation, caller = _rotation(evs)
        assert caller == "Green" and rotation[0] == "Green"
        assert rotation[1:] == _plain(eng, s, skip="Green")


def test_monitor_caller_speaks_first():
    for seed in range(1, 8):
        eng, s = engine_with(positions={"Purple": "Infirmary"}, roles=ROLES, seed=seed,
                             bodies={"Cyan": "Bridge"})
        evs, s = eng.resolve_tick(s, {"Purple": call("report_death")})
        rotation, caller = _rotation(evs)
        assert caller == "Purple" and rotation[0] == "Purple"
        assert rotation[1:] == _plain(eng, s, skip="Purple")


def test_stall_meeting_keeps_the_plain_shuffle():
    eng, s = engine_with(roles=ROLES, stall_ticks=2)
    evs = []
    for _ in range(2):
        new, s = eng.resolve_tick(s, {})
        evs += new
    rotation, caller = _rotation(evs)
    assert caller == "" and s.phase == Phase.MEETING
    assert rotation == _plain(eng, s)


def test_rotation_is_deterministic_per_seed_and_the_rest_is_shuffled():
    def run(seed):
        eng, s = engine_with(roles=ROLES, seed=seed)
        evs, _ = eng.resolve_tick(s, {"Red": call("emergency_meeting")})
        return _rotation(evs)[0]

    assert run(3) == run(3)
    rests = {tuple(run(seed)[1:]) for seed in range(1, 12)}
    assert len(rests) > 3  # the others are not in a fixed order
    assert all(run(seed)[0] == "Red" for seed in range(1, 12))


def test_first_speaker_is_the_caller_and_votes_follow_rotation():
    eng, s = engine_with(roles=ROLES, seed=5)
    _, s = eng.resolve_tick(s, {"Blue": call("emergency_meeting")})
    turn = eng.next_turn(s)
    assert turn.agent_id == "Blue" and turn.kind == "speak"
