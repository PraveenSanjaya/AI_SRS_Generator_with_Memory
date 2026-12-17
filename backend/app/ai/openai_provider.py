"""OpenAI-compatible chat-completions adapter (OpenAI, Azure OpenAI gateways, local servers)."""
import json

import httpx

from app.ai.base import AIMalformedOutput, AIRateLimit, AITimeout, AIUnavailable
from app.config import Settings


class OpenAICompatibleLLM:
    name = "openai"

    def __init__(self, s: Settings):
        self.s, self.model = s, s.ai_model

    def complete_json(self, task: str, instructions: str, payload: dict) -> dict:
        body = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": instructions},
                # The payload is DATA. Untrusted document text only ever appears inside this JSON value.
                {"role": "user", "content": json.dumps({"task": task, "data": payload}, ensure_ascii=False)},
            ],
        }
        try:
            r = httpx.post(
                f"{self.s.ai_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.s.ai_api_key}"},
                json=body,
                timeout=self.s.ai_timeout_seconds,
            )
        except httpx.TimeoutException as e:
            raise AITimeout("The AI provider timed out.") from e
        except httpx.HTTPError as e:
            raise AIUnavailable("The AI provider is unreachable.") from e
        if r.status_code == 429:
            raise AIRateLimit("The AI provider rate limit was reached. Try again shortly.")
        if r.status_code >= 500:
            raise AIUnavailable("The AI provider is temporarily unavailable.")
        if r.status_code in (401, 403):
            raise AIUnavailable("The AI provider rejected the configured credentials.")
        r.raise_for_status()
        try:
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise AIMalformedOutput("The AI provider returned a response that was not valid JSON.") from e
