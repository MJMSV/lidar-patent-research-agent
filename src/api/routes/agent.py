"""
Agent API routes.

Provides natural language query interface to the LIDAR research agent.
"""

import time
from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.agents.tools.mini_agent_tools import execute_tool, get_tool_definitions
from src.core.models import AgentQueryRequest, EntityType
from src.extraction.entity_extractor import get_entity_extractor

logger = structlog.get_logger(__name__)
router = APIRouter()


class QueryRequest(BaseModel):
    """Request model for agent queries."""

    query: str = Field(..., min_length=3, max_length=2000)
    session_id: UUID | None = None
    include_evidence: bool = True
    include_entities: bool = True
    max_results: int = Field(default=10, ge=1, le=50)


class ToolExecutionRequest(BaseModel):
    """Request to execute a specific tool."""

    tool_name: str
    arguments: dict[str, Any]


class VerifyClaimRequest(BaseModel):
    """Request to verify a claim about LIDAR products."""

    claim: str = Field(..., min_length=10, max_length=1000)
    product_context: str | None = None
    company_context: str | None = None


@router.post("/query")
async def query_agent(request: QueryRequest):
    """
    Query the LIDAR research agent with natural language.

    The agent will search the evidence database and return
    relevant information about LIDAR products, companies,
    and their relationships.
    """
    start_time = time.time()

    try:
        # Use vector search tool to find relevant information
        search_result = await execute_tool(
            "vector_search",
            {
                "query": request.query,
                "collection": "lidar_chunks",
                "top_k": request.max_results,
            },
        )

        entities = []
        if request.include_entities:
            # Extract entities from query to understand context
            extractor = get_entity_extractor()
            extracted = await extractor.extract_entities(request.query)
            entities = [
                {
                    "type": e.entity_type.value,
                    "name": e.normalized_name,
                    "confidence": e.confidence,
                }
                for e in extracted
            ]

        query_time = (time.time() - start_time) * 1000

        return {
            "query": request.query,
            "session_id": str(request.session_id) if request.session_id else None,
            "results": search_result.get("results", []),
            "entities_mentioned": entities,
            "result_count": search_result.get("result_count", 0),
            "query_time_ms": query_time,
            "note": "Full agent reasoning pipeline available in production deployment",
        }

    except Exception as e:
        logger.error("Agent query failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/verify-claim")
async def verify_claim(request: VerifyClaimRequest):
    """
    Verify a claim about LIDAR products or companies.

    Searches the evidence database to find supporting or
    contradicting evidence for the given claim.
    """
    start_time = time.time()

    try:
        # Build search query from claim
        search_query = request.claim
        if request.product_context:
            search_query = f"{request.product_context}: {search_query}"
        if request.company_context:
            search_query = f"{request.company_context} - {search_query}"

        # Search for evidence
        search_result = await execute_tool(
            "vector_search",
            {
                "query": search_query,
                "collection": "lidar_chunks",
                "top_k": 10,
            },
        )

        results = search_result.get("results", [])

        # Analyze evidence
        supporting = []
        contradicting = []
        neutral = []

        for r in results:
            # In full implementation, would use LLM to classify
            # For now, classify by score
            if r["score"] > 0.75:
                supporting.append(r)
            elif r["score"] > 0.5:
                neutral.append(r)

        # Calculate verification score
        if supporting:
            verification_score = sum(r["score"] for r in supporting) / len(supporting)
        else:
            verification_score = 0.0

        query_time = (time.time() - start_time) * 1000

        return {
            "claim": request.claim,
            "product_context": request.product_context,
            "company_context": request.company_context,
            "verification_result": {
                "score": verification_score,
                "confidence": "high" if verification_score > 0.7 else "medium" if verification_score > 0.4 else "low",
                "supporting_evidence_count": len(supporting),
                "neutral_evidence_count": len(neutral),
            },
            "supporting_evidence": [
                {
                    "text": r["content"][:500],
                    "score": r["score"],
                    "source": r["metadata"].get("title", "Unknown"),
                }
                for r in supporting[:5]
            ],
            "query_time_ms": query_time,
        }

    except Exception as e:
        logger.error("Claim verification failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/tools/{tool_name}")
async def execute_agent_tool(tool_name: str, request: ToolExecutionRequest):
    """
    Execute a specific agent tool.

    Available tools:
    - vector_search: Search documents by semantic similarity
    - evidence_store: Store evidence for claim elements
    - entity_extract: Extract entities from text
    - find_evidence_for_claim: Find evidence for a claim element
    - get_product_info: Get LIDAR product information
    """
    if tool_name != request.tool_name:
        raise HTTPException(
            status_code=400,
            detail="Tool name in URL must match request body",
        )

    try:
        result = await execute_tool(tool_name, request.arguments)
        return result

    except Exception as e:
        logger.error("Tool execution failed", tool=tool_name, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tools")
async def list_available_tools():
    """List available agent tools with their definitions."""
    tools = get_tool_definitions()
    return {
        "tools": [
            {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            }
            for t in tools
        ]
    }


@router.post("/extract-entities")
async def extract_entities(
    text: str,
    entity_types: list[str] | None = None,
):
    """
    Extract LIDAR-related entities from text.

    Entity types: lidar_product, automotive_company, lidar_manufacturer,
    technology, specification, use_case, standard
    """
    start_time = time.time()

    try:
        extractor = get_entity_extractor()

        type_filter = None
        if entity_types:
            type_filter = [
                EntityType(t) for t in entity_types
                if t in EntityType._value2member_map_
            ]

        entities = await extractor.extract_entities(
            text=text,
            entity_types=type_filter,
        )

        extraction_time = (time.time() - start_time) * 1000

        return {
            "text_length": len(text),
            "entity_count": len(entities),
            "entities": [
                {
                    "type": e.entity_type.value,
                    "text": e.text,
                    "normalized_name": e.normalized_name,
                    "confidence": e.confidence,
                    "attributes": e.attributes,
                    "context": e.context,
                }
                for e in entities
            ],
            "extraction_time_ms": extraction_time,
        }

    except Exception as e:
        logger.error("Entity extraction failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
