"""Embedding providers. The mock is a deterministic hashed bag-of-words (lexical, not truly semantic)."""
import hashlib
import math

import httpx

from app.ai.base import AIRateLimit, AITimeout, AIUnavailable
from app.ai.text import stems
from app.config import Settings


class MockEmbeddingProvider:
    name = "mock"

    def __init__(self, model: str, dim: int):
        self.model, self.dim = model, dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for s in stems(t):
                h = int(hashlib.sha256(s.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


class OpenAIEmbeddingProvider:
    name = "openai"

    def __init__(self, s: Settings):
        self.s, self.model, self.dim = s, s.embedding_model, s.embedding_dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            r = httpx.post(
                f"{self.s.ai_base_url.rstrip('/')}/embeddings",
                headers={"Authorization": f"Bearer {self.s.ai_api_key}"},
                json={"model": self.model, "input": texts},
                timeout=self.s.ai_timeout_seconds,
            )
        except httpx.TimeoutException as e:
            raise AITimeout("The embedding provider timed out.") from e
        except httpx.HTTPError as e:
            raise AIUnavailable("The embedding provider is unreachable.") from e
        if r.status_code == 429:
            raise AIRateLimit("The embedding provider rate limit was hit.")
        if r.status_code >= 500:
            raise AIUnavailable("The embedding provider is unavailable.")
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    num = sum(x * y for x, y in zip(a, b, strict=True))
    da, db_ = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return num / (da * db_) if da and db_ else 0.0
