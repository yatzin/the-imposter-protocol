"""`TipClient`: a thin httpx wrapper over the match server's HTTP API, used by the CLI."""
import httpx


class TipError(Exception):
    """A readable failure: a non-2xx answer from the server, or no server at all."""


def _detail(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.text.strip() or f"HTTP {r.status_code}"
    if isinstance(body, dict):
        if body.get("errors"):
            return "; ".join(str(e) for e in body["errors"])
        detail = body.get("detail")
        if isinstance(detail, list):  # request validation errors
            return "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d)
                             for d in detail)
        if detail:
            return str(detail)
    return f"HTTP {r.status_code}"


class TipClient:
    def __init__(self, server: str, token: str, transport: httpx.BaseTransport | None = None):
        self.server = server.rstrip("/")
        self._http = httpx.Client(base_url=self.server, transport=transport,
                                  headers={"Authorization": f"Bearer {token}"}, timeout=None)

    def _call(self, method: str, path: str, *, timeout: float | None = 30.0, **kw):
        try:
            r = self._http.request(method, path, timeout=timeout, **kw)
        except httpx.TransportError:
            raise TipError(f"cannot reach the match server at {self.server}; "
                           "start it with: tip server start") from None
        if r.status_code >= 300:
            raise TipError(_detail(r))
        return r.json()

    def health(self) -> dict:
        return self._call("GET", "/api/health", timeout=3.0)

    def login_code(self) -> str:
        """A one-time browser sign-in code (admin token only)."""
        return self._call("POST", "/api/login-codes")["code"]

    # -- match control --
    def configs(self) -> list[str]:
        return self._call("GET", "/api/configs")

    def create(self, config: str | dict, overrides: dict | None = None) -> dict:
        return self._call("POST", "/api/matches", json={"config": config, "overrides": overrides})

    def list_matches(self) -> list[dict]:
        return self._call("GET", "/api/matches")

    def status(self, id: str) -> dict:
        return self._call("GET", f"/api/matches/{id}")

    def start(self, id: str) -> dict:
        return self._call("POST", f"/api/matches/{id}/start")

    def pause(self, id: str) -> dict:
        return self._call("POST", f"/api/matches/{id}/pause")

    def resume(self, id: str) -> dict:
        return self._call("POST", f"/api/matches/{id}/resume")

    def stop(self, id: str) -> dict:
        return self._call("POST", f"/api/matches/{id}/stop")

    def step(self, id: str, n: int = 1) -> dict:
        return self._call("POST", f"/api/matches/{id}/step", json={"n": n})

    def set_mode(self, id: str, mode: str) -> dict:
        return self._call("PUT", f"/api/matches/{id}/mode", json={"mode": mode})

    def events(self, id: str, since: int = 0, agent: str | None = None,
               type: str | None = None) -> list[dict]:
        params = {"since": since, "agent": agent, "type": type}
        return self._call("GET", f"/api/matches/{id}/events",
                          params={k: v for k, v in params.items() if v is not None})

    # -- seats --
    def join(self, id: str, color: str) -> dict:
        return self._call("POST", f"/api/matches/{id}/seats/{color}/join")

    def seat_wait(self, timeout: float = 25) -> dict:
        return self._call("GET", "/api/seat/wait", params={"timeout": timeout},
                          timeout=timeout + 15)

    def seat_act(self, response, request_id: int | None = None, say: dict | None = None) -> dict:
        body = {"response": response}
        if request_id is not None:
            body["request_id"] = request_id
        if say is not None:
            body["say"] = say
        return self._call("POST", "/api/seat/act", json=body, timeout=120.0)

    # -- stores --
    def store_list(self, kind: str) -> list[dict]:
        return self._call("GET", f"/api/{kind}")

    def store_get(self, kind: str, name: str) -> dict:
        return self._call("GET", f"/api/{kind}/{name}")

    def store_set(self, kind: str, name: str, text: str) -> dict:
        return self._call("PUT", f"/api/{kind}/{name}", json={"text": text})

    def store_reset(self, kind: str, name: str) -> dict:
        return self._call("DELETE", f"/api/{kind}/{name}")
