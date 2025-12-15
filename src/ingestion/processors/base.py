"""
Base document processor interface.

Defines the abstract base class for all document processors.
"""

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import structlog

from src.core.models import SourceType

logger = structlog.get_logger(__name__)


@dataclass
class ProcessedContent:
    """Result of document processing."""

    # Content
    text: str
    title: str | None = None
    summary: str | None = None

    # Metadata
    language: str = "en"
    word_count: int = 0
    publication_date: datetime | None = None

    # Extracted data
    metadata: dict[str, Any] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)
    images: list[dict[str, str]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)

    # Processing info
    processor: str = ""
    processing_time_ms: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self):
        if self.text:
            self.word_count = len(self.text.split())


@dataclass
class ProcessedDocument:
    """Full processed document with all metadata."""

    id: UUID
    url: str
    source_type: SourceType

    # Hashes for deduplication
    url_hash: str
    content_hash: str
    simhash: int | None = None

    # Content
    raw_content: str | None = None
    processed: ProcessedContent | None = None

    # Metadata
    fetch_date: datetime = field(default_factory=datetime.utcnow)
    http_status: int | None = None
    content_type: str | None = None

    @classmethod
    def create(
        cls,
        url: str,
        source_type: SourceType,
        raw_content: str | None = None,
    ) -> "ProcessedDocument":
        """Create new processed document."""
        url_hash = hashlib.sha256(url.encode()).hexdigest()
        content_hash = (
            hashlib.sha256(raw_content.encode()).hexdigest() if raw_content else ""
        )

        return cls(
            id=uuid4(),
            url=url,
            source_type=source_type,
            url_hash=url_hash,
            content_hash=content_hash,
            raw_content=raw_content,
        )


class BaseProcessor(ABC):
    """
    Abstract base class for document processors.

    Implement this class for each document type:
    - HTML: Web pages
    - PDF: Technical documents, patents
    - Academic: Papers from arXiv, etc.
    - Patent: Patent documents
    - GitHub: Repository content
    - OCR: Scanned documents and images
    """

    name: str = "base"
    supported_types: list[SourceType] = []
    supported_extensions: list[str] = []
    supported_mimetypes: list[str] = []

    def __init__(self):
        self.logger = structlog.get_logger(self.__class__.__name__)

    def can_process(
        self,
        source_type: SourceType | None = None,
        extension: str | None = None,
        mimetype: str | None = None,
    ) -> bool:
        """Check if this processor can handle the document."""
        if source_type and source_type in self.supported_types:
            return True
        if extension and extension.lower() in self.supported_extensions:
            return True
        if mimetype and mimetype in self.supported_mimetypes:
            return True
        return False

    @abstractmethod
    async def process(
        self,
        content: str | bytes,
        url: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcessedContent:
        """
        Process document content.

        Args:
            content: Raw document content (text or bytes)
            url: Source URL (optional)
            metadata: Additional metadata

        Returns:
            ProcessedContent with extracted text and metadata
        """
        pass

    async def process_url(self, url: str) -> ProcessedDocument:
        """
        Fetch and process document from URL.

        Args:
            url: URL to fetch and process

        Returns:
            ProcessedDocument with all data
        """
        import time

        import httpx

        start_time = time.time()

        # Determine source type from URL
        source_type = self._guess_source_type(url)

        # Fetch content
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url)
            response.raise_for_status()

            content = response.text if response.headers.get(
                "content-type", ""
            ).startswith("text") else response.content

        # Create document
        doc = ProcessedDocument.create(
            url=url,
            source_type=source_type,
            raw_content=content if isinstance(content, str) else None,
        )
        doc.http_status = response.status_code
        doc.content_type = response.headers.get("content-type")

        # Process content
        processed = await self.process(content, url)
        processed.processing_time_ms = (time.time() - start_time) * 1000
        processed.processor = self.name
        doc.processed = processed

        return doc

    def _guess_source_type(self, url: str) -> SourceType:
        """Guess source type from URL."""
        url_lower = url.lower()

        if ".pdf" in url_lower:
            return SourceType.PDF
        elif "arxiv.org" in url_lower:
            return SourceType.ACADEMIC_PAPER
        elif "patents.google" in url_lower or "uspto.gov" in url_lower:
            return SourceType.PATENT
        elif "github.com" in url_lower:
            return SourceType.GITHUB_REPO
        else:
            return SourceType.WEB_PAGE

    def extract_metadata(self, content: str) -> dict[str, Any]:
        """Extract common metadata from content."""
        metadata = {}

        # Extract potential dates
        import re

        date_patterns = [
            r"\d{4}-\d{2}-\d{2}",
            r"\d{2}/\d{2}/\d{4}",
            r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}",
        ]

        dates = []
        for pattern in date_patterns:
            matches = re.findall(pattern, content)
            dates.extend(matches[:3])  # Limit to first 3

        if dates:
            metadata["extracted_dates"] = dates

        return metadata


class ProcessorRegistry:
    """Registry for document processors."""

    def __init__(self):
        self._processors: dict[str, BaseProcessor] = {}

    def register(self, processor: BaseProcessor) -> None:
        """Register a processor."""
        self._processors[processor.name] = processor
        logger.info(
            "Processor registered",
            name=processor.name,
            types=processor.supported_types,
        )

    def get(self, name: str) -> BaseProcessor | None:
        """Get processor by name."""
        return self._processors.get(name)

    def find_processor(
        self,
        source_type: SourceType | None = None,
        extension: str | None = None,
        mimetype: str | None = None,
    ) -> BaseProcessor | None:
        """Find suitable processor for document."""
        for processor in self._processors.values():
            if processor.can_process(source_type, extension, mimetype):
                return processor
        return None

    def list_processors(self) -> list[str]:
        """List registered processor names."""
        return list(self._processors.keys())


# Global registry
processor_registry = ProcessorRegistry()
