"""Configuration management using pydantic-settings."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

_LOOPBACK_HOSTS = ("127.0.0.1", "localhost")


def validate_radar_origin(value: str) -> str:
    """Return ``value`` normalised (lower-case, no trailing slash) if it's a loopback http origin.

    Raises ValueError for any other scheme or host, userinfo, a bad port, or a path/query/fragment.
    The host is compared exactly, so lookalikes such as ``127.0.0.1.evil.com`` are refused.
    """
    loopback_error = f"radar_origin must be a loopback http origin, got {value!r}"
    parts = urlsplit(value.strip())
    try:
        port = parts.port
    except ValueError:
        raise ValueError(loopback_error) from None
    if (
        parts.scheme != "http"
        or parts.hostname not in _LOOPBACK_HOSTS
        or parts.username is not None
        or "@" in parts.netloc
    ):
        raise ValueError(loopback_error)
    if parts.path not in ("", "/") or parts.query or parts.fragment or "?" in value or "#" in value:
        raise ValueError(f"radar_origin must not have a path, got {value!r}")
    return f"http://{parts.hostname}" + (f":{port}" if port is not None else "")


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="SECONDBRAIN_",
        env_file=str(_PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server settings
    host: str = "127.0.0.1"
    port: int = 8000
    # Host headers the API accepts (DNS-rebinding guard). The UI's Next proxy rewrites
    # Host to 127.0.0.1:8000; tests add FastAPI's "testserver".
    trusted_hosts: list[str] = ["127.0.0.1", "localhost"]
    # The UI's origins: CORS, and the CSRF Origin fallback on the feed write endpoints.
    ui_origins: list[str] = ["http://localhost:7860", "http://127.0.0.1:7860"]
    debug: bool = False

    # Vault settings
    vault_path: Path | None = None

    # Data storage
    data_path: Path = _PROJECT_ROOT / "data"

    # Embedding settings
    embedding_provider: str = "local"  # "local" or "openai"
    embedding_model: str = "BAAI/bge-base-en-v1.5"  # local sentence-transformers model
    openai_embedding_model: str = "text-embedding-3-small"  # OpenAI embedding model
    openai_embedding_dimensions: int | None = None  # None = use model default

    # LLM settings
    rerank_model: str = "claude-haiku-4-5"
    answer_model: str = "claude-haiku-4-5"
    inbox_model: str = "claude-sonnet-4-5"
    inbox_provider: str = "anthropic"

    # Ollama settings (local LLM)
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    # Synthesis model. The 26B MoE keeps ~4B active, so it generates faster than
    # the dense 8B it replaces (52 vs 38 tok/s measured on an M1 Max).
    ollama_model: str = "gemma4:26b-a4b-it-qat"
    # Rerank model. Defaults to the synthesis model: on a 32 GB Mac both models
    # can't stay loaded, so a separate rerank model forces Ollama to swap models
    # on every query (~18-23s vs ~9s measured). Gemma reranks as fast as
    # llama3.2:3b once resident. Point this elsewhere only with RAM to spare.
    ollama_rerank_model: str = "gemma4:26b-a4b-it-qat"

    # API keys (loaded from env or .env file)
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None

    # Gradio UI settings
    gradio_port: int = 7860

    # Metadata extraction settings
    metadata_db_name: str = "metadata.db"

    # Cost alerting
    cost_alert_threshold: float = 1.00

    # Tracing
    tracing_enabled: bool = False

    # Langfuse (trace viewer UI) — self-hosted at localhost:3000
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "http://localhost:3000"

    # Data retention
    usage_retention_days: int = 90

    # Contextual retrieval
    context_generation_enabled: bool = True

    # Recall (spec 001). The sanity floor drops obvious junk only; the calling agent judges
    # relevance. It can't go below the retriever's own 0.3 cut.
    recall_min_similarity: float = Field(default=0.40, ge=0.3, le=1.0)
    # Load the local embedding model at API startup, in the background (local provider only).
    embedder_warmup: bool = False

    # Feed (FEED-1 attention router) — off by default so repo cloners aren't affected
    feed_enabled: bool = False
    feed_config_path: str = "_config/feed.md"  # vault-relative sources/interests note
    feed_db_name: str = "feed.db"
    feed_retention_days: int = 30
    feed_summary_model: str = "claude-haiku-4-5"
    feed_top_n: int = 10  # items sent to the one summary call
    feed_min_per_type: int = 3  # guaranteed slots per type so one domain can't crowd out the other
    feed_page_limit: int = 50  # rows returned by GET /feed
    feed_digest_window_hours: int = 20  # digest counts only refreshes this recent
    feed_min_interval_hours: int = 20  # skip a refresh this soon after the last one

    # Radar (FEED-6, spec 010) — read-only proxy over Radar's local /v1 API. Off by default
    # so repo cloners aren't affected; the origin must be loopback http (Radar refuses other hosts).
    radar_enabled: bool = False
    radar_origin: str = "http://127.0.0.1:8730"

    @field_validator("radar_origin")
    @classmethod
    def _loopback_radar_origin(cls, value: str) -> str:
        return validate_radar_origin(value)


def get_settings() -> Settings:
    """Get application settings instance."""
    return Settings()
