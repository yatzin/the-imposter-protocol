"""httpx.MockTransport factory for OpenAI-compatible chat servers. Never touches the network."""
import asyncio
import json
from dataclasses import dataclass, field

import httpx


@dataclass
class FakeServer:
    transport: httpx.AsyncBaseTransport | None = None
    requests: list[httpx.Request] = field(default_factory=list)
    bodies: list[dict] = field(default_factory=list)
    in_flight: int = 0
    max_in_flight: int = 0


def chat_body(content: str, finish_reason: str = "stop", usage: dict | None = None) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content},
                         "finish_reason": finish_reason}],
            "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5}}


def make_fake(replies: list | None = None, *, default: str = "{}", delay: float = 0.0,
              status: int = 200, raise_exc: Exception | None = None) -> FakeServer:
    """`replies`: queue of str content or full response dicts; then `default` content forever."""
    queue = list(replies or [])
    server = FakeServer()

    async def handler(request: httpx.Request) -> httpx.Response:
        server.requests.append(request)
        if raise_exc is not None:
            raise raise_exc
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        server.bodies.append(json.loads(request.content))
        server.in_flight += 1
        server.max_in_flight = max(server.max_in_flight, server.in_flight)
        try:
            if delay:
                await asyncio.sleep(delay)
        finally:
            server.in_flight -= 1
        if status != 200:
            return httpx.Response(status, json={"error": "boom"})
        item = queue.pop(0) if queue else default
        return httpx.Response(200, json=item if isinstance(item, dict) else chat_body(item))

    server.transport = httpx.MockTransport(handler)
    return server
