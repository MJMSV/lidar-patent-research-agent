"""
Ollama client wrapper for LIDAR Research Agent.

Provides unified interface to GPT-OSS, Qwen3, Qwen3-embedding, and DeepSeek-OCR models.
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
from src.core.models import EmbeddingResponse, LLMRequest, LLMResponse, OllamaModel

logger = structlog.get_logger(__name__)


class OllamaClient:
    """
    Async client for Ollama API.

    Supports:
    - GPT-OSS: Supervisor model for strategy and synthesis
    - Qwen3: Worker model for research and extraction
    - Qwen3-embedding: 4096-dimension embeddings
    - DeepSeek-OCR:3b: Vision model for OCR
    """

    def __init__(
        self,
        host: str | None = None,
        timeout: int | None = None,
    ):
        self.host = host or settings.ollama.host
        self.timeout = timeout or settings.ollama.timeout
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.host,
                timeout=httpx.Timeout(self.timeout, connect=10.0),
            )
        return self._client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "OllamaClient":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    @retry(
        retry=retry_if_exception_type(httpx.ConnectError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def health_check(self) -> bool:
        """Check if Ollama is running and accessible."""
        try:
            client = await self._get_client()
            response = await client.get("/")
            return response.status_code == 200
        except httpx.ConnectError as e:
            logger.error("Cannot connect to Ollama", host=self.host, error=str(e))
            raise OllamaConnectionError(f"Cannot connect to Ollama at {self.host}")

    async def list_models(self) -> list[dict]:
        """List available models in Ollama."""
        client = await self._get_client()
        response = await client.get("/api/tags")
        response.raise_for_status()
        data = response.json()
        return data.get("models", [])

    async def model_exists(self, model: str) -> bool:
        """Check if a model is available."""
        models = await self.list_models()
        model_names = [m.get("name", "").split(":")[0] for m in models]
        return model.split(":")[0] in model_names

    async def ensure_model(self, model: str) -> None:
        """Ensure model is available, pull if not."""
        if not await self.model_exists(model):
            logger.info("Pulling model", model=model)
            await self.pull_model(model)

    async def pull_model(self, model: str) -> None:
        """Pull a model from Ollama registry."""
        client = await self._get_client()
        async with client.stream(
            "POST",
            "/api/pull",
            json={"name": model},
            timeout=httpx.Timeout(600.0),  # Long timeout for model pull
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line:
                    logger.debug("Pull progress", model=model, status=line)

    @retry(
        retry=retry_if_exception_type((httpx.ConnectError, httpx.ReadTimeout)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def generate(
        self,
        prompt: str,
        model: str | OllamaModel = OllamaModel.QWEN3,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        stream: bool = False,
    ) -> LLMResponse:
        """
        Generate text using Ollama.

        Args:
            prompt: The input prompt
            model: Model to use (gpt-oss, qwen3, etc.)
            system_prompt: Optional system prompt
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate
            stream: Whether to stream response (returns first complete response)

        Returns:
            LLMResponse with generated content
        """
        model_name = model.value if isinstance(model, OllamaModel) else model

        # Build messages
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        request_body = {
            "model": model_name,
            "messages": messages,
            "stream": stream,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }

        start_time = time.time()
        client = await self._get_client()

        try:
            if stream:
                # For streaming, collect full response
                content_parts = []
                async with client.stream(
                    "POST", "/api/chat", json=request_body
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line:
                            import json

                            data = json.loads(line)
                            if "message" in data and "content" in data["message"]:
                                content_parts.append(data["message"]["content"])
                content = "".join(content_parts)
                tokens_used = 0  # Not available in streaming
            else:
                response = await client.post("/api/chat", json=request_body)
                response.raise_for_status()
                data = response.json()
                content = data.get("message", {}).get("content", "")
                tokens_used = data.get("eval_count", 0) + data.get("prompt_eval_count", 0)

            generation_time = (time.time() - start_time) * 1000

            return LLMResponse(
                content=content,
                model=model_name,
                tokens_used=tokens_used,
                generation_time_ms=generation_time,
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                raise ModelNotFoundError(model_name)
            raise GenerationError(f"Generation failed: {e}")

    async def generate_stream(
        self,
        prompt: str,
        model: str | OllamaModel = OllamaModel.QWEN3,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        """
        Stream text generation from Ollama.

        Yields:
            String chunks as they're generated
        """
        model_name = model.value if isinstance(model, OllamaModel) else model

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        request_body = {
            "model": model_name,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }

        client = await self._get_client()
        import json

        async with client.stream("POST", "/api/chat", json=request_body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line:
                    data = json.loads(line)
                    if "message" in data and "content" in data["message"]:
                        yield data["message"]["content"]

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
    # Specialized Methods
    # =========================================================================

    async def supervisor_generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """
        Generate using supervisor model (GPT-OSS).

        Used for strategy, synthesis, reflection, and final reports.
        """
        return await self.generate(
            prompt=prompt,
            model=settings.ollama.supervisor_model,
            system_prompt=system_prompt,
            temperature=temperature,
        )

    async def worker_generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.3,  # Lower temp for extraction
    ) -> LLMResponse:
        """
        Generate using worker model (Qwen3).

        Used for research, extraction, and detailed analysis.
        """
        return await self.generate(
            prompt=prompt,
            model=settings.ollama.worker_model,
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
        Generate embeddings using Qwen3-embedding.

        Args:
            texts: List of texts to embed
            model: Model to use (defaults to qwen3-embedding)

        Returns:
            EmbeddingResponse with embeddings list
        """
        model_name = model or settings.ollama.embedding_model
        embeddings = []
        start_time = time.time()

        client = await self._get_client()

        # Process in batches
        batch_size = settings.ollama.embedding_batch_size
        semaphore = asyncio.Semaphore(settings.ollama.embedding_max_concurrent)

        async def embed_single(text: str) -> list[float]:
            async with semaphore:
                response = await client.post(
                    "/api/embeddings",
                    json={"model": model_name, "prompt": text},
                )
                response.raise_for_status()
                data = response.json()
                return data.get("embedding", [])

        # Process all texts
        tasks = [embed_single(text) for text in texts]
        embeddings = await asyncio.gather(*tasks)

        generation_time = (time.time() - start_time) * 1000
        dimensions = len(embeddings[0]) if embeddings else 0

        return EmbeddingResponse(
            embeddings=embeddings,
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
        Perform OCR using DeepSeek-OCR:3b.

        Args:
            image_path: Path to image file
            image_bytes: Raw image bytes
            image_base64: Base64-encoded image
            prompt: Prompt for OCR (can customize for specific extraction)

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

        # Build request for vision model
        request_body = {
            "model": settings.ollama.ocr_model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "images": [image_base64],
                }
            ],
            "stream": False,
        }

        client = await self._get_client()
        start_time = time.time()

        try:
            response = await client.post(
                "/api/chat",
                json=request_body,
                timeout=httpx.Timeout(120.0),  # Longer timeout for OCR
            )
            response.raise_for_status()
            data = response.json()

            extracted_text = data.get("message", {}).get("content", "")
            generation_time = (time.time() - start_time) * 1000

            logger.info(
                "OCR completed",
                model=settings.ollama.ocr_model,
                text_length=len(extracted_text),
                time_ms=generation_time,
            )

            return extracted_text

        except httpx.HTTPStatusError as e:
            raise OCRError(f"OCR failed: {e}")

    async def ocr_document_layout(
        self,
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
    ) -> dict:
        """
        Extract document layout with bounding boxes using DeepSeek-OCR.

        Uses the <|grounding|> prompt for layout recognition.

        Returns:
            Dict with layout information including:
            - text_blocks: List of text regions with positions
            - tables: Detected tables
            - figures: Detected figures/diagrams
        """
        layout_prompt = """<|grounding|>Analyze this document image and extract:
1. All text content with approximate positions (top, middle, bottom)
2. Any tables - convert to markdown format
3. Any figures or diagrams - describe their content
4. Document structure (headers, paragraphs, lists)

Output in JSON format:
{
    "text_blocks": [{"position": "...", "content": "..."}],
    "tables": [{"markdown": "..."}],
    "figures": [{"description": "..."}],
    "structure": {"headers": [...], "paragraphs": [...]}
}"""

        result_text = await self.ocr(
            image_path=image_path,
            image_bytes=image_bytes,
            prompt=layout_prompt,
        )

        # Try to parse as JSON, fallback to raw text
        import json

        try:
            return json.loads(result_text)
        except json.JSONDecodeError:
            return {
                "text_blocks": [{"position": "full", "content": result_text}],
                "tables": [],
                "figures": [],
                "structure": {},
            }

    async def ocr_technical_spec(
        self,
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
    ) -> str:
        """
        Extract technical specifications from LIDAR spec sheets.

        Optimized prompt for extracting product specifications.
        """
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


def get_ollama_client() -> OllamaClient:
    """Get Ollama client instance."""
    return OllamaClient()


async def check_ollama_ready() -> bool:
    """Check if Ollama is ready with required models."""
    async with OllamaClient() as client:
        try:
            if not await client.health_check():
                return False

            # Check required models
            required_models = [
                settings.ollama.supervisor_model,
                settings.ollama.worker_model,
                settings.ollama.embedding_model,
                settings.ollama.ocr_model,
            ]

            for model in required_models:
                if not await client.model_exists(model):
                    logger.warning("Model not found", model=model)
                    return False

            return True
        except Exception as e:
            logger.error("Ollama readiness check failed", error=str(e))
            return False
