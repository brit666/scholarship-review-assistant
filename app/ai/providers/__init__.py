"""Provider selection. `fake` is only constructible when ALLOW_FAKE_AI=1 (tests); never in production."""

from __future__ import annotations

import os

from app.ai.providers.base import Extractor, ProviderError
from app.config import Settings

PROVIDERS = ("gemini", "openrouter", "ollama")


def get_provider(settings: Settings) -> Extractor:
    name = settings.ai_provider.strip().lower()
    if name == "fake":
        if os.environ.get("ALLOW_FAKE_AI") != "1":
            raise ProviderError("NOT_CONFIGURED", "AI_PROVIDER=fake is only available in tests.")
        from app.ai.providers.fake import FakeExtractor

        return FakeExtractor()
    if name == "gemini":
        if not settings.gemini_api_key:
            raise ProviderError("NOT_CONFIGURED", "GEMINI_API_KEY is missing.")
        from app.ai.providers.gemini import GeminiExtractor

        return GeminiExtractor(settings.gemini_api_key, settings.gemini_model, settings.ai_timeout_seconds,
                               settings.ai_max_output_tokens)
    if name == "openrouter":
        from app.ai.providers.openrouter import OpenRouterExtractor

        return OpenRouterExtractor(settings.openrouter_api_key, settings.openrouter_model,
                                   settings.ai_timeout_seconds, settings.ai_max_output_tokens)
    if name == "ollama":
        from app.ai.providers.ollama import OllamaExtractor

        return OllamaExtractor(settings.ollama_url, settings.ollama_model, settings.ai_timeout_seconds)
    raise ProviderError("NOT_CONFIGURED", f"AI_PROVIDER must be one of {', '.join(PROVIDERS)}.")
