"""Provider interfaces and error taxonomy. API keys never leave the backend."""
from typing import Protocol


class AIError(Exception):
    """User-presentable AI failure."""

    transient = False


class AITimeout(AIError):
    transient = True


class AIRateLimit(AIError):
    transient = True


class AIUnavailable(AIError):
    transient = True


class AIMalformedOutput(AIError):
    transient = True


class AIBudgetExhausted(AIError):
    transient = False


class LLMProvider(Protocol):
    name: str
    model: str

    def complete_json(self, task: str, instructions: str, payload: dict) -> dict: ...


class EmbeddingProvider(Protocol):
    name: str
    model: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...
