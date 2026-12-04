from tip.core.events import NewEvent, Phase
from tip.core.log import EVENTS_FILE, MatchLog

from tests.helpers import make_config


def _ev(n: int) -> NewEvent:
    return NewEvent(tick=n, phase=Phase.FREE_ROAM, type="t", payload={"n": n})


def test_subscribe_called_in_order_and_unsubscribe(tmp_path):
    log = MatchLog.create(tmp_path, make_config(1))
    a, b = [], []
    unsub_a = log.subscribe(a.append)
    log.subscribe(b.append)
    log.append(_ev(1))
    log.append(_ev(2))
    assert [e.seq for e in a] == [1, 2] and a == b
    unsub_a()
    unsub_a()  # idempotent
    log.append(_ev(3))
    assert [e.seq for e in a] == [1, 2] and [e.seq for e in b] == [1, 2, 3]
    log.close()


def test_listener_runs_after_flush(tmp_path):
    log = MatchLog.create(tmp_path, make_config(1))
    seen = []
    log.subscribe(lambda e: seen.append(len((log.path / EVENTS_FILE).read_text().splitlines())))
    log.append(_ev(1))
    assert seen == [1]
    log.close()


def test_raising_listener_removed(tmp_path, capsys):
    log = MatchLog.create(tmp_path, make_config(1))
    calls, good = [], []

    def bad(e):
        calls.append(e.seq)
        raise RuntimeError("boom")

    log.subscribe(bad)
    log.subscribe(good.append)
    log.append(_ev(1))
    log.append(_ev(2))
    log.close()
    assert calls == [1]  # dropped after the first failure
    assert [e.seq for e in good] == [1, 2]
    assert len((log.path / EVENTS_FILE).read_text().splitlines()) == 2
    assert capsys.readouterr().err.count("boom") == 1  # reported once
