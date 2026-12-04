"""Layered text store: shipped defaults plus owner edits.

Files live in `root/defaults/` (shipped) and `root/custom/` (edits). A custom file wins over the
default of the same name; reset deletes the custom file. Names are validated because callers
(Plan 3 HTTP) pass them in from outside.
"""
from pathlib import Path

# Windows device names: a file with one of these stems (any extension) is not a normal file.
RESERVED_STEMS = frozenset({"CON", "PRN", "AUX", "NUL",
                            *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))})


class TextStore:
    def __init__(self, root: Path, suffixes: tuple[str, ...]):
        self.root = Path(root)
        self.suffixes = suffixes
        self._defaults = self.root / "defaults"
        self._custom = self.root / "custom"

    def _check(self, name: str) -> str:
        if (not isinstance(name, str) or not name or ".." in name or "/" in name
                or "\\" in name or ":" in name or chr(0) in name
                or name.startswith(".") or not name.endswith(self.suffixes)
                or name.split(".", 1)[0].upper() in RESERVED_STEMS):
            raise ValueError(f"invalid name {name!r} (suffix must be one of {self.suffixes})")
        return name

    @staticmethod
    def _inside(folder: Path, name: str) -> Path:
        p = folder / name
        if p.resolve().parent != folder.resolve():
            raise ValueError(f"invalid name {name!r}")
        return p

    def _files(self, folder: Path) -> set[str]:
        if not folder.is_dir():
            return set()
        return {p.name for p in folder.iterdir() if p.is_file() and p.name.endswith(self.suffixes)}

    def names(self) -> list[str]:
        return sorted(self._files(self._defaults) | self._files(self._custom))

    def default(self, name: str) -> str | None:
        p = self._inside(self._defaults, self._check(name))
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def is_custom(self, name: str) -> bool:
        return (self._inside(self._custom, self._check(name))).is_file()

    def get(self, name: str) -> str:
        self._check(name)
        if self.is_custom(name):
            return self._inside(self._custom, name).read_text(encoding="utf-8")
        text = self.default(name)
        if text is None:
            raise KeyError(name)
        return text

    def set(self, name: str, text: str) -> None:
        self._check(name)
        self._custom.mkdir(parents=True, exist_ok=True)
        with open(self._inside(self._custom, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def reset(self, name: str) -> None:
        (self._inside(self._custom, self._check(name))).unlink(missing_ok=True)

    def snapshot(self) -> dict[str, str]:
        return {n: self.get(n) for n in self.names()}
