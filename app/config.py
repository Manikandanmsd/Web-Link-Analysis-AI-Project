"""Application configuration loaded from environment variables and .env file."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized configuration for the FastAPI application."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "AI Link Analysis & Prospect Discovery API"
    APP_VERSION: str = "1.0.0"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 4000
    LOG_LEVEL: str = "INFO"

    # LLM settings
    LLM_PROVIDER: str = "auto"  # auto | gemini | openai | anthropic | heuristic
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"

    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-3-5-haiku-latest"

    # Discovery / Search APIs
    SERPAPI_API_KEY: str = ""
    GOOGLE_CSE_API_KEY: str = ""
    GOOGLE_CSE_CX: str = ""
    TAVILY_API_KEY: str = ""
    YOUTUBE_API_KEY: str = ""

    # Runtime settings
    REQUEST_TIMEOUT_SECONDS: float = 15.0
    CACHE_TTL_SECONDS: int = 1800
    MAX_HTML_CHARS: int = 15000
    ENABLE_LIVE_PUBLIC_SEARCH: bool = True

    def active_llm_provider(self) -> str:
        """Resolve which LLM provider will be used at runtime."""
        requested = (self.LLM_PROVIDER or "auto").strip().lower()
        if requested != "auto":
            if requested == "gemini" and self.GEMINI_API_KEY:
                return "gemini"
            if requested == "openai" and self.OPENAI_API_KEY:
                return "openai"
            if requested == "anthropic" and self.ANTHROPIC_API_KEY:
                return "anthropic"
            if requested == "heuristic":
                return "heuristic"

        if self.GEMINI_API_KEY:
            return "gemini"
        if self.OPENAI_API_KEY:
            return "openai"
        if self.ANTHROPIC_API_KEY:
            return "anthropic"
        return "heuristic"

    def configured_search_sources(self) -> list[str]:
        """List active search/discovery backends."""
        sources: list[str] = []
        if self.SERPAPI_API_KEY:
            sources.append("serpapi")
        if self.GOOGLE_CSE_API_KEY and self.GOOGLE_CSE_CX:
            sources.append("google_cse")
        if self.TAVILY_API_KEY:
            sources.append("tavily")
        if self.YOUTUBE_API_KEY:
            sources.append("youtube_api")
        if self.ENABLE_LIVE_PUBLIC_SEARCH:
            sources.append("public_web_discovery")
        return sources


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
