import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx2
from pydantic import BaseModel, ValidationError

from novapryx.providers.contracts import (
    Capability,
    ChatRequest,
    ChatResult,
    Delta,
    Embeddings,
    ModelInfo,
    Provider,
    ProviderError,
    ToolCall,
    Usage,
    require,
)

OPENAI_CHAT = {"gpt-4.1-mini", "gpt-4.1-mini-2025-04-14", "gpt-4o-mini", "gpt-4o-mini-2024-07-18"}
OPENAI_EMBEDDINGS = {"text-embedding-3-small", "text-embedding-3-large"}


def parse_object(value: str) -> dict[str, Any]:
    try:
        result = json.loads(value)
    except ValueError:
        raise ProviderError("invalid_response", "Provider returned invalid JSON.") from None
    if not isinstance(result, dict):
        raise ProviderError("invalid_response", "Provider returned an unexpected record.")
    return result


def validate_status(response: httpx2.Response) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status in {401, 403}:
        raise ProviderError("authentication", "The provider denied access. Check its credentials.")
    if status == 429 or status >= 500:
        raise ProviderError("unavailable", "The provider is busy or unavailable.", retryable=True)
    if status == 404:
        raise ProviderError("unknown_model", "The provider resource or model was not found.")
    raise ProviderError("rejected_request", "The provider rejected the request.")


async def records(
    client: httpx2.AsyncClient, path: str, payload: dict[str, Any], *, sse: bool
) -> AsyncIterator[dict[str, Any]]:
    try:
        async with client.stream("POST", path, json=payload) as response:
            validate_status(response)
            async for line in response.aiter_lines():
                if not line or (sse and not line.startswith("data:")):
                    continue
                data = line.removeprefix("data:").strip() if sse else line
                if sse and data == "[DONE]":
                    return
                yield parse_object(data)
    except httpx2.RequestError:
        raise ProviderError(
            "unavailable", "Could not reach the provider.", retryable=True
        ) from None


class HttpProvider:
    def __init__(self, client: httpx2.AsyncClient):
        self.client = client

    async def get_json(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = await self.client.request(
                "GET" if payload is None else "POST", path, json=payload
            )
        except httpx2.RequestError:
            raise ProviderError(
                "unavailable", "Could not reach the provider.", retryable=True
            ) from None
        validate_status(response)
        return parse_object(response.text)


def tool_payload(request: ChatRequest) -> list[dict[str, Any]]:
    return [{"type": "function", "function": t.model_dump()} for t in request.tools]


def read_tools(message: dict[str, Any]) -> list[ToolCall]:
    calls = []
    for call in message.get("tool_calls") or []:
        function = call.get("function", {})
        arguments = function.get("arguments", {})
        if isinstance(arguments, str):
            arguments = parse_object(arguments)
        calls.append(ToolCall(id=call.get("id"), name=function.get("name"), arguments=arguments))
    return calls


def chat_capabilities(model: ModelInfo, request: ChatRequest) -> None:
    require(model, "chat")
    if request.schema_ is not None:
        require(model, "structured")
    if request.tools:
        require(model, "tools")
    if request.tools and request.schema_ is not None:
        raise ProviderError("unsupported_request", "Choose structured output or tool proposals.")


async def structured[T: BaseModel](
    adapter: Provider, request: ChatRequest, result_type: type[T]
) -> tuple[T, Usage]:
    schema = result_type.model_json_schema()
    result = await adapter.chat(request.model_copy(update={"schema_": schema}))
    try:
        return result_type.model_validate_json(result.text), result.usage
    except ValidationError:
        raise ProviderError("invalid_response", "Model output did not match the schema.") from None


class OllamaProvider(HttpProvider):
    def __init__(self, client: httpx2.AsyncClient, *, allow_stream: bool = True):
        super().__init__(client)
        self.allow_stream = allow_stream

    async def installed(self) -> dict[str, str | None]:
        response = await self.get_json("api/tags")
        return {
            row["name"]: row.get("digest")
            for row in response.get("models", [])
            if not row.get("remote_host")
            and not row.get("remote_model")
            and not row["name"].endswith((":cloud", "-cloud"))
        }

    async def describe(self, model_id: str, revision: str | None) -> ModelInfo:
        result = await self.get_json("api/show", {"model": model_id})
        capabilities: list[Capability] = []
        if "completion" in result.get("capabilities", []):
            capabilities.append("chat")
            if self.allow_stream:
                capabilities.append("stream")
            capabilities.append("structured")
        if "tools" in result.get("capabilities", []):
            capabilities.append("tools")
        if "embedding" in result.get("capabilities", []):
            capabilities.append("embeddings")
        if result.get("remote_host") or result.get("remote_model"):
            raise ProviderError(
                "unsupported_model", "Select a model installed on the local server."
            )
        return ModelInfo(id=model_id, capabilities=capabilities, revision=revision)

    async def models(self) -> list[ModelInfo]:
        installed = await self.installed()
        return [await self.describe(name, installed[name]) for name in sorted(installed)[:32]]

    async def model(self, model_id: str) -> ModelInfo:
        installed = await self.installed()
        if model_id not in installed:
            raise ProviderError("unknown_model", "The selected model is not installed locally.")
        return await self.describe(model_id, installed[model_id])

    @staticmethod
    def payload(request: ChatRequest, *, stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model,
            "stream": stream,
            "messages": [m.model_dump() for m in request.messages],
            "options": {
                "num_predict": request.max_output_tokens,
                **({"num_ctx": request.context_tokens} if request.context_tokens else {}),
            },
        }
        if request.schema_ is not None:
            body["format"] = request.schema_
        if request.tools:
            body["tools"] = tool_payload(request)
        return body

    @staticmethod
    def usage(record: dict[str, Any]) -> Usage:
        return Usage(
            input_tokens=record.get("prompt_eval_count"), output_tokens=record.get("eval_count")
        )

    async def chat(self, request: ChatRequest) -> ChatResult:
        chat_capabilities(await self.model(request.model), request)
        result = await self.get_json("api/chat", self.payload(request, stream=False))
        message = result.get("message", {})
        if not result.get("done") or result.get("done_reason") == "length":
            raise ProviderError("incomplete", "The response reached its output limit.")
        return ChatResult(
            text=message.get("content") or "",
            tool_calls=read_tools(message),
            usage=self.usage(result),
        )

    async def stream(self, request: ChatRequest) -> AsyncIterator[Delta]:
        require(await self.model(request.model), "stream")
        if request.tools or request.schema_ is not None:
            raise ProviderError("unsupported_request", "Streaming supports text chat.")
        async for record in records(
            self.client, "api/chat", self.payload(request, stream=True), sse=False
        ):
            if record.get("error"):
                raise ProviderError("provider_error", "Ollama could not complete the request.")
            text = record.get("message", {}).get("content") or ""
            if record.get("done"):
                yield Delta(text=text, usage=self.usage(record))
                if record.get("done_reason") == "length":
                    raise ProviderError("incomplete", "The response reached its output limit.")
                return
            if text:
                yield Delta(text=text)
        raise ProviderError("incomplete", "Ollama closed the stream before completion.")

    async def embed(self, model_id: str, inputs: Sequence[str]) -> Embeddings:
        require(await self.model(model_id), "embeddings")
        result = await self.get_json(
            "api/embed", {"model": model_id, "input": list(inputs), "truncate": False}
        )
        return Embeddings(
            vectors=result["embeddings"], usage=Usage(input_tokens=result.get("prompt_eval_count"))
        )


class OpenAIProvider(HttpProvider):
    @staticmethod
    def info(model_id: str) -> ModelInfo:
        capabilities: list[Capability] = []
        if model_id in OPENAI_CHAT:
            capabilities.extend(("chat", "stream", "structured", "tools"))
        elif model_id in OPENAI_EMBEDDINGS:
            capabilities.append("embeddings")
        return ModelInfo(id=model_id, capabilities=capabilities)

    async def models(self) -> list[ModelInfo]:
        response = await self.get_json("models")
        return [
            self.info(model_id)
            for model_id in sorted({row["id"] for row in response.get("data", [])})
        ]

    async def model(self, model_id: str) -> ModelInfo:
        model = self.info(model_id)
        if not model.capabilities:
            raise ProviderError("unsupported_model", "Capabilities are unlisted for this model.")
        return model

    @staticmethod
    def payload(request: ChatRequest, *, stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model,
            "stream": stream,
            "messages": [m.model_dump() for m in request.messages],
            "max_completion_tokens": request.max_output_tokens,
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        if request.schema_ is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_result",
                    "schema": request.schema_,
                    "strict": True,
                },
            }
        if request.tools:
            body["tools"] = tool_payload(request)
        return body

    @staticmethod
    def usage(record: dict[str, Any]) -> Usage:
        usage = record.get("usage") or {}
        return Usage(
            input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens")
        )

    @staticmethod
    def finish(choice: dict[str, Any], message: dict[str, Any]) -> None:
        if message.get("refusal") or choice.get("finish_reason") == "content_filter":
            raise ProviderError("refusal", "The model declined the request.")
        if choice.get("finish_reason") == "length":
            raise ProviderError("incomplete", "The response reached its output limit.")

    async def chat(self, request: ChatRequest) -> ChatResult:
        chat_capabilities(await self.model(request.model), request)
        result = await self.get_json("chat/completions", self.payload(request, stream=False))
        choices = result.get("choices") or []
        if not choices:
            raise ProviderError("invalid_response", "The provider returned no completion.")
        choice = choices[0]
        message = choice.get("message", {})
        self.finish(choice, message)
        return ChatResult(
            text=message.get("content") or "",
            tool_calls=read_tools(message),
            usage=self.usage(result),
        )

    async def stream(self, request: ChatRequest) -> AsyncIterator[Delta]:
        require(await self.model(request.model), "stream")
        if request.tools or request.schema_ is not None:
            raise ProviderError("unsupported_request", "Streaming supports text chat.")
        finished = False
        async for record in records(
            self.client, "chat/completions", self.payload(request, stream=True), sse=True
        ):
            if record.get("error"):
                raise ProviderError("provider_error", "OpenAI could not complete the request.")
            for choice in record.get("choices") or []:
                message = choice.get("delta") or {}
                self.finish(choice, message)
                if message.get("content"):
                    yield Delta(text=message["content"])
                finished |= choice.get("finish_reason") == "stop"
            if record.get("usage"):
                yield Delta(usage=self.usage(record))
        if not finished:
            raise ProviderError("incomplete", "OpenAI closed the stream before completion.")

    async def embed(self, model_id: str, inputs: Sequence[str]) -> Embeddings:
        require(await self.model(model_id), "embeddings")
        result = await self.get_json("embeddings", {"model": model_id, "input": list(inputs)})
        return Embeddings(
            vectors=[
                item["embedding"] for item in sorted(result["data"], key=lambda item: item["index"])
            ],
            usage=self.usage(result),
        )


def transport(origin: str, secret: str | None) -> httpx2.AsyncClient:
    headers = {"Authorization": f"Bearer {secret}"} if secret else {}
    return httpx2.AsyncClient(
        base_url=origin,
        headers=headers,
        follow_redirects=False,
        trust_env=False,
        timeout=httpx2.Timeout(60, connect=5),
    )
