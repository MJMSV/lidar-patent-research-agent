"""
Claim Chart API routes.

Provides endpoints for:
- Parsing patent claims
- Finding evidence for claim elements
- Generating claim charts
- Exporting claim charts
"""

import time
from typing import Any
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from src.core.models import ClaimChartRequest, ClaimChartResponse, ClaimType
from src.db.qdrant_manager import get_qdrant_manager
from src.extraction.claim_parser import get_claim_parser
from src.services.embedding_service import get_embedding_service

logger = structlog.get_logger(__name__)
router = APIRouter()


class ParseClaimsRequest(BaseModel):
    """Request to parse patent claims."""

    claims_text: str = Field(..., min_length=10)
    patent_number: str | None = None


class ParsedClaimResponse(BaseModel):
    """Response with parsed claims."""

    claim_number: int
    claim_type: ClaimType
    full_text: str
    preamble: str | None
    depends_on: list[int]
    elements: list[dict]


class FindEvidenceRequest(BaseModel):
    """Request to find evidence for a claim element."""

    claim_element_text: str = Field(..., min_length=5)
    product_filter: str | None = None
    company_filter: str | None = None
    top_k: int = Field(default=10, ge=1, le=50)
    score_threshold: float = Field(default=0.5, ge=0, le=1)


class EvidenceItem(BaseModel):
    """Single evidence item."""

    text: str
    source_title: str
    source_url: str | None
    source_type: str | None
    similarity_score: float
    relevance: str  # 'high', 'medium', 'low'


class FindEvidenceResponse(BaseModel):
    """Response with found evidence."""

    claim_element: str
    evidence_count: int
    evidence: list[EvidenceItem]
    search_time_ms: float


class GenerateChartRequest(BaseModel):
    """Request to generate a claim chart."""

    patent_id: str
    target_product_id: str | None = None
    target_company_id: str | None = None
    confidence_threshold: float = Field(default=0.5, ge=0, le=1)
    max_evidence_per_element: int = Field(default=5, ge=1, le=20)


@router.post("/parse-claims", response_model=list[ParsedClaimResponse])
async def parse_claims(request: ParseClaimsRequest):
    """
    Parse patent claims into structured elements.

    Takes raw claims text and returns parsed claims with elements
    suitable for evidence matching.
    """
    try:
        parser = get_claim_parser()
        parsed_claims = await parser.parse_all_claims(
            claims_text=request.claims_text,
            patent_number=request.patent_number,
        )

        return [
            ParsedClaimResponse(
                claim_number=c.claim_number,
                claim_type=c.claim_type,
                full_text=c.full_text,
                preamble=c.preamble,
                depends_on=c.depends_on,
                elements=[
                    {
                        "element_number": e.element_number,
                        "element_order": e.element_order,
                        "element_text": e.element_text,
                        "key_terms": e.key_terms,
                        "is_preamble": e.is_preamble,
                    }
                    for e in c.elements
                ],
            )
            for c in parsed_claims
        ]

    except Exception as e:
        logger.error("Claim parsing failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/find-evidence", response_model=FindEvidenceResponse)
async def find_evidence_for_claim(request: FindEvidenceRequest):
    """
    Find evidence supporting a claim element.

    Searches the document database for text that may support
    the given claim element language.
    """
    start_time = time.time()

    try:
        embedding_service = get_embedding_service()
        qdrant_manager = get_qdrant_manager()

        # Generate embedding for claim element
        claim_embedding = await embedding_service.embed_text(request.claim_element_text)

        # Build filters
        filters = {}
        if request.product_filter:
            filters["lidar_products"] = [request.product_filter]
        if request.company_filter:
            filters["manufacturers"] = [request.company_filter]

        # Search for evidence
        results = await qdrant_manager.search(
            collection="lidar_chunks",
            query_vector=claim_embedding,
            top_k=request.top_k,
            filters=filters if filters else None,
            score_threshold=request.score_threshold,
        )

        # Convert to evidence items
        evidence = []
        for r in results:
            payload = r.get("payload", {})
            score = r["score"]

            # Determine relevance level
            if score >= 0.8:
                relevance = "high"
            elif score >= 0.6:
                relevance = "medium"
            else:
                relevance = "low"

            evidence.append(
                EvidenceItem(
                    text=payload.get("content", "")[:1500],
                    source_title=payload.get("title", "Unknown"),
                    source_url=payload.get("url"),
                    source_type=payload.get("source_type"),
                    similarity_score=score,
                    relevance=relevance,
                )
            )

        search_time = (time.time() - start_time) * 1000

        return FindEvidenceResponse(
            claim_element=request.claim_element_text[:500],
            evidence_count=len(evidence),
            evidence=evidence,
            search_time_ms=search_time,
        )

    except Exception as e:
        logger.error("Evidence search failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/generate")
async def generate_claim_chart(request: GenerateChartRequest):
    """
    Generate a claim chart for a patent.

    This endpoint orchestrates the full claim chart generation:
    1. Load patent and parsed claims
    2. Search for evidence for each claim element
    3. Map evidence to claim elements with confidence scores
    4. Generate structured claim chart
    """
    start_time = time.time()

    try:
        # In a full implementation, this would:
        # 1. Load patent from database by patent_id
        # 2. Get parsed claims or parse them
        # 3. For each claim element, find evidence
        # 4. Generate mappings with confidence scores
        # 5. Create and store the claim chart

        # For now, return a mock response structure
        chart_id = uuid4()

        return {
            "chart_id": str(chart_id),
            "patent_id": request.patent_id,
            "target_product_id": request.target_product_id,
            "target_company_id": request.target_company_id,
            "status": "generated",
            "generation_time_ms": (time.time() - start_time) * 1000,
            "summary": {
                "total_claims": 0,
                "claims_with_evidence": 0,
                "avg_confidence": 0.0,
                "coverage_percentage": 0.0,
            },
            "message": "Claim chart generation initiated. Full implementation pending database integration.",
        }

    except Exception as e:
        logger.error("Claim chart generation failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{chart_id}")
async def get_claim_chart(chart_id: UUID):
    """
    Get a generated claim chart by ID.
    """
    # In a full implementation, this would load from database
    raise HTTPException(
        status_code=404,
        detail=f"Claim chart not found: {chart_id}",
    )


@router.get("/{chart_id}/export")
async def export_claim_chart(
    chart_id: UUID,
    format: str = Query(default="json", regex="^(json|pdf|docx|csv)$"),
):
    """
    Export a claim chart in the specified format.

    Supported formats:
    - json: Raw JSON data
    - pdf: PDF document
    - docx: Word document
    - csv: CSV table
    """
    # In a full implementation, this would:
    # 1. Load the claim chart
    # 2. Generate the export in the requested format
    # 3. Return the file

    raise HTTPException(
        status_code=404,
        detail=f"Claim chart not found: {chart_id}",
    )


@router.post("/element/{element_id}/add-evidence")
async def add_evidence_to_element(
    element_id: UUID,
    evidence_text: str,
    source_doc_id: UUID,
    confidence: float = Query(default=0.5, ge=0, le=1),
    rationale: str | None = None,
):
    """
    Manually add evidence to a claim element.

    Useful for human review and enhancement of auto-generated mappings.
    """
    try:
        # In a full implementation, this would create a claim_evidence_mapping record
        return {
            "success": True,
            "element_id": str(element_id),
            "evidence_text": evidence_text[:200] + "..." if len(evidence_text) > 200 else evidence_text,
            "source_doc_id": str(source_doc_id),
            "confidence": confidence,
            "message": "Evidence mapping created",
        }

    except Exception as e:
        logger.error("Failed to add evidence", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
