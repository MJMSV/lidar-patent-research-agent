"""
Web Content Extractor Service

Enhanced content extraction from manufacturer websites.
Handles product specification pages, datasheets, and technical documentation.
"""

import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
import structlog
from bs4 import BeautifulSoup

try:
    import trafilatura
    HAS_TRAFILATURA = True
except ImportError:
    HAS_TRAFILATURA = False

logger = structlog.get_logger(__name__)


# =============================================================================
# DATA CLASSES
# =============================================================================


class WebContentResult:
    """Result of web content extraction."""

    def __init__(
        self,
        url: str,
        title: str,
        main_content: str,
        product_specs: Optional[dict] = None,
        pdf_links: Optional[list[str]] = None,
        image_links: Optional[list[str]] = None,
        source_type: str = "WEB_PAGE",
        reliability_score: float = 0.5,
        extraction_method: str = "html",
        content_hash: str = "",
        metadata: Optional[dict] = None,
    ):
        self.url = url
        self.title = title
        self.main_content = main_content
        self.product_specs = product_specs or {}
        self.pdf_links = pdf_links or []
        self.image_links = image_links or []
        self.source_type = source_type
        self.reliability_score = reliability_score
        self.extraction_method = extraction_method
        self.content_hash = content_hash
        self.metadata = metadata or {}

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "url": self.url,
            "title": self.title,
            "main_content": self.main_content,
            "product_specs": self.product_specs,
            "pdf_links": self.pdf_links,
            "image_links": self.image_links,
            "source_type": self.source_type,
            "reliability_score": self.reliability_score,
            "extraction_method": self.extraction_method,
            "content_hash": self.content_hash,
            "metadata": self.metadata,
        }


# =============================================================================
# MANUFACTURER EXTRACTION PATTERNS
# =============================================================================

# Patterns for extracting product specifications from different manufacturers
MANUFACTURER_PATTERNS = {
    "hesai": {
        "domain": "hesaitech.com",
        "product_selector": ".product-card, .product-item, .spec-table",
        "spec_selector": ".specifications, .tech-specs, .product-specs",
        "datasheet_pattern": r"/download/.*\.pdf|/assets/.*\.pdf",
        "spec_patterns": {
            "wavelength": r"wavelength[:\s]*(\d+)\s*nm",
            "range": r"range[:\s]*(\d+)\s*m",
            "fov": r"fov[:\s]*(\d+)[°x×](\d+)[°]?",
            "points_per_second": r"(\d+[,.]?\d*)\s*(?:million\s*)?points?\s*per\s*second",
        },
    },
    "luminar": {
        "domain": "luminartech.com",
        "product_selector": ".product-module, .product-section",
        "spec_selector": ".specs-table, .specifications",
        "datasheet_pattern": r"/assets/.*\.pdf|/downloads/.*\.pdf",
        "spec_patterns": {
            "wavelength": r"1550\s*nm",
            "range": r"range[:\s]*(\d+)\s*m|(\d+)\s*meter",
            "fov": r"field\s*of\s*view[:\s]*(\d+)[°x×](\d+)",
        },
    },
    "velodyne": {
        "domain": "velodynelidar.com",
        "product_selector": ".product-card, .product-item",
        "spec_selector": ".specifications, .spec-list",
        "datasheet_pattern": r"/downloads/.*\.pdf|/resources/.*\.pdf",
        "spec_patterns": {
            "channels": r"(\d+)\s*channels?",
            "range": r"range[:\s]*(\d+)\s*m",
            "fov": r"(\d+)[°]\s*[x×]\s*(\d+)[°]",
        },
    },
    "ouster": {
        "domain": "ouster.com",
        "product_selector": ".product-card, .sensor-specs",
        "spec_selector": ".specs-section, .specifications",
        "datasheet_pattern": r"/resources/.*\.pdf|/downloads/.*\.pdf",
        "spec_patterns": {
            "channels": r"(\d+)\s*channels?",
            "range": r"range[:\s]*(\d+)\s*m",
            "resolution": r"(\d+)\s*x\s*(\d+)\s*resolution",
        },
    },
    "innoviz": {
        "domain": "innoviz.tech",
        "product_selector": ".product-info, .product-specs",
        "spec_selector": ".specifications, .tech-details",
        "datasheet_pattern": r"/resources/.*\.pdf|/download/.*\.pdf",
        "spec_patterns": {
            "range": r"range[:\s]*up\s*to\s*(\d+)\s*m",
            "fov": r"(\d+)[°]\s*[x×]\s*(\d+)[°]",
        },
    },
    "generic": {
        "domain": "*",
        "product_selector": ".product, .specs, .specifications, table",
        "spec_selector": ".specifications, .specs, .tech-specs, table",
        "datasheet_pattern": r"\.pdf$",
        "spec_patterns": {
            "wavelength": r"wavelength[:\s]*(\d+)\s*nm",
            "range": r"range[:\s]*(\d+)\s*m",
            "fov": r"fov[:\s]*(\d+)[°x×](\d+)",
            "channels": r"(\d+)\s*channels?",
            "points_per_second": r"(\d+[,.]?\d*)\s*(?:million\s*)?points?(?:\s*per\s*second)?",
        },
    },
}

# Source type classification
SOURCE_TYPE_PATTERNS = {
    "OFFICIAL_SITE": [
        "hesaitech.com", "luminartech.com", "velodynelidar.com",
        "ouster.com", "innoviz.tech", "robosense.ai", "valeo.com",
        "continental.com", "cepton.com", "aeva.com", "seyond.com",
    ],
    "REGULATORY": [
        "iso.org", "iec.ch", "nhtsa.gov", "unece.org",
        "euroncap.com", "ancap.com.au",
    ],
    "ACADEMIC": [
        "arxiv.org", "ieee.org", "doi.org", "scholar.google.com",
    ],
    "PATENT": [
        "patents.google.com", "patents.justia.com", "uspto.gov", "epo.org",
    ],
}


# =============================================================================
# WEB CONTENT EXTRACTOR SERVICE
# =============================================================================


class WebContentExtractor:
    """
    Extracts content from manufacturer websites.

    Features:
    - Product specification extraction
    - Datasheet PDF discovery
    - Image/diagram capture
    - Source reliability scoring
    - Manufacturer-specific extraction patterns
    """

    def __init__(self, timeout: float = 30.0):
        self.timeout = httpx.Timeout(timeout, connect=10.0)
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

    def _identify_manufacturer(self, url: str) -> str:
        """Identify manufacturer from URL."""
        domain = urlparse(url).netloc.lower().replace("www.", "")
        for manufacturer, config in MANUFACTURER_PATTERNS.items():
            if config.get("domain") in domain:
                return manufacturer
        return "generic"

    def _classify_source_type(self, url: str) -> tuple[str, float]:
        """
        Classify source type and reliability from URL.

        Returns:
            Tuple of (source_type, reliability_score)
        """
        domain = urlparse(url).netloc.lower()

        for source_type, domains in SOURCE_TYPE_PATTERNS.items():
            for pattern_domain in domains:
                if pattern_domain in domain:
                    reliability = {
                        "OFFICIAL_SITE": 0.95,
                        "REGULATORY": 0.85,
                        "ACADEMIC": 0.85,
                        "PATENT": 0.80,
                    }.get(source_type, 0.5)
                    return source_type, reliability

        # Check URL patterns
        if ".pdf" in url.lower():
            return "PDF", 0.70
        elif any(x in url.lower() for x in ["datasheet", "spec", "technical"]):
            return "TECHNICAL_DOC", 0.80
        elif any(x in url.lower() for x in ["news", "press", "blog"]):
            return "NEWS", 0.60

        return "WEB_PAGE", 0.50

    async def extract_from_url(
        self,
        url: str,
        extract_specs: bool = True,
        discover_pdfs: bool = True,
        extract_images: bool = False,
    ) -> WebContentResult:
        """
        Extract content from a URL.

        Args:
            url: URL to extract from
            extract_specs: Extract product specifications
            discover_pdfs: Find linked PDF datasheets
            extract_images: Extract image links

        Returns:
            WebContentResult with extracted content
        """
        logger.info("Extracting content from URL", url=url)

        # Fetch the page
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                headers=self.headers,
                follow_redirects=True,
            ) as client:
                response = await client.get(url)
                response.raise_for_status()
                html = response.text
        except httpx.HTTPError as e:
            logger.error("HTTP error fetching URL", url=url, error=str(e))
            return WebContentResult(
                url=url,
                title="",
                main_content="",
                source_type="ERROR",
                reliability_score=0.0,
                metadata={"error": str(e)},
            )

        # Parse HTML
        soup = BeautifulSoup(html, "html.parser")

        # Extract title
        title = self._extract_title(soup)

        # Extract main content
        main_content = self._extract_main_content(html, soup)

        # Classify source
        source_type, reliability = self._classify_source_type(url)

        # Extract specifications if requested
        product_specs = {}
        if extract_specs:
            manufacturer = self._identify_manufacturer(url)
            product_specs = self._extract_product_specs(soup, manufacturer)

        # Discover PDF links if requested
        pdf_links = []
        if discover_pdfs:
            pdf_links = self._discover_pdf_links(soup, url)

        # Extract image links if requested
        image_links = []
        if extract_images:
            image_links = self._extract_image_links(soup, url)

        # Compute content hash
        import hashlib
        content_hash = hashlib.sha256(main_content.encode()).hexdigest()

        result = WebContentResult(
            url=url,
            title=title,
            main_content=main_content,
            product_specs=product_specs,
            pdf_links=pdf_links,
            image_links=image_links,
            source_type=source_type,
            reliability_score=reliability,
            extraction_method="trafilatura" if HAS_TRAFILATURA else "beautifulsoup",
            content_hash=content_hash,
            metadata={
                "manufacturer": self._identify_manufacturer(url),
                "extracted_at": datetime.now(timezone.utc).isoformat(),
            },
        )

        logger.info(
            "Content extracted",
            url=url,
            title=title[:50] if title else "",
            content_length=len(main_content),
            specs_found=len(product_specs),
            pdfs_found=len(pdf_links),
        )

        return result

    def _extract_title(self, soup: BeautifulSoup) -> str:
        """Extract page title."""
        # Try og:title first
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            return og_title["content"].strip()

        # Try title tag
        title_tag = soup.find("title")
        if title_tag:
            return title_tag.get_text().strip()

        # Try h1
        h1 = soup.find("h1")
        if h1:
            return h1.get_text().strip()

        return ""

    def _extract_main_content(self, html: str, soup: BeautifulSoup) -> str:
        """Extract main content from page."""
        # Try trafilatura first (best quality)
        if HAS_TRAFILATURA:
            try:
                content = trafilatura.extract(
                    html,
                    include_tables=True,
                    include_links=False,
                    include_images=False,
                    output_format="txt",
                )
                if content and len(content) > 100:
                    return content
            except Exception as e:
                logger.debug("Trafilatura extraction failed", error=str(e))

        # Fallback to BeautifulSoup
        # Remove unwanted elements
        for element in soup(["script", "style", "nav", "footer", "header", "aside"]):
            element.decompose()

        # Try main content area
        main = soup.find("main") or soup.find("article") or soup.find("div", class_=re.compile(r"content|main|body"))
        if main:
            return main.get_text(separator="\n", strip=True)

        # Fallback to body
        body = soup.find("body")
        if body:
            return body.get_text(separator="\n", strip=True)

        return soup.get_text(separator="\n", strip=True)

    def _extract_product_specs(self, soup: BeautifulSoup, manufacturer: str) -> dict:
        """Extract product specifications using manufacturer-specific patterns."""
        specs = {}
        config = MANUFACTURER_PATTERNS.get(manufacturer, MANUFACTURER_PATTERNS["generic"])

        # Get specification section
        spec_selectors = config.get("spec_selector", "").split(", ")
        spec_section = None
        for selector in spec_selectors:
            spec_section = soup.select_one(selector)
            if spec_section:
                break

        if not spec_section:
            spec_section = soup

        # Extract text for pattern matching
        text = spec_section.get_text(separator=" ", strip=True).lower()

        # Apply spec patterns
        spec_patterns = config.get("spec_patterns", {})
        for spec_name, pattern in spec_patterns.items():
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                # Handle different match types
                if match.lastindex and match.lastindex > 1:
                    specs[spec_name] = [match.group(i) for i in range(1, match.lastindex + 1)]
                elif match.group(1):
                    specs[spec_name] = match.group(1)

        # Extract from tables
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            for row in rows:
                cells = row.find_all(["td", "th"])
                if len(cells) >= 2:
                    key = cells[0].get_text(strip=True).lower()
                    value = cells[1].get_text(strip=True)
                    if key and value:
                        # Map common spec names
                        key_mappings = {
                            "wavelength": "wavelength",
                            "range": "range",
                            "detection range": "range",
                            "field of view": "fov",
                            "fov": "fov",
                            "channels": "channels",
                            "points per second": "points_per_second",
                            "angular resolution": "angular_resolution",
                        }
                        for pattern, mapped_key in key_mappings.items():
                            if pattern in key:
                                specs[mapped_key] = value
                                break

        return specs

    def _discover_pdf_links(self, soup: BeautifulSoup, base_url: str) -> list[str]:
        """Find PDF links on the page."""
        pdf_links = []

        # Find all links
        for link in soup.find_all("a", href=True):
            href = link["href"]

            # Check if it's a PDF
            if ".pdf" in href.lower():
                # Make absolute URL
                full_url = urljoin(base_url, href)
                if full_url not in pdf_links:
                    pdf_links.append(full_url)

            # Check link text for datasheet keywords
            link_text = link.get_text().lower()
            if any(kw in link_text for kw in ["datasheet", "spec sheet", "brochure", "manual"]):
                full_url = urljoin(base_url, href)
                if full_url not in pdf_links:
                    pdf_links.append(full_url)

        return pdf_links[:10]  # Limit to 10 PDFs

    def _extract_image_links(self, soup: BeautifulSoup, base_url: str) -> list[str]:
        """Extract relevant image links."""
        image_links = []

        for img in soup.find_all("img", src=True):
            src = img["src"]
            alt = img.get("alt", "").lower()

            # Filter for relevant images (product, diagram, spec)
            if any(kw in alt for kw in ["product", "lidar", "sensor", "diagram", "spec"]) or \
               any(kw in src.lower() for kw in ["product", "lidar", "sensor"]):
                full_url = urljoin(base_url, src)
                if full_url not in image_links:
                    image_links.append(full_url)

        return image_links[:20]  # Limit to 20 images

    async def extract_batch(
        self,
        urls: list[str],
        extract_specs: bool = True,
        discover_pdfs: bool = True,
    ) -> list[WebContentResult]:
        """
        Extract content from multiple URLs.

        Args:
            urls: List of URLs to extract from
            extract_specs: Extract product specifications
            discover_pdfs: Find linked PDF datasheets

        Returns:
            List of WebContentResult objects
        """
        results = []
        for url in urls:
            try:
                result = await self.extract_from_url(
                    url,
                    extract_specs=extract_specs,
                    discover_pdfs=discover_pdfs,
                )
                results.append(result)
            except Exception as e:
                logger.error("Error extracting URL", url=url, error=str(e))
                results.append(WebContentResult(
                    url=url,
                    title="",
                    main_content="",
                    source_type="ERROR",
                    reliability_score=0.0,
                    metadata={"error": str(e)},
                ))

        return results


# =============================================================================
# SERVICE FACTORY
# =============================================================================

_extractor_instance: Optional[WebContentExtractor] = None


def get_web_content_extractor() -> WebContentExtractor:
    """Get or create the web content extractor instance."""
    global _extractor_instance
    if _extractor_instance is None:
        _extractor_instance = WebContentExtractor()
    return _extractor_instance
