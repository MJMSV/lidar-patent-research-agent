"""
Patent downloader service using patent-downloader library.

Integrates with https://github.com/MJMSV/patent-downloader for
downloading patent documents from multiple sources:
- EPO Open Patent Services (OPS) API
- USPTO APIs
- Google Patents
- Espacenet
"""

import asyncio
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import structlog

from src.core.config import settings
from src.core.exceptions import FetchError, ProcessingError

logger = structlog.get_logger(__name__)


@dataclass
class PatentDocument:
    """Downloaded patent document."""

    patent_number: str
    patent_office: str  # USPTO, EPO, CN, JP, KR, WO, etc.

    # Document content
    title: str | None = None
    abstract: str | dict | None = None
    description_paragraphs: list[dict] = field(default_factory=list)
    claims: list[dict] = field(default_factory=list)

    # Metadata
    filing_date: datetime | None = None
    publication_date: datetime | None = None
    grant_date: datetime | None = None

    # Parties
    assignees: list[str] = field(default_factory=list)
    applicants: list[str] = field(default_factory=list)
    inventors: list[str] = field(default_factory=list)

    # Classification
    cpc_codes: list[str] = field(default_factory=list)
    ipc_codes: list[str] = field(default_factory=list)

    # Language info
    original_language: str | None = None
    translated: bool = False

    # Status
    biblio_retrieved: bool = False
    description_retrieved: bool = False
    claims_retrieved: bool = False
    sources_used: list[str] = field(default_factory=list)

    # Raw data
    raw_data: dict[str, Any] = field(default_factory=dict)

    # Download info
    downloaded_at: datetime = field(default_factory=datetime.utcnow)
    json_path: Path | None = None

    @property
    def claims_text(self) -> str | None:
        """Get claims as plain text."""
        if not self.claims:
            return None

        claims_parts = []
        for claim in self.claims:
            num = claim.get('number', '')
            text = claim.get('text', '') or claim.get('translated_text', '') or claim.get('original_text', '')
            if text:
                claims_parts.append(f"{num}. {text}" if num else text)

        return "\n\n".join(claims_parts) if claims_parts else None

    @property
    def description_text(self) -> str | None:
        """Get description as plain text."""
        if not self.description_paragraphs:
            return None

        parts = []
        for para in self.description_paragraphs:
            text = para.get('text', '') or para.get('translated_text', '') or para.get('original_text', '')
            if text:
                parts.append(text)

        return "\n\n".join(parts) if parts else None

    @property
    def abstract_text(self) -> str | None:
        """Get abstract as plain text."""
        if not self.abstract:
            return None
        if isinstance(self.abstract, str):
            return self.abstract
        if isinstance(self.abstract, dict):
            return self.abstract.get('text') or self.abstract.get('translated_text') or self.abstract.get('original_text')
        return None


class PatentDownloaderService:
    """
    Service for downloading patents using patent-downloader library.

    Supports multiple patent offices via multiple sources:
    - EPO (European Patent Office) via OPS API
    - USPTO (United States) via PatentsView and PatFT
    - Google Patents for CN, JP, KR, and fallback
    - Supports: EP, US, CN, JP, KR, DE, FR, GB, WO and more
    """

    def __init__(
        self,
        epo_consumer_key: str | None = None,
        epo_consumer_secret: str | None = None,
        download_dir: Path | None = None,
        target_language: str = "en",
    ):
        self.epo_consumer_key = epo_consumer_key or os.environ.get("EPO_CONSUMER_KEY", "")
        self.epo_consumer_secret = epo_consumer_secret or os.environ.get("EPO_CONSUMER_SECRET", "")
        self.download_dir = download_dir or settings.data_dir / "patents"
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.target_language = target_language

        # Clients (lazy initialized)
        self._epo_client = None
        self._uspto_client = None
        self._google_client = None
        self._initialized = False

    def _initialize_clients(self):
        """Initialize the patent downloader clients."""
        if self._initialized:
            return

        try:
            from patent_downloader import EPOClient, USPTOClient, GooglePatentsClient

            # Initialize EPO client
            if self.epo_consumer_key and self.epo_consumer_secret:
                self._epo_client = EPOClient(self.epo_consumer_key, self.epo_consumer_secret)
                if not self._epo_client.authenticate():
                    logger.warning("EPO authentication failed - EPO source will be unavailable")
                    self._epo_client = None
            else:
                logger.warning("EPO credentials not provided - EPO source will be unavailable")

            # Initialize USPTO client
            self._uspto_client = USPTOClient()

            # Initialize Google Patents client
            self._google_client = GooglePatentsClient()

            self._initialized = True
            logger.info("Patent downloader clients initialized")

        except ImportError as e:
            logger.error("patent-downloader library not installed", error=str(e))
            raise ImportError(
                "patent-downloader library not found. "
                "Install with: pip install git+https://github.com/MJMSV/patent-downloader.git"
            )

    async def download_patent(
        self,
        patent_number: str,
        office: str | None = None,
        target_language: str | None = None,
    ) -> PatentDocument:
        """
        Download a patent document from multiple sources.

        Args:
            patent_number: Patent number (e.g., "US10123456", "EP3048840B1", "CN110000001A")
            office: Patent office (auto-detected if not provided)
            target_language: Target language for translation (default: "en")

        Returns:
            PatentDocument with metadata and content
        """
        target_lang = target_language or self.target_language

        logger.info(
            "Downloading patent",
            patent_number=patent_number,
            target_language=target_lang,
        )

        # Initialize clients if not done
        self._initialize_clients()

        try:
            # Run download in executor (library is synchronous)
            loop = asyncio.get_event_loop()
            patent_data = await loop.run_in_executor(
                None,
                self._sync_download_patent,
                patent_number,
                target_lang,
            )

            # Convert to PatentDocument
            doc = self._parse_patent_data(patent_data, patent_number)

            logger.info(
                "Patent downloaded successfully",
                patent_number=patent_number,
                office=doc.patent_office,
                has_claims=doc.claims_retrieved,
                has_description=doc.description_retrieved,
                sources=doc.sources_used,
            )

            return doc

        except Exception as e:
            logger.error(
                "Patent download failed",
                patent_number=patent_number,
                error=str(e),
            )
            raise FetchError(
                url=f"patent://{patent_number}",
                reason=str(e),
            )

    def _sync_download_patent(self, patent_number: str, target_language: str) -> dict:
        """Synchronous patent download using the library."""
        from patent_downloader import download_patent, detect_patent_office

        # Use the library's download function
        output_file = download_patent(
            epo_client=self._epo_client,
            uspto_client=self._uspto_client,
            google_client=self._google_client,
            patent_number=patent_number,
            output_dir=str(self.download_dir),
            target_language=target_language,
        )

        # Read the JSON file
        if output_file and Path(output_file).exists():
            with open(output_file, 'r', encoding='utf-8') as f:
                return json.load(f)

        # If no file was created, return minimal data
        return {
            'patent_number': patent_number,
            'patent_office': detect_patent_office(patent_number),
            'status': {
                'biblio_retrieved': False,
                'description_retrieved': False,
                'claims_retrieved': False,
                'sources_used': []
            }
        }

    def _parse_patent_data(self, data: dict, patent_number: str) -> PatentDocument:
        """Parse downloaded data into PatentDocument."""

        # Extract bibliographic data
        biblio = data.get('bibliographic_data', {})

        # Extract claims
        claims_data = data.get('claims', {})
        claims = claims_data.get('claims', []) if isinstance(claims_data, dict) else []

        # Extract description
        desc_data = data.get('description', {})
        paragraphs = desc_data.get('paragraphs', []) if isinstance(desc_data, dict) else []

        # Extract status
        status = data.get('status', {})

        # Build PatentDocument
        doc = PatentDocument(
            patent_number=data.get('patent_number', patent_number),
            patent_office=data.get('patent_office', 'UNKNOWN'),
            title=data.get('title'),
            abstract=data.get('abstract'),
            description_paragraphs=paragraphs,
            claims=claims,
            applicants=biblio.get('applicants', []),
            inventors=biblio.get('inventors', []),
            cpc_codes=biblio.get('cpc_classifications', []),
            ipc_codes=biblio.get('ipc_classifications', []),
            original_language=desc_data.get('original_language') if isinstance(desc_data, dict) else None,
            translated=status.get('translated', False),
            biblio_retrieved=status.get('biblio_retrieved', False),
            description_retrieved=status.get('description_retrieved', False),
            claims_retrieved=status.get('claims_retrieved', False),
            sources_used=status.get('sources_used', []),
            raw_data=data,
        )

        # Set JSON path if file exists
        clean_number = patent_number.strip().upper().replace(" ", "").replace("-", "")
        json_path = self.download_dir / f"{clean_number}.json"
        if json_path.exists():
            doc.json_path = json_path

        return doc

    async def download_batch(
        self,
        patent_numbers: list[str],
        target_language: str | None = None,
        max_concurrent: int = 3,
    ) -> list[PatentDocument]:
        """
        Download multiple patents with rate limiting.

        Args:
            patent_numbers: List of patent numbers
            target_language: Target language for translation
            max_concurrent: Maximum concurrent downloads (limited due to rate limits)

        Returns:
            List of downloaded PatentDocuments
        """
        semaphore = asyncio.Semaphore(max_concurrent)
        target_lang = target_language or self.target_language

        async def download_with_semaphore(patent_num: str):
            async with semaphore:
                try:
                    # Add delay between requests to respect rate limits
                    await asyncio.sleep(2)
                    return await self.download_patent(patent_num, target_language=target_lang)
                except Exception as e:
                    logger.error(
                        "Batch download failed for patent",
                        patent_number=patent_num,
                        error=str(e),
                    )
                    return None

        tasks = [download_with_semaphore(pn) for pn in patent_numbers]
        results = await asyncio.gather(*tasks)

        return [r for r in results if r is not None]

    async def download_from_file(
        self,
        file_path: str | Path,
        target_language: str | None = None,
    ) -> list[PatentDocument]:
        """
        Download patents from a file (one patent number per line).

        Args:
            file_path: Path to file with patent numbers
            target_language: Target language for translation

        Returns:
            List of downloaded PatentDocuments
        """
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Patent list file not found: {file_path}")

        patent_numbers = []
        with open(file_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    patent_numbers.append(line)

        logger.info(f"Found {len(patent_numbers)} patents in file")
        return await self.download_batch(patent_numbers, target_language)

    def get_cached_patent(self, patent_number: str) -> PatentDocument | None:
        """
        Get patent from local cache if available.

        Args:
            patent_number: Patent number

        Returns:
            PatentDocument if cached, None otherwise
        """
        clean_number = patent_number.strip().upper().replace(" ", "").replace("-", "")
        json_path = self.download_dir / f"{clean_number}.json"

        if not json_path.exists():
            return None

        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return self._parse_patent_data(data, patent_number)
        except Exception as e:
            logger.warning(f"Failed to load cached patent: {e}")
            return None

    def list_cached_patents(self) -> list[str]:
        """List all cached patent numbers."""
        patents = []
        for json_file in self.download_dir.glob("*.json"):
            patents.append(json_file.stem)
        return patents


# =============================================================================
# Factory Functions
# =============================================================================


def get_patent_downloader(
    epo_consumer_key: str | None = None,
    epo_consumer_secret: str | None = None,
) -> PatentDownloaderService:
    """Get patent downloader service instance."""
    return PatentDownloaderService(
        epo_consumer_key=epo_consumer_key,
        epo_consumer_secret=epo_consumer_secret,
    )
