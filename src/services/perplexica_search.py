"""
Perplexica Search Service

Implements web search using Perplexica (self-hosted AI search engine).
Perplexica provides structured search results with AI-generated answers.

Key features:
- Self-hosted solution (no API key needed)
- Multiple focus modes (web, academic, YouTube, Reddit, etc.)
- Streaming support for real-time results
- Source citations with URLs
"""

import os
import json
import asyncio
from typing import Optional
from dataclasses import dataclass, field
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
    score: float = 0.5  # Perplexica doesn't provide scores, use default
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
    answer: Optional[str] = None  # Perplexica's AI-generated answer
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


class PerplexicaSearchService:
    """
    Web search service using Perplexica API.

    Optimized for patent research and product discovery:
    - Uses web search focus mode for technical queries
    - Provides AI-generated answers with source citations
    - Self-hosted for privacy and control
    """

    # Focus modes available in Perplexica
    FOCUS_MODES = {
        "web": "webSearch",
        "academic": "academicSearch",
        "writing": "writingAssistant",
        "wolfram": "wolframAlphaSearch",
        "youtube": "youtubeSearch",
        "reddit": "redditSearch",
    }

    def __init__(self, base_url: Optional[str] = None):
        """Initialize Perplexica client."""
        self.base_url = base_url or os.getenv("PERPLEXICA_URL", "http://localhost:3000")
        self.base_url = self.base_url.rstrip("/")
        self.timeout = httpx.Timeout(60.0, connect=10.0)
        logger.info("Perplexica search service initialized", base_url=self.base_url)

    async def _get_providers(self) -> dict:
        """Get available providers and models."""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self.base_url}/api/providers")
            response.raise_for_status()
            return response.json()

    async def search(
        self,
        query: str,
        focus_mode: str = "web",
        optimization_mode: str = "balanced",
        max_results: int = 10,
        include_answer: bool = True,
        stream: bool = False,
    ) -> SearchResponse:
        """
        Execute a web search.

        Args:
            query: Search query
            focus_mode: "web", "academic", "writing", "wolfram", "youtube", "reddit"
            optimization_mode: "speed" or "balanced"
            max_results: Maximum results to return (for filtering)
            include_answer: Include AI-generated answer
            stream: Use streaming (not implemented yet)

        Returns:
            SearchResponse with results
        """
        start_time = datetime.now()

        # Map focus mode
        perplexica_mode = self.FOCUS_MODES.get(focus_mode, "webSearch")

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                payload = {
                    "query": query,
                    "focusMode": perplexica_mode,
                    "optimizationMode": optimization_mode,
                    "stream": False,  # Non-streaming for simplicity
                }

                response = await client.post(
                    f"{self.base_url}/api/search",
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()

            elapsed = (datetime.now() - start_time).total_seconds()

            # Parse results
            results = []
            sources = data.get("sources", [])

            for i, source in enumerate(sources[:max_results]):
                # Extract domain from URL
                url = source.get("url", "")
                domain = url.split("/")[2] if url.startswith("http") else ""

                results.append(SearchResult(
                    title=source.get("title", f"Result {i+1}"),
                    url=url,
                    content=source.get("pageContent", source.get("content", "")),
                    score=0.5,  # Perplexica doesn't provide scores
                    domain=domain,
                ))

            logger.info(
                "Perplexica search completed",
                query=query[:50],
                results_count=len(results),
                response_time=elapsed,
            )

            return SearchResponse(
                query=query,
                results=results,
                answer=data.get("message") if include_answer else None,
                response_time=elapsed,
                total_results=len(results),
            )

        except httpx.ConnectError as e:
            logger.warning("Perplexica connection failed, falling back to DuckDuckGo", error=str(e))
            return await self._fallback_search(query, max_results)
        except Exception as e:
            logger.warning("Perplexica search failed, falling back to DuckDuckGo", query=query, error=str(e))
            return await self._fallback_search(query, max_results)

    async def _fallback_search(self, query: str, max_results: int = 10) -> SearchResponse:
        """Fallback to DuckDuckGo when Perplexica fails."""
        try:
            from src.services.duckduckgo_search import get_duckduckgo_search
            ddg = get_duckduckgo_search()
            return await ddg.search(query=query, max_results=max_results)
        except Exception as e:
            logger.error("Fallback search also failed", error=str(e))
            return SearchResponse(
                query=query,
                results=[],
                answer=None,
                response_time=0.0,
                total_results=0,
            )

    async def search_lidar_products(
        self,
        patent_title: str,
        patent_abstract: str,
        technology_keywords: list[str],
    ) -> SearchResponse:
        """
        Search for LIDAR products that may practice a patent.

        Args:
            patent_title: Title of the patent
            patent_abstract: Abstract text
            technology_keywords: Key technical terms

        Returns:
            SearchResponse with product-focused results
        """
        keywords = " ".join(technology_keywords[:5])
        query = f"LIDAR sensor product specifications {keywords}"

        return await self.search(
            query=query,
            focus_mode="web",
            optimization_mode="balanced",
            max_results=15,
            include_answer=True,
        )

    async def search_technical_documentation(
        self,
        product_name: str,
        manufacturer: str,
        spec_keywords: list[str],
    ) -> SearchResponse:
        """
        Search for technical documentation about a specific product.

        Args:
            product_name: Name of the product
            manufacturer: Manufacturer name
            spec_keywords: Technical specification keywords

        Returns:
            SearchResponse with documentation results
        """
        specs = " ".join(spec_keywords[:3])
        query = f"{manufacturer} {product_name} datasheet specifications {specs}"

        return await self.search(
            query=query,
            focus_mode="web",
            optimization_mode="balanced",
            max_results=10,
            include_answer=False,
        )

    async def search_company_products(
        self,
        company_name: str,
    ) -> SearchResponse:
        """
        Search for all LIDAR products from a specific company.

        Args:
            company_name: Name of the company

        Returns:
            SearchResponse with company product results
        """
        query = f"{company_name} LIDAR products portfolio automotive autonomous"

        return await self.search(
            query=query,
            focus_mode="web",
            optimization_mode="balanced",
            max_results=10,
            include_answer=True,
        )

    async def search_patent_citations(
        self,
        patent_number: str,
    ) -> SearchResponse:
        """
        Search for citations and references to a patent.

        Args:
            patent_number: Patent number (e.g., US11199850B2)

        Returns:
            SearchResponse with citation results
        """
        query = f"{patent_number} patent LIDAR citations references"

        return await self.search(
            query=query,
            focus_mode="web",
            optimization_mode="speed",
            max_results=10,
            include_answer=False,
        )

    async def search_academic(
        self,
        query: str,
        max_results: int = 10,
    ) -> SearchResponse:
        """
        Search academic papers (uses academicSearch focus mode).

        Args:
            query: Search query
            max_results: Maximum results

        Returns:
            SearchResponse with academic results
        """
        return await self.search(
            query=query,
            focus_mode="academic",
            optimization_mode="balanced",
            max_results=max_results,
            include_answer=True,
        )

    async def batch_search(
        self,
        queries: list[str],
        focus_mode: str = "web",
        max_results_per_query: int = 5,
    ) -> list[SearchResponse]:
        """
        Execute multiple searches in sequence.

        Args:
            queries: List of search queries
            focus_mode: Focus mode for all queries
            max_results_per_query: Max results per query

        Returns:
            List of SearchResponse objects
        """
        results = []
        for query in queries:
            response = await self.search(
                query=query,
                focus_mode=focus_mode,
                optimization_mode="speed",
                max_results=max_results_per_query,
                include_answer=False,
            )
            results.append(response)

        return results

    async def health_check(self) -> bool:
        """Check if Perplexica is accessible."""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as client:
                response = await client.get(f"{self.base_url}/api/providers")
                return response.status_code == 200
        except Exception:
            return False


# Singleton instance
_perplexica_service: Optional[PerplexicaSearchService] = None


def get_perplexica_search() -> PerplexicaSearchService:
    """Get or create the Perplexica search service instance."""
    global _perplexica_service
    if _perplexica_service is None:
        _perplexica_service = PerplexicaSearchService()
    return _perplexica_service


async def check_perplexica_ready() -> bool:
    """Check if Perplexica is ready to use."""
    service = get_perplexica_search()
    return await service.health_check()
