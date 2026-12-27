from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

Kind = Literal["ollama", "openai"]
Capability = Literal["chat", "stream", "structured", "tools", "embeddings"]


class ProviderError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class ModelInfo(BaseModel):
    id: str
    capabilities: list[Capability]
    revision: str | None = None


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class Tool(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


class ToolCall(BaseModel):
    id: str | None = None
    name: str
    arguments: dict[str, Any]


class Usage(BaseModel):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class ChatRequest(BaseModel):
    model: str
    messages: list[Message]
    max_output_tokens: int = Field(default=128, ge=1, le=4096)
    context_tokens: int | None = Field(default=None, ge=512, le=8192)
    schema_: dict[str, Any] | None = None
    tools: list[Tool] = Field(default_factory=list)


class ChatResult(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


class Delta(BaseModel):
    text: str = ""
    usage: Usage | None = None


class Embeddings(BaseModel):
    vectors: list[list[float]]
    usage: Usage


class Provider(Protocol):
    async def models(self) -> list[ModelInfo]: ...

    async def model(self, model_id: str) -> ModelInfo: ...

    async def chat(self, request: ChatRequest) -> ChatResult: ...

    def stream(self, request: ChatRequest) -> AsyncIterator[Delta]: ...

    async def embed(self, model_id: str, inputs: Sequence[str]) -> Embeddings: ...


def require(model: ModelInfo, *capabilities: Capability) -> None:
    if not set(capabilities).issubset(model.capabilities):
        raise ProviderError("unsupported_model", "The model does not support this operation.")
