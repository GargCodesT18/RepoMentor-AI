"""OpenAI-compatible provider configuration and transport."""

import os
from typing import Protocol
from urllib.parse import urlsplit

from pydantic import Field

from repomentor.core.models import Record


class ExplanationSettings(Record):
    model: str = Field(default="openrouter/free", min_length=1, max_length=160)
    base_url: str = "https://openrouter.ai/api/v1"
    timeout: float = Field(default=20, gt=0, le=120)
    max_output_tokens: int = Field(default=600, ge=64, le=2000)
    input_budget: int = Field(default=8000, ge=1024, le=32_000)
    reasoning_enabled: bool | None = None

    @classmethod
    def from_environment(cls) -> "ExplanationSettings":
        values = {
            name: os.environ[f"REPOMENTOR_LLM_{name.upper()}"]
            for name in cls.model_fields
            if f"REPOMENTOR_LLM_{name.upper()}" in os.environ
        }
        return cls.model_validate(values)


class Provider(Protocol):
    def complete(self, system: str, payload: str, settings: ExplanationSettings) -> str: ...


class OpenRouter:
    """OpenAI-compatible client configured by operator settings and environment."""

    @classmethod
    def from_environment(cls) -> "OpenRouter | None":
        return cls() if os.getenv("OPENROUTER_API_KEY", "").strip() else None

    def complete(self, system: str, payload: str, settings: ExplanationSettings) -> str:
        from openai import DefaultHttpxClient, OpenAI

        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            raise ValueError("Provider credentials are unavailable.")
        url = urlsplit(settings.base_url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
        ):
            raise ValueError("Provider must be a credential-free HTTPS API endpoint.")
        reasoning_options = None
        if url.hostname == "openrouter.ai" and settings.reasoning_enabled is not None:
            reasoning_options = {"reasoning": {"enabled": settings.reasoning_enabled}}
        with OpenAI(
            api_key=api_key,
            base_url=settings.base_url,
            timeout=settings.timeout,
            max_retries=0,
            http_client=DefaultHttpxClient(follow_redirects=False),
        ) as client:
            result = client.chat.completions.create(
                model=settings.model,
                max_tokens=settings.max_output_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": payload},
                ],
                response_format={"type": "json_object"},
                extra_body=reasoning_options,
            )
        if len(result.choices) != 1 or result.choices[0].finish_reason != "stop":
            raise ValueError("Provider did not return a complete result.")
        return (result.choices[0].message.content or "").replace(api_key, "[redacted]")
