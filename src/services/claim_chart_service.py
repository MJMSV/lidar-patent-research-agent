"""
Claim Chart Service

Phase 2: Maps claim elements to products following EoU methodology.
Generates claim charts with evidence and citations.

EoU Standard Requirements:
- Every mapping MUST have verifiable citation
- Include: URL, document name, page/section
- For images: figure number, description
- For non-English: original + translation
- Flag EXPLICIT vs IMPLICIT/INFERENCE evidence
"""

import uuid
import json
import re
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field, asdict
from enum import Enum

import asyncpg
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

from src.services.document_processor import SourceType
from src.services.reference_tracker import ReferenceTracker, DocumentReference, CitationStyle
from src.services.product_database_service import ProductDatabaseService, ProductSpec


class EvidenceType(str, Enum):
    """Type of evidence for claim mapping."""
    EXPLICIT = "EXPLICIT"  # Direct statement from official docs
    IMPLICIT = "IMPLICIT"  # Inferred from context
    INFERENCE = "INFERENCE"  # Logical inference with reasoning


class EvidenceStrength(str, Enum):
    """Strength of evidence."""
    STRONG = "STRONG"  # Direct match, official source
    MODERATE = "MODERATE"  # Good match, secondary source
    WEAK = "WEAK"  # Partial match, inference needed


@dataclass
class ClaimElement:
    """
    Normalized claim element (E1, E2, E3...).

    Represents a single element extracted from a patent claim.
    """
    element_id: str  # E1, E2, E3...
    claim_number: int
    claim_text: str  # Original claim language for this element
    normalized_text: str  # Normalized/simplified version
    keywords: list[str] = field(default_factory=list)  # Key terms for matching

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ElementEvidence:
    """
    Evidence mapping for a single claim element.

    Links element to product evidence with citation.
    """
    element_id: str
    product_id: uuid.UUID
    product_name: str
    evidence_text: str  # Text supporting the mapping
    evidence_type: EvidenceType
    evidence_strength: EvidenceStrength
    source_type: str  # OFFICIAL_SITE, TECHNICAL_DOC, etc.
    reliability_score: float
    citation: str  # Formatted citation
    reference_id: Optional[uuid.UUID] = None
    page_section: Optional[str] = None
    figure_number: Optional[str] = None
    reasoning: Optional[str] = None  # For IMPLICIT/INFERENCE types
    original_text: Optional[str] = None  # For non-English sources
    english_translation: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            **asdict(self),
            "product_id": str(self.product_id),
            "reference_id": str(self.reference_id) if self.reference_id else None,
            "evidence_type": self.evidence_type.value,
            "evidence_strength": self.evidence_strength.value,
        }


@dataclass
class ClaimChart:
    """
    Complete claim chart for a patent-product pair.

    Contains all element mappings with evidence and citations.
    """
    id: uuid.UUID
    patent_number: str
    claim_number: int
    product_id: uuid.UUID
    product_name: str
    manufacturer: str
    elements: list[ClaimElement]
    evidence_mappings: list[ElementEvidence]
    overall_score: float  # Average evidence score
    gaps: list[str]  # Elements with weak/missing evidence
    created_at: datetime

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "patent_number": self.patent_number,
            "claim_number": self.claim_number,
            "product_id": str(self.product_id),
            "product_name": self.product_name,
            "manufacturer": self.manufacturer,
            "elements": [e.to_dict() for e in self.elements],
            "evidence_mappings": [e.to_dict() for e in self.evidence_mappings],
            "overall_score": self.overall_score,
            "gaps": self.gaps,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class GapAnalysis:
    """Analysis of gaps in evidence coverage."""
    patent_number: str
    product_name: str
    total_elements: int
    covered_elements: int
    coverage_percentage: float
    strong_evidence: int
    moderate_evidence: int
    weak_evidence: int
    missing_elements: list[str]
    recommendations: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


class ClaimChartService:
    """
    Maps claim elements to products following EoU methodology.

    Phase 2 of patent analysis workflow:
    1. Load elements (E1, E2, E3...) from database
    2. Load discovered products from database
    3. For each element:
       - Search Qdrant for matching product evidence
       - Apply source priority: TIER1 > TIER2 > TIER3
       - Score relevance, coverage, confidence
       - Flag as EXPLICIT or IMPLICIT/INFERENCE
       - Attach citation: URL, page/section, figure
    """

    # Source type reliability (TIER ordering)
    SOURCE_RELIABILITY = {
        SourceType.OFFICIAL_SITE.value: 0.95,
        SourceType.TECHNICAL_DOC.value: 0.90,
        SourceType.REGULATORY.value: 0.85,
        SourceType.PATENT.value: 0.80,
        SourceType.PDF.value: 0.70,
        SourceType.NEWS.value: 0.60,
        SourceType.IMAGE.value: 0.50,
        SourceType.OTHER.value: 0.40,
    }

    COLLECTION_NAME = "lidar_chunks"

    CREATE_TABLES_SQL = """
    -- Claim elements table
    CREATE TABLE IF NOT EXISTS claim_elements (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        patent_number VARCHAR(50) NOT NULL,
        claim_number INT NOT NULL,
        element_id VARCHAR(10) NOT NULL,
        claim_text TEXT NOT NULL,
        normalized_text TEXT,
        keywords JSONB DEFAULT '[]',
        created_at TIMESTAMP DEFAULT NOW(),
        UNIQUE(patent_number, claim_number, element_id)
    );

    -- Evidence extractions
    CREATE TABLE IF NOT EXISTS evidence_extractions (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        element_id UUID REFERENCES claim_elements(id),
        product_id UUID REFERENCES lidar_products(id),
        evidence_text TEXT NOT NULL,
        evidence_type VARCHAR(20) NOT NULL,
        evidence_strength VARCHAR(20) NOT NULL,
        source_type VARCHAR(50),
        reliability_score FLOAT,
        reference_id UUID,
        page_section VARCHAR(255),
        figure_number VARCHAR(50),
        reasoning TEXT,
        original_text TEXT,
        english_translation TEXT,
        created_at TIMESTAMP DEFAULT NOW()
    );

    -- Claim charts
    CREATE TABLE IF NOT EXISTS claim_charts (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        patent_number VARCHAR(50) NOT NULL,
        claim_number INT NOT NULL,
        product_id UUID REFERENCES lidar_products(id),
        overall_score FLOAT,
        gaps JSONB DEFAULT '[]',
        created_at TIMESTAMP DEFAULT NOW()
    );

    -- Indexes
    CREATE INDEX IF NOT EXISTS idx_claim_elements_patent ON claim_elements(patent_number);
    CREATE INDEX IF NOT EXISTS idx_evidence_element ON evidence_extractions(element_id);
    CREATE INDEX IF NOT EXISTS idx_claim_charts_patent ON claim_charts(patent_number);
    """

    def __init__(
        self,
        pool: asyncpg.Pool,
        qdrant: AsyncQdrantClient,
        ref_tracker: ReferenceTracker,
        product_service: ProductDatabaseService,
    ):
        self.pool = pool
        self.qdrant = qdrant
        self.ref_tracker = ref_tracker
        self.product_service = product_service

    async def ensure_tables(self) -> None:
        """Create tables if they don't exist."""
        async with self.pool.acquire() as conn:
            await conn.execute(self.CREATE_TABLES_SQL)

    async def parse_claim_to_elements(
        self,
        patent_number: str,
        claim_number: int,
        claim_text: str,
    ) -> list[ClaimElement]:
        """
        Parse claim text into normalized elements (E1, E2, E3...).

        Args:
            patent_number: Patent number
            claim_number: Claim number
            claim_text: Full claim text

        Returns:
            List of ClaimElement instances
        """
        elements = []

        # Split claim by common delimiters (semicolon, wherein, comprising, etc.)
        # This is a simplified parser - production would use LLM
        split_patterns = [
            r";\s*",
            r"\s+wherein\s+",
            r"\s+comprising\s+",
            r"\s+including\s+",
            r"\s+configured to\s+",
            r"\s+adapted to\s+",
        ]

        # Start with the preamble (before first delimiter)
        parts = [claim_text]
        for pattern in split_patterns:
            new_parts = []
            for part in parts:
                split_result = re.split(pattern, part, flags=re.IGNORECASE)
                new_parts.extend(split_result)
            parts = new_parts

        # Filter out empty parts and create elements
        parts = [p.strip() for p in parts if p.strip() and len(p.strip()) > 20]

        for i, part in enumerate(parts[:15], start=1):  # Max 15 elements
            element_id = f"E{i}"
            keywords = self._extract_keywords(part)

            element = ClaimElement(
                element_id=element_id,
                claim_number=claim_number,
                claim_text=part,
                normalized_text=self._normalize_text(part),
                keywords=keywords,
            )
            elements.append(element)

            # Store in database
            await self._store_element(patent_number, element)

        return elements

    def _extract_keywords(self, text: str) -> list[str]:
        """Extract key terms from claim element text."""
        # Remove common claim language
        noise_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "may", "might", "must", "shall",
            "can", "said", "such", "wherein", "comprising", "configured",
            "adapted", "includes", "including", "having", "based", "upon",
        }

        words = re.findall(r"\b[a-zA-Z][a-zA-Z0-9-]+\b", text.lower())
        keywords = [w for w in words if w not in noise_words and len(w) > 2]

        # Deduplicate while preserving order
        seen = set()
        unique_keywords = []
        for kw in keywords:
            if kw not in seen:
                seen.add(kw)
                unique_keywords.append(kw)

        return unique_keywords[:20]

    def _normalize_text(self, text: str) -> str:
        """Normalize claim element text for matching."""
        # Remove common claim boilerplate
        text = re.sub(r"\bsaid\s+", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\bthe\s+", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+", " ", text)
        return text.strip()[:500]

    async def _store_element(
        self, patent_number: str, element: ClaimElement
    ) -> uuid.UUID:
        """Store claim element in database."""
        element_uuid = uuid.uuid4()

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO claim_elements
                (id, patent_number, claim_number, element_id, claim_text, normalized_text, keywords)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                ON CONFLICT (patent_number, claim_number, element_id) DO UPDATE SET
                    claim_text = EXCLUDED.claim_text,
                    normalized_text = EXCLUDED.normalized_text,
                    keywords = EXCLUDED.keywords
                """,
                element_uuid,
                patent_number,
                element.claim_number,
                element.element_id,
                element.claim_text,
                element.normalized_text,
                json.dumps(element.keywords),
            )

        return element_uuid

    async def generate_chart(
        self,
        patent_number: str,
        product_id: uuid.UUID,
        claim_number: int = 1,
    ) -> ClaimChart:
        """
        Generate claim chart for patent-product pair.

        Args:
            patent_number: Patent number
            product_id: Product UUID
            claim_number: Claim number (default: 1 - independent claim)

        Returns:
            ClaimChart with all element mappings
        """
        # Get claim elements
        elements = await self._get_elements(patent_number, claim_number)

        if not elements:
            # Parse claim if elements don't exist
            claim_text = await self._get_claim_text(patent_number, claim_number)
            if claim_text:
                elements = await self.parse_claim_to_elements(
                    patent_number, claim_number, claim_text
                )

        # Get product info
        product = await self.product_service.get_product(product_id)
        if not product:
            raise ValueError(f"Product {product_id} not found")

        # Map each element to evidence
        evidence_mappings = []
        gaps = []

        for element in elements:
            mapping = await self._find_evidence_for_element(element, product)
            if mapping:
                evidence_mappings.append(mapping)
                if mapping.evidence_strength == EvidenceStrength.WEAK:
                    gaps.append(f"{element.element_id}: weak evidence")
            else:
                gaps.append(f"{element.element_id}: no evidence found")

        # Calculate overall score
        if evidence_mappings:
            overall_score = sum(m.reliability_score for m in evidence_mappings) / len(
                evidence_mappings
            )
        else:
            overall_score = 0.0

        # Create chart
        chart_id = uuid.uuid4()
        chart = ClaimChart(
            id=chart_id,
            patent_number=patent_number,
            claim_number=claim_number,
            product_id=product_id,
            product_name=product.name,
            manufacturer=product.manufacturer,
            elements=elements,
            evidence_mappings=evidence_mappings,
            overall_score=overall_score,
            gaps=gaps,
            created_at=datetime.utcnow(),
        )

        # Store chart
        await self._store_chart(chart)

        return chart

    async def _get_elements(
        self, patent_number: str, claim_number: int
    ) -> list[ClaimElement]:
        """Get stored claim elements."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT element_id, claim_number, claim_text, normalized_text, keywords
                FROM claim_elements
                WHERE patent_number = $1 AND claim_number = $2
                ORDER BY element_id
                """,
                patent_number,
                claim_number,
            )

        elements = []
        for row in rows:
            keywords = row["keywords"]
            if isinstance(keywords, str):
                keywords = json.loads(keywords)

            elements.append(ClaimElement(
                element_id=row["element_id"],
                claim_number=row["claim_number"],
                claim_text=row["claim_text"],
                normalized_text=row["normalized_text"] or "",
                keywords=keywords or [],
            ))

        return elements

    async def _get_claim_text(
        self, patent_number: str, claim_number: int
    ) -> Optional[str]:
        """Get claim text from database."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT claim_text FROM patent_claims
                WHERE patent_number = $1 AND claim_number = $2
                """,
                patent_number,
                claim_number,
            )

        return row["claim_text"] if row else None

    async def _find_evidence_for_element(
        self,
        element: ClaimElement,
        product: ProductSpec,
    ) -> Optional[ElementEvidence]:
        """
        Find best evidence for element-product mapping.

        Uses Qdrant semantic search and applies source priority.

        Args:
            element: ClaimElement to map
            product: ProductSpec to search for evidence

        Returns:
            ElementEvidence or None if no evidence found
        """
        # Build search query from element
        query = f"{element.normalized_text} {' '.join(element.keywords[:5])}"

        # Search Qdrant for evidence
        try:
            from src.services.embedding_service import get_embedding_service
            embedding_service = get_embedding_service()
            query_embedding = await embedding_service.embed_text(query)

            # Search with product filter
            search_results = await self.qdrant.search(
                collection_name=self.COLLECTION_NAME,
                query_vector=query_embedding,
                query_filter={
                    "should": [
                        {"key": "product_id", "match": {"value": str(product.name)}},
                        {"key": "manufacturer", "match": {"value": product.manufacturer}},
                    ]
                },
                limit=5,
            )

            if search_results:
                # Get best result by score and source reliability
                best_result = None
                best_score = 0.0

                for result in search_results:
                    source_type = result.payload.get("source_type", "OTHER")
                    reliability = self.SOURCE_RELIABILITY.get(source_type, 0.4)
                    combined_score = result.score * reliability

                    if combined_score > best_score:
                        best_score = combined_score
                        best_result = result

                if best_result and best_result.score > 0.3:
                    return await self._create_evidence_mapping(
                        element, product, best_result
                    )

        except Exception as e:
            pass  # Fall through to text-based search

        # Fallback: Check product description for keyword matches
        description = product.description.lower()
        matching_keywords = [kw for kw in element.keywords if kw in description]

        if matching_keywords:
            # Create inference-based evidence
            evidence_text = f"Product description mentions: {', '.join(matching_keywords)}"

            return ElementEvidence(
                element_id=element.element_id,
                product_id=uuid.uuid4(),  # Would need actual product_id
                product_name=product.name,
                evidence_text=evidence_text,
                evidence_type=EvidenceType.INFERENCE,
                evidence_strength=EvidenceStrength.WEAK,
                source_type=SourceType.OTHER.value,
                reliability_score=0.4,
                citation=f"{product.name} product description",
                reasoning=f"Keywords '{', '.join(matching_keywords)}' found in product description",
            )

        return None

    async def _create_evidence_mapping(
        self,
        element: ClaimElement,
        product: ProductSpec,
        search_result,
    ) -> ElementEvidence:
        """Create evidence mapping from search result."""
        payload = search_result.payload

        source_type = payload.get("source_type", SourceType.OTHER.value)
        reliability = self.SOURCE_RELIABILITY.get(source_type, 0.4)

        # Determine evidence type and strength
        score = search_result.score
        if score > 0.8 and source_type in [
            SourceType.OFFICIAL_SITE.value,
            SourceType.TECHNICAL_DOC.value,
        ]:
            evidence_type = EvidenceType.EXPLICIT
            evidence_strength = EvidenceStrength.STRONG
        elif score > 0.6:
            evidence_type = EvidenceType.EXPLICIT
            evidence_strength = EvidenceStrength.MODERATE
        else:
            evidence_type = EvidenceType.IMPLICIT
            evidence_strength = EvidenceStrength.WEAK

        # Get or create reference
        url = payload.get("url", "")
        reference_id = None
        if url:
            refs = await self.ref_tracker.get_references_by_url(url)
            if refs:
                reference_id = refs[0].id

        # Generate citation
        citation = f"{product.name}. "
        if url:
            citation += f"Source: {url}. "
        citation += f"[{source_type}]"

        return ElementEvidence(
            element_id=element.element_id,
            product_id=uuid.uuid4(),  # Would come from search
            product_name=product.name,
            evidence_text=payload.get("text", "")[:500],
            evidence_type=evidence_type,
            evidence_strength=evidence_strength,
            source_type=source_type,
            reliability_score=reliability * score,
            citation=citation,
            reference_id=reference_id,
            page_section=payload.get("page_section"),
            figure_number=payload.get("figure_number"),
        )

    async def _store_chart(self, chart: ClaimChart) -> None:
        """Store claim chart in database."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO claim_charts
                (id, patent_number, claim_number, product_id, overall_score, gaps, created_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                """,
                chart.id,
                chart.patent_number,
                chart.claim_number,
                chart.product_id,
                chart.overall_score,
                json.dumps(chart.gaps),
                chart.created_at,
            )

            # Store evidence mappings
            for mapping in chart.evidence_mappings:
                # Get element UUID
                element_row = await conn.fetchrow(
                    """
                    SELECT id FROM claim_elements
                    WHERE patent_number = $1 AND claim_number = $2 AND element_id = $3
                    """,
                    chart.patent_number,
                    chart.claim_number,
                    mapping.element_id,
                )

                if element_row:
                    await conn.execute(
                        """
                        INSERT INTO evidence_extractions
                        (element_id, product_id, evidence_text, evidence_type,
                         evidence_strength, source_type, reliability_score,
                         reference_id, page_section, figure_number, reasoning,
                         original_text, english_translation)
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                        """,
                        element_row["id"],
                        chart.product_id,
                        mapping.evidence_text,
                        mapping.evidence_type.value,
                        mapping.evidence_strength.value,
                        mapping.source_type,
                        mapping.reliability_score,
                        mapping.reference_id,
                        mapping.page_section,
                        mapping.figure_number,
                        mapping.reasoning,
                        mapping.original_text,
                        mapping.english_translation,
                    )

    async def analyze_gaps(
        self, patent_number: str, product_id: uuid.UUID
    ) -> GapAnalysis:
        """
        Analyze gaps in evidence coverage.

        Args:
            patent_number: Patent number
            product_id: Product UUID

        Returns:
            GapAnalysis with recommendations
        """
        # Get the latest chart
        async with self.pool.acquire() as conn:
            chart_row = await conn.fetchrow(
                """
                SELECT id, overall_score, gaps FROM claim_charts
                WHERE patent_number = $1 AND product_id = $2
                ORDER BY created_at DESC LIMIT 1
                """,
                patent_number,
                product_id,
            )

        if not chart_row:
            raise ValueError(f"No chart found for {patent_number} - {product_id}")

        # Get element counts
        async with self.pool.acquire() as conn:
            elements = await conn.fetch(
                """
                SELECT ce.element_id, ee.evidence_strength, ee.evidence_type
                FROM claim_elements ce
                LEFT JOIN evidence_extractions ee ON ce.id = ee.element_id
                WHERE ce.patent_number = $1
                """,
                patent_number,
            )

        total_elements = len(set(e["element_id"] for e in elements))
        covered_elements = len([e for e in elements if e["evidence_strength"]])

        strong = len([e for e in elements if e["evidence_strength"] == "STRONG"])
        moderate = len([e for e in elements if e["evidence_strength"] == "MODERATE"])
        weak = len([e for e in elements if e["evidence_strength"] == "WEAK"])

        missing_elements = [
            e["element_id"] for e in elements if not e["evidence_strength"]
        ]

        # Get product info for recommendations
        product = await self.product_service.get_product(product_id)
        product_name = product.name if product else "Unknown"

        recommendations = []
        if missing_elements:
            recommendations.append(
                f"Search for official documentation covering elements: {', '.join(missing_elements[:5])}"
            )
        if weak > 0:
            recommendations.append(
                "Upgrade weak evidence by finding official TIER1 sources"
            )
        if covered_elements < total_elements:
            recommendations.append(
                f"Need evidence for {total_elements - covered_elements} more elements"
            )

        return GapAnalysis(
            patent_number=patent_number,
            product_name=product_name,
            total_elements=total_elements,
            covered_elements=covered_elements,
            coverage_percentage=(covered_elements / total_elements * 100)
            if total_elements > 0
            else 0,
            strong_evidence=strong,
            moderate_evidence=moderate,
            weak_evidence=weak,
            missing_elements=missing_elements,
            recommendations=recommendations,
        )

    async def get_chart(self, chart_id: uuid.UUID) -> Optional[ClaimChart]:
        """Get claim chart by ID."""
        async with self.pool.acquire() as conn:
            chart_row = await conn.fetchrow(
                "SELECT * FROM claim_charts WHERE id = $1",
                chart_id,
            )

        if not chart_row:
            return None

        # Load elements and evidence
        elements = await self._get_elements(
            chart_row["patent_number"], chart_row["claim_number"]
        )

        evidence_mappings = await self._get_evidence_mappings(chart_id)

        product = await self.product_service.get_product(chart_row["product_id"])

        gaps = chart_row["gaps"]
        if isinstance(gaps, str):
            gaps = json.loads(gaps)

        return ClaimChart(
            id=chart_row["id"],
            patent_number=chart_row["patent_number"],
            claim_number=chart_row["claim_number"],
            product_id=chart_row["product_id"],
            product_name=product.name if product else "Unknown",
            manufacturer=product.manufacturer if product else "Unknown",
            elements=elements,
            evidence_mappings=evidence_mappings,
            overall_score=chart_row["overall_score"] or 0.0,
            gaps=gaps or [],
            created_at=chart_row["created_at"],
        )

    async def _get_evidence_mappings(
        self, chart_id: uuid.UUID
    ) -> list[ElementEvidence]:
        """Get evidence mappings for a chart."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT ee.*, ce.element_id as elem_id, lp.name as product_name
                FROM evidence_extractions ee
                JOIN claim_elements ce ON ee.element_id = ce.id
                JOIN claim_charts cc ON cc.patent_number = ce.patent_number
                    AND cc.claim_number = ce.claim_number
                JOIN lidar_products lp ON ee.product_id = lp.id
                WHERE cc.id = $1
                """,
                chart_id,
            )

        return [
            ElementEvidence(
                element_id=row["elem_id"],
                product_id=row["product_id"],
                product_name=row["product_name"],
                evidence_text=row["evidence_text"],
                evidence_type=EvidenceType(row["evidence_type"]),
                evidence_strength=EvidenceStrength(row["evidence_strength"]),
                source_type=row["source_type"] or "",
                reliability_score=row["reliability_score"] or 0.0,
                citation="",  # Would regenerate
                reference_id=row["reference_id"],
                page_section=row["page_section"],
                figure_number=row["figure_number"],
                reasoning=row["reasoning"],
                original_text=row["original_text"],
                english_translation=row["english_translation"],
            )
            for row in rows
        ]

    async def list_charts(
        self, patent_number: Optional[str] = None, limit: int = 50
    ) -> list[dict]:
        """List claim charts."""
        async with self.pool.acquire() as conn:
            if patent_number:
                rows = await conn.fetch(
                    """
                    SELECT cc.*, lp.name as product_name, lp.manufacturer
                    FROM claim_charts cc
                    JOIN lidar_products lp ON cc.product_id = lp.id
                    WHERE cc.patent_number = $1
                    ORDER BY cc.created_at DESC
                    LIMIT $2
                    """,
                    patent_number,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT cc.*, lp.name as product_name, lp.manufacturer
                    FROM claim_charts cc
                    JOIN lidar_products lp ON cc.product_id = lp.id
                    ORDER BY cc.created_at DESC
                    LIMIT $1
                    """,
                    limit,
                )

        return [
            {
                "id": str(row["id"]),
                "patent_number": row["patent_number"],
                "claim_number": row["claim_number"],
                "product_name": row["product_name"],
                "manufacturer": row["manufacturer"],
                "overall_score": row["overall_score"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]

    # =========================================================================
    # Enhanced methods with EvidenceSynthesizer integration
    # =========================================================================

    async def generate_chart_with_synthesis(
        self,
        patent_number: str,
        claim_text: str,
        claim_number: int,
        products: list[dict],
        sources: list[dict],
    ) -> dict:
        """
        Generate claim charts for multiple products using the EvidenceSynthesizer.

        This method provides enhanced analysis by:
        - Using multi-source evidence aggregation
        - Calculating confidence scores based on source reliability
        - Providing detailed claim element coverage analysis
        - Identifying gaps in evidence

        Args:
            patent_number: Patent number
            claim_text: Full text of the claim
            claim_number: Claim number
            products: List of product dictionaries to analyze
            sources: List of source documents/references

        Returns:
            Dict with synthesis result and claim charts
        """
        try:
            from src.services.evidence_synthesizer import (
                get_evidence_synthesizer,
                SynthesisResult,
            )

            # Get evidence synthesizer
            synthesizer = await get_evidence_synthesizer(
                pool=self.pool,
                use_llm=True,
            )

            # Run synthesis across all products
            synthesis_result = await synthesizer.synthesize_evidence(
                patent_number=patent_number,
                claim_text=claim_text,
                claim_number=claim_number,
                products=products,
                sources=sources,
            )

            # Convert synthesis to claim charts
            charts = []
            for product_synthesis in synthesis_result.product_syntheses:
                # Create ClaimChart from synthesis
                elements = []
                for synth_element in synthesis_result.claim_elements:
                    elements.append(ClaimElement(
                        element_id=synth_element.id,
                        claim_number=claim_number,
                        claim_text=synth_element.text,
                        normalized_text=synth_element.text[:500],
                        keywords=synth_element.keywords,
                    ))

                # Convert evidence mappings
                evidence_mappings = []
                for mapping in product_synthesis.element_mappings:
                    # Map synthesis strength to EvidenceStrength
                    if mapping.evidence_strength.value == "strong":
                        strength = EvidenceStrength.STRONG
                    elif mapping.evidence_strength.value == "moderate":
                        strength = EvidenceStrength.MODERATE
                    elif mapping.evidence_strength.value == "weak":
                        strength = EvidenceStrength.WEAK
                    else:
                        strength = EvidenceStrength.WEAK

                    # Determine evidence type
                    if mapping.confidence_score >= 0.8:
                        evidence_type = EvidenceType.EXPLICIT
                    elif mapping.confidence_score >= 0.5:
                        evidence_type = EvidenceType.IMPLICIT
                    else:
                        evidence_type = EvidenceType.INFERENCE

                    evidence_mappings.append(ElementEvidence(
                        element_id=mapping.element_id,
                        product_id=uuid.uuid4(),
                        product_name=product_synthesis.product_name,
                        evidence_text=mapping.product_evidence[:500],
                        evidence_type=evidence_type,
                        evidence_strength=strength,
                        source_type="synthesized",
                        reliability_score=mapping.confidence_score,
                        citation=f"Synthesized from {len(mapping.sources)} sources",
                        reasoning=mapping.reasoning,
                    ))

                # Collect gaps
                gaps = []
                for mapping in product_synthesis.element_mappings:
                    gaps.extend(mapping.gaps)

                chart = ClaimChart(
                    id=uuid.uuid4(),
                    patent_number=patent_number,
                    claim_number=claim_number,
                    product_id=uuid.uuid4(),
                    product_name=product_synthesis.product_name,
                    manufacturer=product_synthesis.manufacturer,
                    elements=elements,
                    evidence_mappings=evidence_mappings,
                    overall_score=product_synthesis.overall_score,
                    gaps=gaps,
                    created_at=datetime.utcnow(),
                )

                charts.append(chart)

            return {
                "patent_number": patent_number,
                "claim_number": claim_number,
                "synthesis_result": synthesis_result.to_dict(),
                "charts": [c.to_dict() for c in charts],
                "best_matches": synthesis_result.best_matches,
                "coverage_summary": synthesis_result.coverage_summary,
            }

        except ImportError:
            # Fall back to basic chart generation if synthesizer not available
            return {
                "patent_number": patent_number,
                "claim_number": claim_number,
                "error": "EvidenceSynthesizer not available",
                "charts": [],
            }

    async def generate_batch_charts(
        self,
        patent_number: str,
        products: list[dict],
        claim_number: int = 1,
    ) -> list[ClaimChart]:
        """
        Generate claim charts for multiple products.

        Convenience method for batch processing.

        Args:
            patent_number: Patent number
            products: List of product dictionaries
            claim_number: Claim number (default: 1)

        Returns:
            List of ClaimChart instances
        """
        charts = []

        # Get claim text
        claim_text = await self._get_claim_text(patent_number, claim_number)
        if not claim_text:
            return charts

        # Parse elements once
        elements = await self._get_elements(patent_number, claim_number)
        if not elements:
            elements = await self.parse_claim_to_elements(
                patent_number, claim_number, claim_text
            )

        # Generate chart for each product
        for product in products:
            try:
                # Create or get product in database
                product_spec = await self.product_service.search_products(
                    query=product.get("name", ""),
                    limit=1,
                )

                if product_spec:
                    product_id = uuid.uuid4()  # Would get from product_spec
                    chart = await self.generate_chart(
                        patent_number=patent_number,
                        product_id=product_id,
                        claim_number=claim_number,
                    )
                    charts.append(chart)

            except Exception as e:
                # Log error but continue with other products
                pass

        return charts


# Factory function
async def get_claim_chart_service(
    pool: asyncpg.Pool,
    qdrant: AsyncQdrantClient,
) -> ClaimChartService:
    """
    Get a ClaimChartService instance.

    Args:
        pool: asyncpg connection pool
        qdrant: Qdrant client

    Returns:
        ClaimChartService instance
    """
    from src.services.reference_tracker import get_reference_tracker
    from src.services.product_database_service import get_product_database_service

    ref_tracker = await get_reference_tracker(pool)
    product_service = await get_product_database_service(pool, qdrant)

    service = ClaimChartService(pool, qdrant, ref_tracker, product_service)
    await service.ensure_tables()

    return service
