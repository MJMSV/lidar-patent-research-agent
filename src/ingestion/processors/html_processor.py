"""
HTML document processor.

Extracts clean text from web pages using trafilatura and BeautifulSoup.
"""

import re
from typing import Any
from urllib.parse import urljoin, urlparse

import structlog
from bs4 import BeautifulSoup

from src.core.models import SourceType
from src.ingestion.processors.base import BaseProcessor, ProcessedContent

logger = structlog.get_logger(__name__)


class HTMLProcessor(BaseProcessor):
    """
    Processor for HTML web pages.

    Uses trafilatura for main content extraction and
    BeautifulSoup for structured data extraction.
    """

    name = "html"
    supported_types = [SourceType.WEB_PAGE, SourceType.NEWS_ARTICLE, SourceType.PRESS_RELEASE]
    supported_extensions = [".html", ".htm"]
    supported_mimetypes = ["text/html", "application/xhtml+xml"]

    def __init__(
        self,
        include_links: bool = True,
        include_images: bool = True,
        include_tables: bool = True,
        min_content_length: int = 100,
    ):
        super().__init__()
        self.include_links = include_links
        self.include_images = include_images
        self.include_tables = include_tables
        self.min_content_length = min_content_length

    async def process(
        self,
        content: str | bytes,
        url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcessedContent:
        """
        Process HTML content.

        Args:
            content: HTML content (string or bytes)
            url: Source URL for resolving relative links
            metadata: Additional metadata

        Returns:
            ProcessedContent with extracted text
        """
        import time

        import trafilatura

        start_time = time.time()
        warnings = []

        # Ensure string content
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="replace")

        # Extract main content using trafilatura
        extracted = trafilatura.extract(
            content,
            include_links=self.include_links,
            include_images=self.include_images,
            include_tables=self.include_tables,
            include_comments=False,
            no_fallback=False,
            favor_recall=True,
        )

        # Fallback to BeautifulSoup if trafilatura fails
        if not extracted or len(extracted) < self.min_content_length:
            warnings.append("Trafilatura extraction failed, using fallback")
            extracted = self._fallback_extraction(content)

        # Parse with BeautifulSoup for additional data
        soup = BeautifulSoup(content, "lxml")

        # Extract title
        title = self._extract_title(soup)

        # Extract metadata
        meta = self._extract_meta(soup)
        if metadata:
            meta.update(metadata)

        # Extract links
        links = self._extract_links(soup, url) if self.include_links else []

        # Extract images
        images = self._extract_images(soup, url) if self.include_images else []

        # Extract tables
        tables = self._extract_tables(soup) if self.include_tables else []

        # Detect language
        language = self._detect_language(soup, extracted)

        # Get publication date
        pub_date = self._extract_publication_date(soup, meta)

        processing_time = (time.time() - start_time) * 1000

        return ProcessedContent(
            text=extracted or "",
            title=title,
            language=language,
            publication_date=pub_date,
            metadata=meta,
            links=links,
            images=images,
            tables=tables,
            processor=self.name,
            processing_time_ms=processing_time,
            warnings=warnings,
        )

    def _fallback_extraction(self, html: str) -> str:
        """Fallback text extraction using BeautifulSoup."""
        soup = BeautifulSoup(html, "lxml")

        # Remove script and style elements
        for element in soup(["script", "style", "nav", "header", "footer", "aside"]):
            element.decompose()

        # Get text
        text = soup.get_text(separator="\n", strip=True)

        # Clean up whitespace
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        text = "\n".join(lines)

        return text

    def _extract_title(self, soup: BeautifulSoup) -> str | None:
        """Extract page title."""
        # Try og:title first
        og_title = soup.find("meta", property="og:title")
        if og_title and og_title.get("content"):
            return og_title["content"]

        # Try title tag
        title_tag = soup.find("title")
        if title_tag:
            return title_tag.get_text(strip=True)

        # Try h1
        h1 = soup.find("h1")
        if h1:
            return h1.get_text(strip=True)

        return None

    def _extract_meta(self, soup: BeautifulSoup) -> dict[str, Any]:
        """Extract metadata from meta tags."""
        meta = {}

        # Standard meta tags
        meta_tags = {
            "description": ["description", "og:description"],
            "author": ["author", "article:author"],
            "keywords": ["keywords"],
            "publisher": ["og:site_name", "publisher"],
        }

        for key, names in meta_tags.items():
            for name in names:
                tag = soup.find("meta", attrs={"name": name}) or soup.find(
                    "meta", attrs={"property": name}
                )
                if tag and tag.get("content"):
                    meta[key] = tag["content"]
                    break

        # JSON-LD structured data
        json_ld = soup.find("script", type="application/ld+json")
        if json_ld:
            import json

            try:
                ld_data = json.loads(json_ld.string)
                meta["structured_data"] = ld_data
            except json.JSONDecodeError:
                pass

        return meta

    def _extract_links(self, soup: BeautifulSoup, base_url: str | None) -> list[str]:
        """Extract links from page."""
        links = []

        for a in soup.find_all("a", href=True):
            href = a["href"]

            # Skip anchors and javascript
            if href.startswith("#") or href.startswith("javascript:"):
                continue

            # Resolve relative URLs
            if base_url and not href.startswith(("http://", "https://")):
                href = urljoin(base_url, href)

            links.append(href)

        return list(set(links))  # Deduplicate

    def _extract_images(
        self, soup: BeautifulSoup, base_url: str | None
    ) -> list[dict[str, str]]:
        """Extract images from page."""
        images = []

        for img in soup.find_all("img", src=True):
            src = img["src"]

            # Resolve relative URLs
            if base_url and not src.startswith(("http://", "https://", "data:")):
                src = urljoin(base_url, src)

            images.append(
                {
                    "src": src,
                    "alt": img.get("alt", ""),
                    "title": img.get("title", ""),
                }
            )

        return images

    def _extract_tables(self, soup: BeautifulSoup) -> list[dict[str, Any]]:
        """Extract tables from page."""
        tables = []

        for table in soup.find_all("table"):
            rows = []

            for tr in table.find_all("tr"):
                cells = []
                for cell in tr.find_all(["td", "th"]):
                    cells.append(cell.get_text(strip=True))
                if cells:
                    rows.append(cells)

            if rows:
                # Try to identify headers
                headers = rows[0] if rows else []
                data = rows[1:] if len(rows) > 1 else []

                tables.append(
                    {
                        "headers": headers,
                        "rows": data,
                        "row_count": len(rows),
                    }
                )

        return tables

    def _detect_language(self, soup: BeautifulSoup, text: str) -> str:
        """Detect content language."""
        # Check html lang attribute
        html_tag = soup.find("html")
        if html_tag and html_tag.get("lang"):
            return html_tag["lang"][:2]

        # Check meta tag
        lang_meta = soup.find("meta", attrs={"http-equiv": "content-language"})
        if lang_meta and lang_meta.get("content"):
            return lang_meta["content"][:2]

        # Default to English
        return "en"

    def _extract_publication_date(
        self, soup: BeautifulSoup, meta: dict
    ):
        """Extract publication date."""
        from datetime import datetime

        # Try structured data
        if "structured_data" in meta:
            sd = meta["structured_data"]
            if isinstance(sd, dict):
                for key in ["datePublished", "dateCreated", "dateModified"]:
                    if key in sd:
                        try:
                            return datetime.fromisoformat(sd[key].replace("Z", "+00:00"))
                        except (ValueError, AttributeError):
                            pass

        # Try meta tags
        date_metas = [
            ("meta", {"property": "article:published_time"}),
            ("meta", {"name": "date"}),
            ("meta", {"name": "DC.date"}),
            ("time", {"datetime": True}),
        ]

        for tag_name, attrs in date_metas:
            tag = soup.find(tag_name, attrs=attrs)
            if tag:
                date_str = tag.get("content") or tag.get("datetime")
                if date_str:
                    try:
                        return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                    except ValueError:
                        pass

        return None


# Register processor
from src.ingestion.processors.base import processor_registry

processor_registry.register(HTMLProcessor())
