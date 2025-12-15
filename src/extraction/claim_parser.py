"""
Patent claim parser for claim chart generation.

Parses patent claims into structured elements for evidence matching.
Supports both Ollama and OpenRouter LLM providers.
"""

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog

from src.core.exceptions import ClaimParsingError
from src.core.models import ClaimType
from src.services.llm_client import LLMClientProtocol, get_llm_client

if TYPE_CHECKING:
    from src.services.llm_client import LLMClientProtocol

logger = structlog.get_logger(__name__)


@dataclass
class ParsedClaimElement:
    """A single element within a claim."""

    element_number: str  # '1a', '1b', '2', etc.
    element_order: int
    element_text: str
    key_terms: list[str] = field(default_factory=list)
    is_preamble: bool = False


@dataclass
class ParsedClaim:
    """A parsed patent claim."""

    claim_number: int
    claim_type: ClaimType
    full_text: str
    preamble: str | None = None
    depends_on: list[int] = field(default_factory=list)
    elements: list[ParsedClaimElement] = field(default_factory=list)


CLAIM_PARSING_PROMPT = """Parse this patent claim into its constituent elements.

CLAIM {claim_number}:
{claim_text}

Instructions:
1. Identify if this is an independent or dependent claim
2. If dependent, identify which claim(s) it depends on
3. Extract the preamble (the introductory phrase before "comprising" or "wherein")
4. Break down the claim body into distinct elements/limitations
5. For each element, extract key technical terms that could be used for evidence matching

Output as JSON:
```json
{{
  "claim_number": {claim_number},
  "claim_type": "independent" or "dependent",
  "depends_on": [list of claim numbers, empty for independent],
  "preamble": "A LIDAR system...",
  "elements": [
    {{
      "element_number": "1a",
      "element_text": "a laser source operating at 1550nm wavelength",
      "key_terms": ["laser source", "1550nm", "wavelength"],
      "is_preamble": false
    }}
  ]
}}
```

Key terms should include:
- Technical components (laser, detector, processor)
- Specifications (wavelengths, ranges, angles)
- Actions/methods (scanning, detecting, processing)
- Relationships (connected to, in communication with)
"""

KEY_TERMS_PROMPT = """Extract key technical terms from this claim element for evidence matching.

ELEMENT TEXT:
{element_text}

Extract terms that would help find evidence of this claim element in product documentation.
Focus on:
- Component names (laser, photodetector, MEMS mirror)
- Technical specifications (wavelength, range, resolution)
- Actions and methods (scanning, modulating, detecting)
- Structural relationships (mounted on, connected to)

Output as JSON array of terms:
```json
["term1", "term2", "term3"]
```
"""


class ClaimParser:
    """
    Parser for patent claims.

    Converts raw claim text into structured elements
    suitable for claim chart generation.
    Supports both Ollama and OpenRouter LLM providers.
    """

    def __init__(
        self,
        llm_client: "LLMClientProtocol | None" = None,
    ):
        self._client = llm_client

    @property
    def client(self) -> "LLMClientProtocol":
        """Get or create LLM client based on provider setting."""
        if self._client is None:
            self._client = get_llm_client()
        return self._client

    async def parse_claim(
        self,
        claim_text: str,
        claim_number: int,
        use_llm: bool = True,
    ) -> ParsedClaim:
        """
        Parse a single patent claim.

        Args:
            claim_text: Raw claim text
            claim_number: Claim number
            use_llm: Whether to use LLM for parsing (vs. regex-based)

        Returns:
            ParsedClaim with elements
        """
        if use_llm:
            return await self._parse_with_llm(claim_text, claim_number)
        else:
            return self._parse_with_regex(claim_text, claim_number)

    async def parse_all_claims(
        self,
        claims_text: str,
        patent_number: str | None = None,
    ) -> list[ParsedClaim]:
        """
        Parse all claims from a patent.

        Args:
            claims_text: Full claims section text
            patent_number: Patent number for error messages

        Returns:
            List of ParsedClaim objects
        """
        # Split into individual claims
        claim_texts = self._split_claims(claims_text)

        if not claim_texts:
            raise ClaimParsingError(
                patent_number or "unknown",
                "No claims found in text",
            )

        parsed_claims = []
        for claim_num, claim_text in claim_texts.items():
            try:
                parsed = await self.parse_claim(claim_text, claim_num)
                parsed_claims.append(parsed)
            except Exception as e:
                logger.error(
                    "Failed to parse claim",
                    claim_number=claim_num,
                    error=str(e),
                )
                # Create basic claim without detailed parsing
                parsed_claims.append(
                    ParsedClaim(
                        claim_number=claim_num,
                        claim_type=self._detect_claim_type(claim_text),
                        full_text=claim_text,
                        elements=[
                            ParsedClaimElement(
                                element_number="1",
                                element_order=1,
                                element_text=claim_text,
                            )
                        ],
                    )
                )

        return parsed_claims

    async def extract_key_terms(self, element_text: str) -> list[str]:
        """
        Extract key terms from a claim element.

        Args:
            element_text: Element text

        Returns:
            List of key terms for evidence matching
        """
        prompt = KEY_TERMS_PROMPT.format(element_text=element_text)

        try:
            response = await self.client.worker_generate(
                prompt=prompt,
                temperature=0.1,
            )

            # Parse JSON response
            json_match = re.search(r"\[.*\]", response.content, re.DOTALL)
            if json_match:
                terms = json.loads(json_match.group())
                return [t.lower().strip() for t in terms if t.strip()]

        except Exception as e:
            logger.warning("Key term extraction failed", error=str(e))

        # Fallback to basic extraction
        return self._extract_terms_basic(element_text)

    async def _parse_with_llm(
        self, claim_text: str, claim_number: int
    ) -> ParsedClaim:
        """Parse claim using LLM."""
        prompt = CLAIM_PARSING_PROMPT.format(
            claim_number=claim_number,
            claim_text=claim_text,
        )

        response = await self.client.worker_generate(
            prompt=prompt,
            temperature=0.1,
        )

        # Parse JSON response
        json_match = re.search(r"```json\s*(.*?)\s*```", response.content, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
        else:
            json_match = re.search(r"\{.*\}", response.content, re.DOTALL)
            if json_match:
                json_str = json_match.group()
            else:
                raise ClaimParsingError(str(claim_number), "No JSON in LLM response")

        try:
            data = json.loads(json_str)

            claim_type = ClaimType.INDEPENDENT
            if data.get("claim_type", "").lower() == "dependent":
                claim_type = ClaimType.DEPENDENT

            elements = []
            for i, elem_data in enumerate(data.get("elements", [])):
                elements.append(
                    ParsedClaimElement(
                        element_number=elem_data.get("element_number", str(i + 1)),
                        element_order=i + 1,
                        element_text=elem_data.get("element_text", ""),
                        key_terms=elem_data.get("key_terms", []),
                        is_preamble=elem_data.get("is_preamble", False),
                    )
                )

            return ParsedClaim(
                claim_number=claim_number,
                claim_type=claim_type,
                full_text=claim_text,
                preamble=data.get("preamble"),
                depends_on=data.get("depends_on", []),
                elements=elements,
            )

        except json.JSONDecodeError as e:
            raise ClaimParsingError(str(claim_number), f"Invalid JSON: {e}")

    def _parse_with_regex(
        self, claim_text: str, claim_number: int
    ) -> ParsedClaim:
        """Parse claim using regex patterns."""
        # Detect claim type
        claim_type = self._detect_claim_type(claim_text)

        # Extract dependencies
        depends_on = []
        dep_match = re.search(
            r"(?:claim|claims?)\s+(\d+(?:\s*(?:,|and|or)\s*\d+)*)",
            claim_text.lower(),
        )
        if dep_match:
            dep_nums = re.findall(r"\d+", dep_match.group(1))
            depends_on = [int(n) for n in dep_nums]

        # Extract preamble (text before "comprising", "consisting", "wherein")
        preamble = None
        preamble_match = re.match(
            r"^(.*?)(?:comprising|consisting|wherein|including|having)",
            claim_text,
            re.IGNORECASE | re.DOTALL,
        )
        if preamble_match:
            preamble = preamble_match.group(1).strip()

        # Split into elements
        elements = self._split_into_elements(claim_text, preamble)

        return ParsedClaim(
            claim_number=claim_number,
            claim_type=claim_type,
            full_text=claim_text,
            preamble=preamble,
            depends_on=depends_on,
            elements=elements,
        )

    def _detect_claim_type(self, claim_text: str) -> ClaimType:
        """Detect if claim is independent or dependent."""
        claim_lower = claim_text.lower()

        # Dependent claim indicators
        if re.search(
            r"(?:the|a)\s+(?:system|method|device|apparatus)\s+(?:of|according\s+to)\s+claim",
            claim_lower,
        ):
            return ClaimType.DEPENDENT
        if re.search(r"^(?:the|a)\s+\w+\s+of\s+claim\s+\d+", claim_lower):
            return ClaimType.DEPENDENT
        if "claim" in claim_lower and re.search(r"claim\s+\d+", claim_lower):
            return ClaimType.DEPENDENT

        return ClaimType.INDEPENDENT

    def _split_claims(self, claims_text: str) -> dict[int, str]:
        """Split claims section into individual claims."""
        claims = {}

        # Pattern for claim start
        claim_pattern = re.compile(
            r"(?:^|\n)\s*(\d+)\.\s+",
            re.MULTILINE,
        )

        matches = list(claim_pattern.finditer(claims_text))

        for i, match in enumerate(matches):
            claim_num = int(match.group(1))
            start = match.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(claims_text)

            claim_text = claims_text[start:end].strip()
            claims[claim_num] = claim_text

        return claims

    def _split_into_elements(
        self,
        claim_text: str,
        preamble: str | None,
    ) -> list[ParsedClaimElement]:
        """Split claim into elements/limitations."""
        elements = []

        # Remove preamble for element extraction
        body = claim_text
        if preamble:
            body = claim_text[len(preamble):].strip()
            # Add preamble as first element
            elements.append(
                ParsedClaimElement(
                    element_number="1a",
                    element_order=1,
                    element_text=preamble,
                    key_terms=self._extract_terms_basic(preamble),
                    is_preamble=True,
                )
            )

        # Split on common element separators
        # Look for semicolons, "and", or lettered/numbered items
        element_texts = re.split(
            r";\s*|\s+and\s+(?=[a-z])|(?<=\))\s*(?=[a-z])",
            body,
        )

        element_order = len(elements) + 1
        for i, elem_text in enumerate(element_texts):
            elem_text = elem_text.strip()
            if not elem_text or len(elem_text) < 10:
                continue

            # Generate element number
            elem_num = f"{len(elements) + 1}" if not preamble else chr(ord('a') + i)

            elements.append(
                ParsedClaimElement(
                    element_number=elem_num,
                    element_order=element_order,
                    element_text=elem_text,
                    key_terms=self._extract_terms_basic(elem_text),
                )
            )
            element_order += 1

        return elements

    def _extract_terms_basic(self, text: str) -> list[str]:
        """Basic key term extraction using patterns."""
        terms = []
        text_lower = text.lower()

        # Technical terms patterns
        patterns = [
            r"\d+\s*nm",  # wavelength
            r"\d+\s*m(?:eter)?s?",  # distance
            r"\d+\s*°",  # angles
            r"\d+\s*hz",  # frequency
            r"(?:laser|detector|mirror|lens|processor|sensor|scanner)",
            r"(?:lidar|radar|camera|imu)",
            r"(?:solid[\s-]?state|mechanical|mems|opa|fmcw)",
            r"(?:beam|pulse|signal|data|point\s*cloud)",
        ]

        for pattern in patterns:
            matches = re.findall(pattern, text_lower)
            terms.extend(matches)

        # Extract noun phrases (simplified)
        words = text_lower.split()
        for i in range(len(words) - 1):
            if words[i] in ["a", "an", "the"]:
                continue
            bigram = f"{words[i]} {words[i+1]}"
            if any(
                tech in bigram
                for tech in ["laser", "detector", "sensor", "mirror", "beam"]
            ):
                terms.append(bigram)

        return list(set(terms))[:20]  # Limit to 20 terms


# =============================================================================
# Factory Functions
# =============================================================================


def get_claim_parser() -> ClaimParser:
    """Get claim parser instance."""
    return ClaimParser()
