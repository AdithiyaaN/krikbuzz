"""Provider-neutral structured text generation and optional compatible adapter."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=1, max_length=6000)
    facts: dict[str, object]
    max_output_chars: int = Field(default=800, ge=1, le=4000)


class GenerationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    provider: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=160)


class TextGenerationProvider(Protocol):
    provider_name: str
    model_name: str

    async def generate(self, request: GenerationRequest) -> GenerationResponse: ...


class ProviderUnavailable(RuntimeError):
    pass


class OpenAICompatibleProvider:
    """Adapter for providers implementing the common chat-completions HTTP shape."""

    provider_name = "openai_compatible"

    def __init__(self, *, model: str, api_key: str, base_url: str, timeout: float):
        self.model_name = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def generate(self, request: GenerationRequest) -> GenerationResponse:
        return await asyncio.to_thread(self._generate_sync, request)

    def _generate_sync(self, request: GenerationRequest) -> GenerationResponse:
        if not self.model_name or not self.base_url or not self.api_key:
            raise ProviderUnavailable("AI provider configuration is incomplete")
        endpoint = self.base_url if self.base_url.endswith("/chat/completions") else f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model_name,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": request.instructions},
                {"role": "user", "content": json.dumps({"task": request.task, "facts": request.facts}, ensure_ascii=False)},
            ],
        }
        body = json.dumps(payload).encode("utf-8")
        http_request = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "OpenAI/Python",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self.timeout) as response:
                data = json.loads(response.read(1_000_000).decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
            return GenerationResponse(text=text, provider=self.provider_name, model=self.model_name)
        except urllib.error.HTTPError as exc:
            # HTTP status is useful for operations; never include response text or request details.
            raise ProviderUnavailable(f"AI provider returned HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as exc:
            # Do not include provider payloads or secrets in the exception text.
            raise ProviderUnavailable("AI provider request failed") from exc


def create_text_provider(settings: Settings) -> TextGenerationProvider | None:
    provider = settings.ai_provider.strip().lower()
    if provider == "none":
        return None
    if provider == "openai_compatible":
        key = settings.ai_api_key.get_secret_value() if settings.ai_api_key is not None else ""
        return OpenAICompatibleProvider(
            model=settings.ai_model,
            api_key=key,
            base_url=settings.ai_base_url,
            timeout=settings.ai_request_timeout_seconds,
        )
    raise ValueError(f"Unsupported AI_PROVIDER: {settings.ai_provider}")


def create_ask_text_provider(settings: Settings) -> TextGenerationProvider | None:
    """Build the Ask Match provider independently from commentary configuration."""
    provider = settings.ask_ai_provider.strip().lower()
    if provider == "none":
        return None
    if provider == "openai_compatible":
        key = settings.ask_ai_api_key.get_secret_value() if settings.ask_ai_api_key is not None else ""
        return OpenAICompatibleProvider(
            model=settings.ask_ai_model,
            api_key=key,
            base_url=settings.ask_ai_base_url,
            timeout=settings.ask_ai_request_timeout_seconds,
        )
    raise ValueError(f"Unsupported ASK_AI_PROVIDER: {settings.ask_ai_provider}")
