"""
Evidence Synthesizer Service

Maps findings from multiple sources to patent claim elements with:
- Multi-source evidence aggregation
- Confidence scoring based on source reliability
- Claim element coverage analysis
- Gap identification for incomplete evidence

Implements EoU (Evidence of Use) methodology for patent infringement analysis.
"""

import asyncio
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import asyncpg
import structlog

logger = structlog.get_logger(__name__)


class EvidenceStrength(str, Enum):
    """Strength of evidence for a claim element."""
    STRONG = "strong"  # Direct match with high-reliability source
    MODERATE = "moderate"  # Likely match or indirect evidence
    WEAK = "weak"  # Possible match, needs verification
    NONE = "none"  # No evidence found


class ClaimElementType(str, Enum):
    """Types of claim elements for categorization."""
    STRUCTURAL = "structural"  # Physical components, structure
    FUNCTIONAL = "functional"  # Functions, operations, methods
    PARAMETER = "parameter"  # Numerical specifications, ranges
    RELATIONSHIP = "relationship"  # Connections, interactions between components
    MATERIAL = "material"  # Materials, substances
    METHOD_STEP = "method_step"  # Steps in a method claim


@dataclass
class ClaimElement:
    """Represents a single element of a patent claim."""
    id: str
    claim_number: int
    element_index: int
    element_type: ClaimElementType
    text: str
    keywords: list[str] = field(default_factory=list)
    requires_all_of: list[str] = field(default_factory=list)  # AND relationship
    requires_any_of: list[str] = field(default_factory=list)  # OR relationship

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "claim_number": self.claim_number,
            "element_index": self.element_index,
            "element_type": self.element_type.value,
            "text": self.text,
            "keywords": self.keywords,
        }


@dataclass
class EvidenceSource:
    """A source of evidence for a claim element."""
    source_id: str
    source_url: str
    source_type: str
    title: str
    reliability_score: float
    content_excerpt: str
    page_reference: Optional[str] = None
    access_date: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "source_id": self.source_id,
            "source_url": self.source_url,
            "source_type": self.source_type,
            "title": self.title,
            "reliability_score": self.reliability_score,
            "content_excerpt": self.content_excerpt[:200],
            "page_reference": self.page_reference,
            "access_date": self.access_date.isoformat(),
        }


@dataclass
class EvidenceMapping:
    """Maps evidence to a claim element."""
    element_id: str
    product_name: str
    product_manufacturer: str
    evidence_strength: EvidenceStrength
    confidence_score: float  # 0.0 to 1.0
    sources: list[EvidenceSource] = field(default_factory=list)
    product_evidence: str = ""  # How the product implements this element
    reasoning: str = ""  # Technical reasoning for the mapping
    gaps: list[str] = field(default_factory=list)  # What's missing

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "element_id": self.element_id,
            "product_name": self.product_name,
            "product_manufacturer": self.product_manufacturer,
            "evidence_strength": self.evidence_strength.value,
            "confidence_score": self.confidence_score,
            "sources_count": len(self.sources),
            "sources": [s.to_dict() for s in self.sources],
            "product_evidence": self.product_evidence,
            "reasoning": self.reasoning,
            "gaps": self.gaps,
        }


@dataclass
class ProductSynthesis:
    """Synthesized evidence for a single product."""
    product_name: str
    manufacturer: str
    overall_match: str  # HIGH, MEDIUM, LOW, NONE
    overall_score: float
    element_mappings: list[EvidenceMapping] = field(default_factory=list)
    coverage_percentage: float = 0.0
    strong_elements: int = 0
    moderate_elements: int = 0
    weak_elements: int = 0
    missing_elements: int = 0
    total_sources: int = 0
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "product_name": self.product_name,
            "manufacturer": self.manufacturer,
            "overall_match": self.overall_match,
            "overall_score": self.overall_score,
            "coverage_percentage": self.coverage_percentage,
            "strong_elements": self.strong_elements,
            "moderate_elements": self.moderate_elements,
            "weak_elements": self.weak_elements,
            "missing_elements": self.missing_elements,
            "total_sources": self.total_sources,
            "element_mappings": [m.to_dict() for m in self.element_mappings],
            "summary": self.summary,
        }


@dataclass
class SynthesisResult:
    """Complete synthesis result for a patent."""
    patent_number: str
    claim_number: int
    synthesis_date: datetime = field(default_factory=datetime.now)
    claim_elements: list[ClaimElement] = field(default_factory=list)
    product_syntheses: list[ProductSynthesis] = field(default_factory=list)
    best_matches: list[dict] = field(default_factory=list)
    coverage_summary: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "patent_number": self.patent_number,
            "claim_number": self.claim_number,
            "synthesis_date": self.synthesis_date.isoformat(),
            "elements_count": len(self.claim_elements),
            "products_analyzed": len(self.product_syntheses),
            "claim_elements": [e.to_dict() for e in self.claim_elements],
            "product_syntheses": [p.to_dict() for p in self.product_syntheses],
            "best_matches": self.best_matches,
            "coverage_summary": self.coverage_summary,
        }


class EvidenceSynthesizer:
    """
    Synthesizes evidence from multiple sources to map to patent claim elements.

    Implements EoU methodology:
    1. Parse claims into elements
    2. For each product, gather evidence from all sources
    3. Map evidence to claim elements with confidence scoring
    4. Generate coverage analysis and identify gaps
    """

    # Evidence strength thresholds
    STRONG_THRESHOLD = 0.8
    MODERATE_THRESHOLD = 0.5
    WEAK_THRESHOLD = 0.3

    # Source type weights for confidence calculation
    SOURCE_WEIGHTS = {
        "official_site": 1.0,
        "datasheet": 0.95,
        "technical_doc": 0.90,
        "regulatory": 0.85,
        "patent": 0.80,
        "pdf": 0.75,
        "news": 0.50,
        "other": 0.40,
    }

    def __init__(
        self,
        pool: Optional[asyncpg.Pool] = None,
        use_llm: bool = True,
        output_dir: str = "data/synthesis",
    ):
        """
        Initialize the evidence synthesizer.

        Args:
            pool: Database connection pool
            use_llm: Whether to use LLM for evidence analysis
            output_dir: Directory for output files
        """
        self.pool = pool
        self.use_llm = use_llm
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._llm = None

    async def _get_llm(self):
        """Lazy load LLM client."""
        if self._llm is None and self.use_llm:
            try:
                from src.services.llm_client import get_llm_client
                self._llm = get_llm_client()
            except Exception as e:
                logger.warning(f"Could not initialize LLM: {e}")
        return self._llm

    async def parse_claim_elements(
        self,
        claim_text: str,
        claim_number: int = 1,
    ) -> list[ClaimElement]:
        """
        Parse a patent claim into distinct elements.

        Args:
            claim_text: Full text of the claim
            claim_number: Claim number

        Returns:
            List of ClaimElement instances
        """
        import re

        elements = []

        # Split on common claim element patterns
        # Claims typically use: "comprising:", "wherein", "a", "an", semicolons, etc.
        split_patterns = [
            r"(?:;\s*|\s+and\s+|\s+or\s+)",  # semicolons, and/or
            r"(?:\n\s*[a-z]\)\s*|\n\s*[ivx]+\.\s*)",  # a), b), i., ii.
            r"(?:\n\s*-\s*|\n\s*•\s*)",  # bullets
        ]

        # First, try to identify main structural components
        main_text = claim_text

        # Remove preamble (typically before "comprising:" or "including:")
        preamble_match = re.search(
            r"^(.+?)(?:comprising|including|consisting of):\s*",
            claim_text,
            re.IGNORECASE | re.DOTALL,
        )
        if preamble_match:
            # Add preamble as first element
            preamble = preamble_match.group(1).strip()
            elements.append(ClaimElement(
                id=f"C{claim_number}E1",
                claim_number=claim_number,
                element_index=1,
                element_type=ClaimElementType.STRUCTURAL,
                text=preamble,
                keywords=self._extract_keywords(preamble),
            ))
            main_text = claim_text[preamble_match.end():]

        # Split remaining text into elements
        # Simple approach: split on semicolons or numbered items
        parts = re.split(r";\s*|\n\s*(?:[a-z]\)|\d+\.)\s*", main_text)

        for i, part in enumerate(parts):
            part = part.strip()
            if not part or len(part) < 10:
                continue

            element_type = self._classify_element_type(part)
            element_index = len(elements) + 1

            elements.append(ClaimElement(
                id=f"C{claim_number}E{element_index}",
                claim_number=claim_number,
                element_index=element_index,
                element_type=element_type,
                text=part,
                keywords=self._extract_keywords(part),
            ))

        # If no elements found, treat whole claim as one element
        if not elements:
            elements.append(ClaimElement(
                id=f"C{claim_number}E1",
                claim_number=claim_number,
                element_index=1,
                element_type=ClaimElementType.STRUCTURAL,
                text=claim_text,
                keywords=self._extract_keywords(claim_text),
            ))

        logger.info(
            f"Parsed claim {claim_number} into {len(elements)} elements"
        )

        return elements

    def _classify_element_type(self, text: str) -> ClaimElementType:
        """Classify the type of claim element."""
        text_lower = text.lower()

        # Check for method steps
        if any(verb in text_lower for verb in [
            "receiving", "transmitting", "processing", "generating",
            "detecting", "calculating", "determining", "outputting",
        ]):
            return ClaimElementType.METHOD_STEP

        # Check for parameters
        if any(pattern in text_lower for pattern in [
            "range", "angle", "frequency", "wavelength", "rate",
            "resolution", "between", "at least", "greater than",
        ]):
            return ClaimElementType.PARAMETER

        # Check for functional elements
        if any(word in text_lower for word in [
            "configured to", "adapted to", "capable of", "operable to",
            "function", "operation",
        ]):
            return ClaimElementType.FUNCTIONAL

        # Check for relationships
        if any(word in text_lower for word in [
            "connected", "coupled", "associated", "communicat",
            "interface", "between", "relative to",
        ]):
            return ClaimElementType.RELATIONSHIP

        # Default to structural
        return ClaimElementType.STRUCTURAL

    def _extract_keywords(self, text: str) -> list[str]:
        """Extract technical keywords from text."""
        import re

        # LiDAR-specific keywords to look for
        lidar_keywords = {
            "lidar", "laser", "beam", "scanner", "detector", "photodiode",
            "wavelength", "905nm", "1550nm", "fov", "range", "resolution",
            "point cloud", "mems", "solid-state", "rotating", "flash",
            "spad", "apd", "sipm", "tof", "fmcw", "adas", "perception",
        }

        text_lower = text.lower()
        found_keywords = []

        # Check for LiDAR keywords
        for kw in lidar_keywords:
            if kw in text_lower:
                found_keywords.append(kw)

        # Extract noun phrases (simple approach)
        # Look for capitalized words or technical terms
        technical_patterns = [
            r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b",  # Capitalized phrases
            r"\b(\d+(?:\.\d+)?\s*(?:nm|m|°|Hz|mm|cm|MHz|GHz))\b",  # Measurements
        ]

        for pattern in technical_patterns:
            matches = re.findall(pattern, text)
            found_keywords.extend(matches[:5])

        return list(set(found_keywords))[:15]

    async def synthesize_evidence(
        self,
        patent_number: str,
        claim_text: str,
        claim_number: int,
        products: list[dict],
        sources: list[dict],
    ) -> SynthesisResult:
        """
        Synthesize evidence from multiple sources for all products.

        Args:
            patent_number: Patent number
            claim_text: Claim text to analyze
            claim_number: Claim number
            products: List of products to analyze
            sources: List of source documents/references

        Returns:
            SynthesisResult with all product syntheses
        """
        logger.info(
            f"Starting evidence synthesis for {patent_number} claim {claim_number}",
            products_count=len(products),
            sources_count=len(sources),
        )

        # Parse claim into elements
        elements = await self.parse_claim_elements(claim_text, claim_number)

        # Synthesize for each product
        product_syntheses = []
        for product in products:
            synthesis = await self._synthesize_product(
                product=product,
                elements=elements,
                sources=sources,
                claim_number=claim_number,
            )
            product_syntheses.append(synthesis)

        # Sort by overall score
        product_syntheses.sort(key=lambda x: x.overall_score, reverse=True)

        # Generate best matches
        best_matches = [
            {
                "product": s.product_name,
                "manufacturer": s.manufacturer,
                "score": s.overall_score,
                "match_level": s.overall_match,
            }
            for s in product_syntheses[:5]
        ]

        # Generate coverage summary
        coverage_summary = self._generate_coverage_summary(
            elements=elements,
            syntheses=product_syntheses,
        )

        result = SynthesisResult(
            patent_number=patent_number,
            claim_number=claim_number,
            claim_elements=elements,
            product_syntheses=product_syntheses,
            best_matches=best_matches,
            coverage_summary=coverage_summary,
        )

        # Save result
        await self._save_synthesis_result(result)

        return result

    async def _synthesize_product(
        self,
        product: dict,
        elements: list[ClaimElement],
        sources: list[dict],
        claim_number: int,
    ) -> ProductSynthesis:
        """
        Synthesize evidence for a single product.

        Args:
            product: Product information
            elements: Claim elements to map
            sources: Available sources
            claim_number: Claim number

        Returns:
            ProductSynthesis with all evidence mappings
        """
        product_name = product.get("name", "Unknown Product")
        manufacturer = product.get("manufacturer", "Unknown")

        logger.debug(f"Synthesizing evidence for {product_name}")

        # Find relevant sources for this product
        product_sources = self._find_relevant_sources(product, sources)

        # Map each element
        element_mappings = []
        for element in elements:
            mapping = await self._map_element_to_product(
                element=element,
                product=product,
                sources=product_sources,
            )
            element_mappings.append(mapping)

        # Calculate statistics
        strong = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.STRONG)
        moderate = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.MODERATE)
        weak = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.WEAK)
        missing = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.NONE)

        total_elements = len(elements)
        covered_elements = total_elements - missing
        coverage = (covered_elements / total_elements * 100) if total_elements > 0 else 0

        # Calculate overall score
        overall_score = self._calculate_overall_score(element_mappings)

        # Determine match level
        if overall_score >= 0.8:
            overall_match = "HIGH"
        elif overall_score >= 0.5:
            overall_match = "MEDIUM"
        elif overall_score >= 0.3:
            overall_match = "LOW"
        else:
            overall_match = "NONE"

        # Generate summary
        summary = await self._generate_synthesis_summary(
            product_name=product_name,
            manufacturer=manufacturer,
            element_mappings=element_mappings,
            overall_score=overall_score,
        )

        return ProductSynthesis(
            product_name=product_name,
            manufacturer=manufacturer,
            overall_match=overall_match,
            overall_score=overall_score,
            element_mappings=element_mappings,
            coverage_percentage=coverage,
            strong_elements=strong,
            moderate_elements=moderate,
            weak_elements=weak,
            missing_elements=missing,
            total_sources=len(product_sources),
            summary=summary,
        )

    def _find_relevant_sources(
        self,
        product: dict,
        sources: list[dict],
    ) -> list[dict]:
        """Find sources relevant to a specific product."""
        product_name = product.get("name", "").lower()
        manufacturer = product.get("manufacturer", "").lower()
        product_url = product.get("source_url", "")

        relevant = []
        for source in sources:
            source_content = (
                source.get("title", "") +
                source.get("content", "") +
                source.get("url", "")
            ).lower()

            # Check relevance
            if (
                product_name and product_name in source_content
                or manufacturer and manufacturer in source_content
                or product_url and product_url == source.get("url", "")
            ):
                relevant.append(source)

        return relevant or sources[:5]  # Fall back to first 5 sources

    async def _map_element_to_product(
        self,
        element: ClaimElement,
        product: dict,
        sources: list[dict],
    ) -> EvidenceMapping:
        """
        Map a single claim element to a product with evidence.

        Args:
            element: Claim element to map
            product: Product information
            sources: Relevant sources

        Returns:
            EvidenceMapping with confidence and sources
        """
        product_name = product.get("name", "Unknown")
        manufacturer = product.get("manufacturer", "Unknown")

        # Gather evidence from sources
        evidence_sources = []
        evidence_texts = []

        for source in sources:
            # Check if element keywords appear in source
            source_text = (
                source.get("content", "") +
                source.get("title", "")
            ).lower()

            keyword_matches = sum(
                1 for kw in element.keywords
                if kw.lower() in source_text
            )

            if keyword_matches > 0 or any(
                word in source_text
                for word in element.text.lower().split()[:5]
            ):
                evidence_sources.append(EvidenceSource(
                    source_id=hashlib.md5(
                        source.get("url", str(uuid.uuid4())).encode()
                    ).hexdigest()[:12],
                    source_url=source.get("url", ""),
                    source_type=source.get("source_type", "other"),
                    title=source.get("title", ""),
                    reliability_score=source.get("reliability_score", 0.5),
                    content_excerpt=source.get("content", "")[:300],
                ))
                evidence_texts.append(source.get("content", "")[:200])

        # Calculate confidence based on sources
        confidence = self._calculate_element_confidence(
            element=element,
            sources=evidence_sources,
            product=product,
        )

        # Determine evidence strength
        if confidence >= self.STRONG_THRESHOLD:
            strength = EvidenceStrength.STRONG
        elif confidence >= self.MODERATE_THRESHOLD:
            strength = EvidenceStrength.MODERATE
        elif confidence >= self.WEAK_THRESHOLD:
            strength = EvidenceStrength.WEAK
        else:
            strength = EvidenceStrength.NONE

        # Generate product evidence and reasoning
        product_evidence = ""
        reasoning = ""

        if evidence_sources:
            product_evidence = f"Found in {len(evidence_sources)} source(s)"
            reasoning = f"Keywords matched: {', '.join(element.keywords[:5])}"
        else:
            product_evidence = "No direct evidence found"
            reasoning = "No sources mention this element"

        # Use LLM for better reasoning if available
        if self.use_llm and evidence_texts:
            llm_result = await self._llm_analyze_evidence(
                element=element,
                product=product,
                evidence_texts=evidence_texts,
            )
            if llm_result:
                product_evidence = llm_result.get("evidence", product_evidence)
                reasoning = llm_result.get("reasoning", reasoning)
                # Adjust confidence based on LLM analysis
                llm_confidence = llm_result.get("confidence", confidence)
                confidence = (confidence + llm_confidence) / 2

        # Identify gaps
        gaps = []
        if strength == EvidenceStrength.NONE:
            gaps.append(f"No evidence found for element: {element.text[:50]}...")
        elif strength == EvidenceStrength.WEAK:
            gaps.append(f"Weak evidence for element: {element.text[:50]}...")

        return EvidenceMapping(
            element_id=element.id,
            product_name=product_name,
            product_manufacturer=manufacturer,
            evidence_strength=strength,
            confidence_score=confidence,
            sources=evidence_sources,
            product_evidence=product_evidence,
            reasoning=reasoning,
            gaps=gaps,
        )

    def _calculate_element_confidence(
        self,
        element: ClaimElement,
        sources: list[EvidenceSource],
        product: dict,
    ) -> float:
        """Calculate confidence score for element mapping."""
        if not sources:
            return 0.0

        # Base confidence from sources
        source_scores = []
        for source in sources:
            weight = self.SOURCE_WEIGHTS.get(source.source_type, 0.4)
            source_scores.append(source.reliability_score * weight)

        base_confidence = max(source_scores) if source_scores else 0.0

        # Boost for multiple sources
        if len(sources) > 1:
            base_confidence = min(base_confidence * 1.2, 1.0)
        if len(sources) > 3:
            base_confidence = min(base_confidence * 1.1, 1.0)

        # Check product specifications
        product_specs = product.get("specifications", {})
        if product_specs:
            # Check if any keywords match product specs
            spec_text = " ".join(str(v) for v in product_specs.values()).lower()
            keyword_matches = sum(
                1 for kw in element.keywords
                if kw.lower() in spec_text
            )
            if keyword_matches > 0:
                base_confidence = min(base_confidence + 0.1 * keyword_matches, 1.0)

        return round(base_confidence, 2)

    def _calculate_overall_score(
        self,
        mappings: list[EvidenceMapping],
    ) -> float:
        """Calculate overall score from element mappings."""
        if not mappings:
            return 0.0

        # Weight by element position (earlier elements often more important)
        total_weight = 0.0
        weighted_score = 0.0

        for i, mapping in enumerate(mappings):
            # Higher weight for earlier elements
            weight = 1.0 / (1 + i * 0.1)
            total_weight += weight
            weighted_score += mapping.confidence_score * weight

        return round(weighted_score / total_weight, 2) if total_weight > 0 else 0.0

    async def _llm_analyze_evidence(
        self,
        element: ClaimElement,
        product: dict,
        evidence_texts: list[str],
    ) -> Optional[dict]:
        """Use LLM to analyze evidence for element mapping."""
        llm = await self._get_llm()
        if not llm:
            return None

        try:
            prompt = f"""Analyze if this product implements the patent claim element.

CLAIM ELEMENT:
{element.text}

PRODUCT:
{product.get('name', 'Unknown')} by {product.get('manufacturer', 'Unknown')}

EVIDENCE FROM SOURCES:
{chr(10).join(evidence_texts[:3])}

Provide:
1. Evidence: How the product implements this element (or why not)
2. Confidence: 0.0-1.0 score
3. Reasoning: Technical explanation

Respond in JSON:
{{"evidence": "...", "confidence": 0.0, "reasoning": "..."}}"""

            response = await llm.generate(prompt, max_tokens=500)
            response_text = response.content if hasattr(response, "content") else str(response)

            # Parse JSON
            import json
            import re
            json_match = re.search(r"\{[\s\S]*\}", response_text)
            if json_match:
                return json.loads(json_match.group())

        except Exception as e:
            logger.debug(f"LLM analysis failed: {e}")

        return None

    async def _generate_synthesis_summary(
        self,
        product_name: str,
        manufacturer: str,
        element_mappings: list[EvidenceMapping],
        overall_score: float,
    ) -> str:
        """Generate a summary of the synthesis for a product."""
        strong = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.STRONG)
        moderate = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.MODERATE)
        weak = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.WEAK)
        missing = sum(1 for m in element_mappings if m.evidence_strength == EvidenceStrength.NONE)

        summary = f"""Product: {product_name} ({manufacturer})
Overall Score: {overall_score:.2f}
Evidence Summary:
- Strong matches: {strong} elements
- Moderate matches: {moderate} elements
- Weak matches: {weak} elements
- Missing evidence: {missing} elements"""

        return summary

    def _generate_coverage_summary(
        self,
        elements: list[ClaimElement],
        syntheses: list[ProductSynthesis],
    ) -> dict:
        """Generate coverage summary across all products."""
        summary = {
            "total_elements": len(elements),
            "products_analyzed": len(syntheses),
            "element_coverage": {},
            "best_covered_elements": [],
            "worst_covered_elements": [],
        }

        # Track coverage per element
        for element in elements:
            element_scores = []
            for synthesis in syntheses:
                mapping = next(
                    (m for m in synthesis.element_mappings if m.element_id == element.id),
                    None,
                )
                if mapping:
                    element_scores.append(mapping.confidence_score)

            avg_coverage = sum(element_scores) / len(element_scores) if element_scores else 0
            summary["element_coverage"][element.id] = {
                "text": element.text[:50] + "...",
                "average_score": round(avg_coverage, 2),
                "max_score": max(element_scores) if element_scores else 0,
            }

        # Identify best and worst covered elements
        sorted_elements = sorted(
            summary["element_coverage"].items(),
            key=lambda x: x[1]["average_score"],
            reverse=True,
        )

        summary["best_covered_elements"] = [e[0] for e in sorted_elements[:3]]
        summary["worst_covered_elements"] = [e[0] for e in sorted_elements[-3:]]

        return summary

    async def _save_synthesis_result(
        self,
        result: SynthesisResult,
    ) -> str:
        """Save synthesis result to file."""
        import json

        # Save JSON
        json_path = self.output_dir / f"{result.patent_number}_C{result.claim_number}_synthesis.json"
        with open(json_path, "w") as f:
            json.dump(result.to_dict(), f, indent=2)

        # Save markdown summary
        md_path = self.output_dir / f"{result.patent_number}_C{result.claim_number}_synthesis.md"
        md_content = self._generate_markdown_report(result)
        md_path.write_text(md_content)

        return str(json_path)

    def _generate_markdown_report(self, result: SynthesisResult) -> str:
        """Generate markdown report from synthesis result."""
        lines = [
            f"# Evidence Synthesis Report",
            f"\n**Patent:** {result.patent_number}",
            f"**Claim:** {result.claim_number}",
            f"**Generated:** {result.synthesis_date.strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Products Analyzed:** {len(result.product_syntheses)}",
            "",
            "---",
            "",
            "## Best Matches",
            "",
            "| Rank | Product | Manufacturer | Score | Match Level |",
            "|------|---------|--------------|-------|-------------|",
        ]

        for i, match in enumerate(result.best_matches, 1):
            lines.append(
                f"| {i} | {match['product']} | {match['manufacturer']} | "
                f"{match['score']:.2f} | {match['match_level']} |"
            )

        lines.extend(["", "---", "", "## Claim Elements", ""])

        for element in result.claim_elements:
            lines.append(f"### {element.id}: {element.element_type.value}")
            lines.append(f"*{element.text[:200]}...*")
            lines.append(f"**Keywords:** {', '.join(element.keywords[:5])}")
            lines.append("")

        lines.extend(["---", "", "## Product Analysis", ""])

        for synthesis in result.product_syntheses[:10]:  # Limit to 10
            lines.append(f"### {synthesis.product_name} ({synthesis.manufacturer})")
            lines.append(f"**Overall Score:** {synthesis.overall_score:.2f}")
            lines.append(f"**Match Level:** {synthesis.overall_match}")
            lines.append(f"**Coverage:** {synthesis.coverage_percentage:.1f}%")
            lines.append("")
            lines.append("| Element | Strength | Confidence |")
            lines.append("|---------|----------|------------|")

            for mapping in synthesis.element_mappings:
                lines.append(
                    f"| {mapping.element_id} | {mapping.evidence_strength.value} | "
                    f"{mapping.confidence_score:.2f} |"
                )

            lines.extend(["", synthesis.summary, "", "---", ""])

        return "\n".join(lines)


# Factory function
async def get_evidence_synthesizer(
    pool: Optional[asyncpg.Pool] = None,
    use_llm: bool = True,
) -> EvidenceSynthesizer:
    """
    Get an EvidenceSynthesizer instance.

    Args:
        pool: Database connection pool
        use_llm: Whether to use LLM for analysis

    Returns:
        EvidenceSynthesizer instance
    """
    return EvidenceSynthesizer(pool=pool, use_llm=use_llm)
