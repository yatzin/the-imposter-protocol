"""HTTP API: match control, the spectator stream (WebSocket) and the seat routes.

Two kinds of bearer token: the admin token (owner: everything) and a seat token (the seat
routes only, for its own seat). A browser signed in through `/login` holds a `tip_session`
cookie that counts as admin (see `tip.server.web`). Everything runs on one event loop, so
manager calls are made directly. A seat is shown only what an API seat sees (`SeatRequest`):
never the log folder id or the seed.
"""
import asyncio
import json
import secrets
import sys
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from tip.agents.decision import DecisionRequest
from tip.agents.prompt.render import default_renderer
from tip.agents.seat_external import NoPendingDecision, StaleRequest
from tip.core.events import can_see
from tip.perception.observe import shown_payload
from tip.core.state import display_name
from tip.core.stores import resolve_setup_path, setup_store
from tip.rules.actions.meeting import SPEECH_CAP, VOTE_POWERS
from tip.runner.setup import SetupError
from tip.server.secrets import secrets_router
from tip.server.stores import store_router
from tip.server.ui_api import ui_router
from tip.server.manager import Busy, MatchHandle, MatchManager, NotRunnable
from tip.server.views import EventTexts, character_log, power_cards, spectator_events, state_view
from tip.server.web import COOKIE, SESSION_ENDED, HostGuard, WebSessions, web_router
from tip.world.map import MapError

MAX_WAIT_S = 60.0
STREAM_POLL_S = 0.1
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
SEAT_HIDDEN = ("decision", "memory_summary", "seat_knobs", "match_started")  # never sent to a seat
BAD_NAME_CHARS = ("/", "\\", ":", "\0")


class CreateBody(BaseModel):
    config: str | dict
    overrides: dict | None = None
    setup: str | None = None  # with a config document: the setup it was made from (a label)


def setup_label(name: str | None) -> str | None:
    """A setup file name as shown in the history list (`local-classic.yaml` -> `local-classic`);
    None for a missing or odd one (it is only a label)."""
    if not isinstance(name, str):
        return None
    name = name.strip().removesuffix(".yaml")
    if not name or len(name) > 100 or ".." in name or any(c in name for c in BAD_NAME_CHARS):
        return None
    return name if name.isprintable() else None


class StepBody(BaseModel):
    n: int = 1


class ModeBody(BaseModel):
    mode: Literal["autopilot", "step"]


class HandoverBody(BaseModel):
    adapter: str
    endpoint: str | None = None
    personality: str | None = None


class ActBody(BaseModel):
    response: Any
    request_id: int | None = None  # when given, must be the pending request's id
    say: dict | None = None  # a message to send with the answer (joins an object `response`)


def seat_request(req: DecisionRequest, request_id: int | None) -> dict:
    """The seat-facing shape. Built only from the prompt, actions and schema, plus the runner's
    opaque `match_id`, the seat's own `request_id` (never the runner's prompt id, whose gaps
    would show what other seats were asked) and the `speech_cap` (the meeting speech length the prompts ask
    for; longer speeches are kept whole)."""
    prompt = req.prompt
    return {
        "match_id": req.match_id,
        "request_id": request_id,
        "kind": req.kind,
        "reason": req.reason,  # why: e.g. final_more (asked again after the replies)
        "attempt": 2 if req.error else 1,
        "system": prompt.system if prompt is not None else "",
        "user": prompt.user if prompt is not None else "",
        "allowed_actions": [a.model_dump(mode="json") for a in req.allowed_actions],
        "response_schema": req.response_schema,
        "error": req.error,
        "speech_cap": SPEECH_CAP,
        "needs": list(req.needs),
        # what the answer form may add: a held power used with the vote, a record to show
        "vote_powers": [p for p in req.observation.self_view.powers if p in VOTE_POWERS],
        "can_show_proof": req.observation.self_view.proof_ready,
        "proof_ticks": req.observation.self_view.proof_ticks,  # [[tick, your room], ...]
        # powers that ride on any meeting answer (sit the meeting out, an anonymous announcement)
        "meeting_powers": [p for p in req.observation.self_view.powers
                           if p in ("skip_meeting", "anonymous_announcement")],
        # where the meeting stands, for the round label on the answer form
        "meeting": None if req.observation.meeting is None else {
            k: req.observation.meeting.get(k) for k in ("round", "rounds", "phase")},
    }


def _same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode(), b.encode())


def _bearer(conn: Request | WebSocket) -> str | None:
    value = conn.headers.get("authorization", "")
    scheme, _, token = value.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def create_app(manager: MatchManager, admin_token: str, data_dir: Path,
               allowed_hosts: set[str] | None = None) -> FastAPI:
    """`allowed_hosts` (e.g. `{"127.0.0.1:8765", "localhost:8765"}`): only these Host values
    are served, and a cookie-signed-in change must come from `http://<one of them>`. None turns
    both checks off (direct construction, tests)."""
    sessions = WebSessions()
    origins = {f"http://{h.lower()}" for h in allowed_hosts} if allowed_hosts is not None else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        sessions.clear()
        await manager.stop_all()  # server shutdown: stop live matches, close their logs

    app = FastAPI(title="The Impostor Protocol", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.web_sessions = sessions  # `tip app` mints its sign-in code here
    if allowed_hosts is not None:
        app.add_middleware(HostGuard, allowed=allowed_hosts)
    data_dir = Path(data_dir)

    def classify(token: str | None) -> Literal["admin", "seat"] | None:
        if not token:
            return None
        if _same(token, admin_token):
            return "admin"
        return "seat" if manager.seat_for(token) is not None else None

    def admin(request: Request) -> None:
        """The admin Bearer token, or a signed-in browser's session cookie. A cookie-signed-in
        change (not GET) also needs `X-TIP: 1` and our own Origin (cross-site forgery)."""
        token = _bearer(request)
        session = request.cookies.get(COOKIE)
        if token is None and session:
            if not sessions.valid(session):
                raise HTTPException(401, SESSION_ENDED)
            if request.method not in SAFE_METHODS:
                origin = request.headers.get("origin", "").lower()
                if request.headers.get("x-tip") != "1" or (
                        origins is not None and origin not in origins):
                    raise HTTPException(403, "request refused: it did not come from this app")
            return
        kind = classify(token)
        if kind is None:
            raise HTTPException(401, "missing or invalid token")
        if kind != "admin":
            raise HTTPException(403, "admin token required")

    def bearer_admin(request: Request) -> None:
        """The admin Bearer token only; a browser session may not mint sign-in codes."""
        token = _bearer(request)
        if token is None and request.cookies.get(COOKIE):
            raise HTTPException(403, "admin token required")
        kind = classify(token)
        if kind is None:
            raise HTTPException(401, "missing or invalid token")
        if kind != "admin":
            raise HTTPException(403, "admin token required")

    def seat_auth(request: Request) -> tuple[MatchHandle, str]:
        token = _bearer(request)
        kind = classify(token)
        if kind is None:
            raise HTTPException(401, "missing or invalid token")
        if kind != "seat":
            raise HTTPException(403, "seat token required")
        return manager.seat_for(token)

    def external_seat(h: MatchHandle, color: str):
        """The seat's mailbox, or 401 when the seat was handed over after the token check
        (the dependency runs in a thread, so a handover can land before the handler runs)."""
        ext = h.seats.get(color)
        if color not in h.seat_tokens.values() or not getattr(ext, "external", False):
            raise HTTPException(401, "seat handed over")
        return ext

    def handle(id: str) -> MatchHandle:
        """The match, or 404. The only place a KeyError means "the client sent a bad id"."""
        try:
            return manager.get(id)
        except KeyError:
            raise HTTPException(404, "no such match") from None

    def status(id: str) -> dict:
        return handle(id).status()

    def event_texts() -> EventTexts:
        return EventTexts(default_renderer(data_dir).templates)

    def with_text(h: MatchHandle, picked: list, line=None) -> list[dict]:
        """`picked` (log events) as JSON, each with its `text`: by default the spectator line
        (`line(texter, event)` picks another); the log is read from the start so names chosen
        earlier apply."""
        wanted = {e.seq for e in picked}
        texts: dict[int, str | None] = {}
        texter = event_texts()
        last = max(wanted, default=0)
        for e in h.log.events():
            if e.seq > last:
                break
            if e.seq in wanted:
                texts[e.seq] = (line or EventTexts.text)(texter, e)
            else:
                texter.learn(e)
        return [{**e.model_dump(mode="json"), "text": texts.get(e.seq)} for e in picked]

    def bad_request(call, *args) -> None:
        """Run a manager call whose ValueError is the client's fault (422)."""
        try:
            call(*args)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    app.include_router(store_router(data_dir), dependencies=[Depends(admin)])
    app.include_router(secrets_router(), dependencies=[Depends(admin)])
    app.include_router(ui_router(data_dir, manager.matches_root), dependencies=[Depends(admin)])

    @app.exception_handler(Busy)
    @app.exception_handler(NotRunnable)
    async def _conflict(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    app.include_router(web_router(sessions))

    @app.get("/api/health")
    async def health() -> dict:
        return {"ok": True}

    @app.post("/api/login-codes", dependencies=[Depends(bearer_admin)])
    async def login_code() -> dict:
        """A one-time sign-in code for `/login?code=` (single use, 120 s)."""
        return {"code": sessions.mint_code()}

    # -- match control (admin) --
    @app.get("/api/configs", dependencies=[Depends(admin)])
    async def configs() -> list[str]:
        return setup_store(data_dir).names()

    @app.post("/api/matches", status_code=201, dependencies=[Depends(admin)])
    async def create_match(body: CreateBody) -> JSONResponse:
        config: Path | dict
        if isinstance(body.config, dict):
            config = body.config
            label = setup_label(body.setup)
        else:
            name = body.config
            if not name or ".." in name or any(c in name for c in BAD_NAME_CHARS):
                return JSONResponse({"errors": [f"bad config name {name!r}"], "warnings": []},
                                    status_code=422)
            config = data_dir / "matches" / (name if name.endswith(".yaml") else name + ".yaml")
            config = resolve_setup_path(config, data_dir)
            label = setup_label(name)
        try:
            h = await manager.create(config, body.overrides, setup=label)
        except SetupError as e:
            return JSONResponse({"errors": e.messages, "warnings": e.warnings}, status_code=422)
        return JSONResponse({**h.status(), "warnings": h.warnings}, status_code=201)

    @app.get("/api/matches", dependencies=[Depends(admin)])
    async def list_matches() -> list[dict]:
        return manager.list()

    @app.get("/api/matches/{id}", dependencies=[Depends(admin)])
    async def get_match(id: str) -> dict:
        return status(id)

    @app.post("/api/matches/{id}/start", dependencies=[Depends(admin)])
    async def start(id: str) -> dict:
        handle(id)
        manager.start(id)
        return status(id)

    @app.post("/api/matches/{id}/pause", dependencies=[Depends(admin)])
    async def pause(id: str) -> dict:
        handle(id)
        manager.pause(id)
        return status(id)

    @app.post("/api/matches/{id}/resume", dependencies=[Depends(admin)])
    async def resume(id: str) -> dict:
        handle(id)
        manager.resume(id)
        return status(id)

    @app.post("/api/matches/{id}/stop", dependencies=[Depends(admin)])
    async def stop(id: str) -> dict:
        handle(id)
        await manager.stop(id)
        return status(id)

    @app.post("/api/matches/{id}/step", dependencies=[Depends(admin)])
    async def step(id: str, body: StepBody | None = None) -> dict:
        handle(id)
        bad_request(manager.step, id, body.n if body is not None else 1)
        return status(id)

    @app.put("/api/matches/{id}/mode", dependencies=[Depends(admin)])
    async def set_mode(id: str, body: ModeBody) -> dict:
        handle(id)
        bad_request(manager.set_mode, id, body.mode)
        return status(id)

    @app.get("/api/matches/{id}/events", dependencies=[Depends(admin)])
    async def events(id: str, since: int = Query(0, ge=0), agent: str | None = None,
                     type: str | None = None, from_seq: int | None = Query(None, ge=0),
                     to_seq: int | None = Query(None, ge=0),
                     view: Literal["world", "spectator"] = "world") -> list[dict]:
        """`since`: seq > since. `from_seq` / `to_seq`: seq in the range, both inclusive.
        `view=spectator`: only what a spectator may see (`spectator_events`)."""
        handle(id)
        if view == "spectator" and agent is not None:
            raise HTTPException(422, "use either agent or view=spectator, not both")
        out = manager.events(id, since, agent, type)
        if view == "spectator":
            out = spectator_events(out)
        if from_seq is not None:
            out = [e for e in out if e.seq >= from_seq]
        if to_seq is not None:
            out = [e for e in out if e.seq <= to_seq]
        # the world view also reads each private power notice, from its recipient's side
        return with_text(handle(id), out, (lambda t, e: t.text(e, world=True))
                         if view == "world" else None)

    @app.get("/api/matches/{id}/log/{agent}", dependencies=[Depends(admin)])
    async def character_log_route(id: str, agent: str) -> list[dict]:
        """One character's own log (what they saw, as they read it, plus their kill or death
        line) for the replay's secrets view."""
        h = handle(id)
        if agent not in h.log.replay().agents:
            raise HTTPException(422, f"no such seat {agent!r}")
        return character_log(h.log.events(), agent, event_texts())

    def match_map(id: str):
        try:
            return manager.game_map(id)
        except (FileNotFoundError, MapError) as e:
            raise HTTPException(404, f"the map for this match is not available: {e}") from None

    @app.get("/api/matches/{id}/map", dependencies=[Depends(admin)])
    async def get_map(id: str) -> dict:
        handle(id)
        return match_map(id).model_dump(mode="json")

    @app.get("/api/matches/{id}/state", dependencies=[Depends(admin)])
    async def get_state(id: str, seq: int | None = Query(None), agent: str | None = None,
                        view: Literal["world", "spectator"] = "world") -> dict:
        """`view=spectator`: the world without roles until the match is over."""
        h = handle(id)
        if view == "spectator" and agent is not None:
            raise HTTPException(422, "use either agent or view=spectator, not both")
        log_events = h.log.events()
        last = len(log_events)
        if seq is None:
            seq = last
        if not 0 <= seq <= last:
            raise HTTPException(422, f"seq must be between 0 and {last}")
        state = h.log.replay(seq)
        if agent is not None and agent not in state.agents:
            raise HTTPException(422, f"no such seat {agent!r} at seq {seq}")
        return state_view(state, h.cfg, match_map(id), agent=agent, events=log_events[:seq],
                          seq=seq, spectator=view == "spectator")

    @app.get("/api/matches/{id}/prompts/{prompt_id}", dependencies=[Depends(admin)])
    async def get_prompt(id: str, prompt_id: int) -> dict:
        h = handle(id)
        path = h.log.path / "prompts.jsonl"
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a half-written last line
                if isinstance(record, dict) and record.get("id") == prompt_id:
                    return record
        raise HTTPException(404, "no such prompt")

    @app.delete("/api/matches/{id}", status_code=204, dependencies=[Depends(admin)])
    async def delete_match(id: str) -> Response:
        try:
            manager.trash(id)
        except KeyError:
            raise HTTPException(404, "no such match") from None
        return Response(status_code=204)

    @app.post("/api/matches/{id}/seats/{color}/join", dependencies=[Depends(admin)])
    async def join(request: Request, id: str, color: str) -> dict:
        handle(id)
        try:
            token = manager.join(id, color)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return {"token": token, "server": str(request.base_url).rstrip("/"), "seat": color}

    @app.post("/api/matches/{id}/seats/{color}/handover", dependencies=[Depends(admin)])
    async def admin_handover(id: str, color: str, body: HandoverBody) -> dict:
        handle(id)
        bad_request(manager.handover, id, color, body.adapter, body.endpoint, body.personality)
        return {"status": "handed_over"}

    # -- spectator stream --
    def stream_refusal(ws: WebSocket, token: str | None) -> int | None:
        """None when the stream may open, else the close code (4401 / 4403). The admin token,
        or a signed-in browser's cookie from our own page: WebSockets have no CORS, so the
        cookie counts only with our Origin (no allowed hosts: the request's own Host)."""
        session = ws.cookies.get(COOKIE)
        if token is None and session:
            if not sessions.valid(session):
                return 4401
            origin = ws.headers.get("origin", "").lower()
            if origins is not None:
                return None if origin in origins else 4403
            host = ws.headers.get("host", "").lower()
            return None if host and origin == f"http://{host}" else 4403
        kind = classify(token)
        if kind != "admin":
            return 4401 if kind is None else 4403
        return None

    @app.websocket("/api/matches/{id}/stream")
    async def stream(ws: WebSocket, id: str, since: int = Query(0, ge=0),
                     token: str | None = None) -> None:
        await ws.accept()
        code = stream_refusal(ws, token or _bearer(ws))
        if code is not None:
            await ws.close(code=code)
            return
        try:
            h = handle(id)
        except HTTPException:
            await ws.close(code=4404)
            return
        queue: asyncio.Queue = asyncio.Queue()
        unsubscribe = manager.subscribe(id, queue.put_nowait)
        last = since

        async def drain() -> None:
            """Read and ignore client messages; return when the client disconnects."""
            try:
                while (await ws.receive())["type"] != "websocket.disconnect":
                    pass
            except (WebSocketDisconnect, OSError, RuntimeError):
                pass

        receiver = asyncio.ensure_future(drain())  # done = the client went away

        texter = event_texts()
        for e in h.log.events()[:last]:
            texter.text(e)  # learn the names chosen before `since`

        async def send_new() -> None:
            nonlocal last
            for e in h.log.events(last):  # also dedups what the queue delivered
                await ws.send_json(texter.with_text(e, world=True))  # the full view, like /events
                last = e.seq

        try:
            await send_new()
            while h.state in ("created", "running", "paused"):
                getter = asyncio.ensure_future(queue.get())
                done, _ = await asyncio.wait({getter, receiver}, timeout=STREAM_POLL_S,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not getter.done():
                    getter.cancel()
                if receiver in done:
                    return  # the client went away
                await send_new()
            await send_new()
            await ws.send_json({"type": "_status", **h.status()})
            await ws.close()
        except (WebSocketDisconnect, OSError, RuntimeError):
            return  # the client went away mid-send (RuntimeError: starlette, socket closed)
        except Exception:  # noqa: BLE001  (a bug: report it, but end only this stream)
            print(f"stream {id}: unexpected error", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
        finally:
            unsubscribe()
            receiver.cancel()

    # -- seat routes --
    @app.get("/api/seat/wait")
    async def seat_wait(timeout: float = Query(25, ge=0),
                        who: tuple[MatchHandle, str] = Depends(seat_auth)) -> dict:
        h, color = who
        ext = external_seat(h, color)
        req = await ext.wait_pending(min(timeout, MAX_WAIT_S))
        if req is not None:
            return {"state": "decide", "request": seat_request(req, ext.request_id(req))}
        reason = ext.closed_reason
        if reason == "ended":
            out = h.outcome
            return {"state": "ended", "winner": out.winner if out else None,
                    "reason": out.reason if out else None}
        if reason == "stopped":
            return {"state": "stopped"}
        if reason is not None:
            return {"state": "failed"}
        return {"state": "waiting"}

    @app.get("/api/seat/events")
    async def seat_events(since: int = Query(0, ge=0),
                          who: tuple[MatchHandle, str] = Depends(seat_auth)) -> list[dict]:
        """The events this seat can see, minus decision and setup bookkeeping. `text`: the line
        of each of them as this seat reads it (private notices included, `you` for itself)."""
        h, color = who
        out = with_text(h, [e for e in h.log.events(since)
                            if can_see(e, color) and e.type not in SEAT_HIDDEN],
                        lambda t, e: t.seat_text(e, color))
        for row in out:  # as the seat's observation shows it (a cloaked choice stays a token)
            row["payload"] = shown_payload(row["payload"], color)
        return out

    @app.get("/api/seat/state")
    async def seat_state(who: tuple[MatchHandle, str] = Depends(seat_auth)) -> dict:
        """The match as this seat knows it now, plus `you` (its own color, name, role, tasks)."""
        h, color = who
        log_events = h.log.events()
        seq = len(log_events)
        state = h.log.replay(seq)
        me = state.agents.get(color)
        if me is None:
            raise HTTPException(409, "the match has not started yet")
        view = state_view(state, h.cfg, match_map(h.id), agent=color, events=log_events, seq=seq)
        view["you"] = {"color": color, "name": display_name(state, color), "role": me.role,
                       "tasks": [t.model_dump(mode="json") for t in me.tasks],
                       **power_cards(state, color, data_dir)}
        return view

    @app.get("/api/seat/map")
    async def seat_map(who: tuple[MatchHandle, str] = Depends(seat_auth)) -> dict:
        """The map of this seat's match (public: rooms, stations, corridors, cameras, layout)."""
        h, _color = who
        return match_map(h.id).model_dump(mode="json")

    @app.post("/api/seat/handover")
    async def seat_handover(body: HandoverBody,
                            who: tuple[MatchHandle, str] = Depends(seat_auth)) -> dict:
        h, color = who
        external_seat(h, color)
        bad_request(manager.handover, h.id, color, body.adapter, body.endpoint, body.personality)
        return {"status": "handed_over"}

    @app.post("/api/seat/talk_now")
    async def seat_talk_now(who: tuple[MatchHandle, str] = Depends(seat_auth)) -> dict:
        """A human seat asks to be asked for a decision at the next tick, to send a message while
        an action is running."""
        h, color = who
        ext = external_seat(h, color)
        if not hasattr(ext, "talk_now"):
            raise HTTPException(409, "this seat cannot ask to talk")
        ext.talk_now()
        return {"status": "ok"}

    @app.post("/api/seat/act")
    async def seat_act(body: ActBody, who: tuple[MatchHandle, str] = Depends(seat_auth)) -> dict:
        h, color = who
        ext = external_seat(h, color)
        response = body.response
        if body.say is not None and isinstance(response, dict):
            response = {**response, "say": body.say}
        raw = response if isinstance(response, str) else json.dumps(response)
        try:
            result = await ext.submit(raw, body.request_id)
        except StaleRequest as e:
            raise HTTPException(409, str(e)) from None
        except NoPendingDecision:
            raise HTTPException(409, "no decision is waiting for an answer") from None
        except TimeoutError:
            raise HTTPException(504, "the match gave no verdict in time; call wait and retry") from None
        nxt = result.next
        return {"status": result.status, "error": result.error,
                "next": seat_request(nxt, ext.request_id(nxt)) if nxt is not None else None}

    return app
