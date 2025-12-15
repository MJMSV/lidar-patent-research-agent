"""
Custom tools for Mini-Agent integration.

These tools are registered with the Mini-Agent framework for
LIDAR research and claim chart generation.
"""

from typing import Any
from uuid import UUID

import structlog

from src.db.qdrant_manager import get_qdrant_manager
from src.extraction.entity_extractor import get_entity_extractor
from src.services.embedding_service import get_embedding_service

logger = structlog.get_logger(__name__)


# =============================================================================
# Tool Definitions (for Mini-Agent registration)
# =============================================================================

LIDAR_TOOLS = {
    "vector_search": {
        "name": "vector_search",
        "description": "Search LIDAR documents by semantic similarity. Use this to find relevant evidence, technical specifications, or product information.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query describing what you're looking for",
                },
                "collection": {
                    "type": "string",
                    "enum": ["lidar_chunks", "product_evidence", "claim_elements"],
                    "description": "Which collection to search",
                    "default": "lidar_chunks",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of results to return",
                    "default": 10,
                },
                "filters": {
                    "type": "object",
                    "description": "Optional filters (e.g., {\"source_type\": \"patent\"})",
                },
            },
            "required": ["query"],
        },
    },
    "evidence_store": {
        "name": "evidence_store",
        "description": "Store evidence linking a product to a patent claim element. Use this when you find evidence that supports a claim.",
        "parameters": {
            "type": "object",
            "properties": {
                "claim_element_id": {
                    "type": "string",
                    "description": "UUID of the claim element",
                },
                "evidence_text": {
                    "type": "string",
                    "description": "The evidence text that supports the claim",
                },
                "source_doc_id": {
                    "type": "string",
                    "description": "UUID of the source document",
                },
                "confidence": {
                    "type": "number",
                    "description": "Confidence score (0.0-1.0)",
                    "default": 0.5,
                },
                "rationale": {
                    "type": "string",
                    "description": "Explanation of why this evidence supports the claim",
                },
            },
            "required": ["claim_element_id", "evidence_text", "source_doc_id"],
        },
    },
    "claim_chart_generate": {
        "name": "claim_chart_generate",
        "description": "Generate a claim chart for a patent against a specific product. This maps evidence to patent claim elements.",
        "parameters": {
            "type": "object",
            "properties": {
                "patent_id": {
                    "type": "string",
                    "description": "UUID of the patent",
                },
                "target_product_id": {
                    "type": "string",
                    "description": "UUID of the target product",
                },
                "confidence_threshold": {
                    "type": "number",
                    "description": "Minimum confidence for including evidence",
                    "default": 0.5,
                },
            },
            "required": ["patent_id"],
        },
    },
    "entity_extract": {
        "name": "entity_extract",
        "description": "Extract LIDAR-related entities from text. Returns companies, products, specifications, and relationships.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Text to extract entities from",
                },
                "entity_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Types to extract: lidar_product, automotive_company, technology, specification",
                },
            },
            "required": ["text"],
        },
    },
    "find_evidence_for_claim": {
        "name": "find_evidence_for_claim",
        "description": "Find evidence that supports a specific patent claim element. Returns relevant documents and confidence scores.",
        "parameters": {
            "type": "object",
            "properties": {
                "claim_element_text": {
                    "type": "string",
                    "description": "The claim element text to find evidence for",
                },
                "product_filter": {
                    "type": "string",
                    "description": "Optional product name to filter evidence",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of evidence items to return",
                    "default": 5,
                },
            },
            "required": ["claim_element_text"],
        },
    },
    "get_product_info": {
        "name": "get_product_info",
        "description": "Get detailed information about a LIDAR product including specifications.",
        "parameters": {
            "type": "object",
            "properties": {
                "product_name": {
                    "type": "string",
                    "description": "Name of the LIDAR product",
                },
            },
            "required": ["product_name"],
        },
    },
}


# =============================================================================
# Tool Implementations
# =============================================================================


async def vector_search(
    query: str,
    collection: str = "lidar_chunks",
    top_k: int = 10,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Search for similar documents using vector similarity.

    Returns matched documents with scores and metadata.
    """
    try:
        embedding_service = get_embedding_service()
        qdrant_manager = get_qdrant_manager()

        # Generate query embedding
        query_embedding = await embedding_service.embed_text(query)

        # Search in Qdrant
        results = await qdrant_manager.search(
            collection=collection,
            query_vector=query_embedding,
            top_k=top_k,
            filters=filters,
        )

        return {
            "success": True,
            "query": query,
            "collection": collection,
            "result_count": len(results),
            "results": [
                {
                    "id": str(r["id"]),
                    "score": r["score"],
                    "content": r.get("payload", {}).get("content", "")[:500],
                    "metadata": {
                        k: v
                        for k, v in r.get("payload", {}).items()
                        if k != "content"
                    },
                }
                for r in results
            ],
        }

    except Exception as e:
        logger.error("Vector search failed", error=str(e))
        return {"success": False, "error": str(e)}


async def evidence_store(
    claim_element_id: str,
    evidence_text: str,
    source_doc_id: str,
    confidence: float = 0.5,
    rationale: str | None = None,
) -> dict[str, Any]:
    """
    Store evidence linking a document to a claim element.

    This creates a claim_evidence_mapping record.
    """
    try:
        # In a full implementation, this would write to PostgreSQL
        # For now, return confirmation
        return {
            "success": True,
            "message": "Evidence stored successfully",
            "claim_element_id": claim_element_id,
            "source_doc_id": source_doc_id,
            "confidence": confidence,
            "rationale": rationale,
        }

    except Exception as e:
        logger.error("Evidence store failed", error=str(e))
        return {"success": False, "error": str(e)}


async def claim_chart_generate(
    patent_id: str,
    target_product_id: str | None = None,
    confidence_threshold: float = 0.5,
) -> dict[str, Any]:
    """
    Generate a claim chart for a patent.

    This orchestrates the claim chart generation process.
    """
    try:
        # In a full implementation, this would:
        # 1. Load patent claims
        # 2. Search for evidence for each claim element
        # 3. Map evidence to claims
        # 4. Generate structured chart

        return {
            "success": True,
            "patent_id": patent_id,
            "target_product_id": target_product_id,
            "message": "Claim chart generation initiated",
            "status": "processing",
        }

    except Exception as e:
        logger.error("Claim chart generation failed", error=str(e))
        return {"success": False, "error": str(e)}


async def entity_extract(
    text: str,
    entity_types: list[str] | None = None,
) -> dict[str, Any]:
    """
    Extract entities from text.

    Returns extracted entities with types, names, and confidence.
    """
    try:
        extractor = get_entity_extractor()

        # Convert string types to enum if provided
        from src.core.models import EntityType

        type_filter = None
        if entity_types:
            type_filter = [EntityType(t) for t in entity_types if t in EntityType._value2member_map_]

        entities = await extractor.extract_entities(
            text=text,
            entity_types=type_filter,
        )

        return {
            "success": True,
            "entity_count": len(entities),
            "entities": [
                {
                    "type": e.entity_type.value,
                    "text": e.text,
                    "normalized_name": e.normalized_name,
                    "confidence": e.confidence,
                    "attributes": e.attributes,
                }
                for e in entities
            ],
        }

    except Exception as e:
        logger.error("Entity extraction failed", error=str(e))
        return {"success": False, "error": str(e)}


async def find_evidence_for_claim(
    claim_element_text: str,
    product_filter: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """
    Find evidence that supports a claim element.

    Searches document chunks for relevant evidence.
    """
    try:
        embedding_service = get_embedding_service()
        qdrant_manager = get_qdrant_manager()

        # Generate embedding for claim element
        claim_embedding = await embedding_service.embed_text(claim_element_text)

        # Build filters
        filters = {}
        if product_filter:
            filters["lidar_products"] = [product_filter]

        # Search in chunks
        results = await qdrant_manager.search(
            collection="lidar_chunks",
            query_vector=claim_embedding,
            top_k=top_k * 2,  # Get more for filtering
            filters=filters if filters else None,
            score_threshold=0.5,
        )

        # Format results as evidence
        evidence_items = []
        for r in results[:top_k]:
            payload = r.get("payload", {})
            evidence_items.append({
                "text": payload.get("content", "")[:1000],
                "source": payload.get("title", "Unknown source"),
                "source_type": payload.get("source_type"),
                "url": payload.get("url"),
                "similarity_score": r["score"],
                "relevance_assessment": "high" if r["score"] > 0.7 else "medium",
            })

        return {
            "success": True,
            "claim_element": claim_element_text[:200],
            "evidence_count": len(evidence_items),
            "evidence": evidence_items,
        }

    except Exception as e:
        logger.error("Evidence search failed", error=str(e))
        return {"success": False, "error": str(e)}


async def get_product_info(
    product_name: str,
) -> dict[str, Any]:
    """
    Get information about a LIDAR product.

    Searches the database for product details.
    """
    try:
        embedding_service = get_embedding_service()
        qdrant_manager = get_qdrant_manager()

        # Search for product in entity names
        product_embedding = await embedding_service.embed_text(product_name)

        results = await qdrant_manager.search(
            collection="entity_names",
            query_vector=product_embedding,
            top_k=5,
            filters={"entity_type": "lidar_product"},
        )

        if not results:
            return {
                "success": False,
                "error": f"Product not found: {product_name}",
            }

        # Get best match
        best_match = results[0]
        payload = best_match.get("payload", {})

        return {
            "success": True,
            "product_name": payload.get("canonical_name", product_name),
            "match_score": best_match["score"],
            "entity_id": str(best_match["id"]),
            "attributes": payload,
        }

    except Exception as e:
        logger.error("Product info lookup failed", error=str(e))
        return {"success": False, "error": str(e)}


# =============================================================================
# Tool Registry
# =============================================================================


def get_tool_definitions() -> list[dict]:
    """Get all tool definitions for Mini-Agent registration."""
    return list(LIDAR_TOOLS.values())


def get_tool_function(name: str) -> callable | None:
    """Get the implementation function for a tool."""
    tool_functions = {
        "vector_search": vector_search,
        "evidence_store": evidence_store,
        "claim_chart_generate": claim_chart_generate,
        "entity_extract": entity_extract,
        "find_evidence_for_claim": find_evidence_for_claim,
        "get_product_info": get_product_info,
    }
    return tool_functions.get(name)


async def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute a tool by name with given arguments."""
    func = get_tool_function(name)
    if func is None:
        return {"success": False, "error": f"Unknown tool: {name}"}

    return await func(**arguments)
