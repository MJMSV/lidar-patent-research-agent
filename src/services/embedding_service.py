"""
Embedding service for LIDAR Research Agent.

Provides high-level embedding operations using Qwen3-embedding.
Supports both local Ollama and cloud OpenRouter providers.
"""

import asyncio
import hashlib
from typing import TYPE_CHECKING, Any
from uuid import UUID

import structlog

from src.core.config import settings
from src.core.exceptions import EmbeddingError
from src.services.llm_client import LLMClientProtocol, get_llm_client, get_active_provider

if TYPE_CHECKING:
    from src.services.llm_client import LLMClientProtocol

logger = structlog.get_logger(__name__)


class EmbeddingService:
    """
    High-level service for generating and managing embeddings.

    Features:
    - Batch processing with configurable concurrency
    - Caching support (optional Redis integration)
    - Dimension validation
    - Error handling and retries
    - Supports Ollama and OpenRouter providers
    """

    def __init__(
        self,
        llm_client: "LLMClientProtocol | None" = None,
        model: str | None = None,
        batch_size: int | None = None,
        max_concurrent: int | None = None,
    ):
        self._client = llm_client
        # Get settings from active provider
        provider_config = settings.active_llm_config
        self.model = model or provider_config.embedding_model
        self.batch_size = batch_size or provider_config.embedding_batch_size
        self.max_concurrent = max_concurrent or provider_config.embedding_max_concurrent
        self.dimensions = provider_config.embedding_dimensions
        self._cache: dict[str, list[float]] = {}  # Simple in-memory cache

    @property
    def client(self) -> "LLMClientProtocol":
        """Get or create LLM client based on provider setting."""
        if self._client is None:
            self._client = get_llm_client()
        return self._client

    def _cache_key(self, text: str) -> str:
        """Generate cache key for text."""
        return hashlib.sha256(text.encode()).hexdigest()

    async def embed_text(self, text: str, use_cache: bool = True) -> list[float]:
        """
        Embed a single text.

        Args:
            text: Text to embed
            use_cache: Whether to use caching

        Returns:
            Embedding vector (4096 dimensions for qwen3-embedding)
        """
        if not text or not text.strip():
            raise EmbeddingError("Cannot embed empty text")

        # Check cache
        if use_cache:
            cache_key = self._cache_key(text)
            if cache_key in self._cache:
                logger.debug("Embedding cache hit", cache_key=cache_key[:16])
                return self._cache[cache_key]

        try:
            embedding = await self.client.embed_single(text, self.model)

            # Validate dimensions
            if len(embedding) != self.dimensions:
                logger.warning(
                    "Unexpected embedding dimensions",
                    expected=self.dimensions,
                    actual=len(embedding),
                )

            # Cache result
            if use_cache:
                self._cache[cache_key] = embedding

            return embedding

        except Exception as e:
            logger.error("Embedding failed", text_length=len(text), error=str(e))
            raise EmbeddingError(f"Failed to generate embedding: {e}")

    async def embed_texts(
        self,
        texts: list[str],
        use_cache: bool = True,
        show_progress: bool = False,
    ) -> list[list[float]]:
        """
        Embed multiple texts with batching.

        Args:
            texts: List of texts to embed
            use_cache: Whether to use caching
            show_progress: Log progress updates

        Returns:
            List of embedding vectors
        """
        if not texts:
            return []

        # Filter empty texts
        valid_texts = [(i, t) for i, t in enumerate(texts) if t and t.strip()]
        if not valid_texts:
            raise EmbeddingError("All texts are empty")

        embeddings: dict[int, list[float]] = {}
        texts_to_embed: list[tuple[int, str]] = []

        # Check cache first
        for idx, text in valid_texts:
            if use_cache:
                cache_key = self._cache_key(text)
                if cache_key in self._cache:
                    embeddings[idx] = self._cache[cache_key]
                    continue
            texts_to_embed.append((idx, text))

        if show_progress:
            logger.info(
                "Embedding texts",
                total=len(valid_texts),
                cached=len(embeddings),
                to_embed=len(texts_to_embed),
            )

        # Embed remaining texts in batches
        if texts_to_embed:
            semaphore = asyncio.Semaphore(self.max_concurrent)

            async def embed_batch(batch: list[tuple[int, str]]) -> None:
                async with semaphore:
                    batch_texts = [t for _, t in batch]
                    response = await self.client.embed(batch_texts, self.model)

                    for (idx, text), embedding in zip(batch, response.embeddings):
                        embeddings[idx] = embedding
                        if use_cache:
                            self._cache[self._cache_key(text)] = embedding

            # Split into batches
            batches = [
                texts_to_embed[i : i + self.batch_size]
                for i in range(0, len(texts_to_embed), self.batch_size)
            ]

            tasks = [embed_batch(batch) for batch in batches]
            await asyncio.gather(*tasks)

            if show_progress:
                logger.info("Embedding complete", total_embedded=len(texts_to_embed))

        # Return in original order, with empty vectors for empty texts
        result = []
        for i in range(len(texts)):
            if i in embeddings:
                result.append(embeddings[i])
            else:
                result.append([0.0] * self.dimensions)  # Zero vector for empty

        return result

    async def embed_chunks(
        self,
        chunks: list[dict[str, Any]],
        content_field: str = "content",
    ) -> list[dict[str, Any]]:
        """
        Embed document chunks and add embedding to each chunk.

        Args:
            chunks: List of chunk dicts with content
            content_field: Field name containing text content

        Returns:
            Chunks with 'embedding' field added
        """
        texts = [c.get(content_field, "") for c in chunks]
        embeddings = await self.embed_texts(texts)

        for chunk, embedding in zip(chunks, embeddings):
            chunk["embedding"] = embedding

        return chunks

    async def similarity(self, text1: str, text2: str) -> float:
        """
        Calculate cosine similarity between two texts.

        Returns:
            Similarity score between 0 and 1
        """
        embeddings = await self.embed_texts([text1, text2])
        return self._cosine_similarity(embeddings[0], embeddings[1])

    async def find_similar(
        self,
        query: str,
        candidates: list[str],
        top_k: int = 5,
        threshold: float = 0.0,
    ) -> list[tuple[int, str, float]]:
        """
        Find most similar texts from candidates.

        Args:
            query: Query text
            candidates: List of candidate texts
            top_k: Number of results to return
            threshold: Minimum similarity threshold

        Returns:
            List of (index, text, similarity) tuples
        """
        all_texts = [query] + candidates
        embeddings = await self.embed_texts(all_texts)

        query_embedding = embeddings[0]
        candidate_embeddings = embeddings[1:]

        # Calculate similarities
        similarities = []
        for i, (text, emb) in enumerate(zip(candidates, candidate_embeddings)):
            sim = self._cosine_similarity(query_embedding, emb)
            if sim >= threshold:
                similarities.append((i, text, sim))

        # Sort by similarity descending
        similarities.sort(key=lambda x: x[2], reverse=True)

        return similarities[:top_k]

    def _cosine_similarity(self, vec1: list[float], vec2: list[float]) -> float:
        """Calculate cosine similarity between two vectors."""
        if len(vec1) != len(vec2):
            raise ValueError("Vectors must have same dimensions")

        dot_product = sum(a * b for a, b in zip(vec1, vec2))
        norm1 = sum(a * a for a in vec1) ** 0.5
        norm2 = sum(b * b for b in vec2) ** 0.5

        if norm1 == 0 or norm2 == 0:
            return 0.0

        return dot_product / (norm1 * norm2)

    def clear_cache(self) -> None:
        """Clear the embedding cache."""
        self._cache.clear()
        logger.info("Embedding cache cleared")

    @property
    def cache_size(self) -> int:
        """Get number of cached embeddings."""
        return len(self._cache)


class EmbeddingBatchProcessor:
    """
    Processor for embedding large numbers of texts efficiently.

    Handles:
    - Progress tracking
    - Error recovery
    - Checkpoint/resume
    """

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        batch_size: int = 100,
        checkpoint_interval: int = 1000,
    ):
        self.service = embedding_service or EmbeddingService()
        self.batch_size = batch_size
        self.checkpoint_interval = checkpoint_interval
        self.processed_count = 0
        self.failed_count = 0
        self.checkpoints: list[int] = []

    async def process(
        self,
        items: list[dict[str, Any]],
        text_field: str = "content",
        id_field: str = "id",
        on_progress: Any = None,
        on_checkpoint: Any = None,
    ) -> list[dict[str, Any]]:
        """
        Process a large list of items, adding embeddings.

        Args:
            items: List of items with text content
            text_field: Field containing text to embed
            id_field: Field containing unique ID
            on_progress: Callback for progress updates
            on_checkpoint: Callback for checkpoint saves

        Returns:
            Items with embeddings added
        """
        results = []
        total = len(items)

        for i in range(0, total, self.batch_size):
            batch = items[i : i + self.batch_size]

            try:
                texts = [item.get(text_field, "") for item in batch]
                embeddings = await self.service.embed_texts(texts)

                for item, embedding in zip(batch, embeddings):
                    item["embedding"] = embedding
                    results.append(item)
                    self.processed_count += 1

            except Exception as e:
                logger.error(
                    "Batch embedding failed",
                    batch_start=i,
                    batch_size=len(batch),
                    error=str(e),
                )
                # Add items without embeddings
                for item in batch:
                    item["embedding"] = None
                    item["embedding_error"] = str(e)
                    results.append(item)
                    self.failed_count += 1

            # Progress callback
            if on_progress:
                progress = (i + len(batch)) / total * 100
                on_progress(self.processed_count, self.failed_count, progress)

            # Checkpoint
            if self.processed_count % self.checkpoint_interval == 0:
                self.checkpoints.append(self.processed_count)
                if on_checkpoint:
                    on_checkpoint(results, self.processed_count)

        logger.info(
            "Batch processing complete",
            processed=self.processed_count,
            failed=self.failed_count,
            total=total,
        )

        return results


# =============================================================================
# Factory Functions
# =============================================================================


def get_embedding_service() -> EmbeddingService:
    """Get embedding service instance."""
    return EmbeddingService()


async def quick_embed(text: str) -> list[float]:
    """Quick helper to embed a single text."""
    service = get_embedding_service()
    return await service.embed_text(text)


async def quick_similarity(text1: str, text2: str) -> float:
    """Quick helper to calculate similarity between two texts."""
    service = get_embedding_service()
    return await service.similarity(text1, text2)
