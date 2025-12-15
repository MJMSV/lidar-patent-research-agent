"""
Entity extraction using LLM for LIDAR automotive domain.

Extracts:
- LIDAR products and manufacturers
- Automotive companies (OEMs, Tier-1s)
- Technical specifications
- Relationships between entities

Supports both Ollama and OpenRouter LLM providers.
"""

import json
import re
from typing import TYPE_CHECKING, Any
from uuid import UUID

import structlog

from src.core.config import settings
from src.core.exceptions import EntityExtractionError
from src.core.models import (
    EntityType,
    ExtractedEntity,
    ExtractedRelationship,
    RelationshipType,
)
from src.services.llm_client import LLMClientProtocol, get_llm_client

if TYPE_CHECKING:
    from src.services.llm_client import LLMClientProtocol

logger = structlog.get_logger(__name__)


# Entity extraction prompts
ENTITY_EXTRACTION_PROMPT = """Extract entities from the following text related to LIDAR and automotive technology.

For each entity, identify:
1. Entity type (one of: lidar_product, automotive_company, lidar_manufacturer, technology, specification, use_case, standard, person)
2. The exact text mention
3. A normalized/canonical name
4. Confidence score (0.0-1.0)
5. Any relevant attributes

Focus on:
- LIDAR products (e.g., "Luminar Iris", "Velodyne Alpha Prime", "Hesai AT128")
- LIDAR manufacturers (e.g., "Luminar", "Velodyne", "Ouster", "Innoviz")
- Automotive companies (e.g., "BMW", "Mercedes", "Volvo", "NIO")
- Technical specifications (e.g., "905nm wavelength", "200m range", "120° FoV")
- Technologies (e.g., "solid-state LIDAR", "FMCW", "time-of-flight")
- Standards (e.g., "ISO 26262", "AEC-Q100")

TEXT:
{text}

Output as JSON array:
```json
[
  {{
    "entity_type": "lidar_product",
    "text": "Luminar Iris",
    "normalized_name": "Luminar Iris",
    "confidence": 0.95,
    "attributes": {{"manufacturer": "Luminar"}},
    "context": "surrounding text for verification"
  }}
]
```
"""

RELATIONSHIP_EXTRACTION_PROMPT = """Given the following text and extracted entities, identify relationships between them.

ENTITIES:
{entities}

TEXT:
{text}

Relationship types:
- uses_product: Company uses a LIDAR product
- manufactures: Company manufactures a product
- partners_with: Two companies in partnership
- supplies_to: One company supplies to another
- competes_with: Competing entities
- integrates_with: Product/technology integration
- based_on: Technology derivation

For each relationship, provide:
1. Source entity name
2. Target entity name
3. Relationship type
4. Confidence score (0.0-1.0)
5. Supporting context from text

Output as JSON array:
```json
[
  {{
    "source_entity": "BMW",
    "target_entity": "Luminar Iris",
    "relationship_type": "uses_product",
    "confidence": 0.9,
    "context": "BMW announced integration of Luminar Iris..."
  }}
]
```
"""


class EntityExtractor:
    """
    LLM-based entity extractor for LIDAR automotive domain.

    Uses worker model for extraction with domain-specific prompts.
    Supports both Ollama and OpenRouter LLM providers.
    """

    def __init__(
        self,
        llm_client: "LLMClientProtocol | None" = None,
        confidence_threshold: float | None = None,
    ):
        self._client = llm_client
        self.confidence_threshold = (
            confidence_threshold or settings.extraction.confidence_threshold
        )

    @property
    def client(self) -> "LLMClientProtocol":
        """Get or create LLM client based on provider setting."""
        if self._client is None:
            self._client = get_llm_client()
        return self._client

    async def extract_entities(
        self,
        text: str,
        entity_types: list[EntityType] | None = None,
        max_entities: int | None = None,
    ) -> list[ExtractedEntity]:
        """
        Extract entities from text.

        Args:
            text: Text to extract entities from
            entity_types: Filter to specific entity types
            max_entities: Maximum entities to return

        Returns:
            List of extracted entities
        """
        if not text or len(text.strip()) < 10:
            return []

        max_entities = max_entities or settings.extraction.max_entities_per_chunk

        # Truncate very long texts
        if len(text) > 8000:
            text = text[:8000] + "..."

        prompt = ENTITY_EXTRACTION_PROMPT.format(text=text)

        try:
            response = await self.client.worker_generate(
                prompt=prompt,
                temperature=0.1,  # Low temperature for extraction
            )

            entities = self._parse_entity_response(response.content)

            # Filter by entity type if specified
            if entity_types:
                type_values = [t.value for t in entity_types]
                entities = [e for e in entities if e.entity_type.value in type_values]

            # Filter by confidence
            entities = [
                e for e in entities if e.confidence >= self.confidence_threshold
            ]

            # Sort by confidence and limit
            entities.sort(key=lambda x: x.confidence, reverse=True)
            return entities[:max_entities]

        except Exception as e:
            logger.error("Entity extraction failed", error=str(e))
            raise EntityExtractionError(f"Entity extraction failed: {e}")

    async def extract_relationships(
        self,
        text: str,
        entities: list[ExtractedEntity],
    ) -> list[ExtractedRelationship]:
        """
        Extract relationships between entities.

        Args:
            text: Source text
            entities: Previously extracted entities

        Returns:
            List of extracted relationships
        """
        if not entities or len(entities) < 2:
            return []

        # Format entities for prompt
        entities_str = "\n".join(
            [f"- {e.normalized_name} ({e.entity_type.value})" for e in entities]
        )

        prompt = RELATIONSHIP_EXTRACTION_PROMPT.format(
            entities=entities_str,
            text=text[:6000],  # Limit text length
        )

        try:
            response = await self.client.worker_generate(
                prompt=prompt,
                temperature=0.1,
            )

            relationships = self._parse_relationship_response(response.content)

            # Filter by confidence
            relationships = [
                r for r in relationships if r.confidence >= self.confidence_threshold
            ]

            return relationships

        except Exception as e:
            logger.error("Relationship extraction failed", error=str(e))
            return []

    async def extract_all(
        self,
        text: str,
        include_relationships: bool = True,
    ) -> tuple[list[ExtractedEntity], list[ExtractedRelationship]]:
        """
        Extract both entities and relationships.

        Args:
            text: Text to process
            include_relationships: Whether to extract relationships

        Returns:
            Tuple of (entities, relationships)
        """
        entities = await self.extract_entities(text)

        relationships = []
        if include_relationships and entities:
            relationships = await self.extract_relationships(text, entities)

        return entities, relationships

    def _parse_entity_response(self, response: str) -> list[ExtractedEntity]:
        """Parse LLM response into entities."""
        entities = []

        # Try to extract JSON from response
        json_match = re.search(r"```json\s*(.*?)\s*```", response, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
        else:
            # Try to find JSON array directly
            json_match = re.search(r"\[.*\]", response, re.DOTALL)
            if json_match:
                json_str = json_match.group()
            else:
                logger.warning("No JSON found in entity response")
                return []

        try:
            data = json.loads(json_str)
            if not isinstance(data, list):
                data = [data]

            for item in data:
                try:
                    entity_type = EntityType(item.get("entity_type", "technology"))
                    entities.append(
                        ExtractedEntity(
                            entity_type=entity_type,
                            text=item.get("text", ""),
                            normalized_name=item.get(
                                "normalized_name", item.get("text", "")
                            ),
                            confidence=float(item.get("confidence", 0.5)),
                            context=item.get("context"),
                            attributes=item.get("attributes", {}),
                        )
                    )
                except (ValueError, KeyError) as e:
                    logger.debug("Skipping invalid entity", error=str(e))
                    continue

        except json.JSONDecodeError as e:
            logger.warning("Failed to parse entity JSON", error=str(e))

        return entities

    def _parse_relationship_response(
        self, response: str
    ) -> list[ExtractedRelationship]:
        """Parse LLM response into relationships."""
        relationships = []

        # Try to extract JSON from response
        json_match = re.search(r"```json\s*(.*?)\s*```", response, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
        else:
            json_match = re.search(r"\[.*\]", response, re.DOTALL)
            if json_match:
                json_str = json_match.group()
            else:
                return []

        try:
            data = json.loads(json_str)
            if not isinstance(data, list):
                data = [data]

            for item in data:
                try:
                    rel_type = RelationshipType(
                        item.get("relationship_type", "uses_product")
                    )
                    relationships.append(
                        ExtractedRelationship(
                            source_entity=item.get("source_entity", ""),
                            target_entity=item.get("target_entity", ""),
                            relationship_type=rel_type,
                            confidence=float(item.get("confidence", 0.5)),
                            context=item.get("context"),
                        )
                    )
                except (ValueError, KeyError) as e:
                    logger.debug("Skipping invalid relationship", error=str(e))
                    continue

        except json.JSONDecodeError as e:
            logger.warning("Failed to parse relationship JSON", error=str(e))

        return relationships


class LidarEntityExtractor(EntityExtractor):
    """
    Specialized extractor for LIDAR-specific entities.

    Enhanced extraction for:
    - LIDAR product specifications
    - Technical parameters
    - Manufacturing details
    """

    LIDAR_SPEC_PROMPT = """Extract LIDAR technical specifications from this text.

Look for:
- Wavelength (nm): 905nm, 1550nm, etc.
- Range (meters): detection range
- Field of View: horizontal and vertical FoV in degrees
- Angular Resolution: in degrees
- Points per second: scan rate
- LIDAR type: mechanical, solid-state, MEMS, OPA, Flash

TEXT:
{text}

Output specifications as JSON:
```json
{{
  "wavelength_nm": 1550,
  "range_m": 250,
  "fov_horizontal": 120,
  "fov_vertical": 25,
  "angular_resolution": 0.1,
  "points_per_second": 300000,
  "lidar_type": "solid-state"
}}
```
"""

    async def extract_lidar_specs(self, text: str) -> dict[str, Any]:
        """Extract LIDAR specifications from text."""
        prompt = self.LIDAR_SPEC_PROMPT.format(text=text[:4000])

        try:
            response = await self.client.worker_generate(
                prompt=prompt,
                temperature=0.1,
            )

            # Parse JSON response
            json_match = re.search(r"```json\s*(.*?)\s*```", response.content, re.DOTALL)
            if json_match:
                return json.loads(json_match.group(1))

            json_match = re.search(r"\{.*\}", response.content, re.DOTALL)
            if json_match:
                return json.loads(json_match.group())

        except Exception as e:
            logger.error("LIDAR spec extraction failed", error=str(e))

        return {}


# =============================================================================
# Factory Functions
# =============================================================================


def get_entity_extractor() -> EntityExtractor:
    """Get entity extractor instance."""
    return EntityExtractor()


def get_lidar_extractor() -> LidarEntityExtractor:
    """Get LIDAR-specialized extractor."""
    return LidarEntityExtractor()
