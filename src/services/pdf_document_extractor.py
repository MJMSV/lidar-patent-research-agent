"""
PDF Document Extractor Service

Structured extraction from PDF documents including:
- Technical datasheets (specifications, tables, figures)
- Patent documents (claims, descriptions, figures)
- Regulatory documents (standards, requirements, compliance info)

Features:
- Table extraction using pdfplumber
- Figure/image extraction using PyMuPDF
- Text structure analysis
- Specification pattern matching
- LLM-assisted interpretation for complex content
"""

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


class PDFDocumentType(str, Enum):
    """Type of PDF document for specialized extraction."""
    DATASHEET = "datasheet"
    PATENT = "patent"
    REGULATORY = "regulatory"
    WHITEPAPER = "whitepaper"
    PRESENTATION = "presentation"
    UNKNOWN = "unknown"


@dataclass
class ExtractedTable:
    """Represents a table extracted from PDF."""
    page_number: int
    table_index: int
    headers: list[str]
    rows: list[list[str]]
    caption: str = ""
    context: str = ""  # Surrounding text

    def to_markdown(self) -> str:
        """Convert table to markdown format."""
        if not self.headers and not self.rows:
            return ""

        lines = []
        if self.caption:
            lines.append(f"**{self.caption}**\n")

        # Headers
        if self.headers:
            lines.append("| " + " | ".join(str(h) for h in self.headers) + " |")
            lines.append("| " + " | ".join("---" for _ in self.headers) + " |")
        elif self.rows:
            # Use first row as header
            lines.append("| " + " | ".join(str(c) for c in self.rows[0]) + " |")
            lines.append("| " + " | ".join("---" for _ in self.rows[0]) + " |")
            self.rows = self.rows[1:]

        # Data rows
        for row in self.rows:
            lines.append("| " + " | ".join(str(c) for c in row) + " |")

        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "page_number": self.page_number,
            "table_index": self.table_index,
            "headers": self.headers,
            "rows": self.rows,
            "caption": self.caption,
            "context": self.context,
        }


@dataclass
class ExtractedFigure:
    """Represents a figure/image extracted from PDF."""
    page_number: int
    figure_index: int
    image_path: Optional[str] = None
    image_bytes: Optional[bytes] = None
    caption: str = ""
    description: str = ""
    width: int = 0
    height: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary (excluding raw bytes)."""
        return {
            "page_number": self.page_number,
            "figure_index": self.figure_index,
            "image_path": self.image_path,
            "caption": self.caption,
            "description": self.description,
            "width": self.width,
            "height": self.height,
        }


@dataclass
class ExtractedSpecification:
    """A single technical specification extracted from document."""
    name: str
    value: str
    unit: str = ""
    category: str = ""
    confidence: float = 1.0
    source_page: int = 0
    source_context: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "category": self.category,
            "confidence": self.confidence,
            "source_page": self.source_page,
        }


@dataclass
class PatentSection:
    """Section from a patent document."""
    section_type: str  # abstract, claims, description, figures
    content: str
    start_page: int
    end_page: int
    subsections: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "section_type": self.section_type,
            "content": self.content[:1000] + "..." if len(self.content) > 1000 else self.content,
            "full_length": len(self.content),
            "start_page": self.start_page,
            "end_page": self.end_page,
            "subsections": self.subsections,
        }


@dataclass
class RegulatoryRequirement:
    """A regulatory requirement extracted from standards document."""
    requirement_id: str
    title: str
    description: str
    category: str = ""
    compliance_level: str = ""  # mandatory, recommended, optional
    test_method: str = ""
    source_section: str = ""
    source_page: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "requirement_id": self.requirement_id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "compliance_level": self.compliance_level,
            "test_method": self.test_method,
            "source_section": self.source_section,
            "source_page": self.source_page,
        }


@dataclass
class PDFExtractionResult:
    """Complete result of PDF extraction."""
    # Metadata
    file_path: str
    file_name: str
    document_type: PDFDocumentType
    extracted_at: datetime = field(default_factory=datetime.now)
    content_hash: str = ""

    # Basic content
    title: str = ""
    author: str = ""
    creation_date: str = ""
    page_count: int = 0
    full_text: str = ""

    # Structured content
    tables: list[ExtractedTable] = field(default_factory=list)
    figures: list[ExtractedFigure] = field(default_factory=list)
    specifications: list[ExtractedSpecification] = field(default_factory=list)

    # Document-type specific
    patent_sections: list[PatentSection] = field(default_factory=list)
    regulatory_requirements: list[RegulatoryRequirement] = field(default_factory=list)

    # Analysis
    summary: str = ""
    key_findings: list[str] = field(default_factory=list)
    reliability_score: float = 0.8
    extraction_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to serializable dictionary."""
        return {
            "file_path": self.file_path,
            "file_name": self.file_name,
            "document_type": self.document_type.value,
            "extracted_at": self.extracted_at.isoformat(),
            "content_hash": self.content_hash,
            "title": self.title,
            "author": self.author,
            "creation_date": self.creation_date,
            "page_count": self.page_count,
            "full_text_length": len(self.full_text),
            "tables_count": len(self.tables),
            "figures_count": len(self.figures),
            "specifications_count": len(self.specifications),
            "tables": [t.to_dict() for t in self.tables],
            "specifications": [s.to_dict() for s in self.specifications],
            "patent_sections": [p.to_dict() for p in self.patent_sections],
            "regulatory_requirements": [r.to_dict() for r in self.regulatory_requirements],
            "summary": self.summary,
            "key_findings": self.key_findings,
            "reliability_score": self.reliability_score,
            "extraction_notes": self.extraction_notes,
        }

    def to_markdown(self) -> str:
        """Generate markdown summary of extraction."""
        lines = [
            f"# PDF Extraction: {self.title or self.file_name}",
            "",
            f"**Document Type:** {self.document_type.value}",
            f"**Pages:** {self.page_count}",
            f"**Extracted:** {self.extracted_at.strftime('%Y-%m-%d %H:%M')}",
            "",
        ]

        if self.summary:
            lines.extend(["## Summary", "", self.summary, ""])

        if self.key_findings:
            lines.extend(["## Key Findings", ""])
            for finding in self.key_findings:
                lines.append(f"- {finding}")
            lines.append("")

        if self.specifications:
            lines.extend(["## Technical Specifications", ""])
            lines.append("| Specification | Value | Unit |")
            lines.append("|---------------|-------|------|")
            for spec in self.specifications:
                lines.append(f"| {spec.name} | {spec.value} | {spec.unit} |")
            lines.append("")

        if self.tables:
            lines.extend(["## Extracted Tables", ""])
            for i, table in enumerate(self.tables, 1):
                lines.append(f"### Table {i} (Page {table.page_number})")
                lines.append("")
                lines.append(table.to_markdown())
                lines.append("")

        if self.patent_sections:
            lines.extend(["## Patent Sections", ""])
            for section in self.patent_sections:
                lines.append(f"### {section.section_type.title()}")
                lines.append(f"Pages {section.start_page}-{section.end_page}")
                lines.append("")
                preview = section.content[:500] + "..." if len(section.content) > 500 else section.content
                lines.append(preview)
                lines.append("")

        if self.regulatory_requirements:
            lines.extend(["## Regulatory Requirements", ""])
            for req in self.regulatory_requirements:
                lines.append(f"### {req.requirement_id}: {req.title}")
                lines.append(f"**Compliance Level:** {req.compliance_level}")
                lines.append("")
                lines.append(req.description)
                lines.append("")

        return "\n".join(lines)


class PDFDocumentExtractor:
    """
    Extracts structured content from PDF documents.

    Specialized extraction for:
    - Datasheets: specifications, tables, performance data
    - Patents: claims, descriptions, figures
    - Regulatory: requirements, standards, compliance info
    """

    # Specification patterns for LiDAR datasheets
    LIDAR_SPEC_PATTERNS = {
        "range": [
            r"(?:max(?:imum)?\.?\s*)?range[:\s]+(\d+(?:\.\d+)?)\s*(m|meter|km)?",
            r"detection\s+range[:\s]+(\d+(?:\.\d+)?)\s*(m|meter)?",
            r"(\d+(?:\.\d+)?)\s*(m|meter)\s+(?:max(?:imum)?\.?\s*)?range",
        ],
        "fov_horizontal": [
            r"h(?:orizontal)?\.?\s*fov[:\s]+(\d+(?:\.\d+)?)\s*°?",
            r"fov\s*\(?h(?:orizontal)?\)?[:\s]+(\d+(?:\.\d+)?)\s*°?",
            r"(\d+(?:\.\d+)?)\s*°?\s*h(?:orizontal)?\.?\s*fov",
        ],
        "fov_vertical": [
            r"v(?:ertical)?\.?\s*fov[:\s]+(\d+(?:\.\d+)?)\s*°?",
            r"fov\s*\(?v(?:ertical)?\)?[:\s]+(\d+(?:\.\d+)?)\s*°?",
            r"(\d+(?:\.\d+)?)\s*°?\s*v(?:ertical)?\.?\s*fov",
        ],
        "resolution_angular": [
            r"angular\s+resolution[:\s]+(\d+(?:\.\d+)?)\s*°?",
            r"resolution[:\s]+(\d+(?:\.\d+)?)\s*°",
        ],
        "points_per_second": [
            r"(\d+(?:\.\d+)?)\s*(?:M|million)?\s*points?/s(?:ec(?:ond)?)?",
            r"point\s+rate[:\s]+(\d+(?:\.\d+)?)\s*(?:M|million)?",
        ],
        "wavelength": [
            r"wavelength[:\s]+(\d+)\s*nm",
            r"(\d+)\s*nm\s+(?:laser|wavelength)",
            r"laser[:\s]+(\d+)\s*nm",
        ],
        "laser_class": [
            r"(?:laser\s+)?class[:\s]+(\d+[A-Z]?)",
            r"class\s+(\d+[A-Z]?)\s+laser",
            r"eye[- ]safe.*?class\s+(\d+)",
        ],
        "power_consumption": [
            r"power(?:\s+consumption)?[:\s]+(\d+(?:\.\d+)?)\s*(W|watt)",
            r"(\d+(?:\.\d+)?)\s*(W|watt)\s+(?:typ(?:ical)?|max(?:imum)?)?",
        ],
        "weight": [
            r"weight[:\s]+(\d+(?:\.\d+)?)\s*(g|kg|gram|kilogram)",
            r"(\d+(?:\.\d+)?)\s*(g|kg)\s+weight",
        ],
        "operating_temp": [
            r"operating\s+temp(?:erature)?[:\s]+(-?\d+)\s*(?:to|~|-)\s*(-?\d+)\s*°?C?",
            r"temp(?:erature)?\s+range[:\s]+(-?\d+)\s*(?:to|~|-)\s*(-?\d+)\s*°?C?",
        ],
        "frame_rate": [
            r"frame\s+rate[:\s]+(\d+(?:\.\d+)?)\s*(?:Hz|fps)",
            r"(\d+(?:\.\d+)?)\s*(?:Hz|fps)\s+frame\s+rate",
        ],
        "channels": [
            r"(\d+)\s*(?:ch(?:annel)?s?|lines?|beams?)",
            r"channels?[:\s]+(\d+)",
        ],
    }

    # Patent section markers
    PATENT_SECTION_MARKERS = {
        "abstract": [r"abstract", r"summary\s+of\s+(?:the\s+)?invention"],
        "claims": [r"claims?", r"what\s+is\s+claimed"],
        "description": [r"detailed\s+description", r"description\s+of\s+(?:the\s+)?(?:preferred\s+)?embodiment"],
        "background": [r"background", r"field\s+of\s+(?:the\s+)?invention"],
        "figures": [r"brief\s+description\s+of\s+(?:the\s+)?(?:drawings?|figures?)"],
    }

    # Regulatory patterns
    REGULATORY_PATTERNS = {
        "requirement_id": [
            r"(?:section|clause|requirement|§)\s*(\d+(?:\.\d+)*)",
            r"(\d+(?:\.\d+)*)\s+",
        ],
        "compliance_level": [
            r"(shall|must|mandatory|required)",
            r"(should|recommended)",
            r"(may|optional)",
        ],
    }

    def __init__(
        self,
        output_dir: str = "data/pdf_extractions",
        use_llm: bool = True,
    ):
        """
        Initialize PDF extractor.

        Args:
            output_dir: Directory for saving extracted content
            use_llm: Whether to use LLM for complex interpretation
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.use_llm = use_llm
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

    def _detect_document_type(self, text: str, filename: str) -> PDFDocumentType:
        """Detect the type of PDF document."""
        text_lower = text.lower()
        filename_lower = filename.lower()

        # Check filename hints
        if any(x in filename_lower for x in ["datasheet", "spec", "product"]):
            return PDFDocumentType.DATASHEET
        if any(x in filename_lower for x in ["patent", "us", "ep", "wo"]):
            return PDFDocumentType.PATENT
        if any(x in filename_lower for x in ["iec", "iso", "standard", "regulation"]):
            return PDFDocumentType.REGULATORY
        if any(x in filename_lower for x in ["whitepaper", "white-paper"]):
            return PDFDocumentType.WHITEPAPER

        # Check content
        if "claims" in text_lower and "patent" in text_lower:
            return PDFDocumentType.PATENT
        if any(x in text_lower for x in ["specification", "datasheet", "technical data"]):
            return PDFDocumentType.DATASHEET
        if any(x in text_lower for x in ["iec ", "iso ", "shall comply", "standard"]):
            return PDFDocumentType.REGULATORY

        return PDFDocumentType.UNKNOWN

    def _compute_content_hash(self, content: bytes) -> str:
        """Compute SHA-256 hash of content."""
        return hashlib.sha256(content).hexdigest()

    async def extract_from_path(
        self,
        file_path: str | Path,
        document_type: Optional[PDFDocumentType] = None,
    ) -> PDFExtractionResult:
        """
        Extract content from a PDF file.

        Args:
            file_path: Path to PDF file
            document_type: Optional override for document type

        Returns:
            PDFExtractionResult with all extracted content
        """
        file_path = Path(file_path)

        if not file_path.exists():
            raise FileNotFoundError(f"PDF file not found: {file_path}")

        logger.info(f"Extracting PDF: {file_path.name}")

        # Read file content for hash
        with open(file_path, "rb") as f:
            content = f.read()
        content_hash = self._compute_content_hash(content)

        # Initialize result
        result = PDFExtractionResult(
            file_path=str(file_path),
            file_name=file_path.name,
            document_type=document_type or PDFDocumentType.UNKNOWN,
            content_hash=content_hash,
        )

        try:
            # Extract with PyMuPDF (fitz)
            result = await self._extract_with_pymupdf(file_path, result)
        except ImportError:
            logger.warning("PyMuPDF not available, trying pdfplumber only")
            result.extraction_notes.append("PyMuPDF not available")
        except Exception as e:
            logger.error(f"PyMuPDF extraction failed: {e}")
            result.extraction_notes.append(f"PyMuPDF error: {str(e)}")

        try:
            # Extract tables with pdfplumber
            result = await self._extract_tables_with_pdfplumber(file_path, result)
        except ImportError:
            logger.warning("pdfplumber not available")
            result.extraction_notes.append("pdfplumber not available")
        except Exception as e:
            logger.error(f"pdfplumber extraction failed: {e}")
            result.extraction_notes.append(f"pdfplumber error: {str(e)}")

        # Auto-detect document type if not specified
        if result.document_type == PDFDocumentType.UNKNOWN:
            result.document_type = self._detect_document_type(
                result.full_text, file_path.name
            )

        # Run specialized extraction based on type
        if result.document_type == PDFDocumentType.DATASHEET:
            result = await self._extract_datasheet_specs(result)
        elif result.document_type == PDFDocumentType.PATENT:
            result = await self._extract_patent_sections(result)
        elif result.document_type == PDFDocumentType.REGULATORY:
            result = await self._extract_regulatory_requirements(result)

        # Generate summary with LLM if available
        if self.use_llm and result.full_text:
            result = await self._generate_llm_summary(result)

        logger.info(
            f"Extraction complete: {len(result.tables)} tables, "
            f"{len(result.figures)} figures, {len(result.specifications)} specs"
        )

        return result

    async def _extract_with_pymupdf(
        self,
        file_path: Path,
        result: PDFExtractionResult,
    ) -> PDFExtractionResult:
        """Extract text and images using PyMuPDF."""
        import fitz

        doc = fitz.open(str(file_path))

        # Get metadata
        result.page_count = len(doc)
        metadata = doc.metadata
        result.title = metadata.get("title", "")
        result.author = metadata.get("author", "")
        result.creation_date = metadata.get("creationDate", "")

        # Extract text from all pages
        text_parts = []
        for page_num, page in enumerate(doc):
            text = page.get_text()
            text_parts.append(text)

            # Extract images
            images = page.get_images()
            for img_idx, img in enumerate(images):
                try:
                    xref = img[0]
                    base_image = doc.extract_image(xref)
                    if base_image:
                        image_bytes = base_image["image"]

                        # Save image
                        img_ext = base_image.get("ext", "png")
                        img_filename = f"{file_path.stem}_p{page_num + 1}_img{img_idx + 1}.{img_ext}"
                        img_path = self.output_dir / "images" / img_filename
                        img_path.parent.mkdir(parents=True, exist_ok=True)

                        with open(img_path, "wb") as f:
                            f.write(image_bytes)

                        result.figures.append(ExtractedFigure(
                            page_number=page_num + 1,
                            figure_index=img_idx + 1,
                            image_path=str(img_path),
                            image_bytes=image_bytes,
                            width=base_image.get("width", 0),
                            height=base_image.get("height", 0),
                        ))
                except Exception as e:
                    logger.debug(f"Could not extract image {img_idx} from page {page_num}: {e}")

        result.full_text = "\n\n".join(text_parts)
        doc.close()

        return result

    async def _extract_tables_with_pdfplumber(
        self,
        file_path: Path,
        result: PDFExtractionResult,
    ) -> PDFExtractionResult:
        """Extract tables using pdfplumber."""
        import pdfplumber

        with pdfplumber.open(str(file_path)) as pdf:
            for page_num, page in enumerate(pdf.pages):
                tables = page.extract_tables()

                for table_idx, table in enumerate(tables):
                    if not table or len(table) < 2:
                        continue

                    # First row as headers
                    headers = [str(cell) if cell else "" for cell in table[0]]
                    rows = [
                        [str(cell) if cell else "" for cell in row]
                        for row in table[1:]
                    ]

                    # Get surrounding text for context
                    text = page.extract_text() or ""
                    context = text[:200] if text else ""

                    result.tables.append(ExtractedTable(
                        page_number=page_num + 1,
                        table_index=table_idx + 1,
                        headers=headers,
                        rows=rows,
                        context=context,
                    ))

        return result

    async def _extract_datasheet_specs(
        self,
        result: PDFExtractionResult,
    ) -> PDFExtractionResult:
        """Extract technical specifications from datasheet."""
        text = result.full_text

        for spec_name, patterns in self.LIDAR_SPEC_PATTERNS.items():
            for pattern in patterns:
                matches = re.finditer(pattern, text, re.IGNORECASE)
                for match in matches:
                    try:
                        value = match.group(1)
                        unit = match.group(2) if len(match.groups()) > 1 else ""

                        # Skip if already found this spec
                        if any(s.name == spec_name for s in result.specifications):
                            continue

                        result.specifications.append(ExtractedSpecification(
                            name=spec_name,
                            value=value,
                            unit=unit or "",
                            category="lidar",
                            source_context=match.string[max(0, match.start() - 50):match.end() + 50],
                        ))
                        break  # Found this spec, move to next
                    except Exception as e:
                        logger.debug(f"Error extracting {spec_name}: {e}")

        # Also extract specs from tables
        for table in result.tables:
            await self._extract_specs_from_table(table, result)

        return result

    async def _extract_specs_from_table(
        self,
        table: ExtractedTable,
        result: PDFExtractionResult,
    ) -> None:
        """Extract specifications from a table structure."""
        # Look for parameter-value tables
        spec_keywords = [
            "specification", "parameter", "characteristic", "item",
            "feature", "property", "metric"
        ]

        # Check if this looks like a spec table
        headers_lower = [h.lower() for h in table.headers]
        is_spec_table = any(kw in " ".join(headers_lower) for kw in spec_keywords)

        if not is_spec_table and table.rows:
            # Check first column for spec-like content
            first_col = [row[0].lower() if row else "" for row in table.rows]
            is_spec_table = any(kw in " ".join(first_col) for kw in spec_keywords)

        if is_spec_table:
            for row in table.rows:
                if len(row) >= 2:
                    name = row[0].strip()
                    value = row[1].strip()
                    unit = row[2].strip() if len(row) > 2 else ""

                    if name and value:
                        result.specifications.append(ExtractedSpecification(
                            name=name,
                            value=value,
                            unit=unit,
                            category="table",
                            source_page=table.page_number,
                        ))

    async def _extract_patent_sections(
        self,
        result: PDFExtractionResult,
    ) -> PDFExtractionResult:
        """Extract patent sections (claims, description, etc.)."""
        text = result.full_text
        lines = text.split("\n")

        # Find section boundaries
        sections = {}
        current_section = None
        current_content = []
        current_start = 0

        for i, line in enumerate(lines):
            line_lower = line.lower().strip()

            # Check for section markers
            for section_type, markers in self.PATENT_SECTION_MARKERS.items():
                if any(re.search(marker, line_lower) for marker in markers):
                    # Save previous section
                    if current_section and current_content:
                        sections[current_section] = {
                            "content": "\n".join(current_content),
                            "start": current_start,
                            "end": i,
                        }

                    current_section = section_type
                    current_content = []
                    current_start = i
                    break
            else:
                if current_section:
                    current_content.append(line)

        # Save last section
        if current_section and current_content:
            sections[current_section] = {
                "content": "\n".join(current_content),
                "start": current_start,
                "end": len(lines),
            }

        # Convert to PatentSection objects
        for section_type, data in sections.items():
            # Estimate page numbers
            chars_per_page = len(text) // max(result.page_count, 1)
            start_char = sum(len(l) for l in lines[:data["start"]])
            end_char = sum(len(l) for l in lines[:data["end"]])

            start_page = start_char // max(chars_per_page, 1) + 1
            end_page = end_char // max(chars_per_page, 1) + 1

            result.patent_sections.append(PatentSection(
                section_type=section_type,
                content=data["content"],
                start_page=min(start_page, result.page_count),
                end_page=min(end_page, result.page_count),
            ))

        # Extract individual claims if claims section exists
        claims_section = next(
            (s for s in result.patent_sections if s.section_type == "claims"),
            None
        )
        if claims_section:
            claims = await self._parse_patent_claims(claims_section.content)
            claims_section.subsections = claims

        return result

    async def _parse_patent_claims(self, claims_text: str) -> list[dict]:
        """Parse individual claims from claims section."""
        claims = []

        # Pattern for claim numbers
        claim_pattern = r"(?:^|\n)\s*(\d+)\.\s+"

        matches = list(re.finditer(claim_pattern, claims_text))

        for i, match in enumerate(matches):
            claim_num = int(match.group(1))
            start = match.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(claims_text)

            claim_text = claims_text[start:end].strip()

            # Determine if independent or dependent
            is_dependent = any(
                dep in claim_text.lower()[:100]
                for dep in ["claim 1", "claim 2", "claims 1", "according to claim"]
            )

            claims.append({
                "claim_number": claim_num,
                "text": claim_text,
                "type": "dependent" if is_dependent else "independent",
            })

        return claims

    async def _extract_regulatory_requirements(
        self,
        result: PDFExtractionResult,
    ) -> PDFExtractionResult:
        """Extract requirements from regulatory documents."""
        text = result.full_text

        # Split into sections
        sections = re.split(r"\n(?=\d+(?:\.\d+)*\s+)", text)

        for section in sections:
            if not section.strip():
                continue

            # Look for section numbers
            section_match = re.match(r"(\d+(?:\.\d+)*)\s+(.+)", section, re.DOTALL)
            if not section_match:
                continue

            req_id = section_match.group(1)
            content = section_match.group(2)

            # Extract title (first line)
            lines = content.split("\n")
            title = lines[0].strip() if lines else ""
            description = "\n".join(lines[1:]).strip() if len(lines) > 1 else ""

            # Determine compliance level
            compliance_level = "informational"
            content_lower = content.lower()
            if any(x in content_lower for x in ["shall", "must", "required"]):
                compliance_level = "mandatory"
            elif any(x in content_lower for x in ["should", "recommended"]):
                compliance_level = "recommended"
            elif any(x in content_lower for x in ["may", "optional"]):
                compliance_level = "optional"

            if title:
                result.regulatory_requirements.append(RegulatoryRequirement(
                    requirement_id=req_id,
                    title=title,
                    description=description[:500],
                    compliance_level=compliance_level,
                    source_section=req_id,
                ))

        return result

    async def _generate_llm_summary(
        self,
        result: PDFExtractionResult,
    ) -> PDFExtractionResult:
        """Generate summary and key findings using LLM."""
        llm = await self._get_llm()
        if not llm:
            return result

        # Prepare content for LLM
        content_preview = result.full_text[:8000]
        specs_summary = "\n".join(
            f"- {s.name}: {s.value} {s.unit}"
            for s in result.specifications[:20]
        )

        prompt = f"""Analyze this PDF document and provide:
1. A concise summary (2-3 sentences)
2. Key findings relevant to LiDAR/automotive technology (bullet points)

Document Type: {result.document_type.value}
Title: {result.title or result.file_name}

Extracted Specifications:
{specs_summary or "None extracted"}

Document Content:
{content_preview}

Respond in JSON format:
{{
    "summary": "...",
    "key_findings": ["finding 1", "finding 2", ...]
}}"""

        try:
            response = await llm.generate(prompt, max_tokens=1000)
            response_text = response.content if hasattr(response, "content") else str(response)

            # Parse JSON
            import json
            json_match = re.search(r"\{[\s\S]*\}", response_text)
            if json_match:
                data = json.loads(json_match.group())
                result.summary = data.get("summary", "")
                result.key_findings = data.get("key_findings", [])
        except Exception as e:
            logger.warning(f"LLM summary generation failed: {e}")
            result.extraction_notes.append(f"LLM summary failed: {str(e)}")

        return result

    async def extract_from_url(
        self,
        url: str,
        document_type: Optional[PDFDocumentType] = None,
    ) -> PDFExtractionResult:
        """
        Download and extract content from a PDF URL.

        Args:
            url: URL to PDF file
            document_type: Optional override for document type

        Returns:
            PDFExtractionResult with all extracted content
        """
        import aiohttp

        # Parse filename from URL
        parsed = urlparse(url)
        filename = Path(parsed.path).name or "downloaded.pdf"
        if not filename.endswith(".pdf"):
            filename += ".pdf"

        # Download file
        local_path = self.output_dir / "downloads" / filename
        local_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info(f"Downloading PDF: {url}")

        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as response:
                if response.status != 200:
                    raise Exception(f"Failed to download PDF: HTTP {response.status}")

                content = await response.read()
                with open(local_path, "wb") as f:
                    f.write(content)

        # Extract from downloaded file
        result = await self.extract_from_path(local_path, document_type)
        result.extraction_notes.append(f"Downloaded from: {url}")

        return result

    async def batch_extract(
        self,
        paths: list[str | Path],
        document_type: Optional[PDFDocumentType] = None,
    ) -> list[PDFExtractionResult]:
        """
        Extract content from multiple PDF files.

        Args:
            paths: List of file paths or URLs
            document_type: Optional document type for all files

        Returns:
            List of extraction results
        """
        results = []

        for path in paths:
            try:
                path_str = str(path)
                if path_str.startswith(("http://", "https://")):
                    result = await self.extract_from_url(path_str, document_type)
                else:
                    result = await self.extract_from_path(path, document_type)
                results.append(result)
            except Exception as e:
                logger.error(f"Failed to extract {path}: {e}")
                results.append(PDFExtractionResult(
                    file_path=str(path),
                    file_name=Path(path).name if not str(path).startswith("http") else path,
                    document_type=PDFDocumentType.UNKNOWN,
                    extraction_notes=[f"Extraction failed: {str(e)}"],
                    reliability_score=0.0,
                ))

        return results

    async def save_extraction(
        self,
        result: PDFExtractionResult,
        output_name: Optional[str] = None,
    ) -> dict[str, str]:
        """
        Save extraction result to files.

        Args:
            result: Extraction result to save
            output_name: Base name for output files

        Returns:
            Dictionary of output file paths
        """
        import json

        base_name = output_name or Path(result.file_name).stem

        # Save JSON
        json_path = self.output_dir / f"{base_name}_extraction.json"
        with open(json_path, "w") as f:
            json.dump(result.to_dict(), f, indent=2)

        # Save markdown
        md_path = self.output_dir / f"{base_name}_extraction.md"
        md_path.write_text(result.to_markdown())

        # Save full text
        txt_path = self.output_dir / f"{base_name}_fulltext.txt"
        txt_path.write_text(result.full_text)

        return {
            "json": str(json_path),
            "markdown": str(md_path),
            "text": str(txt_path),
        }


# Convenience functions
async def extract_datasheet(file_path: str | Path) -> PDFExtractionResult:
    """Quick extraction of a LiDAR datasheet."""
    extractor = PDFDocumentExtractor()
    return await extractor.extract_from_path(file_path, PDFDocumentType.DATASHEET)


async def extract_patent_pdf(file_path: str | Path) -> PDFExtractionResult:
    """Quick extraction of a patent PDF."""
    extractor = PDFDocumentExtractor()
    return await extractor.extract_from_path(file_path, PDFDocumentType.PATENT)


async def extract_regulatory_doc(file_path: str | Path) -> PDFExtractionResult:
    """Quick extraction of a regulatory document."""
    extractor = PDFDocumentExtractor()
    return await extractor.extract_from_path(file_path, PDFDocumentType.REGULATORY)
