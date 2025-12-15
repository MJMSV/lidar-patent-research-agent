"""
Patent Analysis API routes.

Provides endpoints for the two-phase patent analysis workflow:
- Phase 1: Deep Research (product discovery)
- Phase 2: Report Generation (EoU claim charts)

Plus combined full analysis endpoint.
"""

import uuid
from typing import Optional

import structlog
from fastapi import APIRouter, HTTPException, Query, BackgroundTasks
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from src.db.postgres import get_pool
from src.db.qdrant_manager import get_qdrant_manager

logger = structlog.get_logger(__name__)
router = APIRouter()


# =============================================================================
# Request/Response Models
# =============================================================================

class StartResearchRequest(BaseModel):
    """Request to start Phase 1 deep research."""
    patent_number: str = Field(..., min_length=5, description="Patent number (e.g., US11199850B2)")


class WorkflowStatusResponse(BaseModel):
    """Workflow status response."""
    workflow_id: str
    patent_number: str
    state: str
    progress: dict
    created_at: str
    updated_at: str
    error_message: Optional[str] = None


class GenerateChartRequest(BaseModel):
    """Request to generate Phase 2 claim chart."""
    patent_number: str = Field(..., min_length=5)
    product_id: str = Field(..., description="Product UUID")
    claim_number: int = Field(default=1, ge=1, description="Claim number to analyze")


class ChartResponse(BaseModel):
    """Claim chart response."""
    chart_id: str
    patent_number: str
    claim_number: int
    product_name: str
    manufacturer: str
    overall_score: float
    element_count: int
    evidence_count: int
    gaps: list[str]


class ReportRequest(BaseModel):
    """Request to generate report."""
    patent_number: str
    product_id: str
    format: str = Field(default="markdown", description="Output format: markdown, docx")
    claim_number: int = Field(default=1, ge=1)


class FullAnalysisRequest(BaseModel):
    """Request for full analysis (Phase 1 + Phase 2)."""
    patent_number: str = Field(..., min_length=5)
    claim_number: int = Field(default=1, ge=1)
    generate_reports: bool = Field(default=True)


# =============================================================================
# Phase 1: Deep Research Endpoints
# =============================================================================

@router.post("/phase1/research", response_model=WorkflowStatusResponse)
async def start_research(
    request: StartResearchRequest,
    background_tasks: BackgroundTasks,
):
    """
    Start Phase 1 deep research for a patent.

    This initiates the iterative research loop:
    1. Download and parse full patent
    2. Analyze algorithms and extract technology keywords
    3. Spawn parallel sub-agents for product discovery
    4. Evaluate coverage and iterate until sufficient

    Returns workflow ID for status tracking.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.deep_research_supervisor import get_deep_research_supervisor

        supervisor = await get_deep_research_supervisor(pool, qdrant_manager.client)

        # Start research (this will run in background)
        workflow = await supervisor.start_research(request.patent_number)

        return WorkflowStatusResponse(
            workflow_id=str(workflow.id),
            patent_number=workflow.patent_number,
            state=workflow.state.value,
            progress=workflow.progress.to_dict(),
            created_at=workflow.created_at.isoformat(),
            updated_at=workflow.updated_at.isoformat(),
            error_message=workflow.error_message,
        )

    except Exception as e:
        logger.error("Failed to start research", error=str(e), patent=request.patent_number)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/phase1/resume/{workflow_id}", response_model=WorkflowStatusResponse)
async def resume_research(workflow_id: str):
    """
    Resume a paused or interrupted research workflow.

    Uses stored notes and context to continue from where it left off.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.deep_research_supervisor import get_deep_research_supervisor

        supervisor = await get_deep_research_supervisor(pool, qdrant_manager.client)
        workflow = await supervisor.resume_research(uuid.UUID(workflow_id))

        return WorkflowStatusResponse(
            workflow_id=str(workflow.id),
            patent_number=workflow.patent_number,
            state=workflow.state.value,
            progress=workflow.progress.to_dict(),
            created_at=workflow.created_at.isoformat(),
            updated_at=workflow.updated_at.isoformat(),
            error_message=workflow.error_message,
        )

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("Failed to resume research", error=str(e), workflow_id=workflow_id)
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Workflow Status Endpoints
# =============================================================================

@router.get("/workflow/{workflow_id}/status", response_model=WorkflowStatusResponse)
async def get_workflow_status(workflow_id: str):
    """
    Get current status of a workflow.
    """
    try:
        pool = await get_pool()

        from src.services.patent_analysis_workflow import get_patent_workflow_service

        service = await get_patent_workflow_service(pool)
        workflow = await service.get(uuid.UUID(workflow_id))

        if not workflow:
            raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

        return WorkflowStatusResponse(
            workflow_id=str(workflow.id),
            patent_number=workflow.patent_number,
            state=workflow.state.value,
            progress=workflow.progress.to_dict(),
            created_at=workflow.created_at.isoformat(),
            updated_at=workflow.updated_at.isoformat(),
            error_message=workflow.error_message,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get workflow status", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/workflow/{workflow_id}/context")
async def get_workflow_context(workflow_id: str):
    """
    Get compact context for a workflow (useful for debugging/resumption).
    """
    try:
        pool = await get_pool()

        from src.services.patent_analysis_workflow import get_patent_workflow_service

        service = await get_patent_workflow_service(pool)
        context = await service.get_context_for_resume(uuid.UUID(workflow_id))

        if not context:
            raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")

        return {"workflow_id": workflow_id, "context": context}

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get workflow context", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/workflows")
async def list_workflows(
    state: Optional[str] = Query(None, description="Filter by state"),
    limit: int = Query(50, ge=1, le=100),
):
    """
    List all workflows, optionally filtered by state.
    """
    try:
        pool = await get_pool()

        from src.services.patent_analysis_workflow import (
            get_patent_workflow_service,
            WorkflowState,
        )

        service = await get_patent_workflow_service(pool)

        state_filter = None
        if state:
            try:
                state_filter = WorkflowState(state)
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid state. Valid values: {[s.value for s in WorkflowState]}",
                )

        workflows = await service.list_workflows(state=state_filter, limit=limit)

        return {
            "count": len(workflows),
            "workflows": [
                {
                    "workflow_id": str(w.id),
                    "patent_number": w.patent_number,
                    "state": w.state.value,
                    "progress": w.progress.to_dict(),
                    "created_at": w.created_at.isoformat(),
                }
                for w in workflows
            ],
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to list workflows", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Phase 2: Report Generation Endpoints
# =============================================================================

@router.post("/phase2/generate-chart", response_model=ChartResponse)
async def generate_claim_chart(request: GenerateChartRequest):
    """
    Generate EoU claim chart for patent-product pair.

    Maps claim elements (E1, E2, E3...) to product evidence:
    1. Load claim elements from database
    2. Search Qdrant for matching product evidence
    3. Apply source priority (TIER1 > TIER2 > TIER3)
    4. Score relevance, flag EXPLICIT vs IMPLICIT evidence
    5. Generate claim chart with citations
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.claim_chart_service import get_claim_chart_service

        service = await get_claim_chart_service(pool, qdrant_manager.client)

        chart = await service.generate_chart(
            patent_number=request.patent_number,
            product_id=uuid.UUID(request.product_id),
            claim_number=request.claim_number,
        )

        return ChartResponse(
            chart_id=str(chart.id),
            patent_number=chart.patent_number,
            claim_number=chart.claim_number,
            product_name=chart.product_name,
            manufacturer=chart.manufacturer,
            overall_score=chart.overall_score,
            element_count=len(chart.elements),
            evidence_count=len(chart.evidence_mappings),
            gaps=chart.gaps,
        )

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("Failed to generate chart", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/chart/{chart_id}")
async def get_chart(chart_id: str):
    """
    Get a claim chart by ID.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.claim_chart_service import get_claim_chart_service

        service = await get_claim_chart_service(pool, qdrant_manager.client)
        chart = await service.get_chart(uuid.UUID(chart_id))

        if not chart:
            raise HTTPException(status_code=404, detail=f"Chart {chart_id} not found")

        return chart.to_dict()

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get chart", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/chart/{chart_id}/gaps")
async def get_chart_gap_analysis(chart_id: str):
    """
    Get gap analysis for a claim chart.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.claim_chart_service import get_claim_chart_service

        service = await get_claim_chart_service(pool, qdrant_manager.client)
        chart = await service.get_chart(uuid.UUID(chart_id))

        if not chart:
            raise HTTPException(status_code=404, detail=f"Chart {chart_id} not found")

        gap_analysis = await service.analyze_gaps(chart.patent_number, chart.product_id)

        return gap_analysis.to_dict()

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get gap analysis", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/charts")
async def list_charts(
    patent_number: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
):
    """
    List claim charts, optionally filtered by patent.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.claim_chart_service import get_claim_chart_service

        service = await get_claim_chart_service(pool, qdrant_manager.client)
        charts = await service.list_charts(patent_number=patent_number, limit=limit)

        return {"count": len(charts), "charts": charts}

    except Exception as e:
        logger.error("Failed to list charts", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Report Generation Endpoints
# =============================================================================

@router.post("/report/generate")
async def generate_report(request: ReportRequest):
    """
    Generate EoU report in specified format.

    Supported formats:
    - markdown: Returns markdown string
    - docx: Returns Word document file
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.report_generator import get_report_generator

        generator = await get_report_generator(pool, qdrant_manager.client)

        if request.format == "docx":
            filepath = await generator.generate_docx(
                patent_number=request.patent_number,
                product_id=uuid.UUID(request.product_id),
                claim_number=request.claim_number,
            )
            return FileResponse(
                path=str(filepath),
                filename=filepath.name,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )

        else:  # markdown
            markdown = await generator.generate_markdown(
                patent_number=request.patent_number,
                product_id=uuid.UUID(request.product_id),
                claim_number=request.claim_number,
            )
            return {"format": "markdown", "content": markdown}

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ImportError as e:
        raise HTTPException(
            status_code=501,
            detail=f"Required library not installed: {e}",
        )
    except Exception as e:
        logger.error("Failed to generate report", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/report/summary/{patent_number}")
async def get_patent_summary(patent_number: str):
    """
    Get executive summary comparing all products analyzed for a patent.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.report_generator import get_report_generator

        generator = await get_report_generator(pool, qdrant_manager.client)
        summary = await generator.generate_summary(patent_number)

        return {"patent_number": patent_number, "summary": summary}

    except Exception as e:
        logger.error("Failed to generate summary", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Combined Full Analysis Endpoint
# =============================================================================

@router.post("/full-analysis")
async def run_full_analysis(
    request: FullAnalysisRequest,
    background_tasks: BackgroundTasks,
):
    """
    Run full patent analysis (Phase 1 + Phase 2).

    This is a convenience endpoint that:
    1. Runs Phase 1 deep research to discover products
    2. Generates claim charts for discovered products
    3. Optionally generates reports

    Returns workflow ID for tracking. Use /workflow/{id}/status to monitor.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.deep_research_supervisor import get_deep_research_supervisor
        from src.services.patent_analysis_workflow import WorkflowState

        supervisor = await get_deep_research_supervisor(pool, qdrant_manager.client)

        # Start Phase 1
        workflow = await supervisor.start_research(request.patent_number)

        # Note: In production, Phase 2 would be triggered after Phase 1 completes
        # via workflow tracker subscription or background task

        return {
            "workflow_id": str(workflow.id),
            "patent_number": request.patent_number,
            "state": workflow.state.value,
            "message": "Full analysis started. Monitor progress via /workflow/{workflow_id}/status",
            "endpoints": {
                "status": f"/api/v1/patent-analysis/workflow/{workflow.id}/status",
                "context": f"/api/v1/patent-analysis/workflow/{workflow.id}/context",
                "charts": f"/api/v1/patent-analysis/charts?patent_number={request.patent_number}",
            },
        }

    except Exception as e:
        logger.error("Failed to start full analysis", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# =============================================================================
# Product Endpoints (from Phase 1 research)
# =============================================================================

@router.get("/products")
async def list_products(
    manufacturer: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
):
    """
    List discovered products.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.product_database_service import get_product_database_service

        service = await get_product_database_service(pool, qdrant_manager.client)

        if manufacturer:
            products = await service.get_products_by_manufacturer(manufacturer)
        else:
            products = await service.get_all_products(limit=limit)

        return {
            "count": len(products),
            "products": [p.to_dict() for p in products],
        }

    except Exception as e:
        logger.error("Failed to list products", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/products/search")
async def search_products(
    query: str = Query(..., min_length=2),
    limit: int = Query(20, ge=1, le=50),
):
    """
    Search products by name, manufacturer, or technology keywords.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.product_database_service import get_product_database_service

        service = await get_product_database_service(pool, qdrant_manager.client)
        matches = await service.search_products(query, limit=limit)

        return {
            "query": query,
            "count": len(matches),
            "products": [
                {
                    "product_id": str(m.product_id),
                    "name": m.name,
                    "manufacturer": m.manufacturer,
                    "relevance_score": m.relevance_score,
                    "matching_specs": m.matching_specs,
                }
                for m in matches
            ],
        }

    except Exception as e:
        logger.error("Failed to search products", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/products/stats")
async def get_product_stats():
    """
    Get product database statistics.
    """
    try:
        pool = await get_pool()
        qdrant_manager = get_qdrant_manager()

        from src.services.product_database_service import get_product_database_service

        service = await get_product_database_service(pool, qdrant_manager.client)

        product_count = await service.get_product_count()
        manufacturer_count = await service.get_manufacturer_count()

        return {
            "total_products": product_count,
            "total_manufacturers": manufacturer_count,
        }

    except Exception as e:
        logger.error("Failed to get product stats", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
