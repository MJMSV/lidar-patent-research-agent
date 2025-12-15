"""
Extraction module for LIDAR Research Agent.

Contains entity extraction and claim parsing components.
"""

from src.extraction.entity_extractor import (
    EntityExtractor,
    LidarEntityExtractor,
    get_entity_extractor,
    get_lidar_extractor,
)
from src.extraction.claim_parser import (
    ClaimParser,
    ParsedClaim,
    ParsedClaimElement,
    get_claim_parser,
)

__all__ = [
    "EntityExtractor",
    "LidarEntityExtractor",
    "get_entity_extractor",
    "get_lidar_extractor",
    "ClaimParser",
    "ParsedClaim",
    "ParsedClaimElement",
    "get_claim_parser",
]
