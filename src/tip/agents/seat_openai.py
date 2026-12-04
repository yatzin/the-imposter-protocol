"""`openai_compat` seat: sends the rendered prompt to an OpenAI-compatible chat endpoint."""
import time

from tip.agents.decision import DecisionRequest
from tip.agents.llm import ChatClient, LLMError, strip_think
from tip.agents.seats import SeatContext
from tip.core.config import EndpointConfig, SeatConfig
from tip.core.registry import SEATS
from tip.core.rng import Rng


@SEATS.register("openai_compat")
class OpenAICompatSeat:
    wants_prompt = True
    has_chat_client = True  # `client` serves `memory.summarizer: self`

    def __init__(self, seat: SeatConfig, ctx: SeatContext):
        if seat.endpoint is None or seat.endpoint not in ctx.endpoints:
            raise ValueError(f"seat {seat.color}: unknown endpoint {seat.endpoint!r}")
        for locked in ("base_url", "concurrency"):  # would bypass the ping / the shared pool
            if locked in seat.options:
                raise ValueError(f"seat {seat.color}: options cannot set {locked}; "
                                 "set it on the endpoint")
        fields = {k: v for k, v in seat.options.items() if k in EndpointConfig.model_fields}
        self.endpoint = EndpointConfig.model_validate(
            {**ctx.endpoints[seat.endpoint].model_dump(), **fields})
        self.color = seat.color
        self.timeout_s = self.endpoint.timeout_s
        self.temperature = min(2.0, max(0.0, self.endpoint.temperature + seat.temperature_offset))
        self.io_log = ctx.io_log
        self.client = ChatClient(self.endpoint, ctx.pools[seat.endpoint], ctx.transport)

    @classmethod
    def from_config(cls, seat: SeatConfig, rng: Rng,
                    ctx: SeatContext | None = None) -> "OpenAICompatSeat":
        """options: any EndpointConfig field overrides the endpoint's value for this seat."""
        if ctx is None:
            raise ValueError(f"seat {seat.color}: openai_compat needs endpoints")
        return cls(seat, ctx)

    async def decide(self, req: DecisionRequest) -> str:
        if req.prompt is None:
            raise ValueError("no prompt")
        ep = self.endpoint
        record = {"seat": self.color, "purpose": "decision", "prompt_id": req.prompt.id,
                  "params": {"model": ep.model, "temperature": self.temperature,
                             "max_tokens": ep.max_tokens, "json_mode": ep.json_mode},
                  "response": None, "finish_reason": None, "usage": {}, "latency_ms": 0,
                  "error": None}
        start = time.monotonic()
        try:
            reply = await self.client.chat(req.prompt.system, req.prompt.user,
                                           temperature=self.temperature)
            record.update(response=reply.content, finish_reason=reply.finish_reason,
                          usage=reply.usage, latency_ms=reply.latency_ms)
            if reply.reasoning_chars is not None:
                record["reasoning_chars"] = reply.reasoning_chars
            if reply.finish_reason == "length":
                raise LLMError("reply truncated at max_tokens")
            return strip_think(reply.content)
        except BaseException as e:
            record["error"] = str(e) or type(e).__name__
            if isinstance(e, LLMError) and e.body:
                record["error_body"] = e.body
            record["latency_ms"] = record["latency_ms"] or int((time.monotonic() - start) * 1000)
            raise
        finally:
            if self.io_log is not None:
                self.io_log.write(record)
