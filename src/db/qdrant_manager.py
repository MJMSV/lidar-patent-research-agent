"""
Qdrant vector database manager for LIDAR Research Agent.

Manages collections:
- lidar_chunks: Document chunks for semantic search
- product_evidence: Product-specific evidence
- entity_names: Entity embeddings for resolution
- claim_elements: Patent claim elements for matching
"""

from typing import Any
from uuid import UUID, uuid4

import structlog
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from qdrant_client.http.exceptions import ResponseHandlingException

from src.core.config import settings
from src.core.exceptions import (
    CollectionNotFoundError,
    VectorDBError,
    VectorSearchError,
)

logger = structlog.get_logger(__name__)


# Collection configurations
COLLECTIONS = {
    "lidar_chunks": {
        "description": "Document chunks for semantic search",
        "payload_indexes": [
            ("document_id", "keyword"),
            ("source_type", "keyword"),
            ("publication_date", "datetime"),
            ("lidar_products", "keyword"),
            ("manufacturers", "keyword"),
        ],
    },
    "product_evidence": {
        "description": "Product-specific evidence entries",
        "payload_indexes": [
            ("product_id", "keyword"),
            ("evidence_type", "keyword"),
            ("confidence_score", "float"),
            ("automotive_oem", "keyword"),
        ],
    },
    "entity_names": {
        "description": "Entity embeddings for resolution",
        "payload_indexes": [
            ("entity_type", "keyword"),
            ("entity_id", "keyword"),
            ("canonical_name", "text"),
        ],
    },
    "claim_elements": {
        "description": "Patent claim elements for evidence matching",
        "payload_indexes": [
            ("patent_id", "keyword"),
            ("claim_id", "keyword"),
            ("claim_number", "integer"),
            ("element_number", "keyword"),
            ("key_terms", "keyword"),
        ],
    },
}


class QdrantManager:
    """
    Manager for Qdrant vector database operations.

    Handles:
    - Collection management
    - Vector storage and retrieval
    - Semantic search with filtering
    - Batch operations
    """

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        api_key: str | None = None,
        prefer_grpc: bool | None = None,
    ):
        self.host = host or settings.qdrant.host
        self.port = port or settings.qdrant.port
        self.api_key = api_key or settings.qdrant.api_key
        self.prefer_grpc = prefer_grpc if prefer_grpc is not None else settings.qdrant.prefer_grpc
        self.vector_size = settings.qdrant.default_vector_size
        self.distance = settings.qdrant.default_distance

        self._client: QdrantClient | None = None

    @property
    def client(self) -> QdrantClient:
        """Get or create Qdrant client."""
        if self._client is None:
            self._client = QdrantClient(
                host=self.host,
                port=self.port,
                api_key=self.api_key,
                prefer_grpc=self.prefer_grpc,
            )
        return self._client

    def close(self) -> None:
        """Close the client connection."""
        if self._client is not None:
            self._client.close()
            self._client = None

    # =========================================================================
    # Collection Management
    # =========================================================================

    async def create_collection(
        self,
        name: str,
        vector_size: int | None = None,
        distance: str | None = None,
        on_disk: bool = True,
    ) -> bool:
        """
        Create a new collection.

        Args:
            name: Collection name
            vector_size: Vector dimensions (default: 4096 for qwen3-embedding)
            distance: Distance metric (Cosine, Euclid, Dot)
            on_disk: Store vectors on disk (recommended for large collections)

        Returns:
            True if created, False if already exists
        """
        vector_size = vector_size or self.vector_size
        distance = distance or self.distance

        distance_map = {
            "Cosine": qmodels.Distance.COSINE,
            "Euclid": qmodels.Distance.EUCLID,
            "Dot": qmodels.Distance.DOT,
        }

        try:
            # Check if exists
            collections = self.client.get_collections()
            if name in [c.name for c in collections.collections]:
                logger.info("Collection already exists", collection=name)
                return False

            # Create collection
            self.client.create_collection(
                collection_name=name,
                vectors_config=qmodels.VectorParams(
                    size=vector_size,
                    distance=distance_map.get(distance, qmodels.Distance.COSINE),
                    on_disk=on_disk,
                ),
                optimizers_config=qmodels.OptimizersConfigDiff(
                    indexing_threshold=20000,  # Start indexing after 20k vectors
                ),
            )

            # Create payload indexes if defined
            if name in COLLECTIONS:
                for field_name, field_type in COLLECTIONS[name].get("payload_indexes", []):
                    await self.create_payload_index(name, field_name, field_type)

            logger.info(
                "Collection created",
                collection=name,
                vector_size=vector_size,
                distance=distance,
            )
            return True

        except Exception as e:
            raise VectorDBError(f"Failed to create collection {name}: {e}")

    async def create_payload_index(
        self,
        collection: str,
        field_name: str,
        field_type: str,
    ) -> None:
        """Create payload index for filtering."""
        schema_map = {
            "keyword": qmodels.PayloadSchemaType.KEYWORD,
            "integer": qmodels.PayloadSchemaType.INTEGER,
            "float": qmodels.PayloadSchemaType.FLOAT,
            "text": qmodels.PayloadSchemaType.TEXT,
            "datetime": qmodels.PayloadSchemaType.DATETIME,
            "bool": qmodels.PayloadSchemaType.BOOL,
        }

        try:
            self.client.create_payload_index(
                collection_name=collection,
                field_name=field_name,
                field_schema=schema_map.get(field_type, qmodels.PayloadSchemaType.KEYWORD),
            )
            logger.debug("Payload index created", collection=collection, field=field_name)
        except Exception as e:
            logger.warning(
                "Failed to create payload index",
                collection=collection,
                field=field_name,
                error=str(e),
            )

    async def delete_collection(self, name: str) -> bool:
        """Delete a collection."""
        try:
            self.client.delete_collection(collection_name=name)
            logger.info("Collection deleted", collection=name)
            return True
        except Exception as e:
            logger.error("Failed to delete collection", collection=name, error=str(e))
            return False

    async def collection_exists(self, name: str) -> bool:
        """Check if collection exists."""
        collections = self.client.get_collections()
        return name in [c.name for c in collections.collections]

    async def get_collection_info(self, name: str) -> dict:
        """Get collection information."""
        try:
            info = self.client.get_collection(collection_name=name)
            return {
                "name": name,
                "vectors_count": info.vectors_count,
                "points_count": info.points_count,
                "status": info.status.value,
                "config": {
                    "vector_size": info.config.params.vectors.size,
                    "distance": info.config.params.vectors.distance.value,
                },
            }
        except ResponseHandlingException:
            raise CollectionNotFoundError(name)

    async def ensure_collections(self) -> None:
        """Ensure all required collections exist."""
        for name in COLLECTIONS:
            if not await self.collection_exists(name):
                await self.create_collection(name)
                logger.info("Created collection", collection=name)

    # =========================================================================
    # Vector Operations
    # =========================================================================

    async def upsert(
        self,
        collection: str,
        point_id: UUID | str,
        vector: list[float],
        payload: dict[str, Any] | None = None,
    ) -> None:
        """
        Insert or update a single vector.

        Args:
            collection: Collection name
            point_id: Unique point identifier
            vector: Embedding vector
            payload: Metadata payload
        """
        point_id_str = str(point_id) if isinstance(point_id, UUID) else point_id

        try:
            self.client.upsert(
                collection_name=collection,
                points=[
                    qmodels.PointStruct(
                        id=point_id_str,
                        vector=vector,
                        payload=payload or {},
                    )
                ],
            )
        except ResponseHandlingException as e:
            raise VectorDBError(f"Failed to upsert vector: {e}")

    async def upsert_batch(
        self,
        collection: str,
        points: list[dict[str, Any]],
        batch_size: int = 100,
    ) -> int:
        """
        Batch upsert vectors.

        Args:
            collection: Collection name
            points: List of dicts with 'id', 'vector', 'payload'
            batch_size: Number of points per batch

        Returns:
            Number of points upserted
        """
        total_upserted = 0

        for i in range(0, len(points), batch_size):
            batch = points[i : i + batch_size]
            qdrant_points = [
                qmodels.PointStruct(
                    id=str(p["id"]) if isinstance(p["id"], UUID) else p["id"],
                    vector=p["vector"],
                    payload=p.get("payload", {}),
                )
                for p in batch
            ]

            try:
                self.client.upsert(
                    collection_name=collection,
                    points=qdrant_points,
                )
                total_upserted += len(batch)
            except Exception as e:
                logger.error(
                    "Batch upsert failed",
                    collection=collection,
                    batch_start=i,
                    error=str(e),
                )
                raise VectorDBError(f"Batch upsert failed: {e}")

        logger.info(
            "Batch upsert complete",
            collection=collection,
            total=total_upserted,
        )
        return total_upserted

    async def delete(self, collection: str, point_ids: list[UUID | str]) -> None:
        """Delete vectors by IDs."""
        ids = [str(pid) if isinstance(pid, UUID) else pid for pid in point_ids]
        try:
            self.client.delete(
                collection_name=collection,
                points_selector=qmodels.PointIdsList(points=ids),
            )
        except Exception as e:
            raise VectorDBError(f"Failed to delete vectors: {e}")

    async def get(
        self,
        collection: str,
        point_id: UUID | str,
        with_vector: bool = False,
    ) -> dict | None:
        """Get a single point by ID."""
        point_id_str = str(point_id) if isinstance(point_id, UUID) else point_id

        try:
            results = self.client.retrieve(
                collection_name=collection,
                ids=[point_id_str],
                with_vectors=with_vector,
            )
            if results:
                point = results[0]
                return {
                    "id": point.id,
                    "payload": point.payload,
                    "vector": point.vector if with_vector else None,
                }
            return None
        except Exception as e:
            raise VectorDBError(f"Failed to get vector: {e}")

    # =========================================================================
    # Search Operations
    # =========================================================================

    async def search(
        self,
        collection: str,
        query_vector: list[float],
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
        with_payload: bool = True,
        with_vectors: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Semantic search with optional filtering.

        Args:
            collection: Collection name
            query_vector: Query embedding vector
            top_k: Number of results
            filters: Payload filters
            score_threshold: Minimum similarity score
            with_payload: Include payload in results
            with_vectors: Include vectors in results

        Returns:
            List of search results with id, score, payload
        """
        # Build filter
        qdrant_filter = self._build_filter(filters) if filters else None

        try:
            results = self.client.search(
                collection_name=collection,
                query_vector=query_vector,
                limit=top_k,
                query_filter=qdrant_filter,
                score_threshold=score_threshold,
                with_payload=with_payload,
                with_vectors=with_vectors,
            )

            return [
                {
                    "id": r.id,
                    "score": r.score,
                    "payload": r.payload if with_payload else None,
                    "vector": r.vector if with_vectors else None,
                }
                for r in results
            ]

        except ResponseHandlingException as e:
            raise CollectionNotFoundError(collection) from e
        except Exception as e:
            raise VectorSearchError(f"Search failed: {e}")

    async def search_with_embedding(
        self,
        collection: str,
        query_text: str,
        embedding_service,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        """
        Search using text query (generates embedding automatically).

        Args:
            collection: Collection name
            query_text: Text to search for
            embedding_service: EmbeddingService instance
            top_k: Number of results
            filters: Payload filters
            score_threshold: Minimum similarity score

        Returns:
            List of search results
        """
        query_vector = await embedding_service.embed_text(query_text)
        return await self.search(
            collection=collection,
            query_vector=query_vector,
            top_k=top_k,
            filters=filters,
            score_threshold=score_threshold,
        )

    async def hybrid_search(
        self,
        collection: str,
        query_vector: list[float],
        text_query: str | None = None,
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        text_field: str = "content",
    ) -> list[dict[str, Any]]:
        """
        Hybrid search combining vector similarity and text matching.

        Performs vector search first, then re-ranks based on text matches.
        """
        # First, get more results than needed for re-ranking
        results = await self.search(
            collection=collection,
            query_vector=query_vector,
            top_k=top_k * 3,  # Get more for re-ranking
            filters=filters,
        )

        if not text_query or not results:
            return results[:top_k]

        # Re-rank based on text match
        text_query_lower = text_query.lower()
        query_terms = set(text_query_lower.split())

        for result in results:
            payload = result.get("payload", {})
            content = payload.get(text_field, "").lower()

            # Calculate text match boost
            content_terms = set(content.split())
            matching_terms = query_terms & content_terms
            text_boost = len(matching_terms) / len(query_terms) if query_terms else 0

            # Combine scores (weighted)
            result["hybrid_score"] = result["score"] * 0.7 + text_boost * 0.3
            result["text_match_count"] = len(matching_terms)

        # Sort by hybrid score
        results.sort(key=lambda x: x.get("hybrid_score", 0), reverse=True)

        return results[:top_k]

    def _build_filter(self, filters: dict[str, Any]) -> qmodels.Filter:
        """Build Qdrant filter from dict."""
        conditions = []

        for key, value in filters.items():
            if isinstance(value, list):
                # OR condition for lists
                conditions.append(
                    qmodels.FieldCondition(
                        key=key,
                        match=qmodels.MatchAny(any=value),
                    )
                )
            elif isinstance(value, dict):
                # Range condition
                if "gte" in value or "lte" in value:
                    conditions.append(
                        qmodels.FieldCondition(
                            key=key,
                            range=qmodels.Range(
                                gte=value.get("gte"),
                                lte=value.get("lte"),
                            ),
                        )
                    )
            else:
                # Exact match
                conditions.append(
                    qmodels.FieldCondition(
                        key=key,
                        match=qmodels.MatchValue(value=value),
                    )
                )

        return qmodels.Filter(must=conditions)

    # =========================================================================
    # Specialized Search Methods
    # =========================================================================

    async def search_chunks(
        self,
        query_vector: list[float],
        top_k: int = 10,
        source_types: list[str] | None = None,
        product_ids: list[str] | None = None,
        date_range: tuple[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Search document chunks with LIDAR-specific filters.

        Args:
            query_vector: Query embedding
            top_k: Number of results
            source_types: Filter by source types
            product_ids: Filter by related products
            date_range: Filter by publication date (start, end)

        Returns:
            Matching chunks with metadata
        """
        filters = {}

        if source_types:
            filters["source_type"] = source_types
        if product_ids:
            filters["lidar_products"] = product_ids
        if date_range:
            filters["publication_date"] = {
                "gte": date_range[0],
                "lte": date_range[1],
            }

        return await self.search(
            collection="lidar_chunks",
            query_vector=query_vector,
            top_k=top_k,
            filters=filters if filters else None,
        )

    async def search_claim_elements(
        self,
        query_vector: list[float],
        patent_id: str | None = None,
        top_k: int = 10,
        score_threshold: float = 0.5,
    ) -> list[dict[str, Any]]:
        """
        Search for similar claim elements.

        Used for finding evidence that matches claim language.
        """
        filters = {"patent_id": patent_id} if patent_id else None

        return await self.search(
            collection="claim_elements",
            query_vector=query_vector,
            top_k=top_k,
            filters=filters,
            score_threshold=score_threshold,
        )

    async def find_similar_entities(
        self,
        query_vector: list[float],
        entity_type: str | None = None,
        top_k: int = 5,
        score_threshold: float = 0.85,
    ) -> list[dict[str, Any]]:
        """
        Find similar entities for entity resolution.

        Args:
            query_vector: Entity name embedding
            entity_type: Filter by entity type
            top_k: Number of results
            score_threshold: Minimum similarity (default 0.85 for entity matching)

        Returns:
            Similar entities with scores
        """
        filters = {"entity_type": entity_type} if entity_type else None

        return await self.search(
            collection="entity_names",
            query_vector=query_vector,
            top_k=top_k,
            filters=filters,
            score_threshold=score_threshold,
        )


# =============================================================================
# Factory Functions
# =============================================================================


def get_qdrant_manager() -> QdrantManager:
    """Get Qdrant manager instance."""
    return QdrantManager()


async def initialize_qdrant() -> None:
    """Initialize Qdrant with required collections."""
    manager = get_qdrant_manager()
    await manager.ensure_collections()
    logger.info("Qdrant initialized with all collections")
