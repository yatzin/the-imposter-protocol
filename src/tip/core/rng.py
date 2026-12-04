import hashlib
import random
from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")


class Rng:
    def __init__(self, seed: int):
        self.seed = seed
        self._r = random.Random(seed)

    def child(self, name: str) -> "Rng":
        digest = hashlib.sha256(f"{self.seed}:{name}".encode()).digest()
        return Rng(int.from_bytes(digest[:8], "big"))

    def random(self) -> float:
        return self._r.random()

    def randint(self, a: int, b: int) -> int:
        return self._r.randint(a, b)

    def choice(self, seq: Sequence[T]) -> T:
        return self._r.choice(seq)

    def shuffle(self, items: Sequence[T]) -> list[T]:
        out = list(items)
        self._r.shuffle(out)
        return out

    def sample(self, seq: Sequence[T], k: int) -> list[T]:
        return self._r.sample(seq, k)
