"""
Research Category Coordinator Service

Orchestrates parallel research across multiple categories:
- OEM Products (vehicles with integrated LiDAR)
- Tier-1 Suppliers (LiDAR manufacturers and modules)
- Regulatory Standards (safety, compliance, certifications)

Implements multi-agent coordination with:
- Category-specific search strategies
- Research plan tracking with status updates
- Source management and deduplication
- Cross-category evidence synthesis
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import asyncpg
import structlog
from qdrant_client import AsyncQdrantClient

from src.core.models import (
    ResearchCategory,
    ResearchPlanTaskStatus,
    CategoryFinding,
    CategoryResearchConfig,
)
from src.services.research_plan_tracker import ResearchPlanTracker
from src.services.source_manager import SourceManager, SourceType
from src.services.web_content_extractor import WebContentExtractor
from src.services.pdf_document_extractor import PDFDocumentExtractor

logger = structlog.get_logger(__name__)


@dataclass
class CategoryResult:
    """Result from a single category research."""
    category: ResearchCategory
    findings: list[CategoryFinding]
    sources_count: int
    products_discovered: list[dict]
    specifications_extracted: list[dict]
    documents_processed: list[str]
    status: str = "completed"
    error: Optional[str] = None
    duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert to serializable dictionary."""
        return {
            "category": self.category.value,
            "findings_count": len(self.findings),
            "sources_count": self.sources_count,
            "products_discovered": len(self.products_discovered),
            "specifications_extracted": len(self.specifications_extracted),
            "documents_processed": len(self.documents_processed),
            "status": self.status,
            "error": self.error,
            "duration_seconds": self.duration_seconds,
        }


@dataclass
class CoordinatedResearchResult:
    """Complete result from all category research."""
    patent_number: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    category_results: dict[ResearchCategory, CategoryResult] = field(default_factory=dict)
    total_products: int = 0
    total_sources: int = 0
    research_plan_path: Optional[str] = None
    evidence_summary_path: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to serializable dictionary."""
        return {
            "patent_number": self.patent_number,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "categories": {
                cat.value: result.to_dict()
                for cat, result in self.category_results.items()
            },
            "total_products": self.total_products,
            "total_sources": self.total_sources,
            "research_plan_path": str(self.research_plan_path) if self.research_plan_path else None,
            "evidence_summary_path": str(self.evidence_summary_path) if self.evidence_summary_path else None,
        }


# Default category configurations
DEFAULT_CATEGORY_CONFIGS: dict[ResearchCategory, CategoryResearchConfig] = {
    ResearchCategory.OEM_PRODUCTS: CategoryResearchConfig(
        category=ResearchCategory.OEM_PRODUCTS,
        search_queries=[
            "automotive LiDAR vehicles 2024 2025",
            "cars with LiDAR sensor",
            "Level 3 autonomous vehicles LiDAR",
            "ADAS LiDAR production vehicles",
            "highway driving assist LiDAR",
            "Mercedes Drive Pilot LiDAR",
            "Volvo EX90 LiDAR specifications",
            "BMW Level 3 LiDAR vehicle",
        ],
        target_companies=[
            "Volvo", "Mercedes-Benz", "BMW", "Audi", "Lexus", "Genesis",
            "Honda", "Toyota", "Lucid", "Li Auto", "XPeng", "NIO", "Polestar",
            "Hyundai", "Genesis", "Kia", "BYD", "Great Wall", "GAC", "SAIC",
        ],
        keywords=[
            "ADAS", "Level 3", "Drive Pilot", "highway assist", "autonomous driving",
            "LiDAR-equipped", "sensor suite", "perception system", "L3 highway",
            "hands-free driving", "conditional automation",
        ],
        min_results=5,
        max_depth=2,
    ),
    ResearchCategory.TIER1_SUPPLIERS: CategoryResearchConfig(
        category=ResearchCategory.TIER1_SUPPLIERS,
        search_queries=[
            "automotive LiDAR manufacturers 2024",
            "LiDAR sensor suppliers automotive",
            "solid-state LiDAR products",
            "MEMS LiDAR specifications",
            "1550nm LiDAR automotive",
            "905nm LiDAR eye-safe",
            "flash LiDAR automotive grade",
            "automotive LiDAR datasheet",
        ],
        target_companies=[
            "Hesai", "Robosense", "Velodyne", "Luminar", "Innoviz", "Ouster",
            "Cepton", "Valeo", "Continental", "Ibeo", "AEye", "Aeva",
            "Seyond", "Leishen", "Livox", "Zvision", "Benewake", "Quanergy",
        ],
        keywords=[
            "solid-state", "MEMS", "spinning", "flash LiDAR", "905nm", "1550nm",
            "automotive grade", "ASIL-B", "ASIL-D", "ISO 26262", "range",
            "points per second", "FoV", "resolution", "eye-safe",
        ],
        min_results=8,
        max_depth=3,
    ),
    ResearchCategory.REGULATORY_STANDARDS: CategoryResearchConfig(
        category=ResearchCategory.REGULATORY_STANDARDS,
        search_queries=[
            "IEC 60825 laser safety LiDAR",
            "ISO 26262 LiDAR functional safety",
            "UN ECE R79 automatic steering",
            "UN ECE R157 automated lane keeping",
            "automotive LiDAR certification requirements",
            "Class 1 laser eye safety automotive",
            "NCAP LiDAR requirements",
        ],
        target_companies=[
            "IEC", "ISO", "SAE", "UNECE", "Euro NCAP", "NHTSA",
        ],
        keywords=[
            "Class 1", "eye-safe", "ASIL", "functional safety", "TUV",
            "certification", "homologation", "type approval", "EMC",
            "ISO 16750", "ISO 11452", "laser safety",
        ],
        min_results=3,
        max_depth=2,
    ),
}


class ResearchCategoryCoordinator:
    """
    Coordinates parallel research across multiple categories.

    Manages:
    - Category-specific research strategies
    - Research plan generation and tracking
    - Source management and deduplication
    - Cross-category result aggregation
    """

    def __init__(
        self,
        pool: asyncpg.Pool,
        qdrant: AsyncQdrantClient,
        plan_tracker: Optional[ResearchPlanTracker] = None,
        source_manager: Optional[SourceManager] = None,
        web_extractor: Optional[WebContentExtractor] = None,
        pdf_extractor: Optional[PDFDocumentExtractor] = None,
        output_dir: str = "data/research",
    ):
        """
        Initialize the coordinator.

        Args:
            pool: Database connection pool
            qdrant: Qdrant vector client
            plan_tracker: Research plan tracker (created if not provided)
            source_manager: Source manager (created if not provided)
            web_extractor: Web content extractor (created if not provided)
            pdf_extractor: PDF document extractor (created if not provided)
            output_dir: Output directory for research artifacts
        """
        self.pool = pool
        self.qdrant = qdrant
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Initialize components
        self.plan_tracker = plan_tracker or ResearchPlanTracker(pool)
        self.source_manager = source_manager or SourceManager(pool)
        self.web_extractor = web_extractor or WebContentExtractor()
        self.pdf_extractor = pdf_extractor or PDFDocumentExtractor()

        # Category configurations
        self.category_configs = DEFAULT_CATEGORY_CONFIGS.copy()

        # LLM client (lazy loaded)
        self._llm = None

    async def _get_llm(self):
        """Lazy load LLM client."""
        if self._llm is None:
            try:
                from src.services.llm_client import get_llm_client
                self._llm = get_llm_client()
            except Exception as e:
                logger.warning(f"Could not initialize LLM: {e}")
        return self._llm

    def configure_category(
        self,
        category: ResearchCategory,
        config: CategoryResearchConfig,
    ) -> None:
        """
        Update configuration for a specific category.

        Args:
            category: Category to configure
            config: New configuration
        """
        self.category_configs[category] = config

    async def run_coordinated_research(
        self,
        patent_number: str,
        patent_data: dict,
        categories: Optional[list[ResearchCategory]] = None,
        parallel: bool = True,
    ) -> CoordinatedResearchResult:
        """
        Run coordinated research across all or specified categories.

        Args:
            patent_number: Patent number being researched
            patent_data: Parsed patent data with claims, description, etc.
            categories: Categories to research (all if None)
            parallel: Whether to run categories in parallel

        Returns:
            CoordinatedResearchResult with all findings
        """
        start_time = datetime.now()
        categories = categories or list(ResearchCategory)

        # Generate workflow ID for this coordinated research session
        workflow_id = uuid.uuid4()

        logger.info(
            "Starting coordinated research",
            patent_number=patent_number,
            workflow_id=str(workflow_id),
            categories=[c.value for c in categories],
            parallel=parallel,
        )

        # Create research plan
        plan = await self.plan_tracker.create_plan(
            workflow_id=workflow_id,
            patent_number=patent_number,
            categories=categories,
        )
        plan_path = await self.plan_tracker.save_plan_markdown(plan)

        result = CoordinatedResearchResult(
            patent_number=patent_number,
            started_at=start_time,
            research_plan_path=plan_path,
        )

        # Run category research
        if parallel:
            # Run all categories in parallel
            category_tasks = [
                self._research_category(
                    patent_number=patent_number,
                    patent_data=patent_data,
                    category=category,
                    plan=plan,
                )
                for category in categories
            ]
            category_results = await asyncio.gather(*category_tasks, return_exceptions=True)

            for cat, cat_result in zip(categories, category_results):
                if isinstance(cat_result, Exception):
                    logger.error(f"Category {cat.value} failed: {cat_result}")
                    result.category_results[cat] = CategoryResult(
                        category=cat,
                        findings=[],
                        sources_count=0,
                        products_discovered=[],
                        specifications_extracted=[],
                        documents_processed=[],
                        status="failed",
                        error=str(cat_result),
                    )
                else:
                    result.category_results[cat] = cat_result
        else:
            # Run categories sequentially
            for category in categories:
                try:
                    cat_result = await self._research_category(
                        patent_number=patent_number,
                        patent_data=patent_data,
                        category=category,
                        plan=plan,
                    )
                    result.category_results[category] = cat_result
                except Exception as e:
                    logger.error(f"Category {category.value} failed: {e}")
                    result.category_results[category] = CategoryResult(
                        category=category,
                        findings=[],
                        sources_count=0,
                        products_discovered=[],
                        specifications_extracted=[],
                        documents_processed=[],
                        status="failed",
                        error=str(e),
                    )

        # Aggregate totals
        for cat_result in result.category_results.values():
            result.total_products += len(cat_result.products_discovered)
            result.total_sources += cat_result.sources_count

        result.completed_at = datetime.now()

        # Generate final research plan markdown
        plan_path = await self.plan_tracker.save_plan_markdown(plan)
        result.research_plan_path = plan_path

        # Save coordinated result
        await self._save_coordinated_result(result)

        logger.info(
            "Coordinated research complete",
            patent_number=patent_number,
            total_products=result.total_products,
            total_sources=result.total_sources,
            duration_seconds=(result.completed_at - result.started_at).total_seconds(),
        )

        return result

    async def _research_category(
        self,
        patent_number: str,
        patent_data: dict,
        category: ResearchCategory,
        plan,  # ResearchPlanDocument
    ) -> CategoryResult:
        """
        Research a single category.

        Args:
            patent_number: Patent number
            patent_data: Patent data
            category: Category to research
            plan: Research plan document

        Returns:
            CategoryResult with all findings
        """
        start_time = datetime.now()
        config = self.category_configs.get(category)

        if not config:
            raise ValueError(f"No configuration for category: {category}")

        logger.info(f"Starting {category.value} research", patent_number=patent_number)

        findings: list[CategoryFinding] = []
        products_discovered: list[dict] = []
        specifications_extracted: list[dict] = []
        documents_processed: list[str] = []

        # Update plan status
        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="Web Search",
            status=ResearchPlanTaskStatus.IN_PROGRESS,
        )

        # 1. Web Search Phase
        search_results = await self._execute_web_search(
            category=category,
            config=config,
            patent_data=patent_data,
        )

        # Add sources
        for result in search_results:
            await self.source_manager.sources_add(
                workflow_id=plan.workflow_id,
                url=result.get("url", ""),
                title=result.get("title", ""),
                category=category,
                source_type=self._get_source_type_for_category(category),
                content=result.get("content", ""),
            )

        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="Web Search",
            status=ResearchPlanTaskStatus.COMPLETED,
            details=f"Found {len(search_results)} results",
        )

        # 2. Website Extraction Phase
        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="Website Extraction",
            status=ResearchPlanTaskStatus.IN_PROGRESS,
        )

        website_findings = await self._extract_from_websites(
            category=category,
            config=config,
            search_results=search_results,
        )

        for wf in website_findings:
            if wf.get("products"):
                products_discovered.extend(wf["products"])
            if wf.get("specifications"):
                specifications_extracted.extend(wf["specifications"])

        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="Website Extraction",
            status=ResearchPlanTaskStatus.COMPLETED,
            details=f"Extracted {len(products_discovered)} products",
        )

        # 3. PDF Extraction Phase
        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="PDF Extraction",
            status=ResearchPlanTaskStatus.IN_PROGRESS,
        )

        pdf_urls = []
        for result in search_results:
            url = result.get("url", "")
            if url.endswith(".pdf") or "pdf" in url.lower():
                pdf_urls.append(url)

        # Also get PDF URLs from website extraction
        for wf in website_findings:
            pdf_urls.extend(wf.get("pdf_links", []))

        pdf_findings = await self._extract_from_pdfs(
            category=category,
            pdf_urls=pdf_urls[:10],  # Limit to 10 PDFs
        )

        for pf in pdf_findings:
            documents_processed.append(pf.get("file_name", ""))
            if pf.get("specifications"):
                specifications_extracted.extend(pf["specifications"])

        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="PDF Extraction",
            status=ResearchPlanTaskStatus.COMPLETED,
            details=f"Processed {len(documents_processed)} documents",
        )

        # 4. Create CategoryFindings
        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="File Writing",
            status=ResearchPlanTaskStatus.IN_PROGRESS,
        )

        for product in products_discovered:
            findings.append(CategoryFinding(
                id=uuid.uuid4(),
                category=category,
                finding_type="product",
                title=product.get("name", "Unknown Product"),
                description=product.get("description", ""),
                source_urls=[product.get("source_url", "")],
                specifications=product.get("specifications", {}),
                confidence=product.get("confidence", 0.7),
            ))

        # Save category findings to file
        await self._save_category_findings(
            patent_number=patent_number,
            category=category,
            findings=findings,
            products=products_discovered,
            specifications=specifications_extracted,
        )

        await self.plan_tracker.update_task_by_name(
            plan=plan,
            category=category,
            task_name="File Writing",
            status=ResearchPlanTaskStatus.COMPLETED,
        )

        duration = (datetime.now() - start_time).total_seconds()

        return CategoryResult(
            category=category,
            findings=findings,
            sources_count=len(search_results),
            products_discovered=products_discovered,
            specifications_extracted=specifications_extracted,
            documents_processed=documents_processed,
            status="completed",
            duration_seconds=duration,
        )

    async def _execute_web_search(
        self,
        category: ResearchCategory,
        config: CategoryResearchConfig,
        patent_data: dict,
    ) -> list[dict]:
        """
        Execute web searches for a category.

        Args:
            category: Research category
            config: Category configuration
            patent_data: Patent data for context

        Returns:
            List of search result dictionaries
        """
        from src.services.duckduckgo_search import get_duckduckgo_search

        search_service = get_duckduckgo_search()
        all_results = []
        seen_urls = set()

        for query in config.search_queries:
            try:
                response = await search_service.search(
                    query=query,
                    max_results=10,
                )

                for result in response.results:
                    if result.url not in seen_urls:
                        seen_urls.add(result.url)
                        all_results.append({
                            "url": result.url,
                            "title": result.title,
                            "content": result.content,
                            "query": query,
                        })

                # Rate limiting
                await asyncio.sleep(1.0)

            except Exception as e:
                logger.warning(f"Search failed for query '{query}': {e}")

        # Filter results by target companies if applicable
        if config.target_companies:
            filtered_results = []
            for result in all_results:
                content_lower = (result["title"] + " " + result["content"]).lower()
                if any(company.lower() in content_lower for company in config.target_companies):
                    filtered_results.append(result)
                elif len(filtered_results) < config.min_results:
                    # Keep some results even if they don't match target companies
                    filtered_results.append(result)
            all_results = filtered_results

        return all_results[:50]  # Limit total results

    async def _extract_from_websites(
        self,
        category: ResearchCategory,
        config: CategoryResearchConfig,
        search_results: list[dict],
    ) -> list[dict]:
        """
        Extract content from discovered websites.

        Args:
            category: Research category
            config: Category configuration
            search_results: Search results to process

        Returns:
            List of extraction result dictionaries
        """
        findings = []

        for result in search_results[:20]:  # Limit to 20 websites
            url = result.get("url", "")
            if not url:
                continue

            try:
                extraction = await self.web_extractor.extract_from_url(url)

                finding = {
                    "url": url,
                    "title": extraction.title,
                    "products": [],
                    "specifications": [],
                    "pdf_links": extraction.pdf_links,
                }

                # Extract products from content
                if extraction.product_specs:
                    for spec in extraction.product_specs:
                        finding["products"].append({
                            "name": spec.get("name", extraction.title),
                            "manufacturer": spec.get("manufacturer", ""),
                            "source_url": url,
                            "specifications": spec,
                            "confidence": extraction.reliability_score,
                        })
                        finding["specifications"].append(spec)

                findings.append(finding)

            except Exception as e:
                logger.debug(f"Website extraction failed for {url}: {e}")

        return findings

    async def _extract_from_pdfs(
        self,
        category: ResearchCategory,
        pdf_urls: list[str],
    ) -> list[dict]:
        """
        Extract content from PDF documents.

        Args:
            category: Research category
            pdf_urls: List of PDF URLs to process

        Returns:
            List of PDF extraction results
        """
        findings = []

        for url in pdf_urls:
            try:
                extraction = await self.pdf_extractor.extract_from_url(url)

                finding = {
                    "file_name": extraction.file_name,
                    "url": url,
                    "specifications": [s.to_dict() for s in extraction.specifications],
                    "tables": [t.to_dict() for t in extraction.tables],
                    "summary": extraction.summary,
                }

                findings.append(finding)

            except Exception as e:
                logger.debug(f"PDF extraction failed for {url}: {e}")

        return findings

    def _get_source_type_for_category(self, category: ResearchCategory) -> SourceType:
        """Get appropriate source type for a category."""
        mapping = {
            ResearchCategory.OEM_PRODUCTS: SourceType.OFFICIAL_SITE,
            ResearchCategory.TIER1_SUPPLIERS: SourceType.DATASHEET,
            ResearchCategory.REGULATORY_STANDARDS: SourceType.REGULATORY,
        }
        return mapping.get(category, SourceType.NEWS)

    async def _save_category_findings(
        self,
        patent_number: str,
        category: ResearchCategory,
        findings: list[CategoryFinding],
        products: list[dict],
        specifications: list[dict],
    ) -> str:
        """
        Save category findings to markdown file.

        Args:
            patent_number: Patent number
            category: Research category
            findings: Category findings
            products: Discovered products
            specifications: Extracted specifications

        Returns:
            Path to saved file
        """
        import json

        # Create category-specific directory
        category_dir = self.output_dir / "evidence"
        category_dir.mkdir(parents=True, exist_ok=True)

        # Generate markdown
        lines = [
            f"# {category.value.replace('_', ' ').title()} Research Findings",
            f"\n**Patent:** {patent_number}",
            f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Total Findings:** {len(findings)}",
            "",
            "---",
            "",
        ]

        # Products section
        if products:
            lines.append("## Discovered Products\n")
            for i, prod in enumerate(products, 1):
                lines.append(f"### {i}. {prod.get('name', 'Unknown Product')}")
                if prod.get("manufacturer"):
                    lines.append(f"**Manufacturer:** {prod['manufacturer']}")
                if prod.get("source_url"):
                    lines.append(f"**Source:** [{prod['source_url']}]({prod['source_url']})")
                if prod.get("specifications"):
                    lines.append("\n**Specifications:**")
                    for key, value in prod["specifications"].items():
                        if value:
                            lines.append(f"- {key}: {value}")
                lines.append("")

        # Specifications section
        if specifications:
            lines.append("## Technical Specifications Summary\n")
            lines.append("| Specification | Value | Source |")
            lines.append("|---------------|-------|--------|")
            for spec in specifications[:50]:
                name = spec.get("name", spec.get("specification", "N/A"))
                value = spec.get("value", "N/A")
                source = spec.get("source", spec.get("source_url", ""))[:30]
                lines.append(f"| {name} | {value} | {source}... |")
            lines.append("")

        # Save markdown
        md_filename = f"{category.value}_findings.md"
        md_path = category_dir / md_filename
        md_path.write_text("\n".join(lines))

        # Save JSON
        json_filename = f"{category.value}_findings.json"
        json_path = category_dir / json_filename
        with open(json_path, "w") as f:
            json.dump({
                "patent_number": patent_number,
                "category": category.value,
                "generated_at": datetime.now().isoformat(),
                "findings_count": len(findings),
                "products": products,
                "specifications": specifications,
            }, f, indent=2)

        return str(md_path)

    async def _save_coordinated_result(
        self,
        result: CoordinatedResearchResult,
    ) -> None:
        """Save the coordinated research result."""
        import json

        # Save JSON summary
        summary_path = self.output_dir / f"{result.patent_number}_coordinated_research.json"
        with open(summary_path, "w") as f:
            json.dump(result.to_dict(), f, indent=2)

        # Generate and save markdown summary
        lines = [
            f"# Coordinated Research Summary: {result.patent_number}",
            f"\n**Started:** {result.started_at.strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Completed:** {result.completed_at.strftime('%Y-%m-%d %H:%M:%S') if result.completed_at else 'In Progress'}",
            f"**Total Products:** {result.total_products}",
            f"**Total Sources:** {result.total_sources}",
            "",
            "---",
            "",
            "## Category Results",
            "",
        ]

        for category, cat_result in result.category_results.items():
            lines.append(f"### {category.value.replace('_', ' ').title()}")
            lines.append(f"- **Status:** {cat_result.status}")
            lines.append(f"- **Products Found:** {len(cat_result.products_discovered)}")
            lines.append(f"- **Sources:** {cat_result.sources_count}")
            lines.append(f"- **Documents Processed:** {len(cat_result.documents_processed)}")
            lines.append(f"- **Duration:** {cat_result.duration_seconds:.1f}s")
            if cat_result.error:
                lines.append(f"- **Error:** {cat_result.error}")
            lines.append("")

        if result.research_plan_path:
            lines.append(f"## Research Plan")
            lines.append(f"[View Full Plan]({result.research_plan_path})")

        summary_md_path = self.output_dir / f"{result.patent_number}_research_summary.md"
        summary_md_path.write_text("\n".join(lines))

        result.evidence_summary_path = str(summary_md_path)


# Factory function
async def get_research_category_coordinator(
    pool: asyncpg.Pool,
    qdrant: AsyncQdrantClient,
) -> ResearchCategoryCoordinator:
    """
    Get a ResearchCategoryCoordinator instance.

    Args:
        pool: Database connection pool
        qdrant: Qdrant vector client

    Returns:
        ResearchCategoryCoordinator instance
    """
    plan_tracker = ResearchPlanTracker(pool)
    source_manager = SourceManager(pool)
    web_extractor = WebContentExtractor()
    pdf_extractor = PDFDocumentExtractor()

    return ResearchCategoryCoordinator(
        pool=pool,
        qdrant=qdrant,
        plan_tracker=plan_tracker,
        source_manager=source_manager,
        web_extractor=web_extractor,
        pdf_extractor=pdf_extractor,
    )
