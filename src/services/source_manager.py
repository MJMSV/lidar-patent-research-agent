"""
Source Manager Service

Comprehensive source tracking for EoU analysis.
Implements sources_add functionality with deduplication,
reliability scoring, and citation management.
"""

import hashlib
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import structlog
from asyncpg import Pool

from src.core.models import ResearchCategory

logger = structlog.get_logger(__name__)


# =============================================================================
# ENUMS AND CONSTANTS
# =============================================================================


class SourceType(str, Enum):
    """Types of sources with reliability tiers."""

    OFFICIAL_SITE = "OFFICIAL_SITE"  # Manufacturer product pages
    TECHNICAL_DOC = "TECHNICAL_DOC"  # Technical documents, white papers
    DATASHEET = "DATASHEET"  # Product datasheets, specifications
    REGULATORY = "REGULATORY"  # Government/regulatory documents
    PATENT = "PATENT"  # Related patents
    PDF = "PDF"  # PDF documents
    NEWS = "NEWS"  # News articles, press releases
    ACADEMIC = "ACADEMIC"  # Academic papers
    IMAGE = "IMAGE"  # Photos, diagrams
    WEB_PAGE = "WEB_PAGE"  # Generic web pages
    OTHER = "OTHER"  # Uncategorized


class CitationStyle(str, Enum):
    """Citation formatting styles."""

    SIMPLE = "SIMPLE"
    APA = "APA"
    IEEE = "IEEE"
    CHICAGO = "CHICAGO"


# Source reliability scores by type (0.0 - 1.0)
SOURCE_RELIABILITY = {
    SourceType.OFFICIAL_SITE: 0.95,
    SourceType.TECHNICAL_DOC: 0.90,
    SourceType.DATASHEET: 0.90,
    SourceType.REGULATORY: 0.85,
    SourceType.PATENT: 0.80,
    SourceType.ACADEMIC: 0.85,
    SourceType.PDF: 0.70,
    SourceType.NEWS: 0.60,
    SourceType.IMAGE: 0.50,
    SourceType.WEB_PAGE: 0.55,
    SourceType.OTHER: 0.40,
}

# Known manufacturer domains for source classification
MANUFACTURER_DOMAINS = {
    "hesaitech.com": ("Hesai Technology", SourceType.OFFICIAL_SITE),
    "luminartech.com": ("Luminar", SourceType.OFFICIAL_SITE),
    "velodynelidar.com": ("Velodyne", SourceType.OFFICIAL_SITE),
    "ouster.com": ("Ouster", SourceType.OFFICIAL_SITE),
    "innoviz.tech": ("Innoviz", SourceType.OFFICIAL_SITE),
    "robosense.ai": ("RoboSense", SourceType.OFFICIAL_SITE),
    "valeo.com": ("Valeo", SourceType.OFFICIAL_SITE),
    "continental.com": ("Continental", SourceType.OFFICIAL_SITE),
    "aeva.com": ("Aeva", SourceType.OFFICIAL_SITE),
    "cepton.com": ("Cepton", SourceType.OFFICIAL_SITE),
    "seyond.com": ("Seyond", SourceType.OFFICIAL_SITE),
    "mercedes-benz.com": ("Mercedes-Benz", SourceType.OFFICIAL_SITE),
    "bmw.com": ("BMW", SourceType.OFFICIAL_SITE),
    "volvo.com": ("Volvo", SourceType.OFFICIAL_SITE),
    "nio.com": ("NIO", SourceType.OFFICIAL_SITE),
    "patents.google.com": ("Google Patents", SourceType.PATENT),
    "patents.justia.com": ("Justia Patents", SourceType.PATENT),
    "iso.org": ("ISO", SourceType.REGULATORY),
    "iec.ch": ("IEC", SourceType.REGULATORY),
    "nhtsa.gov": ("NHTSA", SourceType.REGULATORY),
    "unece.org": ("UNECE", SourceType.REGULATORY),
    "arxiv.org": ("arXiv", SourceType.ACADEMIC),
    "ieee.org": ("IEEE", SourceType.ACADEMIC),
    "mdpi.com": ("MDPI", SourceType.ACADEMIC),
}


# =============================================================================
# DATA CLASSES
# =============================================================================


class Source:
    """Tracked source with full metadata."""

    def __init__(
        self,
        source_id: uuid.UUID,
        url: str,
        title: str,
        source_type: SourceType,
        category: ResearchCategory,
        reliability_score: float,
        content_hash: str,
        extraction_date: datetime,
        page_section: Optional[str] = None,
        figure_number: Optional[str] = None,
        original_language: str = "en",
        translated_text: Optional[str] = None,
        products_linked: Optional[list[str]] = None,
        claims_linked: Optional[list[str]] = None,
        metadata: Optional[dict] = None,
    ):
        self.source_id = source_id
        self.url = url
        self.title = title
        self.source_type = source_type
        self.category = category
        self.reliability_score = reliability_score
        self.content_hash = content_hash
        self.extraction_date = extraction_date
        self.page_section = page_section
        self.figure_number = figure_number
        self.original_language = original_language
        self.translated_text = translated_text
        self.products_linked = products_linked or []
        self.claims_linked = claims_linked or []
        self.metadata = metadata or {}

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "source_id": str(self.source_id),
            "url": self.url,
            "title": self.title,
            "source_type": self.source_type.value,
            "category": self.category.value,
            "reliability_score": self.reliability_score,
            "content_hash": self.content_hash,
            "extraction_date": self.extraction_date.isoformat(),
            "page_section": self.page_section,
            "figure_number": self.figure_number,
            "original_language": self.original_language,
            "translated_text": self.translated_text,
            "products_linked": self.products_linked,
            "claims_linked": self.claims_linked,
            "metadata": self.metadata,
        }

    def to_citation(self, style: CitationStyle = CitationStyle.SIMPLE) -> str:
        """Generate citation string in specified style."""
        date_str = self.extraction_date.strftime("%Y-%m-%d")

        if style == CitationStyle.SIMPLE:
            citation = f"{self.title}."
            if self.page_section:
                citation += f" ({self.page_section})."
            citation += f" Retrieved from {self.url} [Accessed: {date_str}]"
            return citation

        elif style == CitationStyle.APA:
            month_day = self.extraction_date.strftime("%B %d, %Y")
            return f"{self.title}. Retrieved {month_day}, from {self.url}"

        elif style == CitationStyle.IEEE:
            date_ieee = self.extraction_date.strftime("%d-%b-%Y")
            return f'"{self.title}," [Online]. Available: {self.url}. [Accessed: {date_ieee}]'

        elif style == CitationStyle.CHICAGO:
            month_day = self.extraction_date.strftime("%B %d, %Y")
            return f'"{self.title}." Accessed {month_day}. {self.url}.'

        return f"{self.title}. {self.url}"


# =============================================================================
# SOURCE MANAGER SERVICE
# =============================================================================


class SourceManager:
    """
    Manages all sources for EoU analysis.

    Features:
    - sources_add: Add new sources with deduplication
    - sources_link: Link sources to products/claims
    - sources_verify: Re-verify source availability
    - sources_export: Export bibliography
    """

    def __init__(self, pool: Pool):
        self.pool = pool
        self._sources_cache: dict[uuid.UUID, Source] = {}

    @staticmethod
    def _compute_content_hash(content: str) -> str:
        """Compute SHA-256 hash of content."""
        return hashlib.sha256(content.encode()).hexdigest()

    @staticmethod
    def _classify_source_type(url: str) -> tuple[SourceType, Optional[str]]:
        """
        Classify source type based on URL.

        Returns:
            Tuple of (SourceType, manufacturer_name or None)
        """
        parsed = urlparse(url)
        domain = parsed.netloc.lower().replace("www.", "")

        # Check against known domains
        for known_domain, (manufacturer, source_type) in MANUFACTURER_DOMAINS.items():
            if known_domain in domain:
                return source_type, manufacturer

        # Check URL patterns
        if ".pdf" in url.lower():
            return SourceType.PDF, None
        elif any(x in url.lower() for x in ["patent", "uspto", "epo"]):
            return SourceType.PATENT, None
        elif any(x in url.lower() for x in ["news", "press", "blog", "article"]):
            return SourceType.NEWS, None
        elif any(x in url.lower() for x in ["arxiv", "ieee", "doi.org", "scholar"]):
            return SourceType.ACADEMIC, None
        elif any(x in url.lower() for x in ["gov", "regulation", "standard"]):
            return SourceType.REGULATORY, None
        elif any(x in url.lower() for x in ["datasheet", "spec", "technical"]):
            return SourceType.TECHNICAL_DOC, None

        return SourceType.OTHER, None

    async def sources_add(
        self,
        workflow_id: uuid.UUID,
        url: str,
        title: str,
        category: ResearchCategory,
        content: str = "",
        source_type: Optional[SourceType] = None,
        page_section: Optional[str] = None,
        figure_number: Optional[str] = None,
        original_language: str = "en",
        translated_text: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> Source:
        """
        Add a new source with deduplication.

        Args:
            workflow_id: UUID of the parent workflow
            url: Source URL
            title: Source title
            category: Research category (OEM, TIER1, REGULATORY)
            content: Content for hashing (for deduplication)
            source_type: Override auto-detected source type
            page_section: Specific page/section reference
            figure_number: Figure reference
            original_language: Source language
            translated_text: Translation if non-English
            metadata: Additional metadata

        Returns:
            Source object (existing if duplicate, new otherwise)
        """
        # Compute content hash for deduplication
        content_hash = self._compute_content_hash(content or url)

        # Check for existing source with same hash
        async with self.pool.acquire() as conn:
            existing = await conn.fetchrow(
                """
                SELECT id, url, title, source_type, category, reliability_score,
                       content_hash, extraction_date, page_section, figure_number,
                       original_language, translated_text, metadata
                FROM document_references
                WHERE content_hash = $1 OR url = $2
                LIMIT 1
                """,
                content_hash, url
            )

            if existing:
                # Return existing source
                source = Source(
                    source_id=existing["id"],
                    url=existing["url"],
                    title=existing["title"],
                    source_type=SourceType(existing["source_type"]) if existing["source_type"] else SourceType.OTHER,
                    category=ResearchCategory(existing["category"]) if existing.get("category") else category,
                    reliability_score=float(existing["reliability_score"]) if existing["reliability_score"] else 0.5,
                    content_hash=existing["content_hash"],
                    extraction_date=existing["extraction_date"] or datetime.now(timezone.utc),
                    page_section=existing.get("page_section"),
                    figure_number=existing.get("figure_number"),
                    original_language=existing.get("original_language", "en"),
                    translated_text=existing.get("translated_text"),
                    metadata=existing.get("metadata", {}),
                )
                logger.debug("Source already exists", url=url, source_id=str(source.source_id))
                return source

        # Auto-detect source type if not provided
        if source_type is None:
            source_type, _ = self._classify_source_type(url)

        # Get reliability score
        reliability_score = SOURCE_RELIABILITY.get(source_type, 0.5)

        # Create new source
        source_id = uuid.uuid4()
        # Use naive datetime for PostgreSQL TIMESTAMP columns
        extraction_date = datetime.now(timezone.utc).replace(tzinfo=None)

        source = Source(
            source_id=source_id,
            url=url,
            title=title,
            source_type=source_type,
            category=category,
            reliability_score=reliability_score,
            content_hash=content_hash,
            extraction_date=extraction_date,
            page_section=page_section,
            figure_number=figure_number,
            original_language=original_language,
            translated_text=translated_text,
            metadata=metadata or {},
        )

        # Save to database
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO document_references (
                    id, url, title, source_type, category, reliability_score,
                    content_hash, extraction_date, page_section, figure_number,
                    original_language, translated_text, metadata, workflow_id
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
                ON CONFLICT (id) DO NOTHING
                """,
                source_id, url, title, source_type.value, category.value,
                reliability_score, content_hash, extraction_date,
                page_section, figure_number, original_language, translated_text,
                metadata, workflow_id
            )

        self._sources_cache[source_id] = source

        logger.info(
            "Source added",
            source_id=str(source_id),
            url=url,
            source_type=source_type.value,
            reliability=reliability_score,
        )

        return source

    async def sources_add_batch(
        self,
        workflow_id: uuid.UUID,
        sources_data: list[dict],
        category: ResearchCategory,
    ) -> list[Source]:
        """
        Add multiple sources in a batch.

        Args:
            workflow_id: UUID of the parent workflow
            sources_data: List of source dictionaries with url, title, content
            category: Research category for all sources

        Returns:
            List of Source objects
        """
        sources = []
        for data in sources_data:
            source = await self.sources_add(
                workflow_id=workflow_id,
                url=data.get("url", ""),
                title=data.get("title", ""),
                category=category,
                content=data.get("content", ""),
                source_type=SourceType(data["source_type"]) if data.get("source_type") else None,
                page_section=data.get("page_section"),
                figure_number=data.get("figure_number"),
                metadata=data.get("metadata"),
            )
            sources.append(source)

        logger.info(
            "Batch sources added",
            count=len(sources),
            workflow_id=str(workflow_id),
            category=category.value,
        )

        return sources

    async def sources_link_to_claim(
        self,
        source_id: uuid.UUID,
        claim_element_id: uuid.UUID,
        evidence_text: Optional[str] = None,
        confidence_score: float = 0.5,
    ) -> None:
        """
        Link a source to a claim element.

        Args:
            source_id: UUID of the source
            claim_element_id: UUID of the claim element
            evidence_text: Text from source that supports the claim
            confidence_score: Confidence of the link (0.0-1.0)
        """
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO source_claim_links (source_id, claim_element_id, evidence_text, confidence_score)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (source_id, claim_element_id) DO UPDATE SET
                    evidence_text = COALESCE(EXCLUDED.evidence_text, source_claim_links.evidence_text),
                    confidence_score = GREATEST(EXCLUDED.confidence_score, source_claim_links.confidence_score)
                """,
                source_id, claim_element_id, evidence_text, confidence_score
            )

        logger.debug(
            "Source linked to claim",
            source_id=str(source_id),
            claim_element_id=str(claim_element_id),
        )

    async def sources_link_to_finding(
        self,
        source_id: uuid.UUID,
        finding_id: uuid.UUID,
    ) -> None:
        """
        Link a source to a category finding.

        Args:
            source_id: UUID of the source
            finding_id: UUID of the finding
        """
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO source_finding_links (source_id, finding_id)
                VALUES ($1, $2)
                ON CONFLICT (source_id, finding_id) DO NOTHING
                """,
                source_id, finding_id
            )

        logger.debug(
            "Source linked to finding",
            source_id=str(source_id),
            finding_id=str(finding_id),
        )

    async def get_sources_for_workflow(
        self,
        workflow_id: uuid.UUID,
        category: Optional[ResearchCategory] = None,
    ) -> list[Source]:
        """
        Get all sources for a workflow.

        Args:
            workflow_id: UUID of the workflow
            category: Optional filter by category

        Returns:
            List of Source objects
        """
        async with self.pool.acquire() as conn:
            if category:
                rows = await conn.fetch(
                    """
                    SELECT * FROM document_references
                    WHERE workflow_id = $1 AND category = $2
                    ORDER BY extraction_date DESC
                    """,
                    workflow_id, category.value
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT * FROM document_references
                    WHERE workflow_id = $1
                    ORDER BY extraction_date DESC
                    """,
                    workflow_id
                )

        sources = []
        for row in rows:
            sources.append(Source(
                source_id=row["id"],
                url=row["url"],
                title=row["title"],
                source_type=SourceType(row["source_type"]) if row["source_type"] else SourceType.OTHER,
                category=ResearchCategory(row["category"]) if row.get("category") else ResearchCategory.OEM_PRODUCTS,
                reliability_score=float(row["reliability_score"]) if row["reliability_score"] else 0.5,
                content_hash=row["content_hash"] or "",
                extraction_date=row["extraction_date"] or datetime.now(timezone.utc),
                page_section=row.get("page_section"),
                figure_number=row.get("figure_number"),
                original_language=row.get("original_language", "en"),
                translated_text=row.get("translated_text"),
                metadata=row.get("metadata", {}),
            ))

        return sources

    async def get_sources_for_claim_element(
        self,
        claim_element_id: uuid.UUID,
    ) -> list[tuple[Source, str, float]]:
        """
        Get sources linked to a claim element.

        Returns:
            List of tuples (Source, evidence_text, confidence_score)
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT dr.*, scl.evidence_text, scl.confidence_score
                FROM document_references dr
                JOIN source_claim_links scl ON dr.id = scl.source_id
                WHERE scl.claim_element_id = $1
                ORDER BY scl.confidence_score DESC
                """,
                claim_element_id
            )

        results = []
        for row in rows:
            source = Source(
                source_id=row["id"],
                url=row["url"],
                title=row["title"],
                source_type=SourceType(row["source_type"]) if row["source_type"] else SourceType.OTHER,
                category=ResearchCategory(row["category"]) if row.get("category") else ResearchCategory.OEM_PRODUCTS,
                reliability_score=float(row["reliability_score"]) if row["reliability_score"] else 0.5,
                content_hash=row["content_hash"] or "",
                extraction_date=row["extraction_date"] or datetime.now(timezone.utc),
            )
            results.append((source, row["evidence_text"], float(row["confidence_score"])))

        return results

    async def sources_export_bibliography(
        self,
        workflow_id: uuid.UUID,
        style: CitationStyle = CitationStyle.SIMPLE,
        category: Optional[ResearchCategory] = None,
    ) -> str:
        """
        Export sources as a formatted bibliography.

        Args:
            workflow_id: UUID of the workflow
            style: Citation style to use
            category: Optional filter by category

        Returns:
            Formatted bibliography string
        """
        sources = await self.get_sources_for_workflow(workflow_id, category)

        # Group by category
        categories = {}
        for source in sources:
            cat = source.category.value
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(source)

        lines = ["# Bibliography", ""]

        category_names = {
            "oem_products": "OEM Products",
            "tier1_suppliers": "Tier-1 Suppliers",
            "regulatory_standards": "Regulatory Standards",
        }

        for cat, cat_sources in sorted(categories.items()):
            lines.append(f"## {category_names.get(cat, cat)}")
            lines.append("")

            for i, source in enumerate(cat_sources, 1):
                citation = source.to_citation(style)
                lines.append(f"{i}. {citation}")

            lines.append("")

        return "\n".join(lines)

    async def save_bibliography(
        self,
        workflow_id: uuid.UUID,
        patent_number: str,
        style: CitationStyle = CitationStyle.SIMPLE,
    ) -> Path:
        """
        Save bibliography to file.

        Args:
            workflow_id: UUID of the workflow
            patent_number: Patent number for filename
            style: Citation style

        Returns:
            Path to saved file
        """
        bibliography = await self.sources_export_bibliography(workflow_id, style)

        output_dir = Path("data/sources")
        output_dir.mkdir(parents=True, exist_ok=True)

        file_path = output_dir / f"{patent_number}_bibliography.md"
        file_path.write_text(bibliography)

        logger.info(
            "Bibliography saved",
            file_path=str(file_path),
            workflow_id=str(workflow_id),
        )

        return file_path

    async def get_source_statistics(
        self,
        workflow_id: uuid.UUID,
    ) -> dict:
        """
        Get statistics about sources for a workflow.

        Returns:
            Dictionary with source statistics
        """
        async with self.pool.acquire() as conn:
            # Count by category
            category_counts = await conn.fetch(
                """
                SELECT category, COUNT(*) as count
                FROM document_references
                WHERE workflow_id = $1
                GROUP BY category
                """,
                workflow_id
            )

            # Count by source type
            type_counts = await conn.fetch(
                """
                SELECT source_type, COUNT(*) as count
                FROM document_references
                WHERE workflow_id = $1
                GROUP BY source_type
                """,
                workflow_id
            )

            # Average reliability
            avg_reliability = await conn.fetchval(
                """
                SELECT AVG(reliability_score)
                FROM document_references
                WHERE workflow_id = $1
                """,
                workflow_id
            )

            # Total count
            total = await conn.fetchval(
                """
                SELECT COUNT(*)
                FROM document_references
                WHERE workflow_id = $1
                """,
                workflow_id
            )

        return {
            "total_sources": total or 0,
            "by_category": {row["category"]: row["count"] for row in category_counts},
            "by_type": {row["source_type"]: row["count"] for row in type_counts},
            "average_reliability": float(avg_reliability) if avg_reliability else 0.0,
        }


# =============================================================================
# SERVICE FACTORY
# =============================================================================

_manager_instance: Optional[SourceManager] = None


async def get_source_manager(pool: Pool) -> SourceManager:
    """Get or create the source manager instance."""
    global _manager_instance
    if _manager_instance is None:
        _manager_instance = SourceManager(pool)
    return _manager_instance
