"""Build the configured provider."""

from __future__ import annotations

from idp.config import AppSettings
from idp.llm.base import Provider
from idp.llm.gemini import GeminiProvider
from idp.llm.mock import MockProvider


def build(settings: AppSettings) -> Provider | None:
    """Build the provider from LLM_PROVIDER (None disables the LLM step: rules only)."""
    if settings.llm_provider == "none":
        return None
    if settings.llm_provider == "gemini":
        return GeminiProvider(
            settings.gemini_api_key.get_secret_value(),
            settings.gemini_model,
            settings.gemini_base_url,
            settings.llm_timeout_seconds,
        )
    return MockProvider()
