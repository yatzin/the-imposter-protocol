"""Role plug-ins. Registered classes; instantiate via ROLES.get(name)()."""
from typing import Literal

from tip.core.registry import ROLES, Registry


class Role:
    name: str = ""
    team: Literal["crew", "impostor", "neutral"] = "crew"
    sees_in_dark: bool = False  # not redacted by name-hiding sabotages (lights)

    def briefing(self, state, agent_id: str, cfg) -> str:
        raise NotImplementedError

    def extra_win(self, state, outcome, agent_id: str) -> bool:
        """True if `agent_id` (holding this role) also wins alongside `outcome`."""
        return False


@ROLES.register("crew")
class Crew(Role):
    name = "crew"
    team = "crew"

    def briefing(self, state, agent_id, cfg) -> str:
        return ("You are crew. Finish your tasks and find the impostors. "
                "Vote out whoever you believe is lying.")


@ROLES.register("impostor")
class Impostor(Role):
    name = "impostor"
    team = "impostor"
    sees_in_dark = True

    def briefing(self, state, agent_id, cfg) -> str:
        partners = [a.id for a in state.agents.values()
                    if ROLES.get(a.role).team == "impostor" and a.id != agent_id]
        extra = f" Your fellow impostors: {', '.join(partners)}." if partners else ""
        return "You are an impostor. Eliminate crew without being caught; your tasks are fake." + extra


class Objective:
    """Wildcard objective plug-in. Register with `@WILDCARD_OBJECTIVES.register("name")`, then list
    the name in `rules.wildcard_objectives`; no core change needed. The objective lives in
    `AgentState.objective` (a dict; setup adds `type` = the registered name).
    """

    name: str = ""

    def assign(self, agent_id: str, candidates: list[str], rng) -> dict:
        """Objective payload for `agent_id` at setup. `candidates` = non-wildcard agent ids."""
        raise NotImplementedError

    def briefing(self, state, agent) -> str:
        """Goal text appended to the wildcard's briefing."""
        return " Secret objective: " + self.name.replace("_", " ") + "."

    def on_ejected(self, state, agent, who: str) -> None:
        """`who` was just ejected (still alive in `state`); `agent` is an alive holder of this
        objective. May update `agent.objective` (e.g. set "achieved")."""

    def achieved(self, state, agent) -> bool:
        """Whether `agent` has met the objective (read by the wildcard's `extra_win`)."""
        return bool(agent.objective and agent.objective.get("achieved"))


WILDCARD_OBJECTIVES: Registry[type[Objective]] = Registry("wildcard objective")


@WILDCARD_OBJECTIVES.register("eject_target")
class EjectTarget(Objective):
    """Get a secret target ejected by vote while you are alive."""

    name = "eject_target"

    def assign(self, agent_id, candidates, rng) -> dict:
        return {"target": rng.choice(candidates)}

    def briefing(self, state, agent) -> str:
        return f" Secret objective: get {agent.objective['target']} ejected by vote while you are alive."

    def on_ejected(self, state, agent, who) -> None:
        if agent.objective.get("target") == who:
            agent.objective["achieved"] = True


@ROLES.register("wildcard")
class Wildcard(Role):
    """Neutral: counts as "other" for parity, has fake tasks, cannot kill or sabotage.
    Wins in addition to the match outcome when its objective is achieved."""

    name = "wildcard"
    team = "neutral"

    def briefing(self, state, agent_id, cfg) -> str:
        agent = state.agents[agent_id]
        goal = (WILDCARD_OBJECTIVES.get(agent.objective["type"])().briefing(state, agent)
                if agent.objective else "")
        return "You are the wildcard: you win with your own objective, whoever wins the match." + goal

    def extra_win(self, state, outcome, agent_id) -> bool:
        agent = state.agents[agent_id]
        if not agent.objective:
            return False
        return WILDCARD_OBJECTIVES.get(agent.objective["type"])().achieved(state, agent)
