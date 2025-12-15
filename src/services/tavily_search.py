"""
Tavily Search Service

Implements web search using Tavily API for the deep research workflow.
Tavily is optimized for AI agents with structured search results.

Key features:
- Structured JSON responses with content extraction
- Domain filtering for reliable sources
- Search depth control (basic/advanced)
- Include/exclude domains for EoU research
"""

import os
import json
from typing import Optional
from dataclasses import dataclass, field
from datetime import datetime

import structlog
from tavily import TavilyClient

logger = structlog.get_logger(__name__)


@dataclass
class SearchResult:
    """Individual search result."""
    title: str
    url: str
    content: str
    score: float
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
    answer: Optional[str] = None  # Tavily's AI-generated answer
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


class TavilySearchService:
    """
    Web search service using Tavily API.

    Optimized for patent research and product discovery:
    - Prioritizes technical documentation
    - Filters for reliable manufacturer sources
    - Extracts structured content for evidence
    """

    # Domain categories for EoU research (source priority tiers)
    TIER_1_DOMAINS = [
        # Manufacturer official sites
        "velodynelidar.com", "ouster.com", "luminartech.com",
        "innoviz.tech", "aeye.ai", "hesaitech.com", "robosense.ai",
        "valeo.com", "continental-automotive.com", "bosch.com",
        "denso.com", "aptiv.com", "mobileye.com",
        # OEM sites
        "tesla.com", "waymo.com", "cruise.com", "aurora.tech",
        "bmw.com", "mercedes-benz.com", "audi.com", "volkswagen.com",
        "toyota.com", "honda.com", "ford.com", "gm.com",
    ]

    TIER_2_DOMAINS = [
        # Technical publications
        "ieee.org", "sae.org", "spie.org",
        # Industry news
        "electrek.co", "techcrunch.com", "theverge.com",
        "automotive-iq.com", "autonomousvehicleinternational.com",
        # Data sources
        "crunchbase.com", "pitchbook.com",
    ]

    EXCLUDED_DOMAINS = [
        # Avoid unreliable sources
        "wikipedia.org",  # Not primary source
        "reddit.com",     # User-generated
        "quora.com",      # User-generated
        "pinterest.com",  # Not technical
    ]

    def __init__(self, api_key: Optional[str] = None):
        """Initialize Tavily client."""
        self.api_key = api_key or os.getenv("TAVILY_API_KEY")
        if not self.api_key:
            raise ValueError("TAVILY_API_KEY not found in environment")

        self.client = TavilyClient(api_key=self.api_key)
        logger.info("Tavily search service initialized")

    async def search(
        self,
        query: str,
        search_depth: str = "advanced",
        max_results: int = 10,
        include_answer: bool = True,
        include_domains: Optional[list[str]] = None,
        exclude_domains: Optional[list[str]] = None,
    ) -> SearchResponse:
        """
        Execute a web search.

        Args:
            query: Search query
            search_depth: "basic" or "advanced" (more thorough)
            max_results: Maximum results to return
            include_answer: Include Tavily's AI-generated answer
            include_domains: Only search these domains
            exclude_domains: Exclude these domains

        Returns:
            SearchResponse with results
        """
        start_time = datetime.now()

        # Use default exclusions if not specified
        if exclude_domains is None:
            exclude_domains = self.EXCLUDED_DOMAINS

        try:
            response = self.client.search(
                query=query,
                search_depth=search_depth,
                max_results=max_results,
                include_answer=include_answer,
                include_domains=include_domains or [],
                exclude_domains=exclude_domains,
            )

            elapsed = (datetime.now() - start_time).total_seconds()

            results = []
            for r in response.get("results", []):
                # Extract domain from URL
                url = r.get("url", "")
                domain = url.split("/")[2] if url.startswith("http") else ""

                results.append(SearchResult(
                    title=r.get("title", ""),
                    url=url,
                    content=r.get("content", ""),
                    score=r.get("score", 0.0),
                    published_date=r.get("published_date"),
                    domain=domain,
                ))

            logger.info(
                "Tavily search completed",
                query=query[:50],
                results_count=len(results),
                response_time=elapsed,
            )

            return SearchResponse(
                query=query,
                results=results,
                answer=response.get("answer") if include_answer else None,
                response_time=elapsed,
                total_results=len(results),
            )

        except Exception as e:
            logger.error("Tavily search failed", query=query, error=str(e))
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

        Constructs optimized queries for finding:
        - Products with similar technical specifications
        - Manufacturer product pages
        - Technical datasheets

        Args:
            patent_title: Title of the patent
            patent_abstract: Abstract text
            technology_keywords: Key technical terms

        Returns:
            SearchResponse with product-focused results
        """
        # Build search query
        keywords = " ".join(technology_keywords[:5])
        query = f"LIDAR sensor product specifications {keywords}"

        # Search with manufacturer domain priority
        return await self.search(
            query=query,
            search_depth="advanced",
            max_results=15,
            include_answer=True,
            include_domains=self.TIER_1_DOMAINS + self.TIER_2_DOMAINS,
        )

    async def search_technical_documentation(
        self,
        product_name: str,
        manufacturer: str,
        spec_keywords: list[str],
    ) -> SearchResponse:
        """
        Search for technical documentation about a specific product.

        Optimized for finding:
        - Product datasheets
        - User manuals
        - Technical specifications
        - Integration guides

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
            search_depth="advanced",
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
            search_depth="advanced",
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
            search_depth="basic",
            max_results=10,
            include_answer=False,
        )

    async def batch_search(
        self,
        queries: list[str],
        search_depth: str = "basic",
        max_results_per_query: int = 5,
    ) -> list[SearchResponse]:
        """
        Execute multiple searches in sequence.

        Args:
            queries: List of search queries
            search_depth: Search depth for all queries
            max_results_per_query: Max results per query

        Returns:
            List of SearchResponse objects
        """
        results = []
        for query in queries:
            response = await self.search(
                query=query,
                search_depth=search_depth,
                max_results=max_results_per_query,
                include_answer=False,
            )
            results.append(response)

        return results


# Singleton instance
_tavily_service: Optional[TavilySearchService] = None


def get_tavily_search() -> TavilySearchService:
    """Get or create the Tavily search service instance."""
    global _tavily_service
    if _tavily_service is None:
        _tavily_service = TavilySearchService()
    return _tavily_service
