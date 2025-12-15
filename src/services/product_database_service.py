"""
Product Database Service

Stores discovered products in PostgreSQL and Qdrant.
Links products to source references for EoU citations.
"""

import uuid
import json
import hashlib
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field, asdict

import asyncpg
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import PointStruct

from src.services.document_processor import SourceType
from src.services.reference_tracker import ReferenceTracker, DocumentReference


@dataclass
class ProductSpec:
    """
    LIDAR product specification.

    Stores technical specs that can be matched to patent claims.
    """
    name: str
    manufacturer: str
    description: str = ""

    # Technical specifications
    range_m: Optional[float] = None  # Detection range in meters
    fov_horizontal: Optional[float] = None  # Horizontal field of view (degrees)
    fov_vertical: Optional[float] = None  # Vertical field of view (degrees)
    wavelength_nm: Optional[int] = None  # Laser wavelength (nm)
    resolution_horizontal: Optional[float] = None  # Horizontal angular resolution
    resolution_vertical: Optional[float] = None  # Vertical angular resolution
    frame_rate_hz: Optional[float] = None  # Frame rate (Hz)
    points_per_second: Optional[int] = None  # Points per second
    channels: Optional[int] = None  # Number of vertical channels

    # Technology type
    scanning_type: Optional[str] = None  # rotating, MEMS, OPA, flash
    detection_type: Optional[str] = None  # APD, SPAD, SiPM
    ranging_type: Optional[str] = None  # ToF, FMCW

    # Metadata
    url: str = ""
    features: list[str] = field(default_factory=list)
    applications: list[str] = field(default_factory=list)
    source_references: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ProductSpec":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ProductMatch:
    """Result of product search or match."""
    product_id: uuid.UUID
    name: str
    manufacturer: str
    relevance_score: float
    matching_specs: list[str] = field(default_factory=list)
    evidence_text: str = ""


class ProductDatabaseService:
    """
    Stores discovered products in database.

    Functions:
    - Add products to lidar_products table
    - Create entities and aliases
    - Generate embeddings for Qdrant
    - Link products to source references
    """

    COLLECTION_NAME = "lidar_chunks"

    def __init__(
        self,
        pool: asyncpg.Pool,
        qdrant: AsyncQdrantClient,
        ref_tracker: ReferenceTracker,
    ):
        self.pool = pool
        self.qdrant = qdrant
        self.ref_tracker = ref_tracker

    async def add_product(self, product: ProductSpec) -> uuid.UUID:
        """
        Store product in database and Qdrant.

        Args:
            product: ProductSpec to store

        Returns:
            UUID of the product
        """
        # Check for existing product
        existing_id = await self._check_product_exists(product.name, product.manufacturer)
        if existing_id:
            # Update existing product
            await self._update_product(existing_id, product)
            return existing_id

        product_id = uuid.uuid4()

        # Store in lidar_products table
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO lidar_products (
                    id, name, manufacturer, description,
                    range_m, fov_horizontal, fov_vertical,
                    wavelength_nm, resolution_horizontal, resolution_vertical,
                    frame_rate_hz, points_per_second, channels,
                    scanning_type, detection_type, ranging_type,
                    url, features, applications, created_at
                ) VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                    $11, $12, $13, $14, $15, $16, $17, $18, $19, NOW()
                )
                """,
                product_id,
                product.name,
                product.manufacturer,
                product.description,
                product.range_m,
                product.fov_horizontal,
                product.fov_vertical,
                product.wavelength_nm,
                product.resolution_horizontal,
                product.resolution_vertical,
                product.frame_rate_hz,
                product.points_per_second,
                product.channels,
                product.scanning_type,
                product.detection_type,
                product.ranging_type,
                product.url,
                json.dumps(product.features),
                json.dumps(product.applications),
            )

        # Create entity record
        await self._create_entity(product_id, product)

        # Store source references
        for ref_data in product.source_references:
            ref = self.ref_tracker.create_reference(
                url=ref_data.get("url", ""),
                title=ref_data.get("title", product.name),
                source_type=SourceType(ref_data.get("source_type", "OTHER")),
                reliability_score=ref_data.get("reliability_score", 0.5),
                content_hash=ref_data.get("content_hash", ""),
            )
            await self.ref_tracker.add_reference(ref)

            # Link reference to product
            await self._link_reference_to_product(product_id, ref.id)

        # Generate embedding and store in Qdrant
        await self._store_product_embedding(product_id, product)

        return product_id

    async def _check_product_exists(
        self, name: str, manufacturer: str
    ) -> Optional[uuid.UUID]:
        """Check if product already exists."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id FROM lidar_products
                WHERE LOWER(name) = LOWER($1) AND LOWER(manufacturer) = LOWER($2)
                """,
                name,
                manufacturer,
            )
        return row["id"] if row else None

    async def _update_product(self, product_id: uuid.UUID, product: ProductSpec) -> None:
        """Update existing product with new data."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE lidar_products SET
                    description = COALESCE(NULLIF($2, ''), description),
                    range_m = COALESCE($3, range_m),
                    fov_horizontal = COALESCE($4, fov_horizontal),
                    fov_vertical = COALESCE($5, fov_vertical),
                    wavelength_nm = COALESCE($6, wavelength_nm),
                    url = COALESCE(NULLIF($7, ''), url),
                    updated_at = NOW()
                WHERE id = $1
                """,
                product_id,
                product.description,
                product.range_m,
                product.fov_horizontal,
                product.fov_vertical,
                product.wavelength_nm,
                product.url,
            )

    async def _create_entity(self, product_id: uuid.UUID, product: ProductSpec) -> None:
        """Create entity and alias records for product."""
        async with self.pool.acquire() as conn:
            # Create entity
            entity_id = uuid.uuid4()
            await conn.execute(
                """
                INSERT INTO entities (id, name, entity_type, metadata, created_at)
                VALUES ($1, $2, 'product', $3, NOW())
                ON CONFLICT (name, entity_type) DO NOTHING
                """,
                entity_id,
                product.name,
                json.dumps({
                    "manufacturer": product.manufacturer,
                    "product_id": str(product_id),
                }),
            )

            # Create manufacturer entity
            manufacturer_entity_id = uuid.uuid4()
            await conn.execute(
                """
                INSERT INTO entities (id, name, entity_type, metadata, created_at)
                VALUES ($1, $2, 'company', $3, NOW())
                ON CONFLICT (name, entity_type) DO NOTHING
                """,
                manufacturer_entity_id,
                product.manufacturer,
                json.dumps({"type": "lidar_manufacturer"}),
            )

            # Create aliases for common variations
            aliases = self._generate_aliases(product)
            for alias in aliases:
                await conn.execute(
                    """
                    INSERT INTO entity_aliases (entity_id, alias, created_at)
                    VALUES (
                        (SELECT id FROM entities WHERE name = $1 AND entity_type = 'product'),
                        $2, NOW()
                    )
                    ON CONFLICT DO NOTHING
                    """,
                    product.name,
                    alias,
                )

    def _generate_aliases(self, product: ProductSpec) -> list[str]:
        """Generate common name variations."""
        aliases = []
        name = product.name
        manufacturer = product.manufacturer

        # Full name with manufacturer
        aliases.append(f"{manufacturer} {name}")

        # Without spaces
        aliases.append(name.replace(" ", ""))

        # With hyphens
        aliases.append(name.replace(" ", "-"))

        # Lowercase
        aliases.append(name.lower())

        return aliases[:5]

    async def _link_reference_to_product(
        self, product_id: uuid.UUID, reference_id: uuid.UUID
    ) -> None:
        """Link a source reference to a product."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO product_references (product_id, reference_id, created_at)
                VALUES ($1, $2, NOW())
                ON CONFLICT DO NOTHING
                """,
                product_id,
                reference_id,
            )

    async def _store_product_embedding(
        self, product_id: uuid.UUID, product: ProductSpec
    ) -> None:
        """Generate embedding and store in Qdrant."""
        # Build text for embedding
        text_parts = [
            product.name,
            product.manufacturer,
            product.description,
        ]

        # Add specifications as text
        specs = []
        if product.range_m:
            specs.append(f"range {product.range_m}m")
        if product.fov_horizontal:
            specs.append(f"horizontal FoV {product.fov_horizontal} degrees")
        if product.fov_vertical:
            specs.append(f"vertical FoV {product.fov_vertical} degrees")
        if product.wavelength_nm:
            specs.append(f"{product.wavelength_nm}nm wavelength")
        if product.channels:
            specs.append(f"{product.channels} channels")
        if product.scanning_type:
            specs.append(f"{product.scanning_type} scanning")
        if product.detection_type:
            specs.append(f"{product.detection_type} detection")
        if product.ranging_type:
            specs.append(f"{product.ranging_type} ranging")

        text_parts.extend(specs)
        text_parts.extend(product.features)

        embedding_text = " ".join(text_parts)

        # Generate embedding
        try:
            from src.services.embedding_service import get_embedding_service
            embedding_service = get_embedding_service()
            embedding = await embedding_service.embed_text(embedding_text)

            # Store in Qdrant
            point = PointStruct(
                id=str(product_id),
                vector=embedding,
                payload={
                    "type": "product",
                    "product_id": str(product_id),
                    "name": product.name,
                    "manufacturer": product.manufacturer,
                    "text": embedding_text[:2000],
                    "specifications": specs,
                    "url": product.url,
                },
            )

            await self.qdrant.upsert(
                collection_name=self.COLLECTION_NAME,
                points=[point],
            )

        except Exception as e:
            # Log but don't fail - product is still stored in PostgreSQL
            print(f"Warning: Failed to store embedding for {product.name}: {e}")

    async def get_product(self, product_id: uuid.UUID) -> Optional[ProductSpec]:
        """Get product by ID."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM lidar_products WHERE id = $1",
                product_id,
            )

        if not row:
            return None

        return self._row_to_product_spec(row)

    async def get_products_by_manufacturer(self, manufacturer: str) -> list[ProductSpec]:
        """Get all products from a manufacturer."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM lidar_products
                WHERE LOWER(manufacturer) = LOWER($1)
                ORDER BY name
                """,
                manufacturer,
            )

        return [self._row_to_product_spec(row) for row in rows]

    async def search_products(
        self,
        query: str,
        limit: int = 20,
    ) -> list[ProductMatch]:
        """
        Search products using both text and semantic search.

        Args:
            query: Search query
            limit: Maximum results

        Returns:
            List of ProductMatch instances
        """
        matches = []

        # Text search in PostgreSQL
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, name, manufacturer, description,
                       scanning_type, detection_type, ranging_type
                FROM lidar_products
                WHERE name ILIKE $1
                   OR description ILIKE $1
                   OR manufacturer ILIKE $1
                LIMIT $2
                """,
                f"%{query}%",
                limit,
            )

            for row in rows:
                matches.append(ProductMatch(
                    product_id=row["id"],
                    name=row["name"],
                    manufacturer=row["manufacturer"],
                    relevance_score=0.7,  # Text match score
                    matching_specs=[
                        row["scanning_type"],
                        row["detection_type"],
                        row["ranging_type"],
                    ],
                    evidence_text=row["description"][:200] if row["description"] else "",
                ))

        # Semantic search in Qdrant
        try:
            from src.services.embedding_service import get_embedding_service
            embedding_service = get_embedding_service()
            query_embedding = await embedding_service.embed_text(query)

            search_results = await self.qdrant.search(
                collection_name=self.COLLECTION_NAME,
                query_vector=query_embedding,
                query_filter={
                    "must": [{"key": "type", "match": {"value": "product"}}]
                },
                limit=limit,
            )

            for result in search_results:
                # Check if already in matches
                product_id = uuid.UUID(result.payload.get("product_id", ""))
                if not any(m.product_id == product_id for m in matches):
                    matches.append(ProductMatch(
                        product_id=product_id,
                        name=result.payload.get("name", ""),
                        manufacturer=result.payload.get("manufacturer", ""),
                        relevance_score=result.score,
                        matching_specs=result.payload.get("specifications", []),
                        evidence_text=result.payload.get("text", "")[:200],
                    ))

        except Exception as e:
            # Semantic search failed, continue with text results
            pass

        # Sort by relevance score
        matches.sort(key=lambda m: m.relevance_score, reverse=True)

        return matches[:limit]

    async def get_products_for_technology(
        self, tech_keywords: list[str]
    ) -> list[ProductSpec]:
        """
        Get products matching technology keywords.

        Args:
            tech_keywords: List of technology keywords

        Returns:
            List of matching ProductSpec instances
        """
        if not tech_keywords:
            return []

        # Build search condition
        conditions = []
        params = []
        for i, keyword in enumerate(tech_keywords[:10], start=1):
            conditions.append(f"""
                (description ILIKE ${i}
                 OR scanning_type ILIKE ${i}
                 OR detection_type ILIKE ${i}
                 OR ranging_type ILIKE ${i}
                 OR features::text ILIKE ${i})
            """)
            params.append(f"%{keyword}%")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT * FROM lidar_products
                WHERE {' OR '.join(conditions)}
                ORDER BY created_at DESC
                LIMIT 50
                """,
                *params,
            )

        return [self._row_to_product_spec(row) for row in rows]

    async def get_all_products(self, limit: int = 100) -> list[ProductSpec]:
        """Get all products (paginated)."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT lp.*, ac.company_name as manufacturer_name
                FROM lidar_products lp
                LEFT JOIN automotive_companies ac ON lp.manufacturer_id = ac.id
                ORDER BY ac.company_name, lp.product_name
                LIMIT $1
                """,
                limit,
            )

        return [self._row_to_product_spec(row) for row in rows]

    async def get_product_count(self) -> int:
        """Get total product count."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("SELECT COUNT(*) as count FROM lidar_products")
        return row["count"] if row else 0

    async def get_manufacturer_count(self) -> int:
        """Get unique manufacturer count."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT COUNT(DISTINCT manufacturer_id) as count FROM lidar_products WHERE manufacturer_id IS NOT NULL"
            )
        return row["count"] if row else 0

    def _row_to_product_spec(self, row: asyncpg.Record) -> ProductSpec:
        """Convert database row to ProductSpec."""
        # Handle specifications JSONB field
        specs = row.get("specifications")
        if isinstance(specs, str):
            specs = json.loads(specs)
        elif specs is None:
            specs = {}

        # Extract features from specs if available
        features = specs.get("features", []) if isinstance(specs, dict) else []
        applications = specs.get("applications", []) if isinstance(specs, dict) else []

        return ProductSpec(
            name=row.get("product_name") or row.get("name", "Unknown"),
            manufacturer=row.get("manufacturer_name") or row.get("manufacturer", "Unknown"),
            description=specs.get("description", "") if isinstance(specs, dict) else "",
            range_m=row.get("range_meters") or row.get("range_m"),
            fov_horizontal=float(row["fov_horizontal"]) if row.get("fov_horizontal") else None,
            fov_vertical=float(row["fov_vertical"]) if row.get("fov_vertical") else None,
            wavelength_nm=row.get("wavelength_nm"),
            resolution_horizontal=float(row.get("angular_resolution")) if row.get("angular_resolution") else None,
            resolution_vertical=None,
            frame_rate_hz=specs.get("frame_rate_hz") if isinstance(specs, dict) else None,
            points_per_second=row.get("points_per_second"),
            channels=specs.get("channels") if isinstance(specs, dict) else None,
            scanning_type=row.get("lidar_type"),
            detection_type=specs.get("detection_type") if isinstance(specs, dict) else None,
            ranging_type=specs.get("ranging_type") if isinstance(specs, dict) else None,
            url=specs.get("url", "") if isinstance(specs, dict) else "",
            features=features,
            applications=applications,
        )


# Factory function
async def get_product_database_service(
    pool: asyncpg.Pool,
    qdrant: AsyncQdrantClient,
) -> ProductDatabaseService:
    """
    Get a ProductDatabaseService instance.

    Args:
        pool: asyncpg connection pool
        qdrant: Qdrant client

    Returns:
        ProductDatabaseService instance
    """
    from src.services.reference_tracker import get_reference_tracker

    ref_tracker = await get_reference_tracker(pool)

    # Ensure required tables exist
    async with pool.acquire() as conn:
        # Create product_references table if not exists
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS product_references (
                product_id UUID REFERENCES lidar_products(id),
                reference_id UUID REFERENCES document_references(id),
                created_at TIMESTAMP DEFAULT NOW(),
                PRIMARY KEY (product_id, reference_id)
            );
        """)

    return ProductDatabaseService(pool, qdrant, ref_tracker)
