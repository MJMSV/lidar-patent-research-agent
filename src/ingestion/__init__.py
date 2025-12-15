"""
Data ingestion module for LIDAR Research Agent.

Contains document processors, patent downloading, and crawling infrastructure.
"""

from src.ingestion.processors import (
    BaseProcessor,
    HTMLProcessor,
    OCRProcessor,
    PDFProcessor,
    ProcessedContent,
    ProcessedDocument,
    processor_registry,
)
from src.ingestion.patent_downloader import (
    PatentDocument,
    PatentDownloaderService,
    get_patent_downloader,
)

__all__ = [
    "BaseProcessor",
    "HTMLProcessor",
    "OCRProcessor",
    "PDFProcessor",
    "ProcessedContent",
    "ProcessedDocument",
    "processor_registry",
    "PatentDocument",
    "PatentDownloaderService",
    "get_patent_downloader",
]
