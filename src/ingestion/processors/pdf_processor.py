"""
PDF document processor.

Extracts text from PDF documents using multiple strategies:
- unstructured for structured extraction
- pymupdf for fast text extraction
- pdfplumber for table extraction
"""

import io
from pathlib import Path
from typing import Any

import structlog

from src.core.models import SourceType
from src.ingestion.processors.base import BaseProcessor, ProcessedContent

logger = structlog.get_logger(__name__)


class PDFProcessor(BaseProcessor):
    """
    Processor for PDF documents.

    Handles:
    - Technical specifications
    - Patent documents
    - Academic papers
    - Datasheets
    """

    name = "pdf"
    supported_types = [
        SourceType.PDF,
        SourceType.TECHNICAL_SPEC,
        SourceType.DATASHEET,
        SourceType.REGULATORY_DOC,
    ]
    supported_extensions = [".pdf"]
    supported_mimetypes = ["application/pdf"]

    def __init__(
        self,
        extract_tables: bool = True,
        extract_images: bool = False,
        max_pages: int | None = None,
        use_ocr_fallback: bool = True,
    ):
        super().__init__()
        self.extract_tables = extract_tables
        self.extract_images = extract_images
        self.max_pages = max_pages
        self.use_ocr_fallback = use_ocr_fallback

    async def process(
        self,
        content: str | bytes,
        url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcessedContent:
        """
        Process PDF content.

        Args:
            content: PDF content (bytes) or file path (string)
            url: Source URL
            metadata: Additional metadata

        Returns:
            ProcessedContent with extracted text
        """
        import time

        start_time = time.time()
        warnings = []

        # Handle file path
        if isinstance(content, str) and Path(content).exists():
            content = Path(content).read_bytes()
        elif isinstance(content, str):
            # Assume it's base64 encoded
            import base64

            content = base64.b64decode(content)

        # Try pymupdf first (fastest)
        text, pdf_metadata = await self._extract_with_pymupdf(content)

        # If text is too short, try unstructured
        if len(text.strip()) < 100:
            warnings.append("PyMuPDF extraction insufficient, trying unstructured")
            text_unstructured, tables = await self._extract_with_unstructured(content)
            if len(text_unstructured) > len(text):
                text = text_unstructured

        # Extract tables with pdfplumber if enabled
        tables = []
        if self.extract_tables:
            tables = await self._extract_tables_pdfplumber(content)

        # Merge metadata
        meta = pdf_metadata.copy()
        if metadata:
            meta.update(metadata)

        processing_time = (time.time() - start_time) * 1000

        # Get title from metadata or first line
        title = meta.get("title") or self._extract_title_from_text(text)

        return ProcessedContent(
            text=text,
            title=title,
            metadata=meta,
            tables=tables,
            processor=self.name,
            processing_time_ms=processing_time,
            warnings=warnings,
        )

    async def _extract_with_pymupdf(
        self, content: bytes
    ) -> tuple[str, dict[str, Any]]:
        """Extract text using PyMuPDF (fitz)."""
        import fitz

        text_parts = []
        metadata = {}

        try:
            doc = fitz.open(stream=content, filetype="pdf")

            # Get metadata
            metadata = {
                "page_count": doc.page_count,
                "title": doc.metadata.get("title"),
                "author": doc.metadata.get("author"),
                "subject": doc.metadata.get("subject"),
                "keywords": doc.metadata.get("keywords"),
                "creator": doc.metadata.get("creator"),
                "producer": doc.metadata.get("producer"),
            }

            # Extract text from each page
            max_pages = self.max_pages or doc.page_count
            for page_num in range(min(max_pages, doc.page_count)):
                page = doc[page_num]
                text = page.get_text()
                if text.strip():
                    text_parts.append(f"--- Page {page_num + 1} ---\n{text}")

            doc.close()

        except Exception as e:
            self.logger.error("PyMuPDF extraction failed", error=str(e))
            return "", metadata

        return "\n\n".join(text_parts), metadata

    async def _extract_with_unstructured(
        self, content: bytes
    ) -> tuple[str, list[dict]]:
        """Extract text using unstructured library."""
        try:
            from unstructured.partition.pdf import partition_pdf

            # Write to temp file (unstructured needs file path)
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
                f.write(content)
                temp_path = f.name

            try:
                elements = partition_pdf(
                    filename=temp_path,
                    strategy="fast",  # Use 'hi_res' for better quality but slower
                    infer_table_structure=self.extract_tables,
                )

                text_parts = []
                tables = []

                for element in elements:
                    if hasattr(element, "text"):
                        text_parts.append(element.text)

                    # Extract tables
                    if hasattr(element, "metadata") and element.metadata.get(
                        "text_as_html"
                    ):
                        tables.append(
                            {"html": element.metadata["text_as_html"], "type": "table"}
                        )

                return "\n\n".join(text_parts), tables

            finally:
                Path(temp_path).unlink(missing_ok=True)

        except Exception as e:
            self.logger.error("Unstructured extraction failed", error=str(e))
            return "", []

    async def _extract_tables_pdfplumber(self, content: bytes) -> list[dict[str, Any]]:
        """Extract tables using pdfplumber."""
        try:
            import pdfplumber

            tables = []

            with pdfplumber.open(io.BytesIO(content)) as pdf:
                max_pages = self.max_pages or len(pdf.pages)

                for page_num, page in enumerate(pdf.pages[:max_pages]):
                    page_tables = page.extract_tables()

                    for table_idx, table in enumerate(page_tables):
                        if table and len(table) > 1:
                            # First row as headers
                            headers = table[0] if table else []
                            rows = table[1:] if len(table) > 1 else []

                            tables.append(
                                {
                                    "page": page_num + 1,
                                    "table_index": table_idx,
                                    "headers": headers,
                                    "rows": rows,
                                    "row_count": len(rows),
                                }
                            )

            return tables

        except Exception as e:
            self.logger.error("Table extraction failed", error=str(e))
            return []

    def _extract_title_from_text(self, text: str) -> str | None:
        """Extract title from first meaningful line of text."""
        lines = text.strip().split("\n")

        for line in lines[:10]:  # Check first 10 lines
            line = line.strip()
            # Skip page markers and short lines
            if line.startswith("---") or len(line) < 10:
                continue
            # Skip lines that look like headers/footers
            if any(
                x in line.lower()
                for x in ["page", "copyright", "confidential", "draft"]
            ):
                continue
            # Return first substantial line as title
            if len(line) < 200:  # Reasonable title length
                return line

        return None


class PatentPDFProcessor(PDFProcessor):
    """
    Specialized processor for patent PDF documents.

    Extracts additional patent-specific metadata:
    - Patent number
    - Claims section
    - Abstract
    - Inventors
    """

    name = "patent_pdf"
    supported_types = [SourceType.PATENT]

    async def process(
        self,
        content: str | bytes,
        url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcessedContent:
        """Process patent PDF with additional extraction."""
        result = await super().process(content, url, metadata)

        # Extract patent-specific fields
        patent_data = self._extract_patent_fields(result.text)
        result.metadata.update(patent_data)

        return result

    def _extract_patent_fields(self, text: str) -> dict[str, Any]:
        """Extract patent-specific fields from text."""
        import re

        patent_data = {}

        # Patent number patterns
        patent_patterns = [
            r"US\s*[\d,]+\s*[AB]\d*",  # US patent
            r"EP\s*\d+",  # European patent
            r"WO\s*\d{4}/\d+",  # WIPO
        ]

        for pattern in patent_patterns:
            match = re.search(pattern, text)
            if match:
                patent_data["patent_number"] = match.group().replace(" ", "")
                break

        # Extract claims section
        claims_match = re.search(
            r"(?:Claims|CLAIMS)[:\s]*(.*?)(?:Abstract|ABSTRACT|Description|DESCRIPTION|$)",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if claims_match:
            patent_data["claims_text"] = claims_match.group(1).strip()[:5000]

        # Extract abstract
        abstract_match = re.search(
            r"(?:Abstract|ABSTRACT)[:\s]*(.*?)(?:Claims|CLAIMS|Description|DESCRIPTION|Background|BACKGROUND|$)",
            text,
            re.DOTALL | re.IGNORECASE,
        )
        if abstract_match:
            patent_data["abstract"] = abstract_match.group(1).strip()[:2000]

        # Extract inventors
        inventor_match = re.search(
            r"(?:Inventors?|INVENTORS?)[:\s]*(.*?)(?:\n\n|\nAssignee|\nApplicant)",
            text,
            re.IGNORECASE,
        )
        if inventor_match:
            inventors_text = inventor_match.group(1)
            # Split by common delimiters
            inventors = re.split(r"[;,]|\band\b", inventors_text)
            patent_data["inventors"] = [i.strip() for i in inventors if i.strip()]

        return patent_data


# Register processors
from src.ingestion.processors.base import processor_registry

processor_registry.register(PDFProcessor())
processor_registry.register(PatentPDFProcessor())
