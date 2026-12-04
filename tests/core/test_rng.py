from tip.core.rng import Rng


def test_rng_children_deterministic_and_independent():
    assert Rng(42).child("t1").random() == Rng(42).child("t1").random()
    assert Rng(42).child("t1").random() != Rng(42).child("t2").random()


def test_rng_shuffle_returns_new_list():
    src = [1, 2, 3, 4, 5]
    out = Rng(1).shuffle(src)
    assert src == [1, 2, 3, 4, 5]
    assert sorted(out) == src and out is not src


def test_rng_basics_deterministic():
    a, b = Rng(7), Rng(7)
    assert a.randint(1, 100) == b.randint(1, 100)
    assert a.choice("abcdef") == b.choice("abcdef")
    assert a.sample(range(10), 3) == b.sample(range(10), 3)
