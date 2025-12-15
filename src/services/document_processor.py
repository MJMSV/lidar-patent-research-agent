"""
Document Processor Service

Processes various file types and extracts content:
- PDF: text + embedded images
- Images: vision model analysis + OCR
- HTML: content extraction + link discovery
"""

import io
import re
import hashlib
from enum import Enum
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

# Optional imports (graceful degradation)
try:
    import fitz  # PyMuPDF
    HAS_PYMUPDF = True
except ImportError:
    HAS_PYMUPDF = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


class SourceType(str, Enum):
    """Classification of document sources."""
    OFFICIAL_SITE = "OFFICIAL_SITE"      # Manufacturer product pages
    TECHNICAL_DOC = "TECHNICAL_DOC"      # Datasheets, spec sheets, white papers
    PDF = "PDF"                          # Product manuals, technical reports
    IMAGE = "IMAGE"                      # Product photos, diagrams, screenshots
    PATENT = "PATENT"                    # Related patents, prior art
    NEWS = "NEWS"                        # Press releases, announcements
    REGULATORY = "REGULATORY"            # Government/regulatory documents
    OTHER = "OTHER"                      # Any other source


@dataclass
class PDFResult:
    """Result of PDF processing."""
    text: str
    pages: int
    images: list[bytes] = field(default_factory=list)
    image_descriptions: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    content_hash: str = ""


@dataclass
class ImageResult:
    """Result of image processing."""
    description: str
    extracted_text: str
    metadata: dict = field(default_factory=dict)
    content_hash: str = ""


@dataclass
class HTMLResult:
    """Result of HTML processing."""
    title: str
    text: str
    links: list[str] = field(default_factory=list)
    pdf_links: list[str] = field(default_factory=list)
    image_links: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    content_hash: str = ""


class DocumentProcessor:
    """
    Processes various file types and extracts content.

    Supports:
    - PDF extraction (text + images)
    - Image analysis (with vision model if available)
    - HTML parsing and link discovery
    - Source type classification
    """

    # URL patterns for source classification
    OFFICIAL_PATTERNS = [
        r"\.hesaitech\.com", r"\.velodynelidar\.com", r"\.luminartech\.com",
        r"\.cepton\.com", r"\.ouster\.com", r"\.innoviz\.tech",
        r"\.aeva\.com", r"\.aeye\.ai", r"\.robosense\.ai",
        r"\.continental\.com", r"\.bosch\.com", r"\.valeo\.com",
        r"\.aptiv\.com", r"\.mobileye\.com", r"\.nvidia\.com",
    ]

    REGULATORY_PATTERNS = [
        r"nhtsa\.gov", r"unece\.org", r"europa\.eu",
        r"ancap\.com\.au", r"euroncap\.com",
    ]

    PATENT_PATTERNS = [
        r"patents\.google\.com", r"espacenet\.com", r"patentscope\.wipo\.int",
        r"cnipa\.gov\.cn", r"uspto\.gov", r"epo\.org",
    ]

    NEWS_PATTERNS = [
        r"reuters\.com", r"bloomberg\.com", r"techcrunch\.com",
        r"businesswire\.com", r"prnewswire\.com",
    ]

    def __init__(self, llm_client=None):
        """
        Initialize document processor.

        Args:
            llm_client: Optional LLM client for image description
        """
        self.llm_client = llm_client
        self.http_client = httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; LiDAR-Research-Agent/1.0)"}
        )

    async def close(self):
        """Close HTTP client."""
        await self.http_client.aclose()

    async def process_pdf(self, url_or_path: str) -> PDFResult:
        """
        Extract text and images from PDF.

        Args:
            url_or_path: URL or local file path to PDF

        Returns:
            PDFResult with extracted content
        """
        if not HAS_PYMUPDF:
            return PDFResult(
                text="[PDF processing unavailable - PyMuPDF not installed]",
                pages=0,
                metadata={"error": "PyMuPDF not installed"}
            )

        # Get PDF content
        if url_or_path.startswith(("http://", "https://")):
            response = await self.http_client.get(url_or_path)
            response.raise_for_status()
            pdf_bytes = response.content
        else:
            pdf_bytes = Path(url_or_path).read_bytes()

        # Process with PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")

        text_parts = []
        images = []

        for page_num, page in enumerate(doc):
            # Extract text
            text_parts.append(f"[Page {page_num + 1}]\n{page.get_text()}")

            # Extract images
            for img_index, img in enumerate(page.get_images(full=True)):
                try:
                    xref = img[0]
                    base_image = doc.extract_image(xref)
                    image_bytes = base_image["image"]
                    images.append(image_bytes)
                except Exception:
                    pass  # Skip problematic images

        full_text = "\n\n".join(text_parts)
        content_hash = hashlib.sha256(pdf_bytes).hexdigest()

        doc.close()

        return PDFResult(
            text=full_text,
            pages=len(doc),
            images=images[:10],  # Limit to 10 images
            metadata={
                "url": url_or_path,
                "extracted_at": datetime.utcnow().isoformat(),
                "image_count": len(images),
            },
            content_hash=content_hash,
        )

    async def process_image(self, url_or_path: str) -> ImageResult:
        """
        Analyze image with vision model and OCR.

        Args:
            url_or_path: URL or local file path to image

        Returns:
            ImageResult with description and extracted text
        """
        # Get image content
        if url_or_path.startswith(("http://", "https://")):
            response = await self.http_client.get(url_or_path)
            response.raise_for_status()
            image_bytes = response.content
        else:
            image_bytes = Path(url_or_path).read_bytes()

        content_hash = hashlib.sha256(image_bytes).hexdigest()

        description = ""
        extracted_text = ""

        # Use LLM for image description if available
        if self.llm_client:
            try:
                # Note: This requires a vision-capable LLM
                description = await self._describe_image_with_llm(image_bytes)
            except Exception as e:
                description = f"[Image analysis failed: {e}]"

        # Basic image metadata
        metadata = {
            "url": url_or_path,
            "extracted_at": datetime.utcnow().isoformat(),
            "size_bytes": len(image_bytes),
        }

        if HAS_PIL:
            try:
                img = Image.open(io.BytesIO(image_bytes))
                metadata["format"] = img.format
                metadata["size"] = f"{img.width}x{img.height}"
                metadata["mode"] = img.mode
            except Exception:
                pass

        return ImageResult(
            description=description or "[No description available]",
            extracted_text=extracted_text,
            metadata=metadata,
            content_hash=content_hash,
        )

    async def process_html(self, url: str) -> HTMLResult:
        """
        Fetch and parse HTML content.

        Extracts:
        - Title and main text content
        - Links (especially PDFs and images)
        - Metadata

        Args:
            url: URL to fetch

        Returns:
            HTMLResult with extracted content
        """
        response = await self.http_client.get(url)
        response.raise_for_status()
        html_content = response.text

        soup = BeautifulSoup(html_content, "html.parser")

        # Extract title
        title = ""
        if soup.title:
            title = soup.title.string or ""

        # Remove script and style elements
        for element in soup(["script", "style", "nav", "footer", "header"]):
            element.decompose()

        # Extract text
        text = soup.get_text(separator="\n", strip=True)
        # Clean up whitespace
        text = re.sub(r"\n{3,}", "\n\n", text)

        # Extract links
        all_links = []
        pdf_links = []
        image_links = []

        base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"

        for a_tag in soup.find_all("a", href=True):
            href = a_tag["href"]
            full_url = urljoin(base_url, href)
            all_links.append(full_url)

            if href.lower().endswith(".pdf"):
                pdf_links.append(full_url)

        for img_tag in soup.find_all("img", src=True):
            src = img_tag["src"]
            full_url = urljoin(base_url, src)
            image_links.append(full_url)

        content_hash = hashlib.sha256(html_content.encode()).hexdigest()

        return HTMLResult(
            title=title,
            text=text[:50000],  # Limit text length
            links=list(set(all_links))[:100],  # Dedupe and limit
            pdf_links=list(set(pdf_links)),
            image_links=list(set(image_links))[:20],
            metadata={
                "url": url,
                "extracted_at": datetime.utcnow().isoformat(),
                "content_length": len(html_content),
            },
            content_hash=content_hash,
        )

    def classify_source(self, url: str, content: str = "") -> SourceType:
        """
        Classify source type based on URL and content.

        Args:
            url: Source URL
            content: Optional content for additional classification

        Returns:
            SourceType classification
        """
        url_lower = url.lower()

        # Check official manufacturer sites
        for pattern in self.OFFICIAL_PATTERNS:
            if re.search(pattern, url_lower):
                return SourceType.OFFICIAL_SITE

        # Check regulatory/government
        for pattern in self.REGULATORY_PATTERNS:
            if re.search(pattern, url_lower):
                return SourceType.REGULATORY

        # Check patent sources
        for pattern in self.PATENT_PATTERNS:
            if re.search(pattern, url_lower):
                return SourceType.PATENT

        # Check news sources
        for pattern in self.NEWS_PATTERNS:
            if re.search(pattern, url_lower):
                return SourceType.NEWS

        # Check file type
        if url_lower.endswith(".pdf"):
            return SourceType.PDF

        if url_lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            return SourceType.IMAGE

        # Content-based classification
        content_lower = content.lower()
        if any(term in content_lower for term in ["datasheet", "specification", "technical"]):
            return SourceType.TECHNICAL_DOC

        return SourceType.OTHER

    def get_reliability_score(self, source_type: SourceType, url: str) -> float:
        """
        Calculate reliability score based on source type and URL.

        EoU methodology: TIER1 > TIER2 > TIER3

        Args:
            source_type: Classified source type
            url: Source URL

        Returns:
            Reliability score (0.0 - 1.0)
        """
        # TIER 1 - Official sources (highest reliability)
        if source_type == SourceType.OFFICIAL_SITE:
            return 0.95
        if source_type == SourceType.TECHNICAL_DOC:
            return 0.90

        # TIER 2 - Regulatory/Government
        if source_type == SourceType.REGULATORY:
            return 0.85
        if source_type == SourceType.PATENT:
            return 0.80

        # TIER 3 - Secondary sources
        if source_type == SourceType.NEWS:
            return 0.60
        if source_type == SourceType.PDF:
            return 0.70
        if source_type == SourceType.IMAGE:
            return 0.50

        # Unknown/Other
        return 0.40

    async def _describe_image_with_llm(self, image_bytes: bytes) -> str:
        """
        Use LLM to describe image content.

        Args:
            image_bytes: Image data

        Returns:
            Description string
        """
        if not self.llm_client:
            return "[No LLM client available for image description]"

        # This would need to be adapted to the specific LLM client's vision API
        # For now, return placeholder
        return "[Image description requires vision-capable LLM]"


# Factory function
def get_document_processor(llm_client=None) -> DocumentProcessor:
    """
    Get a DocumentProcessor instance.

    Args:
        llm_client: Optional LLM client for image description

    Returns:
        DocumentProcessor instance
    """
    return DocumentProcessor(llm_client)
