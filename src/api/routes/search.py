"""
Search API routes.

Provides semantic and hybrid search endpoints.
"""

import time
from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from src.core.models import SearchQuery, SearchResponse, SearchResult
from src.db.qdrant_manager import get_qdrant_manager
from src.services.embedding_service import get_embedding_service

logger = structlog.get_logger(__name__)
router = APIRouter()


class SemanticSearchRequest(BaseModel):
    """Request model for semantic search."""

    query: str = Field(..., min_length=1, max_length=2000)
    collection: str = Field(default="lidar_chunks")
    top_k: int = Field(default=10, ge=1, le=100)
    filters: dict[str, Any] | None = None
    score_threshold: float | None = Field(default=None, ge=0, le=1)


class HybridSearchRequest(BaseModel):
    """Request model for hybrid search."""

    query: str = Field(..., min_length=1, max_length=2000)
    text_query: str | None = None
    collection: str = Field(default="lidar_chunks")
    top_k: int = Field(default=10, ge=1, le=100)
    filters: dict[str, Any] | None = None


@router.post("/semantic", response_model=SearchResponse)
async def semantic_search(request: SemanticSearchRequest):
    """
    Perform semantic search using vector similarity.

    Generates embedding for query and searches Qdrant.
    """
    start_time = time.time()

    try:
        embedding_service = get_embedding_service()
        qdrant_manager = get_qdrant_manager()

        # Generate query embedding
        query_embedding = await embedding_service.embed_text(request.query)

        # Search
        results = await qdrant_manager.search(
            collection=request.collection,
            query_vector=query_embedding,
            top_k=request.top_k,
            filters=request.filters,
            score_threshold=request.score_threshold,
        )

        search_time = (time.time() - start_time) * 1000

        return SearchResponse(
            query=request.query,
            results=[
                SearchResult(
                    id=UUID(r["id"]) if isinstance(r["id"], str) else r["id"],
                    score=r["score"],
                    content=r.get("payload", {}).get("content", ""),
                    metadata={k: v for k, v in r.get("payload", {}).items() if k != "content"},
                )
                for r in results
            ],
            total_found=len(results),
            search_time_ms=search_time,
        )

    except Exception as e:
        logger.error("Semantic search failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/hybrid")
async def hybrid_search(request: HybridSearchRequest):
    """
    Perform hybrid search combining vector similarity and text matching.

    Uses semantic search as primary, with text boost for re-ranking.
    """
    start_time = time.time()

    try:
        embedding_service = get_embedding_service()
        qdrant_manager = get_qdrant_manager()

        # Generate query embedding
        query_embedding = await embedding_service.embed_text(request.query)

        # Hybrid search
        results = await qdrant_manager.hybrid_search(
            collection=request.collection,
            query_vector=query_embedding,
            text_query=request.text_query or request.query,
            top_k=request.top_k,
            filters=request.filters,
        )

        search_time = (time.time() - start_time) * 1000

        return {
            "query": request.query,
            "text_query": request.text_query,
            "results": [
                {
                    "id": str(r["id"]),
                    "score": r["score"],
                    "hybrid_score": r.get("hybrid_score", r["score"]),
                    "text_match_count": r.get("text_match_count", 0),
                    "content": r.get("payload", {}).get("content", "")[:500],
                    "metadata": {k: v for k, v in r.get("payload", {}).items() if k != "content"},
                }
                for r in results
            ],
            "total_found": len(results),
            "search_time_ms": search_time,
        }

    except Exception as e:
        logger.error("Hybrid search failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/similar/{document_id}")
async def find_similar_documents(
    document_id: UUID,
    collection: str = Query(default="lidar_chunks"),
    top_k: int = Query(default=10, ge=1, le=50),
):
    """
    Find documents similar to a given document.

    Uses the document's embedding to find similar vectors.
    """
    start_time = time.time()

    try:
        qdrant_manager = get_qdrant_manager()

        # Get the document's vector
        doc = await qdrant_manager.get(
            collection=collection,
            point_id=document_id,
            with_vector=True,
        )

        if not doc or not doc.get("vector"):
            raise HTTPException(status_code=404, detail="Document not found")

        # Search for similar
        results = await qdrant_manager.search(
            collection=collection,
            query_vector=doc["vector"],
            top_k=top_k + 1,  # +1 to account for the query doc itself
        )

        # Remove the query document from results
        results = [r for r in results if str(r["id"]) != str(document_id)][:top_k]

        search_time = (time.time() - start_time) * 1000

        return {
            "document_id": str(document_id),
            "similar_documents": [
                {
                    "id": str(r["id"]),
                    "score": r["score"],
                    "content": r.get("payload", {}).get("content", "")[:500],
                    "metadata": {k: v for k, v in r.get("payload", {}).items() if k != "content"},
                }
                for r in results
            ],
            "total_found": len(results),
            "search_time_ms": search_time,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Similar document search failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/collections")
async def list_collections():
    """List available search collections."""
    try:
        qdrant_manager = get_qdrant_manager()
        collections = qdrant_manager.client.get_collections()

        return {
            "collections": [
                {
                    "name": c.name,
                }
                for c in collections.collections
            ]
        }

    except Exception as e:
        logger.error("Failed to list collections", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/collections/{collection_name}")
async def get_collection_info(collection_name: str):
    """Get information about a specific collection."""
    try:
        qdrant_manager = get_qdrant_manager()
        info = await qdrant_manager.get_collection_info(collection_name)
        return info

    except Exception as e:
        logger.error("Failed to get collection info", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
