from typing import Optional

from app.core.config import get_settings


def get_chat_llm():
    """
    Build a LangChain ChatOpenAI client configured for ANY OpenAI-compatible provider
    (Groq, Gemini, OpenRouter, Ollama, OpenAI, etc.) using .env settings.
    Returns None when no API key is configured (except local Ollama).
    """
    settings = get_settings()
    provider = settings.LLM_PROVIDER.lower().strip()
    api_key = settings.effective_llm_api_key
    base_url: Optional[str] = settings.effective_llm_base_url or None

    if provider == "none":
        return None
    if not api_key and provider != "ollama":
        return None

    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.LLM_MODEL,
        api_key=api_key or "ollama",
        base_url=base_url,
        temperature=0,
        max_tokens=settings.AI_MAX_TOKENS,
        timeout=settings.AI_TIMEOUT_SECONDS,
    )
