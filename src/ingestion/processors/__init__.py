"""
Document processors for LIDAR Research Agent.

Available processors:
- HTMLProcessor: Web pages, news articles
- PDFProcessor: Technical documents, datasheets
- PatentPDFProcessor: Patent documents
- OCRProcessor: Scanned documents and images
- LidarSpecSheetProcessor: LIDAR specification sheets
"""

from src.ingestion.processors.base import (
    BaseProcessor,
    ProcessedContent,
    ProcessedDocument,
    ProcessorRegistry,
    processor_registry,
)
from src.ingestion.processors.html_processor import HTMLProcessor
from src.ingestion.processors.pdf_processor import PDFProcessor, PatentPDFProcessor
from src.ingestion.processors.ocr_processor import (
    OCRProcessor,
    LidarSpecSheetProcessor,
)

__all__ = [
    # Base classes
    "BaseProcessor",
    "ProcessedContent",
    "ProcessedDocument",
    "ProcessorRegistry",
    "processor_registry",
    # Processors
    "HTMLProcessor",
    "PDFProcessor",
    "PatentPDFProcessor",
    "OCRProcessor",
    "LidarSpecSheetProcessor",
]
