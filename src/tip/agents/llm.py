"""OpenAI-compatible chat client, think-block stripping and the model I/O log.

Secrets: the API key is read from the env var named by `EndpointConfig.api_key_env`
(else the local key store, see `tip.core.secrets`) and only ever
placed in the request header. It is never logged, never part of an error message.
"""
import asyncio
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from tip.core.config import EndpointConfig
from tip.core.secrets import lookup_key

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class LLMError(Exception):
    """A short, key-free description of why a model call failed. `body` (HTTP errors only) is a
    key-free snippet of the response body, for `model_io.jsonl`; it is not part of the message."""

    def __init__(self, message: str, body: str | None = None):
        super().__init__(message)
        self.body = body


class ChatReply(BaseModel):
    content: str
    finish_reason: str | None = None
    usage: dict = {}
    latency_ms: int = 0
    reasoning_chars: int | None = None  # length of `reasoning_content`/`reasoning`, if sent


def strip_think(text: str) -> str:
    """Remove `<think>...</think>` blocks and an unclosed leading `<think>` (up to the first `{`)."""
    text = _THINK.sub("", text).lstrip()
    if text.startswith("<think>"):
        brace = text.find("{")
        text = text[brace:] if brace >= 0 else ""
    return text.strip()


class ModelIOLog:
    """Append-only JSONL of model calls. Records never carry headers or keys.

    The file opens on the first `write`, so a match without model calls leaves none. `path` may be
    None or reassigned until then (the CLI learns the log folder only after its checks pass).
    `count` is the number of records written."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else None
        self.count = 0
        self._fh = None

    def write(self, record: dict) -> None:
        if self.path is None:
            raise ValueError("ModelIOLog has no path")
        if self._fh is None:
            self._fh = open(self.path, "a", encoding="utf-8", newline="\n")
        record = {"ts": datetime.now(timezone.utc).isoformat(), **record}
        self._fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._fh.flush()
        self.count += 1

    def close(self) -> None:
        if self._fh is not None and not self._fh.closed:
            self._fh.close()


def _host(base_url: str | None) -> str:
    return urlsplit(base_url or "").hostname or "unknown host"


class ChatClient:
    """POSTs `{base_url}/chat/completions`. One httpx client per call: nothing is left open."""

    def __init__(self, endpoint: EndpointConfig, sem: asyncio.Semaphore,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.endpoint = endpoint
        self.sem = sem
        self.transport = transport

    def _url(self, path: str) -> str:
        return (self.endpoint.base_url or "").rstrip("/") + path

    def _headers(self) -> dict[str, str]:
        name = self.endpoint.api_key_env
        key = lookup_key(name) if name else None
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _snippet(self, resp: httpx.Response) -> str:
        """The first 300 characters of an error response body, with the API key masked."""
        text = resp.text[:300]
        name = self.endpoint.api_key_env
        key = lookup_key(name) if name else None
        return text.replace(key, "***") if key else text

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport, timeout=self.endpoint.timeout_s)

    async def chat(self, system: str, user: str, *, temperature: float,
                   max_tokens: int | None = None,
                   json_mode: bool | None = None) -> ChatReply:
        """`json_mode`: None uses the endpoint setting; False omits `response_format`."""
        ep = self.endpoint
        body: dict = {
            "model": ep.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens if max_tokens is not None else ep.max_tokens,
        }
        if ep.json_mode if json_mode is None else json_mode:
            body["response_format"] = {"type": "json_object"}
        body.update(ep.extra_body)
        async with self.sem:
            start = time.monotonic()
            try:
                async with self._client() as client:
                    resp = await client.post(self._url("/chat/completions"), json=body,
                                             headers=self._headers())
            except httpx.ConnectError:
                raise LLMError(f"connect failed: {_host(ep.base_url)}") from None
            except httpx.TimeoutException:
                raise LLMError("timed out") from None
            except httpx.HTTPError as e:
                raise LLMError(f"request failed: {type(e).__name__}") from None
        latency = int((time.monotonic() - start) * 1000)
        if resp.status_code != 200:
            raise LLMError(f"HTTP {resp.status_code}", self._snippet(resp))
        try:
            data = resp.json()
            choices = data.get("choices")
        except (ValueError, AttributeError):
            raise LLMError("bad response") from None
        if not choices:
            raise LLMError("no choices")
        try:
            choice = choices[0]
            content = choice["message"].get("content") or ""
            finish = choice.get("finish_reason")
            reasoning = choice["message"].get("reasoning_content") or choice["message"].get(
                "reasoning")
        except (KeyError, TypeError, AttributeError, IndexError):
            raise LLMError("bad response") from None
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return ChatReply(content=content, finish_reason=finish, usage=usage, latency_ms=latency,
                         reasoning_chars=len(reasoning) if isinstance(reasoning, str) and reasoning
                         else None)

    async def ping(self) -> None:
        """GET `{base_url}/models`. Raises LLMError when the server is unreachable, rejects the
        key (401/403) or fails (>= 500); 404/405 pass (some servers have no `/models`)."""
        try:
            async with self._client() as client:
                resp = await client.get(self._url("/models"), headers=self._headers())
        except httpx.ConnectError:
            raise LLMError(f"connect failed: {_host(self.endpoint.base_url)}") from None
        except httpx.TimeoutException:
            raise LLMError("timed out") from None
        except httpx.HTTPError as e:
            raise LLMError(f"request failed: {type(e).__name__}") from None
        if resp.status_code in (401, 403) or resp.status_code >= 500:
            raise LLMError(f"HTTP {resp.status_code}")
