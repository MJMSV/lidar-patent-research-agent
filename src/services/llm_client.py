"""
Unified LLM client factory for LIDAR Research Agent.

Provides abstraction over Ollama (local) and OpenRouter (cloud) providers.
Use get_llm_client() to get the appropriate client based on LLM_PROVIDER setting.
"""

from typing import Protocol, runtime_checkable
from collections.abc import AsyncIterator
from pathlib import Path

import structlog

from src.core.config import settings
from src.core.models import EmbeddingResponse, LLMRequest, LLMResponse

logger = structlog.get_logger(__name__)


@runtime_checkable
class LLMClientProtocol(Protocol):
    """Protocol defining the interface for LLM clients."""

    async def health_check(self) -> bool:
        """Check if the LLM service is accessible."""
        ...

    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        stream: bool = False,
    ) -> LLMResponse:
        """Generate text completion."""
        ...

    async def generate_stream(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        """Stream text generation."""
        ...

    async def supervisor_generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """Generate using supervisor model (strategy/synthesis)."""
        ...

    async def worker_generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.3,
    ) -> LLMResponse:
        """Generate using worker model (research/extraction)."""
        ...

    async def embed(
        self,
        texts: list[str],
        model: str | None = None,
    ) -> EmbeddingResponse:
        """Generate embeddings for texts."""
        ...

    async def embed_single(
        self,
        text: str,
        model: str | None = None,
    ) -> list[float]:
        """Embed a single text."""
        ...

    async def ocr(
        self,
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
        image_base64: str | None = None,
        prompt: str = "Extract all text from this image.",
    ) -> str:
        """Perform OCR on an image."""
        ...

    async def close(self) -> None:
        """Close the client connection."""
        ...


def get_llm_client() -> "LLMClientProtocol":
    """
    Get LLM client based on LLM_PROVIDER setting.

    Returns:
        Either OllamaClient or OpenRouterClient based on configuration.

    Environment Variables:
        LLM_PROVIDER: "ollama" (default) or "openrouter"
        OPENROUTER_API_KEY: Required when using openrouter provider

    Example:
        ```python
        client = get_llm_client()
        async with client:
            response = await client.generate("Hello, world!")
        ```
    """
    provider = settings.llm_provider.provider.lower()

    if provider == "openrouter":
        if not settings.openrouter.is_configured:
            logger.warning(
                "OpenRouter selected but API key not configured. "
                "Falling back to Ollama. Set OPENROUTER_API_KEY to use OpenRouter."
            )
            from src.services.ollama_client import OllamaClient
            return OllamaClient()

        logger.info(
            "Using OpenRouter provider",
            supervisor_model=settings.openrouter.supervisor_model,
            worker_model=settings.openrouter.worker_model,
            embedding_model=settings.openrouter.embedding_model,
        )
        from src.services.openrouter_client import OpenRouterClient
        return OpenRouterClient()

    # Default to Ollama
    logger.info(
        "Using Ollama provider",
        supervisor_model=settings.ollama.supervisor_model,
        worker_model=settings.ollama.worker_model,
        embedding_model=settings.ollama.embedding_model,
    )
    from src.services.ollama_client import OllamaClient
    return OllamaClient()


async def check_llm_ready() -> bool:
    """
    Check if the configured LLM provider is ready.

    Returns:
        True if provider is accessible and configured correctly.
    """
    provider = settings.llm_provider.provider.lower()

    if provider == "openrouter":
        from src.services.openrouter_client import check_openrouter_ready
        return await check_openrouter_ready()

    from src.services.ollama_client import check_ollama_ready
    return await check_ollama_ready()


def get_active_provider() -> str:
    """Get the name of the active LLM provider."""
    provider = settings.llm_provider.provider.lower()
    if provider == "openrouter" and settings.openrouter.is_configured:
        return "openrouter"
    return "ollama"


def get_provider_info() -> dict:
    """Get information about the active LLM provider configuration."""
    provider = get_active_provider()

    if provider == "openrouter":
        return {
            "provider": "openrouter",
            "base_url": settings.openrouter.base_url,
            "supervisor_model": settings.openrouter.supervisor_model,
            "worker_model": settings.openrouter.worker_model,
            "embedding_model": settings.openrouter.embedding_model,
            "ocr_model": settings.openrouter.ocr_model,
            "embedding_dimensions": settings.openrouter.embedding_dimensions,
        }

    return {
        "provider": "ollama",
        "base_url": settings.ollama.host,
        "supervisor_model": settings.ollama.supervisor_model,
        "worker_model": settings.ollama.worker_model,
        "embedding_model": settings.ollama.embedding_model,
        "ocr_model": settings.ollama.ocr_model,
        "embedding_dimensions": settings.ollama.embedding_dimensions,
    }
