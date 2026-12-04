import importlib
from collections.abc import Callable
from importlib.metadata import entry_points
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class PluginNotFound(KeyError):
    def __init__(self, kind: str, name: str):
        super().__init__(f"no {kind} plugin named {name!r}")
        self.kind = kind
        self.name = name


class PluginConflict(ValueError):
    def __init__(self, kind: str, name: str):
        super().__init__(f"{kind} plugin {name!r} already registered")
        self.kind = kind
        self.name = name


class Registry(Generic[T]):
    def __init__(self, kind: str):
        self.kind = kind
        self._items: dict[str, T] = {}

    def register(self, name: str) -> Callable[[T], T]:
        def deco(obj: T) -> T:
            if name in self._items:
                raise PluginConflict(self.kind, name)
            self._items[name] = obj
            return obj

        return deco

    def get(self, name: str) -> T:
        try:
            return self._items[name]
        except KeyError:
            raise PluginNotFound(self.kind, name) from None

    def names(self) -> list[str]:
        """Registered names, sorted: independent of plug-in import order."""
        return sorted(self._items)


ACTIONS: Registry[Any] = Registry("action")
STATIONS: Registry[Any] = Registry("station")
SABOTAGES: Registry[Any] = Registry("sabotage")
ROLES: Registry[Any] = Registry("role")
POWERS: Registry[Any] = Registry("power")
MODES: Registry[Any] = Registry("mode")
REDUCERS: Registry[Any] = Registry("reducer")
SEATS: Registry[Any] = Registry("seat")
SALIENCE: Registry[Any] = Registry("salience")
EVENT_TEXT: Registry[Any] = Registry("event text")  # fn(ev, viewer) -> str | None
PROMPTS: Registry[Any] = Registry("prompt template")
MEMORIES: Registry[Any] = Registry("memory")

# Built-in plug-in modules; later tasks append their module paths here.
BUILTIN_MODULES: list[str] = [
    "tip.core.state",
    "tip.rules.roles",
    "tip.rules.modes.classic",
    "tip.rules.base",
    "tip.rules.actions.movement",
    "tip.rules.actions.tasks",
    "tip.rules.actions.kill",
    "tip.rules.actions.bodies",
    "tip.rules.actions.vents",
    "tip.rules.actions.sabotage",
    "tip.rules.actions.stations",
    "tip.rules.actions.hide",
    "tip.rules.actions.social",
    "tip.rules.actions.meeting",
    "tip.rules.powers",
    "tip.rules.actions.powers",
    "tip.rules.actions.powers_more",
    "tip.rules.actions.powers_portable",
    "tip.agents.decision",
    "tip.agents.seats",
    "tip.agents.seat_openai",
    "tip.agents.seat_cli",
    "tip.agents.seat_external",
    "tip.agents.schedule",
    "tip.agents.prompt.render",
    "tip.agents.prompt.template",
    "tip.agents.memory",
]


def load_plugins(group: str = "tip.plugins") -> None:
    """Import built-in modules and every entry point in `group`."""
    for mod in BUILTIN_MODULES:
        importlib.import_module(mod)
    for ep in entry_points(group=group):
        ep.load()
