"""
OCR processor using vision models via Ollama or OpenRouter.

Handles:
- Scanned PDF pages
- Technical diagrams
- LIDAR spec sheets (images)
- Document layout recognition

Supports both local DeepSeek-OCR:3b via Ollama and Qwen3-VL-32B via OpenRouter.
"""

import base64
import io
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from src.core.models import SourceType
from src.ingestion.processors.base import BaseProcessor, ProcessedContent
from src.services.llm_client import LLMClientProtocol, get_llm_client

if TYPE_CHECKING:
    from src.services.llm_client import LLMClientProtocol

logger = structlog.get_logger(__name__)


class OCRProcessor(BaseProcessor):
    """
    Processor for scanned documents and images using DeepSeek-OCR:3b.

    Capabilities:
    - Scanned PDF pages → text extraction
    - Technical diagrams → structured description
    - LIDAR spec sheets (images) → markdown tables
    - Document layout recognition with grounding
    """

    name = "ocr"
    supported_types = [SourceType.TECHNICAL_SPEC, SourceType.DATASHEET]
    supported_extensions = [".png", ".jpg", ".jpeg", ".tiff", ".bmp", ".webp"]
    supported_mimetypes = [
        "image/png",
        "image/jpeg",
        "image/tiff",
        "image/bmp",
        "image/webp",
    ]

    # OCR prompts for different content types
    PROMPTS = {
        "general": """Extract all text from this image. Preserve the layout and structure.
Output the text exactly as it appears, maintaining paragraphs and formatting.""",
        "technical_spec": """Extract all technical specifications from this image.
Focus on:
- Model names and numbers
- Numerical specifications with units
- Technical parameters
- Any tables or structured data

Format the output clearly with labels and values.""",
        "lidar_datasheet": """Extract LIDAR specifications from this datasheet image:

Look for and extract:
- Model/Product name
- Wavelength (nm)
- Range (meters)
- Field of View (horizontal/vertical degrees)
- Angular Resolution
- Points per second
- Frame rate
- Power consumption
- Weight and dimensions
- Operating temperature
- Interface types (Ethernet, CAN, etc.)
- Safety classification

Format as a structured list.""",
        "diagram": """Describe this technical diagram in detail:

1. Identify the type of diagram (block diagram, schematic, architecture, etc.)
2. List all labeled components
3. Describe the connections/relationships between components
4. Note any measurements, values, or specifications shown
5. Summarize what the diagram represents

Be thorough and technical in your description.""",
        "table": """Extract all tables from this image.

Format each table in markdown:
| Header1 | Header2 | Header3 |
|---------|---------|---------|
| value1  | value2  | value3  |

Preserve all values and maintain the table structure.""",
        "layout": """<|grounding|>Analyze this document image and extract:

1. All text content with approximate positions (top, middle, bottom, left, right)
2. Any tables - convert to markdown format
3. Any figures or diagrams - describe their content
4. Document structure (headers, paragraphs, lists)
5. Any logos or branding elements

Provide structured output.""",
    }

    def __init__(
        self,
        llm_client: "LLMClientProtocol | None" = None,
        default_prompt_type: str = "general",
    ):
        super().__init__()
        self._client = llm_client
        self.default_prompt_type = default_prompt_type

    @property
    def client(self) -> "LLMClientProtocol":
        """Get or create LLM client based on provider setting."""
        if self._client is None:
            self._client = get_llm_client()
        return self._client

    async def process(
        self,
        content: str | bytes,
        url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcessedContent:
        """
        Process image content with OCR.

        Args:
            content: Image content (bytes, base64 string, or file path)
            url: Source URL
            metadata: Additional metadata including 'prompt_type' for specialized extraction

        Returns:
            ProcessedContent with extracted text
        """
        import time

        start_time = time.time()
        warnings = []
        meta = metadata or {}

        # Convert content to base64
        image_base64 = self._prepare_image(content)

        # Select prompt based on metadata or content analysis
        prompt_type = meta.get("prompt_type", self.default_prompt_type)
        prompt = self.PROMPTS.get(prompt_type, self.PROMPTS["general"])

        # Custom prompt override
        if "custom_prompt" in meta:
            prompt = meta["custom_prompt"]

        try:
            # Call DeepSeek-OCR via Ollama
            extracted_text = await self.client.ocr(
                image_base64=image_base64,
                prompt=prompt,
            )

            # Post-process based on prompt type
            if prompt_type == "lidar_datasheet":
                meta["specifications"] = self._parse_specifications(extracted_text)
            elif prompt_type == "table":
                meta["tables"] = self._parse_tables(extracted_text)

        except Exception as e:
            self.logger.error("OCR extraction failed", error=str(e))
            warnings.append(f"OCR extraction failed: {e}")
            extracted_text = ""

        processing_time = (time.time() - start_time) * 1000

        return ProcessedContent(
            text=extracted_text,
            metadata=meta,
            processor=self.name,
            processing_time_ms=processing_time,
            warnings=warnings,
        )

    def _prepare_image(self, content: str | bytes) -> str:
        """Prepare image content as base64 string."""
        if isinstance(content, bytes):
            return base64.b64encode(content).decode("utf-8")

        if isinstance(content, str):
            # Check if it's a file path
            path = Path(content)
            if path.exists():
                return base64.b64encode(path.read_bytes()).decode("utf-8")

            # Check if it's already base64
            try:
                base64.b64decode(content)
                return content
            except Exception:
                pass

            # Try as URL and fetch
            raise ValueError(f"Cannot process content: {content[:100]}...")

        raise ValueError(f"Unsupported content type: {type(content)}")

    def _parse_specifications(self, text: str) -> dict[str, Any]:
        """Parse LIDAR specifications from extracted text."""
        import re

        specs = {}

        # Common LIDAR specification patterns
        patterns = {
            "wavelength_nm": r"wavelength[:\s]*(\d+)\s*nm",
            "range_m": r"range[:\s]*(\d+)\s*m(?:eters?)?",
            "fov_horizontal": r"(?:horizontal\s+)?(?:fov|field\s+of\s+view)[:\s]*(\d+(?:\.\d+)?)\s*°?",
            "fov_vertical": r"vertical\s+(?:fov|field\s+of\s+view)[:\s]*(\d+(?:\.\d+)?)\s*°?",
            "angular_resolution": r"angular\s+resolution[:\s]*(\d+(?:\.\d+)?)\s*°?",
            "points_per_second": r"(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:points?/s|pts/s|pps)",
            "frame_rate": r"frame\s+rate[:\s]*(\d+)\s*(?:hz|fps)",
            "power_w": r"power[:\s]*(\d+(?:\.\d+)?)\s*w(?:atts?)?",
            "weight_kg": r"weight[:\s]*(\d+(?:\.\d+)?)\s*(?:kg|kilograms?)",
        }

        text_lower = text.lower()

        for key, pattern in patterns.items():
            match = re.search(pattern, text_lower)
            if match:
                value = match.group(1).replace(",", "")
                try:
                    specs[key] = float(value)
                except ValueError:
                    specs[key] = value

        return specs

    def _parse_tables(self, text: str) -> list[dict[str, Any]]:
        """Parse markdown tables from extracted text."""
        import re

        tables = []

        # Find markdown table patterns
        table_pattern = r"\|[^\n]+\|\n\|[-:\s|]+\|\n(?:\|[^\n]+\|\n?)+"
        matches = re.findall(table_pattern, text)

        for match in matches:
            lines = match.strip().split("\n")
            if len(lines) >= 3:
                # Parse header
                header_line = lines[0]
                headers = [
                    cell.strip() for cell in header_line.split("|") if cell.strip()
                ]

                # Parse rows (skip separator line)
                rows = []
                for line in lines[2:]:
                    cells = [cell.strip() for cell in line.split("|") if cell.strip()]
                    if cells:
                        rows.append(cells)

                tables.append(
                    {"headers": headers, "rows": rows, "row_count": len(rows)}
                )

        return tables

    async def process_pdf_pages(
        self,
        pdf_content: bytes,
        max_pages: int | None = None,
        prompt_type: str = "general",
    ) -> ProcessedContent:
        """
        Process PDF pages as images (for scanned PDFs).

        Args:
            pdf_content: PDF file content
            max_pages: Maximum pages to process
            prompt_type: OCR prompt type to use

        Returns:
            ProcessedContent with combined text from all pages
        """
        import fitz  # PyMuPDF

        import time

        start_time = time.time()
        text_parts = []
        warnings = []

        try:
            doc = fitz.open(stream=pdf_content, filetype="pdf")
            total_pages = doc.page_count
            max_pages = max_pages or total_pages

            for page_num in range(min(max_pages, total_pages)):
                page = doc[page_num]

                # Render page to image
                pix = page.get_pixmap(dpi=150)  # 150 DPI for good quality
                img_bytes = pix.tobytes("png")

                # OCR the page
                result = await self.process(
                    img_bytes,
                    metadata={"prompt_type": prompt_type, "page": page_num + 1},
                )

                if result.text:
                    text_parts.append(f"--- Page {page_num + 1} ---\n{result.text}")

                if result.warnings:
                    warnings.extend(result.warnings)

            doc.close()

        except Exception as e:
            self.logger.error("PDF OCR processing failed", error=str(e))
            warnings.append(f"PDF OCR failed: {e}")

        processing_time = (time.time() - start_time) * 1000

        return ProcessedContent(
            text="\n\n".join(text_parts),
            metadata={"total_pages": total_pages, "pages_processed": len(text_parts)},
            processor=self.name,
            processing_time_ms=processing_time,
            warnings=warnings,
        )

    async def extract_diagram_description(
        self,
        image_content: bytes | str,
    ) -> dict[str, Any]:
        """
        Extract detailed description of a technical diagram.

        Returns structured information about the diagram.
        """
        result = await self.process(
            image_content,
            metadata={"prompt_type": "diagram"},
        )

        return {
            "description": result.text,
            "processing_time_ms": result.processing_time_ms,
        }


class LidarSpecSheetProcessor(OCRProcessor):
    """
    Specialized processor for LIDAR specification sheets.

    Optimized for extracting technical specifications from
    manufacturer datasheets and spec sheets.
    """

    name = "lidar_spec_ocr"

    def __init__(self, llm_client: "LLMClientProtocol | None" = None):
        super().__init__(
            llm_client=llm_client,
            default_prompt_type="lidar_datasheet",
        )

    async def process(
        self,
        content: str | bytes,
        url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcessedContent:
        """Process LIDAR spec sheet with specialized extraction."""
        meta = metadata or {}
        meta["prompt_type"] = "lidar_datasheet"

        result = await super().process(content, url, meta)

        # Additional parsing for LIDAR specs
        if result.text:
            specs = self._enhanced_spec_parsing(result.text)
            result.metadata["lidar_specifications"] = specs

        return result

    def _enhanced_spec_parsing(self, text: str) -> dict[str, Any]:
        """Enhanced parsing specifically for LIDAR specifications."""
        import re

        specs = self._parse_specifications(text)

        # Additional LIDAR-specific patterns
        additional_patterns = {
            "lidar_type": r"(?:type|technology)[:\s]*(mechanical|solid[\s-]?state|mems|opa|flash)",
            "automotive_grade": r"(automotive[\s-]?grade|iso\s*\d+|aec[\s-]?q\d+)",
            "ip_rating": r"(ip\d{2})",
            "safety_class": r"(class\s*[1-4]m?|iec\s*\d+)",
            "interface": r"(?:interface|connection)[:\s]*(ethernet|can|usb|pcie|lvds)",
            "voltage": r"(?:voltage|input)[:\s]*(\d+(?:\.\d+)?)\s*v",
        }

        text_lower = text.lower()

        for key, pattern in additional_patterns.items():
            match = re.search(pattern, text_lower)
            if match:
                specs[key] = match.group(1).strip()

        return specs


# Register processors
from src.ingestion.processors.base import processor_registry

processor_registry.register(OCRProcessor())
processor_registry.register(LidarSpecSheetProcessor())
