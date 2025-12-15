"""
Reference Tracker Service

Tracks all sources and generates citations following EoU standards.
Every piece of evidence must have a verifiable citation.
"""

import uuid
import json
import hashlib
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, asdict
from enum import Enum

import asyncpg

from src.services.document_processor import SourceType


class CitationStyle(str, Enum):
    """Citation formatting styles."""
    APA = "APA"
    CHICAGO = "CHICAGO"
    IEEE = "IEEE"
    SIMPLE = "SIMPLE"


@dataclass
class DocumentReference:
    """
    Tracks source URL and metadata for every piece of evidence.

    Every mapping MUST have verifiable citation including:
    - URL
    - Document name / title
    - Page/section reference
    - For images: figure number, description
    """
    id: uuid.UUID
    url: str
    source_type: str  # SourceType value
    access_date: datetime
    title: str
    page_section: Optional[str] = None
    figure_number: Optional[str] = None
    reliability_score: float = 0.5
    content_hash: str = ""  # For deduplication
    original_text: Optional[str] = None  # Original quote if non-English
    english_translation: Optional[str] = None  # Translation if needed
    metadata: dict = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "url": self.url,
            "source_type": self.source_type,
            "access_date": self.access_date.isoformat(),
            "title": self.title,
            "page_section": self.page_section,
            "figure_number": self.figure_number,
            "reliability_score": self.reliability_score,
            "content_hash": self.content_hash,
            "original_text": self.original_text,
            "english_translation": self.english_translation,
            "metadata": self.metadata,
        }

    def to_citation(self, style: CitationStyle = CitationStyle.SIMPLE) -> str:
        """Generate formatted citation."""
        if style == CitationStyle.SIMPLE:
            parts = [self.title]
            if self.page_section:
                parts.append(f"({self.page_section})")
            parts.append(f"Retrieved from {self.url}")
            parts.append(f"[Accessed: {self.access_date.strftime('%Y-%m-%d')}]")
            return ". ".join(parts)

        elif style == CitationStyle.APA:
            date_str = self.access_date.strftime("%Y, %B %d")
            return f"{self.title}. Retrieved {date_str}, from {self.url}"

        elif style == CitationStyle.IEEE:
            return f'"{self.title}," [Online]. Available: {self.url}. [Accessed: {self.access_date.strftime("%d-%b-%Y")}]'

        elif style == CitationStyle.CHICAGO:
            return f'"{self.title}." Accessed {self.access_date.strftime("%B %d, %Y")}. {self.url}.'

        return self.to_citation(CitationStyle.SIMPLE)


class ReferenceTracker:
    """
    Tracks all sources and generates citations.

    EoU Standard Requirements:
    - Every mapping MUST have verifiable citation
    - Include: URL, document name, page/section
    - For images: figure number, description
    - For non-English: original + translation
    """

    CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS document_references (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        url TEXT NOT NULL,
        source_type VARCHAR(50) NOT NULL,
        access_date TIMESTAMP NOT NULL,
        title TEXT NOT NULL,
        page_section VARCHAR(255),
        figure_number VARCHAR(50),
        reliability_score FLOAT DEFAULT 0.5,
        content_hash VARCHAR(64) UNIQUE,
        original_text TEXT,
        english_translation TEXT,
        metadata JSONB DEFAULT '{}',
        created_at TIMESTAMP DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_references_url ON document_references(url);
    CREATE INDEX IF NOT EXISTS idx_references_content_hash ON document_references(content_hash);
    CREATE INDEX IF NOT EXISTS idx_references_source_type ON document_references(source_type);
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def ensure_table(self) -> None:
        """Create the table if it doesn't exist."""
        async with self.pool.acquire() as conn:
            await conn.execute(self.CREATE_TABLE_SQL)

    async def add_reference(self, ref: DocumentReference) -> uuid.UUID:
        """
        Store reference in database.

        Checks for duplicates using content_hash.

        Args:
            ref: DocumentReference to store

        Returns:
            UUID of the reference (existing or new)
        """
        # Check for duplicate by content_hash
        if ref.content_hash:
            existing = await self._get_by_hash(ref.content_hash)
            if existing:
                return existing.id

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO document_references
                (id, url, source_type, access_date, title, page_section, figure_number,
                 reliability_score, content_hash, original_text, english_translation, metadata)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
                ON CONFLICT (content_hash) DO UPDATE SET
                    access_date = EXCLUDED.access_date,
                    metadata = document_references.metadata || EXCLUDED.metadata
                """,
                ref.id,
                ref.url,
                ref.source_type,
                ref.access_date,
                ref.title,
                ref.page_section,
                ref.figure_number,
                ref.reliability_score,
                ref.content_hash or hashlib.sha256(ref.url.encode()).hexdigest(),
                ref.original_text,
                ref.english_translation,
                json.dumps(ref.metadata or {}),
            )

        return ref.id

    async def get_reference(self, ref_id: uuid.UUID) -> Optional[DocumentReference]:
        """
        Get a reference by ID.

        Args:
            ref_id: UUID of the reference

        Returns:
            DocumentReference or None
        """
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM document_references WHERE id = $1
                """,
                ref_id,
            )

        if not row:
            return None

        return self._row_to_reference(row)

    async def get_references_by_url(self, url: str) -> list[DocumentReference]:
        """
        Get all references for a URL.

        Args:
            url: Source URL

        Returns:
            List of DocumentReference instances
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM document_references WHERE url = $1
                ORDER BY access_date DESC
                """,
                url,
            )

        return [self._row_to_reference(row) for row in rows]

    async def _get_by_hash(self, content_hash: str) -> Optional[DocumentReference]:
        """Get reference by content hash (for deduplication)."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM document_references WHERE content_hash = $1
                """,
                content_hash,
            )

        if not row:
            return None

        return self._row_to_reference(row)

    def create_reference(
        self,
        url: str,
        title: str,
        source_type: SourceType,
        page_section: Optional[str] = None,
        figure_number: Optional[str] = None,
        content_hash: str = "",
        original_text: Optional[str] = None,
        english_translation: Optional[str] = None,
        reliability_score: float = 0.5,
        metadata: dict = None,
    ) -> DocumentReference:
        """
        Create a new DocumentReference.

        Args:
            url: Source URL
            title: Document title
            source_type: Type of source (SourceType)
            page_section: Page or section reference
            figure_number: Figure number for images
            content_hash: Hash for deduplication
            original_text: Original text (if non-English)
            english_translation: English translation
            reliability_score: Score 0.0-1.0
            metadata: Additional metadata

        Returns:
            DocumentReference instance (not yet saved)
        """
        return DocumentReference(
            id=uuid.uuid4(),
            url=url,
            source_type=source_type.value if isinstance(source_type, SourceType) else source_type,
            access_date=datetime.utcnow(),
            title=title,
            page_section=page_section,
            figure_number=figure_number,
            reliability_score=reliability_score,
            content_hash=content_hash or hashlib.sha256(url.encode()).hexdigest(),
            original_text=original_text,
            english_translation=english_translation,
            metadata=metadata or {},
        )

    def generate_citation(
        self,
        ref: DocumentReference,
        style: CitationStyle = CitationStyle.SIMPLE
    ) -> str:
        """
        Generate formatted citation for a reference.

        Args:
            ref: DocumentReference
            style: Citation style (APA, CHICAGO, IEEE, SIMPLE)

        Returns:
            Formatted citation string
        """
        return ref.to_citation(style)

    def generate_bibliography(
        self,
        refs: list[DocumentReference],
        style: CitationStyle = CitationStyle.SIMPLE
    ) -> str:
        """
        Generate full bibliography for a list of references.

        Args:
            refs: List of DocumentReference instances
            style: Citation style

        Returns:
            Formatted bibliography string
        """
        # Sort by source type (TIER1 first) and then by title
        tier_order = {
            SourceType.OFFICIAL_SITE.value: 1,
            SourceType.TECHNICAL_DOC.value: 2,
            SourceType.REGULATORY.value: 3,
            SourceType.PATENT.value: 4,
            SourceType.PDF.value: 5,
            SourceType.NEWS.value: 6,
            SourceType.IMAGE.value: 7,
            SourceType.OTHER.value: 8,
        }

        sorted_refs = sorted(
            refs,
            key=lambda r: (tier_order.get(r.source_type, 99), r.title.lower())
        )

        lines = ["## Bibliography\n"]

        current_tier = None
        tier_names = {
            1: "### Primary Sources (Official)",
            2: "### Primary Sources (Technical Documentation)",
            3: "### Regulatory Sources",
            4: "### Patent Sources",
            5: "### PDF Documents",
            6: "### News & Press Releases",
            7: "### Images",
            8: "### Other Sources",
        }

        for ref in sorted_refs:
            tier = tier_order.get(ref.source_type, 99)
            if tier != current_tier:
                current_tier = tier
                if tier in tier_names:
                    lines.append(f"\n{tier_names[tier]}\n")

            citation = ref.to_citation(style)
            lines.append(f"- {citation}")

            # Add original text/translation if present
            if ref.original_text and ref.english_translation:
                lines.append(f"  - Original: \"{ref.original_text[:100]}...\"")
                lines.append(f"  - Translation: \"{ref.english_translation[:100]}...\"")

        return "\n".join(lines)

    def _row_to_reference(self, row: asyncpg.Record) -> DocumentReference:
        """Convert database row to DocumentReference."""
        metadata = row["metadata"]
        if isinstance(metadata, str):
            metadata = json.loads(metadata)

        return DocumentReference(
            id=row["id"],
            url=row["url"],
            source_type=row["source_type"],
            access_date=row["access_date"],
            title=row["title"],
            page_section=row["page_section"],
            figure_number=row["figure_number"],
            reliability_score=row["reliability_score"],
            content_hash=row["content_hash"],
            original_text=row["original_text"],
            english_translation=row["english_translation"],
            metadata=metadata,
        )


# Factory function
async def get_reference_tracker(pool: asyncpg.Pool) -> ReferenceTracker:
    """
    Get a ReferenceTracker service instance.

    Args:
        pool: asyncpg connection pool

    Returns:
        ReferenceTracker instance with table ensured
    """
    tracker = ReferenceTracker(pool)
    await tracker.ensure_table()
    return tracker
