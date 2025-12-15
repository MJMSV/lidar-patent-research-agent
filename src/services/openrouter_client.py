"""
OpenRouter client for LIDAR Research Agent.

Provides cloud-based LLM access via OpenRouter API as alternative to local Ollama.
Uses DeepSeek V3.2, Qwen3-embedding, and Qwen3-VL for OCR.
"""

import asyncio
import base64
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.core.config import settings
from src.core.exceptions import (
    GenerationError,
    ModelNotFoundError,
    OCRError,
    OllamaConnectionError,
)
from src.core.models import EmbeddingResponse, LLMRequest, LLMResponse

logger = structlog.get_logger(__name__)


class OpenRouterClient:
    """
    Async client for OpenRouter API.

    Supports:
    - DeepSeek V3.2: Supervisor/worker model for strategy and extraction
    - Qwen3-embedding-8b: 4096-dimension embeddings
    - Qwen3-VL-32B-Instruct: Vision model for OCR (32 languages)
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int | None = None,
    ):
        self.api_key = api_key or settings.openrouter.api_key
        self.base_url = base_url or settings.openrouter.base_url
        self.timeout = timeout or settings.openrouter.timeout
        self._client: httpx.AsyncClient | None = None

        if not self.api_key:
            logger.warning(
                "OpenRouter API key not configured. "
                "Set OPENROUTER_API_KEY environment variable."
            )

    def _get_headers(self) -> dict[str, str]:
        """Get request headers with authentication and optional site info."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": settings.openrouter.site_url or "https://github.com/lidar-research",
            "X-Title": settings.openrouter.app_name,
        }
        return headers

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=self._get_headers(),
                timeout=httpx.Timeout(self.timeout, connect=30.0),
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "OpenRouterClient":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    @retry(
        retry=retry_if_exception_type(httpx.ConnectError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def health_check(self) -> bool:
        """Check if OpenRouter API is accessible."""
        try:
            client = await self._get_client()
            # Use models endpoint to verify connectivity
            response = await client.get("/models")
            return response.status_code == 200
        except httpx.ConnectError as e:
            logger.error("Cannot connect to OpenRouter", error=str(e))
            raise OllamaConnectionError(f"Cannot connect to OpenRouter: {e}")

    async def list_models(self) -> list[dict]:
        """List available models from OpenRouter."""
        client = await self._get_client()
        response = await client.get("/models")
        response.raise_for_status()
        data = response.json()
        return data.get("data", [])

    async def model_exists(self, model: str) -> bool:
        """Check if a model is available on OpenRouter."""
        models = await self.list_models()
        model_ids = [m.get("id", "") for m in models]
        return model in model_ids

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ReadTimeout)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False,
    ) -> LLMResponse:
        """
        Generate text using OpenRouter.

        Args:
            prompt: The input prompt
            model: Model to use (e.g., 'deepseek/deepseek-v3.2')
            system_prompt: Optional system prompt
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate
            stream: Whether to stream response

        Returns:
            LLMResponse with generated content
        """
        model_name = model or settings.openrouter.worker_model

        # Build messages (OpenAI format)
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        request_body = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }

        start_time = time.time()
        client = await self._get_client()

        try:
            if stream:
                # For streaming, collect full response
                content_parts = []
                async with client.stream(
                    "POST", "/chat/completions", json=request_body
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line.startswith("data: "):
                            data_str = line[6:]
                            if data_str.strip() == "[DONE]":
                                break
                            import json
                            try:
                                data = json.loads(data_str)
                                delta = data.get("choices", [{}])[0].get("delta", {})
                                if "content" in delta:
                                    content_parts.append(delta["content"])
                            except json.JSONDecodeError:
                                continue
                content = "".join(content_parts)
                tokens_used = 0
            else:
                response = await client.post("/chat/completions", json=request_body)
                response.raise_for_status()
                data = response.json()

                choices = data.get("choices", [])
                content = choices[0].get("message", {}).get("content", "") if choices else ""

                usage = data.get("usage", {})
                tokens_used = usage.get("total_tokens", 0)

            generation_time = (time.time() - start_time) * 1000

            return LLMResponse(
                content=content,
                model=model_name,
                tokens_used=tokens_used,
                generation_time_ms=generation_time,
            )

        except httpx.HTTPStatusError as e:
            error_detail = ""
            try:
                error_detail = e.response.json().get("error", {}).get("message", "")
            except Exception:
                error_detail = e.response.text[:200]

            if e.response.status_code == 404:
                raise ModelNotFoundError(f"{model_name}: {error_detail}")
            raise GenerationError(f"Generation failed: {error_detail or e}")

    async def generate_stream(
        self,
        prompt: str,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        """
        Stream text generation from OpenRouter.

        Yields:
            String chunks as they're generated
        """
        model_name = model or settings.openrouter.worker_model

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        request_body = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        client = await self._get_client()
        import json

        async with client.stream("POST", "/chat/completions", json=request_body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data.get("choices", [{}])[0].get("delta", {})
                        if "content" in delta:
                            yield delta["content"]
                    except json.JSONDecodeError:
                        continue

    async def generate_with_request(self, request: LLMRequest) -> LLMResponse:
        """Generate using LLMRequest model."""
        return await self.generate(
            prompt=request.prompt,
            model=request.model,
            system_prompt=request.system_prompt,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            stream=request.stream,
        )

    # =========================================================================
    # Specialized Methods (matching Ollama client interface)
    # =========================================================================

    async def supervisor_generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """
        Generate using supervisor model (DeepSeek V3.2).

        Used for strategy, synthesis, reflection, and final reports.
        """
        return await self.generate(
            prompt=prompt,
            model=settings.openrouter.supervisor_model,
            system_prompt=system_prompt,
            temperature=temperature,
        )

    async def worker_generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.3,
    ) -> LLMResponse:
        """
        Generate using worker model (DeepSeek V3.2).

        Used for research, extraction, and detailed analysis.
        """
        return await self.generate(
            prompt=prompt,
            model=settings.openrouter.worker_model,
            system_prompt=system_prompt,
            temperature=temperature,
        )

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ReadTimeout)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def embed(
        self,
        texts: list[str],
        model: str | None = None,
    ) -> EmbeddingResponse:
        """
        Generate embeddings using Qwen3-embedding-8b via OpenRouter.

        Args:
            texts: List of texts to embed
            model: Model to use (defaults to qwen/qwen3-embedding-8b)

        Returns:
            EmbeddingResponse with embeddings list
        """
        model_name = model or settings.openrouter.embedding_model
        start_time = time.time()
        client = await self._get_client()

        # OpenRouter uses OpenAI-compatible embeddings endpoint
        # Process in batches
        batch_size = settings.openrouter.embedding_batch_size
        semaphore = asyncio.Semaphore(settings.openrouter.embedding_max_concurrent)

        async def embed_batch(batch: list[str]) -> list[list[float]]:
            async with semaphore:
                response = await client.post(
                    "/embeddings",
                    json={
                        "model": model_name,
                        "input": batch,
                    },
                )
                response.raise_for_status()
                data = response.json()
                # Sort by index to preserve order
                embedding_data = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                return [item.get("embedding", []) for item in embedding_data]

        # Split into batches and process
        all_embeddings = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            batch_embeddings = await embed_batch(batch)
            all_embeddings.extend(batch_embeddings)

        generation_time = (time.time() - start_time) * 1000
        dimensions = len(all_embeddings[0]) if all_embeddings else 0

        return EmbeddingResponse(
            embeddings=all_embeddings,
            model=model_name,
            dimensions=dimensions,
            generation_time_ms=generation_time,
        )

    async def embed_single(self, text: str, model: str | None = None) -> list[float]:
        """Embed a single text and return the embedding vector."""
        response = await self.embed([text], model)
        return response.embeddings[0] if response.embeddings else []

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ReadTimeout)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def ocr(
        self,
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
        image_base64: str | None = None,
        prompt: str = "Extract all text from this image. Preserve the layout and structure.",
    ) -> str:
        """
        Perform OCR using Qwen3-VL-32B-Instruct via OpenRouter.

        Args:
            image_path: Path to image file
            image_bytes: Raw image bytes
            image_base64: Base64-encoded image
            prompt: Prompt for OCR

        Returns:
            Extracted text from image
        """
        # Get image as base64
        if image_path:
            image_path = Path(image_path)
            if not image_path.exists():
                raise OCRError(f"Image file not found: {image_path}")
            image_bytes = image_path.read_bytes()

        if image_bytes:
            image_base64 = base64.b64encode(image_bytes).decode("utf-8")

        if not image_base64:
            raise OCRError("No image provided for OCR")

        # Determine image type (default to png)
        image_media_type = "image/png"
        if image_path:
            suffix = Path(image_path).suffix.lower()
            media_types = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".gif": "image/gif",
                ".webp": "image/webp",
            }
            image_media_type = media_types.get(suffix, "image/png")

        # Build request with vision content (OpenAI vision format)
        request_body = {
            "model": settings.openrouter.ocr_model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{image_media_type};base64,{image_base64}"
                            },
                        },
                    ],
                }
            ],
            "max_tokens": 4096,
        }

        client = await self._get_client()
        start_time = time.time()

        try:
            response = await client.post(
                "/chat/completions",
                json=request_body,
                timeout=httpx.Timeout(120.0),
            )
            response.raise_for_status()
            data = response.json()

            choices = data.get("choices", [])
            extracted_text = choices[0].get("message", {}).get("content", "") if choices else ""
            generation_time = (time.time() - start_time) * 1000

            logger.info(
                "OCR completed via OpenRouter",
                model=settings.openrouter.ocr_model,
                text_length=len(extracted_text),
                time_ms=generation_time,
            )

            return extracted_text

        except httpx.HTTPStatusError as e:
            raise OCRError(f"OCR failed: {e}")

    async def ocr_technical_spec(
        self,
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
    ) -> str:
        """Extract technical specifications from LIDAR spec sheets."""
        spec_prompt = """Extract all technical specifications from this LIDAR product spec sheet.
Focus on:
- Model name and number
- Wavelength (nm)
- Range (meters)
- Field of view (horizontal/vertical degrees)
- Angular resolution
- Points per second
- Power consumption
- Weight and dimensions
- Operating temperature range
- Interface types

Format as a structured list with clear labels."""

        return await self.ocr(
            image_path=image_path,
            image_bytes=image_bytes,
            prompt=spec_prompt,
        )


# =============================================================================
# Factory Functions
# =============================================================================


def get_openrouter_client() -> OpenRouterClient:
    """Get OpenRouter client instance."""
    return OpenRouterClient()


async def check_openrouter_ready() -> bool:
    """Check if OpenRouter is ready and configured."""
    if not settings.openrouter.is_configured:
        logger.warning("OpenRouter API key not configured")
        return False

    async with OpenRouterClient() as client:
        try:
            return await client.health_check()
        except Exception as e:
            logger.error("OpenRouter readiness check failed", error=str(e))
            return False
