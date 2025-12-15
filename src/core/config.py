"""
Configuration management for the LIDAR Research Agent.

Uses pydantic-settings for environment variable parsing and validation.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """PostgreSQL database configuration."""

    model_config = SettingsConfigDict(env_prefix="DATABASE_")

    url: str = Field(
        default="postgresql+asyncpg://lidar:lidar_secret@localhost:5432/lidar_research",
        description="PostgreSQL connection URL",
    )
    pool_size: int = Field(default=10, ge=1, le=100)
    max_overflow: int = Field(default=20, ge=0, le=100)
    pool_timeout: int = Field(default=30, ge=1, le=300)
    echo: bool = Field(default=False, description="Echo SQL queries")


class QdrantSettings(BaseSettings):
    """Qdrant vector database configuration."""

    model_config = SettingsConfigDict(env_prefix="QDRANT_")

    host: str = Field(default="localhost")
    port: int = Field(default=6333)
    grpc_port: int = Field(default=6334)
    prefer_grpc: bool = Field(default=True)
    api_key: str | None = Field(default=None)

    # Collection settings
    default_vector_size: int = Field(default=4096, description="Qwen3-embedding dimension")
    default_distance: str = Field(default="Cosine")

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"


class RedisSettings(BaseSettings):
    """Redis configuration for caching and Celery."""

    model_config = SettingsConfigDict(env_prefix="REDIS_")

    url: str = Field(default="redis://localhost:6379/0")
    cache_ttl: int = Field(default=3600, description="Default cache TTL in seconds")


class CelerySettings(BaseSettings):
    """Celery task queue configuration."""

    model_config = SettingsConfigDict(env_prefix="CELERY_")

    broker_url: str = Field(default="redis://localhost:6379/0")
    result_backend: str = Field(default="redis://localhost:6379/1")
    task_serializer: str = Field(default="json")
    result_serializer: str = Field(default="json")
    accept_content: list[str] = Field(default=["json"])
    timezone: str = Field(default="UTC")
    task_acks_late: bool = Field(default=True)
    task_reject_on_worker_lost: bool = Field(default=True)
    worker_prefetch_multiplier: int = Field(default=1)


class OllamaSettings(BaseSettings):
    """Ollama LLM service configuration (local mode)."""

    model_config = SettingsConfigDict(env_prefix="OLLAMA_")

    host: str = Field(default="http://localhost:11434")
    timeout: int = Field(default=300, description="Request timeout in seconds")

    # Model names
    supervisor_model: str = Field(default="gpt-oss:120b", description="Model for strategy/synthesis")
    worker_model: str = Field(default="gpt-oss:120b", description="Model for research/extraction")
    embedding_model: str = Field(default="qwen3-embedding:8b", description="Embedding model")
    ocr_model: str = Field(default="deepseek-ocr:3b", description="OCR model for images")

    # Generation defaults
    default_temperature: float = Field(default=0.7, ge=0, le=2)
    default_max_tokens: int = Field(default=2048)

    # Embedding settings
    embedding_dimensions: int = Field(default=4096, description="Qwen3-embedding vector size")
    embedding_batch_size: int = Field(default=32)
    embedding_max_concurrent: int = Field(default=4)


class OpenRouterSettings(BaseSettings):
    """OpenRouter API configuration (cloud mode - alternative to Ollama)."""

    model_config = SettingsConfigDict(env_prefix="OPENROUTER_")

    # API configuration
    api_key: str = Field(default="", description="OpenRouter API key from openrouter.ai/keys")
    base_url: str = Field(default="https://openrouter.ai/api/v1")
    timeout: int = Field(default=300, description="Request timeout in seconds")

    # Model names (OpenRouter format: provider/model-name)
    supervisor_model: str = Field(
        default="deepseek/deepseek-v3.2",
        description="Model for strategy/synthesis - DeepSeek V3.2 with DSA"
    )
    worker_model: str = Field(
        default="deepseek/deepseek-v3.2",
        description="Model for research/extraction"
    )
    embedding_model: str = Field(
        default="qwen/qwen3-embedding-8b",
        description="Embedding model - 32K context, $0.01/M tokens"
    )
    ocr_model: str = Field(
        default="qwen/qwen3-vl-8b-instruct",
        description="Vision model for OCR - 8B params, cost-effective multimodal"
    )

    # Generation defaults
    default_temperature: float = Field(default=0.7, ge=0, le=2)
    default_max_tokens: int = Field(default=4096)

    # Embedding settings (same dimensions as local qwen3-embedding)
    embedding_dimensions: int = Field(default=4096, description="Qwen3-embedding vector size")
    embedding_batch_size: int = Field(default=32)
    embedding_max_concurrent: int = Field(default=4)

    # Optional headers for OpenRouter rankings/analytics
    site_url: str = Field(default="", description="Your site URL for OpenRouter rankings")
    app_name: str = Field(default="LIDAR-Research-Agent", description="App name for OpenRouter analytics")

    @property
    def is_configured(self) -> bool:
        """Check if OpenRouter is configured with an API key."""
        return bool(self.api_key)


class LLMProviderSettings(BaseSettings):
    """LLM provider selection - switch between local Ollama and cloud OpenRouter."""

    model_config = SettingsConfigDict(env_prefix="LLMPROVIDER_")

    # Provider selection: "ollama" or "openrouter"
    provider: str = Field(
        default="ollama",
        description="LLM provider: 'ollama' (local GPU) or 'openrouter' (cloud API)"
    )


class ChunkingSettings(BaseSettings):
    """Document chunking configuration."""

    model_config = SettingsConfigDict(env_prefix="CHUNKING_")

    target_tokens: int = Field(default=512)
    max_tokens: int = Field(default=1024)
    overlap_tokens: int = Field(default=64)
    separators: list[str] = Field(default=["\n\n", "\n", ". ", " ", ""])


class CrawlSettings(BaseSettings):
    """Web crawling configuration."""

    model_config = SettingsConfigDict(env_prefix="CRAWL_")

    default_rate_limit: float = Field(default=1.0, description="Requests per second")
    max_concurrent_requests: int = Field(default=10)
    request_timeout: int = Field(default=30)
    max_retries: int = Field(default=3)
    retry_delay: int = Field(default=5, description="Base delay in seconds")
    respect_robots_txt: bool = Field(default=True)
    user_agent: str = Field(
        default="LIDAR-ResearchBot/1.0 (+https://github.com/lidar-research)"
    )


class ExtractionSettings(BaseSettings):
    """Entity extraction configuration."""

    model_config = SettingsConfigDict(env_prefix="EXTRACTION_")

    confidence_threshold: float = Field(default=0.5, ge=0, le=1)
    max_entities_per_chunk: int = Field(default=20)
    fuzzy_match_threshold: float = Field(default=0.85, ge=0, le=1)
    embedding_match_threshold: float = Field(default=0.90, ge=0, le=1)


class ScoringSettings(BaseSettings):
    """Confidence scoring configuration."""

    model_config = SettingsConfigDict(env_prefix="SCORING_")

    # Score weights
    source_weight: float = Field(default=0.30)
    extraction_weight: float = Field(default=0.25)
    corroboration_weight: float = Field(default=0.25)
    temporal_weight: float = Field(default=0.20)

    # Temporal decay
    temporal_half_life_days: int = Field(default=365, description="Days until score halves")

    # Source reliability defaults
    sec_filing_reliability: float = Field(default=0.95)
    press_release_reliability: float = Field(default=0.85)
    news_reliability: float = Field(default=0.55)
    academic_reliability: float = Field(default=0.90)
    patent_reliability: float = Field(default=0.95)


class APISettings(BaseSettings):
    """FastAPI configuration."""

    model_config = SettingsConfigDict(env_prefix="API_")

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)
    debug: bool = Field(default=False)
    reload: bool = Field(default=False)
    cors_origins: list[str] = Field(default=["*"])
    api_key: str | None = Field(default=None, description="Optional API key for auth")


class Settings(BaseSettings):
    """Main settings aggregating all configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application info
    app_name: str = Field(default="LIDAR Research Agent")
    app_version: str = Field(default="0.1.0")
    environment: str = Field(default="development")
    log_level: str = Field(default="INFO")

    # Data paths
    data_dir: Path = Field(default=Path("./data"))
    upload_dir: Path = Field(default=Path("./data/uploads"))
    export_dir: Path = Field(default=Path("./data/exports"))

    # Sub-settings
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    qdrant: QdrantSettings = Field(default_factory=QdrantSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    celery: CelerySettings = Field(default_factory=CelerySettings)
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    openrouter: OpenRouterSettings = Field(default_factory=OpenRouterSettings)
    llm_provider: LLMProviderSettings = Field(default_factory=LLMProviderSettings)
    chunking: ChunkingSettings = Field(default_factory=ChunkingSettings)
    crawl: CrawlSettings = Field(default_factory=CrawlSettings)
    extraction: ExtractionSettings = Field(default_factory=ExtractionSettings)
    scoring: ScoringSettings = Field(default_factory=ScoringSettings)
    api: APISettings = Field(default_factory=APISettings)

    @property
    def active_llm_config(self) -> OllamaSettings | OpenRouterSettings:
        """Get the active LLM configuration based on provider selection."""
        if self.llm_provider.provider == "openrouter" and self.openrouter.is_configured:
            return self.openrouter
        return self.ollama

    @field_validator("data_dir", "upload_dir", "export_dir", mode="after")
    @classmethod
    def ensure_directories(cls, v: Path) -> Path:
        """Ensure data directories exist."""
        v.mkdir(parents=True, exist_ok=True)
        return v


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Convenience exports
settings = get_settings()
