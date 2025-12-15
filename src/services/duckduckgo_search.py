"""
DuckDuckGo Search Service

Simple web search using DuckDuckGo - no API key required.
Falls back gracefully when Perplexica is unavailable.
"""

import asyncio
from typing import Optional
from dataclasses import dataclass
from datetime import datetime

import httpx
import structlog

logger = structlog.get_logger(__name__)


@dataclass
class SearchResult:
    """Individual search result."""
    title: str
    url: str
    content: str
    score: float = 0.5
    published_date: Optional[str] = None
    domain: str = ""

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "url": self.url,
            "content": self.content,
            "score": self.score,
            "published_date": self.published_date,
            "domain": self.domain,
        }


@dataclass
class SearchResponse:
    """Complete search response."""
    query: str
    results: list[SearchResult]
    answer: Optional[str] = None
    response_time: float = 0.0
    total_results: int = 0

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "results": [r.to_dict() for r in self.results],
            "answer": self.answer,
            "response_time": self.response_time,
            "total_results": self.total_results,
        }


class DuckDuckGoSearchService:
    """
    Web search service using DuckDuckGo.

    No API key required. Uses DuckDuckGo's HTML interface.
    Includes rate limiting to avoid being blocked.
    """

    # Rate limiting configuration
    MIN_DELAY_BETWEEN_SEARCHES = 2.0  # Minimum seconds between searches
    MAX_DELAY_BETWEEN_SEARCHES = 5.0  # Maximum delay (for backoff)

    def __init__(self):
        """Initialize DuckDuckGo client."""
        self.timeout = httpx.Timeout(30.0, connect=10.0)
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        self._last_search_time: Optional[datetime] = None
        self._consecutive_errors = 0
        self._lock = asyncio.Lock()
        logger.info("DuckDuckGo search service initialized with rate limiting")

    async def _apply_rate_limit(self) -> None:
        """Apply rate limiting with exponential backoff."""
        async with self._lock:
            now = datetime.now()

            # Reset error count after 60 seconds of no errors
            if self._last_search_time:
                time_since_last = (now - self._last_search_time).total_seconds()
                if time_since_last > 60:
                    self._consecutive_errors = 0

            # Calculate delay with exponential backoff
            base_delay = self.MIN_DELAY_BETWEEN_SEARCHES
            if self._consecutive_errors > 0:
                # Exponential backoff: 2^errors seconds, capped at MAX_DELAY
                backoff = min(2 ** self._consecutive_errors, self.MAX_DELAY_BETWEEN_SEARCHES)
                base_delay = max(base_delay, backoff)
                logger.debug(
                    "Rate limit backoff applied",
                    consecutive_errors=self._consecutive_errors,
                    delay=base_delay,
                )

            # Wait if needed
            if self._last_search_time:
                elapsed = (now - self._last_search_time).total_seconds()
                if elapsed < base_delay:
                    wait_time = base_delay - elapsed
                    logger.debug("Rate limiting: waiting", seconds=wait_time)
                    await asyncio.sleep(wait_time)

            self._last_search_time = datetime.now()

    async def search(
        self,
        query: str,
        max_results: int = 10,
        **kwargs,  # Accept but ignore Perplexica-specific params
    ) -> SearchResponse:
        """
        Execute a web search using DuckDuckGo.

        Args:
            query: Search query
            max_results: Maximum results to return

        Returns:
            SearchResponse with results
        """
        # Apply rate limiting before search
        await self._apply_rate_limit()

        start_time = datetime.now()

        try:
            # Use duckduckgo-search library if available
            try:
                from duckduckgo_search import DDGS

                results = []
                with DDGS() as ddgs:
                    for r in ddgs.text(query, max_results=max_results):
                        url = r.get("href", r.get("link", ""))
                        domain = url.split("/")[2] if url.startswith("http") else ""

                        results.append(SearchResult(
                            title=r.get("title", ""),
                            url=url,
                            content=r.get("body", r.get("snippet", "")),
                            score=0.5,
                            domain=domain,
                        ))

                elapsed = (datetime.now() - start_time).total_seconds()

                # Reset error count on success
                self._consecutive_errors = 0

                logger.info(
                    "DuckDuckGo search completed",
                    query=query[:50],
                    results_count=len(results),
                    response_time=elapsed,
                )

                return SearchResponse(
                    query=query,
                    results=results,
                    answer=None,
                    response_time=elapsed,
                    total_results=len(results),
                )

            except ImportError:
                # Fallback to HTTP scraping
                return await self._search_http(query, max_results)

        except Exception as e:
            # Increment error count for exponential backoff
            self._consecutive_errors += 1
            logger.error(
                "DuckDuckGo search failed",
                query=query,
                error=str(e),
                consecutive_errors=self._consecutive_errors,
            )
            return SearchResponse(
                query=query,
                results=[],
                answer=None,
                response_time=0.0,
                total_results=0,
            )

    async def _search_http(
        self,
        query: str,
        max_results: int = 10,
    ) -> SearchResponse:
        """Fallback HTTP-based search."""
        import re
        from html import unescape

        start_time = datetime.now()
        results = []

        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
                # Use DuckDuckGo HTML search
                response = await client.get(
                    "https://html.duckduckgo.com/html/",
                    params={"q": query},
                    headers=self.headers,
                )
                response.raise_for_status()
                html = response.text

                # Parse results from HTML
                result_pattern = r'<a rel="nofollow" class="result__a" href="([^"]+)"[^>]*>([^<]+)</a>'
                snippet_pattern = r'<a class="result__snippet"[^>]*>([^<]+(?:<[^>]+>[^<]+)*)</a>'

                urls = re.findall(result_pattern, html)
                snippets = re.findall(snippet_pattern, html)

                for i, (url, title) in enumerate(urls[:max_results]):
                    snippet = snippets[i] if i < len(snippets) else ""
                    # Clean HTML from snippet
                    snippet = re.sub(r'<[^>]+>', '', snippet)
                    snippet = unescape(snippet)

                    domain = url.split("/")[2] if url.startswith("http") else ""

                    results.append(SearchResult(
                        title=unescape(title),
                        url=url,
                        content=snippet,
                        score=0.5,
                        domain=domain,
                    ))

        except Exception as e:
            logger.error("DuckDuckGo HTTP search failed", error=str(e))

        elapsed = (datetime.now() - start_time).total_seconds()

        return SearchResponse(
            query=query,
            results=results,
            answer=None,
            response_time=elapsed,
            total_results=len(results),
        )

    async def search_lidar_products(
        self,
        patent_title: str,
        patent_abstract: str,
        technology_keywords: list[str],
    ) -> SearchResponse:
        """Search for LIDAR products."""
        keywords = " ".join(technology_keywords[:5])
        query = f"LIDAR sensor product specifications {keywords}"
        return await self.search(query=query, max_results=15)

    async def search_technical_documentation(
        self,
        product_name: str,
        manufacturer: str,
        spec_keywords: list[str],
    ) -> SearchResponse:
        """Search for technical documentation."""
        specs = " ".join(spec_keywords[:3])
        query = f"{manufacturer} {product_name} datasheet specifications {specs}"
        return await self.search(query=query, max_results=10)

    async def search_company_products(
        self,
        company_name: str,
    ) -> SearchResponse:
        """Search for company LIDAR products."""
        query = f"{company_name} LIDAR products portfolio automotive"
        return await self.search(query=query, max_results=10)

    async def health_check(self) -> bool:
        """Check if DuckDuckGo is accessible."""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as client:
                response = await client.get(
                    "https://html.duckduckgo.com/html/",
                    params={"q": "test"},
                    headers=self.headers,
                )
                return response.status_code == 200
        except Exception:
            return False


# Singleton instance
_ddg_service: Optional[DuckDuckGoSearchService] = None


def get_duckduckgo_search() -> DuckDuckGoSearchService:
    """Get or create the DuckDuckGo search service instance."""
    global _ddg_service
    if _ddg_service is None:
        _ddg_service = DuckDuckGoSearchService()
    return _ddg_service
