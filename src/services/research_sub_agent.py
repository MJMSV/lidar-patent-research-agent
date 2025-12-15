"""
Research Sub-Agent Service

Parallel research workers for deep research tasks.
Each agent has a clean context window and returns COMPRESSED summaries only.

Implements patterns from:
- Open Deep Research: compress_research node
- Anthropic Multi-Agent: parallel tool calling (3+ simultaneous)
- LangChain DeepAgents: artifact storage integration

Context Engineering Principle: Sub-agents return only compressed summaries
(1-2k tokens max), NOT full tool outputs. Full results stored as artifacts.
"""

import uuid
import asyncio
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field
from enum import Enum

import asyncpg
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

from src.services.document_processor import (
    DocumentProcessor,
    SourceType,
    HTMLResult,
    PDFResult,
)
from src.services.reference_tracker import ReferenceTracker, DocumentReference
from src.services.llm_client import get_llm_client
from src.services.duckduckgo_search import get_duckduckgo_search, DuckDuckGoSearchService


class ResearchTaskType(str, Enum):
    """Types of research tasks for sub-agents."""
    DB_SEARCH = "DB_SEARCH"
    WEB_SEARCH = "WEB_SEARCH"
    DOCUMENT_EXTRACTION = "DOCUMENT_EXTRACTION"
    PRODUCT_DISCOVERY = "PRODUCT_DISCOVERY"
    # Enhanced task types for advanced research
    WEBSITE_EXTRACTION = "WEBSITE_EXTRACTION"  # Extract structured content from websites
    PDF_EXTRACTION = "PDF_EXTRACTION"  # Extract content from PDF datasheets/patents
    REGULATORY_SEARCH = "REGULATORY_SEARCH"  # Search for regulatory standards
    OEM_VEHICLE_SEARCH = "OEM_VEHICLE_SEARCH"  # Search for OEM vehicles with LiDAR


@dataclass
class ProductMatch:
    """Match from database search."""
    product_name: str
    manufacturer: str
    relevance_score: float
    evidence_text: str
    source_url: Optional[str] = None
    source_type: Optional[str] = None


@dataclass
class WebResult:
    """Result from web search."""
    title: str
    url: str
    snippet: str
    source_type: str
    relevance_score: float


@dataclass
class CompressedResult:
    """
    Compressed summary from sub-agent.

    Context Engineering: Sub-agents return compressed summaries
    of 1,000-2,000 tokens max, NOT full tool outputs.
    """
    agent_type: str
    summary: str  # 1-2k tokens max
    products_found: list[dict] = field(default_factory=list)
    sources_crawled: int = 0
    key_findings: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.utcnow().isoformat()

    def to_dict(self) -> dict:
        return {
            "agent_type": self.agent_type,
            "summary": self.summary,
            "products_found": self.products_found,
            "sources_crawled": self.sources_crawled,
            "key_findings": self.key_findings,
            "gaps": self.gaps,
            "timestamp": self.timestamp,
        }


@dataclass
class ResearchTask:
    """Task definition for sub-agent."""
    task_type: ResearchTaskType
    query: str
    context: dict = field(default_factory=dict)
    max_results: int = 10
    urls_to_crawl: list[str] = field(default_factory=list)


class ResearchSubAgent:
    """
    Parallel research worker for specific tasks.

    Implements context engineering patterns:
    - Clean context window for each task
    - Returns COMPRESSED summaries only (compress_research node)
    - Full outputs stored as artifacts (bypass supervisor context)
    - Parallel tool calling (3+ simultaneous) for efficiency

    Open Deep Research pattern:
    "When the result of the think_tool indicates that the research has
    sufficient information, the research node calls the research_complete
    tool and goes to the compress_research node."
    """

    # Source type priority for EoU methodology
    SOURCE_PRIORITY = {
        SourceType.OFFICIAL_SITE.value: 1,
        SourceType.TECHNICAL_DOC.value: 2,
        SourceType.REGULATORY.value: 3,
        SourceType.PATENT.value: 4,
        SourceType.PDF.value: 5,
        SourceType.NEWS.value: 6,
        SourceType.IMAGE.value: 7,
        SourceType.OTHER.value: 8,
    }

    # Maximum summary length (tokens)
    MAX_SUMMARY_TOKENS = 2000

    # Anthropic pattern: Parallel tool calling (3+ simultaneous)
    MAX_PARALLEL_TOOLS = 5

    def __init__(
        self,
        pool: asyncpg.Pool,
        qdrant: AsyncQdrantClient,
        doc_processor: DocumentProcessor,
        ref_tracker: ReferenceTracker,
        workflow_id: Optional[uuid.UUID] = None,
    ):
        self.pool = pool
        self.qdrant = qdrant
        self.doc_processor = doc_processor
        self.ref_tracker = ref_tracker
        self.llm_client = None  # Lazy load
        self.workflow_id = workflow_id
        self._artifact_storage = None  # Lazy load
        self._search_service: Optional[DuckDuckGoSearchService] = None  # Lazy load

    async def execute(self, task: ResearchTask) -> CompressedResult:
        """
        Execute a research task and return compressed summary.

        Args:
            task: ResearchTask to execute

        Returns:
            CompressedResult with summary (1-2k tokens max)
        """
        if task.task_type == ResearchTaskType.DB_SEARCH:
            return await self._search_database(task)
        elif task.task_type == ResearchTaskType.WEB_SEARCH:
            return await self._search_web(task)
        elif task.task_type == ResearchTaskType.DOCUMENT_EXTRACTION:
            return await self._extract_documents(task)
        elif task.task_type == ResearchTaskType.PRODUCT_DISCOVERY:
            return await self._discover_products(task)
        # Enhanced task types for advanced research
        elif task.task_type == ResearchTaskType.WEBSITE_EXTRACTION:
            return await self._extract_website_content(task)
        elif task.task_type == ResearchTaskType.PDF_EXTRACTION:
            return await self._extract_pdf_documents(task)
        elif task.task_type == ResearchTaskType.REGULATORY_SEARCH:
            return await self._search_regulatory_standards(task)
        elif task.task_type == ResearchTaskType.OEM_VEHICLE_SEARCH:
            return await self._search_oem_vehicles(task)
        else:
            return CompressedResult(
                agent_type=task.task_type.value,
                summary=f"Unknown task type: {task.task_type}",
            )

    async def _search_database(self, task: ResearchTask) -> CompressedResult:
        """
        Search existing products and chunks in database and Qdrant.

        Returns compressed summary of findings.
        """
        products_found = []
        key_findings = []

        # Search PostgreSQL for existing products with correct schema
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT lp.product_name, ac.company_name as manufacturer,
                       lp.specifications, lp.lidar_type
                FROM lidar_products lp
                LEFT JOIN automotive_companies ac ON lp.manufacturer_id = ac.id
                WHERE lp.product_name ILIKE $1
                   OR lp.specifications::text ILIKE $1
                   OR lp.lidar_type ILIKE $1
                LIMIT $2
                """,
                f"%{task.query}%",
                task.max_results,
            )

            for row in rows:
                manufacturer = row.get("manufacturer") or "Unknown"
                products_found.append({
                    "name": row["product_name"],
                    "manufacturer": manufacturer,
                    "relevance": 0.8,  # Database match
                })
                key_findings.append(
                    f"Found {row['product_name']} by {manufacturer} in database"
                )

        # Search Qdrant for semantic matches
        try:
            from src.services.embedding_service import get_embedding_service
            embedding_service = get_embedding_service()
            query_embedding = await embedding_service.embed_text(task.query)

            search_results = await self.qdrant.search(
                collection_name="lidar_chunks",
                query_vector=query_embedding,
                limit=task.max_results,
            )

            for result in search_results:
                key_findings.append(
                    f"Semantic match (score {result.score:.2f}): {result.payload.get('text', '')[:100]}..."
                )
        except Exception as e:
            key_findings.append(f"Qdrant search failed: {str(e)}")

        # Generate compressed summary
        summary = self._compress_findings(
            agent_type="DB_SEARCH",
            products=products_found,
            findings=key_findings,
            query=task.query,
        )

        return CompressedResult(
            agent_type="DB_SEARCH",
            summary=summary,
            products_found=products_found,
            sources_crawled=0,
            key_findings=key_findings[:10],
        )

    def _get_search_service(self) -> DuckDuckGoSearchService:
        """Get DuckDuckGo search service (lazy initialization)."""
        if self._search_service is None:
            self._search_service = get_duckduckgo_search()
        return self._search_service

    async def _search_web(self, task: ResearchTask) -> CompressedResult:
        """
        Search web for LIDAR products related to query using DuckDuckGo.

        Returns compressed summary with URLs to crawl.
        """
        web_results = []
        products_found = []
        key_findings = []
        gaps = []

        try:
            search_service = self._get_search_service()

            # Execute multiple search queries
            search_queries = [
                f"LIDAR {task.query} product specifications automotive",
                f"{task.query} LIDAR sensor datasheet manufacturer",
            ]

            # Run searches
            for query in search_queries:
                response = await search_service.search(
                    query=query,
                    max_results=task.max_results,
                )

                # Process results
                for result in response.results:
                    source_type = self.doc_processor.classify_source(result.url, result.content)
                    web_results.append({
                        "title": result.title,
                        "url": result.url,
                        "content": result.content[:500],
                        "source_type": source_type.value,
                        "relevance": result.score,
                        "domain": result.domain,
                    })

                    # Try to extract product info from content
                    if any(kw in result.content.lower() for kw in ["lidar", "sensor", "range", "fov"]):
                        key_findings.append(
                            f"Found: {result.title} ({result.domain}) - score: {result.score:.2f}"
                        )

            # Extract potential products from web results
            products_found = await self._extract_products_from_web_results(web_results)

            key_findings.append(f"Searched {len(search_queries)} queries, found {len(web_results)} results")

        except Exception as e:
            gaps.append(f"Web search error: {str(e)}")
            key_findings.append(f"DuckDuckGo search failed: {str(e)}")

        # Generate compressed summary
        summary = self._compress_findings(
            agent_type="WEB_SEARCH",
            products=products_found,
            findings=key_findings,
            query=task.query,
            urls=[r["url"] for r in web_results[:10]],
        )

        return CompressedResult(
            agent_type="WEB_SEARCH",
            summary=summary,
            products_found=products_found,
            sources_crawled=len(web_results),
            key_findings=key_findings[:10],
            gaps=gaps,
        )

    async def _extract_products_from_web_results(
        self,
        web_results: list[dict],
    ) -> list[dict]:
        """
        Extract product information from web search results.

        Uses pattern matching first, then LLM for refinement.
        """
        import re
        import json

        products = []
        seen_products = set()  # Dedupe

        # Known LIDAR manufacturers and products for pattern matching
        known_manufacturers = [
            "Velodyne", "Ouster", "Luminar", "Innoviz", "Hesai", "Robosense",
            "Valeo", "Continental", "Bosch", "Ibeo", "Cepton", "Livox", "AEye",
            "Waymo", "Mobileye", "Denso", "MicroVision", "Aeva", "SiLC", "Quanergy"
        ]

        # Product name patterns
        product_patterns = [
            r"(VLP-\d+[A-Z]*)",  # Velodyne VLP-16, VLP-32C
            r"(HDL-\d+[A-Z]*)",  # Velodyne HDL-64E
            r"(OS\d+-\d+)",       # Ouster OS1-128
            r"(Iris[^\s,\.]*)",   # Luminar Iris
            r"(Hydra[^\s,\.]*)",  # Luminar Hydra
            r"(InnovizOne|InnovizTwo)",  # Innoviz
            r"(SCALA[^\s,\.]*)",  # Valeo SCALA
            r"(AT\d+[^\s,\.]*)",  # Hesai AT128
            r"(Pandar[^\s,\.]*)", # Hesai Pandar
            r"(RS-[^\s,\.]+)",    # Robosense RS-LiDAR
            r"(M\d+[A-Z]*-PRO)",  # RoboSense M1-PRO
        ]

        # Extract products from web results
        for result in web_results:
            content = result.get("content", "") + " " + result.get("title", "")

            # Check for manufacturer mentions
            for manufacturer in known_manufacturers:
                if manufacturer.lower() in content.lower():
                    # Look for product names
                    for pattern in product_patterns:
                        matches = re.findall(pattern, content, re.IGNORECASE)
                        for match in matches:
                            key = f"{manufacturer}:{match}"
                            if key not in seen_products:
                                seen_products.add(key)
                                products.append({
                                    "name": match,
                                    "manufacturer": manufacturer,
                                    "specs": "",
                                    "relevance": result.get("relevance", 0.7),
                                    "source_url": result.get("url", ""),
                                })

                    # If no specific product found, add manufacturer as potential
                    if not any(p["manufacturer"] == manufacturer for p in products):
                        key = f"{manufacturer}:general"
                        if key not in seen_products:
                            seen_products.add(key)
                            products.append({
                                "name": f"{manufacturer} LIDAR",
                                "manufacturer": manufacturer,
                                "specs": "Found in search results",
                                "relevance": 0.5,
                                "source_url": result.get("url", ""),
                            })

        # Try LLM extraction if few products found
        if len(products) < 3 and web_results:
            try:
                if not self.llm_client:
                    self.llm_client = await get_llm_client()

                context_parts = []
                for result in web_results[:3]:
                    context_parts.append(
                        f"Title: {result['title']}\nContent: {result['content'][:300]}"
                    )

                prompt = f"""List LIDAR products mentioned in these search results.
Format: ProductName - Manufacturer

{chr(10).join(context_parts)}

Products:"""

                response = await self.llm_client.generate(prompt, max_tokens=500)

                # Parse simple format "ProductName - Manufacturer"
                for line in response.split("\n"):
                    if " - " in line:
                        parts = line.split(" - ")
                        if len(parts) >= 2:
                            name = parts[0].strip().strip("- •*")
                            manufacturer = parts[1].strip()
                            key = f"{manufacturer}:{name}"
                            if key not in seen_products and name:
                                seen_products.add(key)
                                products.append({
                                    "name": name,
                                    "manufacturer": manufacturer,
                                    "specs": "",
                                    "relevance": 0.6,
                                    "source_url": "",
                                })
            except Exception:
                pass  # LLM extraction failed, use pattern results

        return products[:15]  # Limit to 15 products

    async def _extract_documents(self, task: ResearchTask) -> CompressedResult:
        """
        Crawl and extract content from URLs.

        Returns compressed summary with extracted product info.
        """
        products_found = []
        key_findings = []
        sources_crawled = 0

        for url in task.urls_to_crawl[:task.max_results]:
            try:
                # Determine content type
                if url.lower().endswith(".pdf"):
                    result = await self.doc_processor.process_pdf(url)
                    text = result.text
                else:
                    result = await self.doc_processor.process_html(url)
                    text = result.text

                sources_crawled += 1

                # Classify source
                source_type = self.doc_processor.classify_source(url, text)
                reliability = self.doc_processor.get_reliability_score(source_type, url)

                # Create reference
                ref = self.ref_tracker.create_reference(
                    url=url,
                    title=result.title if hasattr(result, 'title') else url,
                    source_type=source_type,
                    reliability_score=reliability,
                    content_hash=result.content_hash,
                )
                await self.ref_tracker.add_reference(ref)

                # Extract product info (simplified - would use LLM in production)
                key_findings.append(
                    f"Crawled {url} ({source_type.value}, reliability: {reliability:.2f})"
                )

            except Exception as e:
                key_findings.append(f"Failed to crawl {url}: {str(e)}")

        summary = self._compress_findings(
            agent_type="DOCUMENT_EXTRACTION",
            products=products_found,
            findings=key_findings,
            query=task.query,
        )

        return CompressedResult(
            agent_type="DOCUMENT_EXTRACTION",
            summary=summary,
            products_found=products_found,
            sources_crawled=sources_crawled,
            key_findings=key_findings[:10],
        )

    async def _discover_products(self, task: ResearchTask) -> CompressedResult:
        """
        Discover products related to patent technology.

        Combines DB search, web search, and extraction.
        """
        # Run sub-tasks in parallel
        db_task = ResearchTask(
            task_type=ResearchTaskType.DB_SEARCH,
            query=task.query,
            max_results=5,
        )

        web_task = ResearchTask(
            task_type=ResearchTaskType.WEB_SEARCH,
            query=task.query,
            max_results=5,
        )

        db_result, web_result = await asyncio.gather(
            self._search_database(db_task),
            self._search_web(web_task),
        )

        # Combine results
        all_products = db_result.products_found + web_result.products_found
        all_findings = db_result.key_findings + web_result.key_findings

        # Compress combined findings
        summary = f"""Product Discovery Summary for: {task.query}

Database Search:
- Found {len(db_result.products_found)} products in database
- {db_result.summary[:500]}

Web Search:
- Identified sources to crawl
- {web_result.summary[:500]}

Combined Findings:
- Total products identified: {len(all_products)}
- Key findings: {len(all_findings)}
"""

        return CompressedResult(
            agent_type="PRODUCT_DISCOVERY",
            summary=summary[:self.MAX_SUMMARY_TOKENS * 4],  # Rough char limit
            products_found=all_products[:10],
            sources_crawled=db_result.sources_crawled + web_result.sources_crawled,
            key_findings=all_findings[:10],
        )

    # =========================================================================
    # Enhanced task types for advanced research
    # =========================================================================

    async def _extract_website_content(self, task: ResearchTask) -> CompressedResult:
        """
        Extract structured content from manufacturer websites.

        Uses WebContentExtractor for intelligent content extraction.
        """
        products_found = []
        key_findings = []
        sources_crawled = 0
        gaps = []

        try:
            from src.services.web_content_extractor import WebContentExtractor

            extractor = WebContentExtractor()

            for url in task.urls_to_crawl[:task.max_results]:
                try:
                    result = await extractor.extract_from_url(url)
                    sources_crawled += 1

                    # Extract products from structured content
                    if result.product_specs:
                        for spec in result.product_specs:
                            products_found.append({
                                "name": spec.get("name", result.title),
                                "manufacturer": spec.get("manufacturer", ""),
                                "specifications": spec,
                                "source_url": url,
                                "relevance": result.reliability_score,
                            })

                    key_findings.append(
                        f"Extracted from {url}: {len(result.product_specs)} specs, "
                        f"{len(result.pdf_links)} PDFs"
                    )

                    # Create reference
                    ref = self.ref_tracker.create_reference(
                        url=url,
                        title=result.title,
                        source_type=SourceType.OFFICIAL_SITE,
                        reliability_score=result.reliability_score,
                        content_hash=result.content_hash,
                    )
                    await self.ref_tracker.add_reference(ref)

                except Exception as e:
                    gaps.append(f"Failed to extract {url}: {str(e)}")

        except ImportError:
            gaps.append("WebContentExtractor not available")

        summary = self._compress_findings(
            agent_type="WEBSITE_EXTRACTION",
            products=products_found,
            findings=key_findings,
            query=task.query,
            urls=task.urls_to_crawl[:5],
        )

        return CompressedResult(
            agent_type="WEBSITE_EXTRACTION",
            summary=summary,
            products_found=products_found,
            sources_crawled=sources_crawled,
            key_findings=key_findings[:10],
            gaps=gaps,
        )

    async def _extract_pdf_documents(self, task: ResearchTask) -> CompressedResult:
        """
        Extract content from PDF datasheets and patents.

        Uses PDFDocumentExtractor for structured extraction.
        """
        products_found = []
        key_findings = []
        sources_crawled = 0
        gaps = []

        try:
            from src.services.pdf_document_extractor import PDFDocumentExtractor

            extractor = PDFDocumentExtractor()

            for url in task.urls_to_crawl[:task.max_results]:
                if not url.lower().endswith(".pdf"):
                    continue

                try:
                    result = await extractor.extract_from_url(url)
                    sources_crawled += 1

                    # Extract product info from specifications
                    if result.specifications:
                        product = {
                            "name": result.title or result.file_name,
                            "manufacturer": "",
                            "specifications": {
                                s.name: f"{s.value} {s.unit}".strip()
                                for s in result.specifications
                            },
                            "source_url": url,
                            "relevance": result.reliability_score,
                        }
                        products_found.append(product)

                    key_findings.append(
                        f"PDF: {result.file_name} - {len(result.specifications)} specs, "
                        f"{len(result.tables)} tables, {result.page_count} pages"
                    )

                    # Create reference
                    ref = self.ref_tracker.create_reference(
                        url=url,
                        title=result.title or result.file_name,
                        source_type=SourceType.PDF,
                        reliability_score=result.reliability_score,
                        content_hash=result.content_hash,
                    )
                    await self.ref_tracker.add_reference(ref)

                except Exception as e:
                    gaps.append(f"Failed to extract PDF {url}: {str(e)}")

        except ImportError:
            gaps.append("PDFDocumentExtractor not available")

        summary = self._compress_findings(
            agent_type="PDF_EXTRACTION",
            products=products_found,
            findings=key_findings,
            query=task.query,
        )

        return CompressedResult(
            agent_type="PDF_EXTRACTION",
            summary=summary,
            products_found=products_found,
            sources_crawled=sources_crawled,
            key_findings=key_findings[:10],
            gaps=gaps,
        )

    async def _search_regulatory_standards(self, task: ResearchTask) -> CompressedResult:
        """
        Search for regulatory standards related to LiDAR and automotive safety.

        Targets: IEC 60825, ISO 26262, UN ECE regulations, NCAP requirements.
        """
        products_found = []  # Standards aren't products but we track them here
        key_findings = []
        gaps = []

        # Regulatory search queries
        regulatory_queries = [
            f"IEC 60825 laser safety {task.query}",
            f"ISO 26262 functional safety {task.query}",
            f"UN ECE R79 R157 ALKS {task.query}",
            f"automotive LiDAR certification requirements {task.query}",
        ]

        try:
            search_service = self._get_search_service()

            all_results = []
            for query in regulatory_queries:
                try:
                    response = await search_service.search(
                        query=query,
                        max_results=5,
                    )
                    all_results.extend(response.results)
                except Exception as e:
                    gaps.append(f"Search failed for {query}: {str(e)}")

            # Process results
            for result in all_results:
                # Check if it's a regulatory document
                content_lower = result.content.lower()
                if any(term in content_lower for term in [
                    "iec", "iso", "sae", "unece", "regulation", "standard",
                    "compliance", "certification", "class 1", "asil"
                ]):
                    products_found.append({
                        "name": result.title,
                        "manufacturer": "Regulatory",
                        "type": "standard",
                        "source_url": result.url,
                        "relevance": result.score,
                    })
                    key_findings.append(
                        f"Standard: {result.title[:60]}... ({result.domain})"
                    )

        except Exception as e:
            gaps.append(f"Regulatory search error: {str(e)}")

        summary = self._compress_findings(
            agent_type="REGULATORY_SEARCH",
            products=products_found,
            findings=key_findings,
            query=task.query,
        )

        return CompressedResult(
            agent_type="REGULATORY_SEARCH",
            summary=summary,
            products_found=products_found,
            sources_crawled=len(all_results) if 'all_results' in dir() else 0,
            key_findings=key_findings[:10],
            gaps=gaps,
        )

    async def _search_oem_vehicles(self, task: ResearchTask) -> CompressedResult:
        """
        Search for OEM vehicles equipped with LiDAR.

        Targets major automotive OEMs with LiDAR-equipped vehicles.
        """
        products_found = []
        key_findings = []
        gaps = []

        # OEM-specific search queries
        oem_queries = [
            f"vehicles with LiDAR {task.query} 2024 2025",
            f"Level 3 autonomous driving LiDAR {task.query}",
            "Mercedes Drive Pilot LiDAR specifications",
            "Volvo EX90 LiDAR sensor specifications",
            "BMW Level 3 highway driving LiDAR",
            "Lexus LS advanced ADAS LiDAR",
            "NIO ET7 LiDAR specifications",
            "XPeng P7 LiDAR sensor",
        ]

        # Known OEMs with LiDAR vehicles
        known_oem_lidar = {
            "Mercedes-Benz": ["EQS", "S-Class", "Drive Pilot"],
            "Volvo": ["EX90", "XC90"],
            "BMW": ["7 Series", "iX"],
            "Lexus": ["LS", "LX"],
            "Genesis": ["GV60", "GV80"],
            "Honda": ["Legend"],
            "Li Auto": ["L9", "L8", "L7"],
            "NIO": ["ET7", "ET5", "ES7"],
            "XPeng": ["G9", "P7"],
            "Lucid": ["Air"],
        }

        try:
            search_service = self._get_search_service()

            all_results = []
            for query in oem_queries[:6]:  # Limit queries
                try:
                    response = await search_service.search(
                        query=query,
                        max_results=5,
                    )
                    all_results.extend(response.results)
                except Exception:
                    pass

            # Process results and match with known OEMs
            seen_vehicles = set()
            for result in all_results:
                content = (result.title + " " + result.content).lower()

                for oem, models in known_oem_lidar.items():
                    if oem.lower() in content:
                        for model in models:
                            if model.lower() in content:
                                vehicle_key = f"{oem}:{model}"
                                if vehicle_key not in seen_vehicles:
                                    seen_vehicles.add(vehicle_key)
                                    products_found.append({
                                        "name": f"{oem} {model}",
                                        "manufacturer": oem,
                                        "type": "vehicle",
                                        "source_url": result.url,
                                        "relevance": result.score,
                                    })
                                    key_findings.append(
                                        f"Vehicle: {oem} {model} with LiDAR"
                                    )

                        # Also add OEM if specific model not found
                        if not any(m.lower() in content for m in models):
                            oem_key = f"{oem}:general"
                            if oem_key not in seen_vehicles:
                                seen_vehicles.add(oem_key)
                                products_found.append({
                                    "name": f"{oem} LiDAR vehicle",
                                    "manufacturer": oem,
                                    "type": "vehicle",
                                    "source_url": result.url,
                                    "relevance": 0.5,
                                })

        except Exception as e:
            gaps.append(f"OEM search error: {str(e)}")

        summary = self._compress_findings(
            agent_type="OEM_VEHICLE_SEARCH",
            products=products_found,
            findings=key_findings,
            query=task.query,
        )

        return CompressedResult(
            agent_type="OEM_VEHICLE_SEARCH",
            summary=summary,
            products_found=products_found,
            sources_crawled=len(all_results) if 'all_results' in dir() else 0,
            key_findings=key_findings[:10],
            gaps=gaps,
        )

    def _compress_findings(
        self,
        agent_type: str,
        products: list[dict],
        findings: list[str],
        query: str,
        urls: list[str] = None,
    ) -> str:
        """
        Generate compressed summary from findings.

        Context Engineering: Keep summary to 1-2k tokens max.
        """
        summary_parts = [
            f"## {agent_type} Summary",
            f"Query: {query}",
            f"Products Found: {len(products)}",
            f"Key Findings: {len(findings)}",
        ]

        if urls:
            summary_parts.append(f"URLs Identified: {len(urls)}")

        summary_parts.append("\n### Products:")
        for prod in products[:5]:  # Limit to 5
            summary_parts.append(
                f"- {prod.get('name', 'Unknown')} ({prod.get('manufacturer', 'Unknown')})"
            )

        summary_parts.append("\n### Findings:")
        for finding in findings[:5]:  # Limit to 5
            summary_parts.append(f"- {finding[:200]}")

        if urls:
            summary_parts.append("\n### URLs to Crawl:")
            for url in urls[:5]:  # Limit to 5
                summary_parts.append(f"- {url}")

        return "\n".join(summary_parts)

    # =========================================================================
    # Open Deep Research: compress_research node
    # =========================================================================

    async def _get_artifact_storage(self):
        """Get artifact storage instance."""
        if self._artifact_storage is None:
            from src.services.artifact_storage import get_artifact_storage
            self._artifact_storage = await get_artifact_storage(self.pool)
        return self._artifact_storage

    async def compress_research(
        self,
        raw_results: list[dict],
        agent_name: str,
        prune_irrelevant: bool = True,
    ) -> CompressedResult:
        """
        Compress research findings before returning to supervisor.

        Open Deep Research pattern: compress_research node
        "Sub-agents prune their research findings to remove irrelevant
        tokens and information before returning to the supervisor."

        Anthropic pattern: Artifact storage bypass
        "Subagent outputs bypass the lead agent, storing results directly
        to filesystem to minimize the 'game of telephone'"

        Args:
            raw_results: Full research results (may be large)
            agent_name: Name of this agent
            prune_irrelevant: Whether to filter low-relevance results

        Returns:
            CompressedResult with summary only (full stored as artifact)
        """
        # 1. Store full results as artifact (bypass supervisor context)
        if self.workflow_id:
            storage = await self._get_artifact_storage()
            await storage.store_subagent_result(
                workflow_id=self.workflow_id,
                agent_name=agent_name,
                result=raw_results,
                compress=True,
            )

        # 2. Filter low-relevance results if requested
        if prune_irrelevant:
            raw_results = [
                r for r in raw_results
                if r.get("relevance_score", 0.5) >= 0.3
            ]

        # 3. Extract key information for summary
        products_found = []
        key_findings = []

        for result in raw_results[:10]:  # Limit to top 10
            if result.get("product_name"):
                products_found.append({
                    "name": result["product_name"],
                    "manufacturer": result.get("manufacturer", "Unknown"),
                    "relevance": result.get("relevance_score", 0.5),
                })

            if result.get("finding"):
                key_findings.append(result["finding"][:200])

        # 4. Generate compressed summary
        summary = self._generate_compression_summary(
            agent_name=agent_name,
            total_results=len(raw_results),
            products=products_found,
            findings=key_findings,
        )

        return CompressedResult(
            agent_type=agent_name,
            summary=summary,
            products_found=products_found,
            sources_crawled=len(raw_results),
            key_findings=key_findings[:5],
            gaps=[],
        )

    def _generate_compression_summary(
        self,
        agent_name: str,
        total_results: int,
        products: list[dict],
        findings: list[str],
    ) -> str:
        """Generate compressed summary for supervisor."""
        lines = [
            f"## {agent_name} Research Summary",
            f"Total results processed: {total_results}",
            f"Products identified: {len(products)}",
            f"Key findings: {len(findings)}",
            "",
            "### Top Products:",
        ]

        for prod in products[:3]:
            lines.append(
                f"- {prod['name']} ({prod['manufacturer']}) "
                f"[relevance: {prod.get('relevance', 0.5):.1f}]"
            )

        lines.append("")
        lines.append("### Key Insights:")
        for finding in findings[:3]:
            lines.append(f"- {finding}")

        # Ensure summary stays under token limit
        summary = "\n".join(lines)
        if len(summary) > self.MAX_SUMMARY_TOKENS * 4:  # ~4 chars per token
            summary = summary[:self.MAX_SUMMARY_TOKENS * 4] + "\n... [truncated]"

        return summary

    # =========================================================================
    # Anthropic: Parallel tool calling (3+ simultaneous)
    # =========================================================================

    async def execute_parallel(
        self,
        tasks: list[ResearchTask],
        max_concurrent: int = None,
    ) -> list[CompressedResult]:
        """
        Execute multiple tasks in parallel.

        Anthropic pattern: Parallel tool calling
        "Subagents execute 3+ tools simultaneously, cutting research
        time by up to 90% for complex queries"

        Args:
            tasks: List of tasks to execute
            max_concurrent: Maximum concurrent tasks (default: MAX_PARALLEL_TOOLS)

        Returns:
            List of CompressedResult from all tasks
        """
        max_concurrent = max_concurrent or self.MAX_PARALLEL_TOOLS

        # Split into batches if needed
        results = []
        for i in range(0, len(tasks), max_concurrent):
            batch = tasks[i:i + max_concurrent]

            # Execute batch in parallel
            batch_results = await asyncio.gather(
                *[self.execute(task) for task in batch],
                return_exceptions=True,
            )

            # Handle results
            for j, result in enumerate(batch_results):
                if isinstance(result, Exception):
                    # Create error result
                    results.append(CompressedResult(
                        agent_type=batch[j].task_type.value,
                        summary=f"Task failed: {str(result)}",
                        gaps=[f"Error in {batch[j].task_type.value}: {str(result)}"],
                    ))
                else:
                    results.append(result)

        return results

    async def execute_with_reflection(
        self,
        task: ResearchTask,
    ) -> CompressedResult:
        """
        Execute task with reflection pattern.

        Combines research with think_tool self-assessment.

        Args:
            task: Research task to execute

        Returns:
            CompressedResult with reflection applied
        """
        # 1. Execute the task
        result = await self.execute(task)

        # 2. Use reflection to assess if sufficient
        if self.workflow_id:
            try:
                from src.services.reflection_service import (
                    get_reflection_service,
                    ReflectionContext,
                    ReflectionType,
                    ReflectionDecision,
                )

                reflection_svc = await get_reflection_service(self.pool)

                context = ReflectionContext(
                    task_description=f"{task.task_type.value}: {task.query}",
                    current_state=f"Found {len(result.products_found)} products",
                    results_so_far=result.key_findings,
                    iteration=1,
                    max_iterations=3,
                )

                reflection = await reflection_svc.think(
                    context,
                    ReflectionType.ASSESSMENT,
                    self.workflow_id,
                )

                # Add reflection insights to result
                if reflection.gaps_identified:
                    result.gaps.extend(reflection.gaps_identified)

                # If insufficient, note it
                if reflection.decision == ReflectionDecision.GATHER_MORE:
                    result.gaps.append("Reflection suggests more research needed")

            except ImportError:
                pass  # Reflection service not available

        return result


# Factory function
async def get_research_sub_agent(
    pool: asyncpg.Pool,
    qdrant: AsyncQdrantClient,
    workflow_id: Optional[uuid.UUID] = None,
) -> ResearchSubAgent:
    """
    Get a ResearchSubAgent instance.

    Args:
        pool: asyncpg connection pool
        qdrant: Qdrant client
        workflow_id: Optional workflow for artifact storage

    Returns:
        ResearchSubAgent instance
    """
    from src.services.document_processor import get_document_processor
    from src.services.reference_tracker import get_reference_tracker

    doc_processor = get_document_processor()
    ref_tracker = await get_reference_tracker(pool)

    return ResearchSubAgent(pool, qdrant, doc_processor, ref_tracker, workflow_id)
