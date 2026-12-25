from __future__ import annotations

import urllib.error
from dataclasses import dataclass


OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
OPENAI_EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_AZURE_API_VERSION = "2024-10-21"


@dataclass(frozen=True)
class ProviderConfig:
    key: str
    display_name: str
    default_chat_model: str | None
    default_embedding_model: str | None
    chat_presets: tuple[tuple[str, str], ...] = ()
    supports_embeddings: bool = True


# Presets are UI examples, not a promise that a provider currently offers a
# model. Users can always enter a model or deployment name directly.
PROVIDER_CONFIGS: dict[str, ProviderConfig] = {
    "openai": ProviderConfig(
        key="openai",
        display_name="OpenAI",
        default_chat_model="gpt-5.5",
        default_embedding_model="text-embedding-3-small",
        chat_presets=(
            ("gpt-5.5", "GPT-5.5"),
            ("gpt-5.4", "GPT-5.4"),
            ("gpt-5.4-mini", "GPT-5.4 Mini"),
        ),
    ),
    "gemini": ProviderConfig(
        key="gemini",
        display_name="Gemini",
        default_chat_model="gemini-3.5-flash",
        default_embedding_model="gemini-embedding-001",
        chat_presets=(
            ("gemini-3.5-flash", "Gemini 3.5 Flash"),
            ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview"),
            ("gemini-3.1-flash", "Gemini 3.1 Flash"),
            ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite"),
        ),
    ),
    "claude": ProviderConfig(
        key="claude",
        display_name="Claude",
        default_chat_model="claude-sonnet-5",
        default_embedding_model=None,
        chat_presets=(
            ("claude-sonnet-5", "Claude Sonnet 5"),
            ("claude-opus-4-8", "Claude Opus 4.8"),
            ("claude-sonnet-4-6", "Claude Sonnet 4.6"),
            ("claude-haiku-4-5-20251001", "Claude Haiku 4.5"),
        ),
        supports_embeddings=False,
    ),
    "azure_openai": ProviderConfig(
        key="azure_openai",
        display_name="Azure OpenAI",
        default_chat_model=None,
        default_embedding_model=None,
    ),
    "openai_compatible": ProviderConfig(
        key="openai_compatible",
        display_name="OpenAI-compatible",
        default_chat_model="gpt-5.5",
        default_embedding_model="text-embedding-3-small",
    ),
}


def provider_config(provider: str) -> ProviderConfig:
    normalized = provider.strip().casefold()
    if normalized == "custom":
        normalized = "openai_compatible"
    try:
        return PROVIDER_CONFIGS[normalized]
    except KeyError as exc:
        raise ValueError(f"Unsupported provider: {provider}") from exc


def explain_failure(exc: Exception) -> str:
    """외부 AI 호출이 실패한 까닭과 할 일. 응답 본문과 키는 넣지 않는다."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in {401, 403}:
            advice = "API 키가 맞지 않거나 쓸 권한이 없습니다. 키를 다시 확인하세요"
        elif exc.code == 404:
            advice = "모델 이름이나 주소를 찾지 못했습니다. 모델명과 주소를 확인하세요"
        elif exc.code == 429:
            advice = "사용 한도를 넘었거나 잔액이 없습니다. 잠시 뒤 다시 하거나 AI 회사 계정을 확인하세요"
        elif exc.code >= 500:
            advice = "AI 회사 서버에 문제가 있습니다. 잠시 뒤 다시 하세요"
        else:
            advice = "AI 회사가 요청을 받지 않았습니다. 모델명과 설정을 확인하세요"
        return f"{advice}(HTTP {exc.code})"
    if isinstance(exc, (urllib.error.URLError, TimeoutError)):
        return "AI 회사 서버에 연결하지 못했습니다. 인터넷 연결이나 기관 방화벽을 확인하세요"
    return f"AI 회사의 답을 읽지 못했습니다. 다른 모델로 다시 해 보세요({exc.__class__.__name__})"


def ui_chat_presets() -> dict[str, list[list[str]]]:
    return {
        key: [[model, label] for model, label in config.chat_presets]
        for key, config in PROVIDER_CONFIGS.items()
        if config.chat_presets
    }
