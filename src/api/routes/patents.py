"""
Patent API routes.

Provides endpoints for patent downloading and management.
"""

from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, HTTPException, Query, BackgroundTasks
from pydantic import BaseModel, Field

logger = structlog.get_logger(__name__)
router = APIRouter()


class DownloadPatentRequest(BaseModel):
    """Request to download a patent."""

    patent_number: str = Field(..., min_length=3, max_length=50)
    office: str = Field(default="USPTO", pattern="^(USPTO|EPO|WIPO|JPO|CNIPA)$")
    include_pdf: bool = True
    include_claims: bool = True


class BatchDownloadRequest(BaseModel):
    """Request to download multiple patents."""

    patent_numbers: list[str] = Field(..., min_length=1, max_length=100)
    office: str = Field(default="USPTO")


class PatentSearchRequest(BaseModel):
    """Request to search for patents."""

    query: str = Field(..., min_length=3)
    office: str = Field(default="USPTO")
    max_results: int = Field(default=20, ge=1, le=100)
    download_results: bool = False


class PatentResponse(BaseModel):
    """Response with patent information."""

    patent_number: str
    office: str
    title: str | None
    abstract: str | None
    filing_date: str | None
    publication_date: str | None
    assignees: list[str]
    inventors: list[str]
    cpc_codes: list[str]
    has_pdf: bool
    has_claims: bool


@router.post("/download", response_model=PatentResponse)
async def download_patent(request: DownloadPatentRequest):
    """
    Download a single patent document.

    Uses the patent-downloader library to fetch patent metadata,
    PDF, and claims from the specified patent office.
    """
    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()
        patent_doc = await downloader.download_patent(
            patent_number=request.patent_number,
            office=request.office,
            include_pdf=request.include_pdf,
            include_claims=request.include_claims,
        )

        return PatentResponse(
            patent_number=patent_doc.patent_number,
            office=patent_doc.patent_office,
            title=patent_doc.title,
            abstract=patent_doc.abstract,
            filing_date=patent_doc.filing_date.isoformat() if patent_doc.filing_date else None,
            publication_date=patent_doc.publication_date.isoformat() if patent_doc.publication_date else None,
            assignees=patent_doc.assignees,
            inventors=patent_doc.inventors,
            cpc_codes=patent_doc.cpc_codes,
            has_pdf=patent_doc.pdf_path is not None,
            has_claims=patent_doc.claims_text is not None,
        )

    except Exception as e:
        logger.error("Patent download failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/download-batch")
async def download_patent_batch(
    request: BatchDownloadRequest,
    background_tasks: BackgroundTasks,
):
    """
    Queue batch patent download.

    Downloads are processed asynchronously via Celery.
    """
    try:
        from src.tasks.crawl_tasks import download_patent_batch as batch_task

        # Queue the batch download task
        task = batch_task.delay(request.patent_numbers, request.office)

        return {
            "status": "queued",
            "task_id": task.id,
            "patent_count": len(request.patent_numbers),
            "office": request.office,
            "message": f"Queued {len(request.patent_numbers)} patents for download",
        }

    except Exception as e:
        logger.error("Batch download queue failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search")
async def search_patents(
    request: PatentSearchRequest,
    background_tasks: BackgroundTasks,
):
    """
    Search for patents matching a query.

    Optionally queue downloads for matching patents.
    """
    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()
        results = await downloader.search_patents(
            query=request.query,
            office=request.office,
            max_results=request.max_results,
        )

        response = {
            "query": request.query,
            "office": request.office,
            "result_count": len(results),
            "results": results,
        }

        # Optionally queue downloads
        if request.download_results and results:
            patent_numbers = []
            for r in results:
                if isinstance(r, dict):
                    pn = r.get("patent_number") or r.get("number")
                else:
                    pn = str(r)
                if pn:
                    patent_numbers.append(pn)

            if patent_numbers:
                from src.tasks.crawl_tasks import download_patent_batch

                task = download_patent_batch.delay(patent_numbers, request.office)
                response["download_task_id"] = task.id
                response["download_status"] = "queued"

        return response

    except Exception as e:
        logger.error("Patent search failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{patent_number}")
async def get_patent(
    patent_number: str,
    office: str = Query(default="USPTO"),
):
    """
    Get patent information from cache or download if not available.
    """
    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()

        # Check cache first
        cached = downloader._check_cache(patent_number)
        if cached:
            return PatentResponse(
                patent_number=cached.patent_number,
                office=cached.patent_office,
                title=cached.title,
                abstract=cached.abstract,
                filing_date=cached.filing_date.isoformat() if cached.filing_date else None,
                publication_date=cached.publication_date.isoformat() if cached.publication_date else None,
                assignees=cached.assignees,
                inventors=cached.inventors,
                cpc_codes=cached.cpc_codes,
                has_pdf=cached.pdf_path is not None,
                has_claims=cached.claims_text is not None,
            )

        # Not in cache, download
        patent_doc = await downloader.download_patent(
            patent_number=patent_number,
            office=office,
        )

        return PatentResponse(
            patent_number=patent_doc.patent_number,
            office=patent_doc.patent_office,
            title=patent_doc.title,
            abstract=patent_doc.abstract,
            filing_date=patent_doc.filing_date.isoformat() if patent_doc.filing_date else None,
            publication_date=patent_doc.publication_date.isoformat() if patent_doc.publication_date else None,
            assignees=patent_doc.assignees,
            inventors=patent_doc.inventors,
            cpc_codes=patent_doc.cpc_codes,
            has_pdf=patent_doc.pdf_path is not None,
            has_claims=patent_doc.claims_text is not None,
        )

    except Exception as e:
        logger.error("Get patent failed", patent_number=patent_number, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{patent_number}/claims")
async def get_patent_claims(
    patent_number: str,
    office: str = Query(default="USPTO"),
):
    """
    Get patent claims text.
    """
    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()
        patent_doc = await downloader.download_patent(
            patent_number=patent_number,
            office=office,
            include_claims=True,
        )

        if not patent_doc.claims_text:
            raise HTTPException(
                status_code=404,
                detail=f"Claims not available for patent {patent_number}",
            )

        return {
            "patent_number": patent_number,
            "office": office,
            "claims_text": patent_doc.claims_text,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Get claims failed", patent_number=patent_number, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search-lidar")
async def search_lidar_patents(
    keywords: list[str] = Query(default=["LIDAR", "automotive", "autonomous"]),
    office: str = Query(default="USPTO"),
    max_results: int = Query(default=50, ge=1, le=200),
    auto_download: bool = Query(default=False),
):
    """
    Search for LIDAR automotive patents.

    Specialized search for LIDAR-related patents in the automotive domain.
    """
    try:
        # Build query from keywords
        query = " ".join(keywords)

        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()
        results = await downloader.search_patents(
            query=query,
            office=office,
            max_results=max_results,
        )

        response = {
            "query": query,
            "keywords": keywords,
            "office": office,
            "result_count": len(results),
            "results": results,
        }

        if auto_download and results:
            from src.tasks.crawl_tasks import search_and_download_lidar_patents

            task = search_and_download_lidar_patents.delay(query, office, max_results)
            response["download_task_id"] = task.id
            response["download_status"] = "queued"

        return response

    except Exception as e:
        logger.error("LIDAR patent search failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))
