"""
Celery tasks for web crawling.
"""

import asyncio
from datetime import datetime

import structlog

from src.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)


def run_async(coro):
    """Run async function in sync context."""
    loop = asyncio.get_event_loop()
    return loop.run_until_complete(coro)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=60)
def crawl_url(self, url: str, source_id: str | None = None):
    """
    Crawl a single URL.

    Args:
        url: URL to crawl
        source_id: Optional source ID for categorization
    """
    logger.info("Starting crawl", url=url, source_id=source_id)

    try:
        # In full implementation:
        # 1. Check rate limits
        # 2. Check robots.txt
        # 3. Fetch content
        # 4. Process and store document
        # 5. Queue discovered links

        return {
            "status": "success",
            "url": url,
            "source_id": source_id,
            "crawled_at": datetime.utcnow().isoformat(),
        }

    except Exception as e:
        logger.error("Crawl failed", url=url, error=str(e))
        raise self.retry(exc=e)


@celery_app.task(bind=True)
def crawl_source_category(self, category: str):
    """
    Crawl all sources in a category.

    Categories: manufacturers, patents, news, academic
    """
    logger.info("Starting category crawl", category=category)

    # In full implementation:
    # 1. Get all active sources for category
    # 2. Queue crawl_url tasks for each
    # 3. Track progress

    return {
        "status": "started",
        "category": category,
        "started_at": datetime.utcnow().isoformat(),
    }


@celery_app.task(bind=True, max_retries=2)
def crawl_academic(self, paper_id: str, source: str = "arxiv"):
    """
    Crawl an academic paper.

    Args:
        paper_id: Paper ID (arXiv ID, DOI, etc.)
        source: Source (arxiv, semanticscholar)
    """
    logger.info("Crawling academic paper", paper_id=paper_id, source=source)

    try:
        # In full implementation:
        # 1. Fetch paper metadata from API
        # 2. Download PDF if available
        # 3. Extract text and metadata
        # 4. Store document

        return {
            "status": "success",
            "paper_id": paper_id,
            "source": source,
        }

    except Exception as e:
        logger.error("Academic crawl failed", paper_id=paper_id, error=str(e))
        raise self.retry(exc=e)


@celery_app.task(bind=True, max_retries=2)
def crawl_patent(self, patent_number: str, office: str = "USPTO"):
    """
    Download and process a patent document using patent-downloader.

    Args:
        patent_number: Patent number (e.g., "US10123456", "EP1234567")
        office: Patent office (USPTO, EPO, WIPO)
    """
    logger.info("Downloading patent", patent_number=patent_number, office=office)

    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        # Download patent using patent-downloader library
        downloader = get_patent_downloader()
        patent_doc = run_async(
            downloader.download_patent(
                patent_number=patent_number,
                office=office,
                include_pdf=True,
                include_claims=True,
            )
        )

        # Queue processing tasks
        if patent_doc.pdf_path:
            # Queue PDF processing
            from src.tasks.process_tasks import process_document
            process_document.delay(str(patent_doc.pdf_path))

        # Queue claim parsing
        if patent_doc.claims_text:
            from src.tasks.process_tasks import parse_patent_claims_task
            parse_patent_claims_task.delay(patent_number)

        return {
            "status": "success",
            "patent_number": patent_number,
            "office": office,
            "title": patent_doc.title,
            "has_pdf": patent_doc.pdf_path is not None,
            "has_claims": patent_doc.claims_text is not None,
            "assignees": patent_doc.assignees,
            "cpc_codes": patent_doc.cpc_codes,
        }

    except Exception as e:
        logger.error("Patent download failed", patent_number=patent_number, error=str(e))
        raise self.retry(exc=e)


@celery_app.task(bind=True, max_retries=2)
def download_patent_batch(self, patent_numbers: list[str], office: str = "USPTO"):
    """
    Download multiple patents in batch.

    Args:
        patent_numbers: List of patent numbers
        office: Patent office
    """
    logger.info("Downloading patent batch", count=len(patent_numbers), office=office)

    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()
        results = run_async(
            downloader.download_batch(
                patent_numbers=patent_numbers,
                office=office,
                max_concurrent=5,
            )
        )

        # Queue processing for each successful download
        for patent_doc in results:
            if patent_doc.claims_text:
                from src.tasks.process_tasks import parse_patent_claims_task
                parse_patent_claims_task.delay(patent_doc.patent_number)

        return {
            "status": "success",
            "requested": len(patent_numbers),
            "downloaded": len(results),
            "patents": [p.patent_number for p in results],
        }

    except Exception as e:
        logger.error("Batch patent download failed", error=str(e))
        raise self.retry(exc=e)


@celery_app.task
def search_and_download_lidar_patents(
    query: str = "LIDAR automotive",
    office: str = "USPTO",
    max_results: int = 50,
):
    """
    Search for LIDAR-related patents and download them.

    Args:
        query: Search query
        office: Patent office
        max_results: Maximum patents to download
    """
    logger.info("Searching for LIDAR patents", query=query, office=office)

    try:
        from src.ingestion.patent_downloader import get_patent_downloader

        downloader = get_patent_downloader()

        # Search for patents
        search_results = run_async(
            downloader.search_patents(
                query=query,
                office=office,
                max_results=max_results,
            )
        )

        if not search_results:
            return {"status": "no_results", "query": query}

        # Extract patent numbers
        patent_numbers = []
        for result in search_results:
            if isinstance(result, dict):
                pn = result.get("patent_number") or result.get("number") or result.get("id")
            else:
                pn = str(result)
            if pn:
                patent_numbers.append(pn)

        # Queue batch download
        if patent_numbers:
            download_patent_batch.delay(patent_numbers, office)

        return {
            "status": "queued",
            "query": query,
            "patents_found": len(patent_numbers),
            "patent_numbers": patent_numbers[:10],  # Return first 10 for visibility
        }

    except Exception as e:
        logger.error("LIDAR patent search failed", error=str(e))
        return {"status": "error", "error": str(e)}


@celery_app.task
def discover_new_urls(source_id: str, base_url: str):
    """
    Discover new URLs from a source page.

    Args:
        source_id: Source ID
        base_url: Base URL to crawl for links
    """
    logger.info("Discovering URLs", source_id=source_id, base_url=base_url)

    # In full implementation:
    # 1. Fetch page
    # 2. Extract links
    # 3. Filter to relevant links
    # 4. Add new URLs to frontier

    return {
        "status": "success",
        "source_id": source_id,
        "urls_found": 0,
    }
