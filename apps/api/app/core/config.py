from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

PROVIDER_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"
    SEED_DEMO_WORKSPACE: bool = True

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/gst_recon"
    SYNC_DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/gst_recon"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET_KEY: str = "dev-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 720

    CORS_ORIGINS: str = "http://localhost:3000"

    # Universal LLM settings (Groq, Gemini, OpenRouter, OpenAI, Ollama, etc.)
    LLM_PROVIDER: str = "groq"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = "openai/gpt-oss-120b"

    # Optional legacy fallbacks
    OPENAI_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    # Separate embedding settings (default "local" needs no paid API key)
    EMBEDDING_PROVIDER: str = "local"
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIM: int = 1536

    # Guardrails & operational limits
    AI_MAX_TOOL_CALLS: int = 8
    AI_MAX_TOKENS: int = 4096
    AI_TIMEOUT_SECONDS: int = 25
    AI_RATE_LIMIT_PER_MINUTE: int = 30
    RAG_MIN_SIMILARITY: float = 0.25

    @property
    def effective_llm_api_key(self) -> str:
        if self.LLM_API_KEY:
            return self.LLM_API_KEY
        if self.LLM_PROVIDER.lower() == "groq" and self.GROQ_API_KEY:
            return self.GROQ_API_KEY
        if self.OPENAI_API_KEY:
            return self.OPENAI_API_KEY
        if self.GROQ_API_KEY:
            return self.GROQ_API_KEY
        return ""

    @property
    def effective_llm_base_url(self) -> str:
        if self.LLM_BASE_URL:
            return self.LLM_BASE_URL
        return PROVIDER_BASE_URLS.get(self.LLM_PROVIDER.lower(), "")

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
