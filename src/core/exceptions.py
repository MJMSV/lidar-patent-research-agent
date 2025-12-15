"""
Custom exceptions for the LIDAR Research Agent.
"""


class LidarResearchError(Exception):
    """Base exception for all LIDAR Research Agent errors."""

    def __init__(self, message: str, details: dict | None = None):
        self.message = message
        self.details = details or {}
        super().__init__(self.message)


# =============================================================================
# Database Exceptions
# =============================================================================


class DatabaseError(LidarResearchError):
    """Base exception for database errors."""

    pass


class ConnectionError(DatabaseError):
    """Database connection error."""

    pass


class RecordNotFoundError(DatabaseError):
    """Requested record not found in database."""

    def __init__(self, table: str, identifier: str):
        super().__init__(
            f"Record not found in {table}: {identifier}",
            {"table": table, "identifier": identifier},
        )


class DuplicateRecordError(DatabaseError):
    """Attempted to create a duplicate record."""

    def __init__(self, table: str, identifier: str):
        super().__init__(
            f"Duplicate record in {table}: {identifier}",
            {"table": table, "identifier": identifier},
        )


# =============================================================================
# Vector Database Exceptions
# =============================================================================


class VectorDBError(LidarResearchError):
    """Base exception for vector database errors."""

    pass


class CollectionNotFoundError(VectorDBError):
    """Qdrant collection not found."""

    def __init__(self, collection: str):
        super().__init__(
            f"Collection not found: {collection}",
            {"collection": collection},
        )


class EmbeddingError(VectorDBError):
    """Error generating embeddings."""

    pass


class VectorSearchError(VectorDBError):
    """Error during vector search."""

    pass


# =============================================================================
# LLM Exceptions
# =============================================================================


class LLMError(LidarResearchError):
    """Base exception for LLM-related errors."""

    pass


class OllamaConnectionError(LLMError):
    """Cannot connect to Ollama service."""

    pass


class ModelNotFoundError(LLMError):
    """Requested model not available in Ollama."""

    def __init__(self, model: str):
        super().__init__(
            f"Model not found in Ollama: {model}",
            {"model": model},
        )


class GenerationError(LLMError):
    """Error during text generation."""

    pass


class TokenLimitError(LLMError):
    """Input exceeds model token limit."""

    def __init__(self, tokens: int, limit: int):
        super().__init__(
            f"Token limit exceeded: {tokens} > {limit}",
            {"tokens": tokens, "limit": limit},
        )


class OCRError(LLMError):
    """Error during OCR processing."""

    pass


# =============================================================================
# Document Processing Exceptions
# =============================================================================


class ProcessingError(LidarResearchError):
    """Base exception for document processing errors."""

    pass


class FetchError(ProcessingError):
    """Error fetching document from URL."""

    def __init__(self, url: str, status_code: int | None = None, reason: str | None = None):
        message = f"Failed to fetch: {url}"
        if status_code:
            message += f" (HTTP {status_code})"
        if reason:
            message += f" - {reason}"
        super().__init__(message, {"url": url, "status_code": status_code, "reason": reason})


class ParseError(ProcessingError):
    """Error parsing document content."""

    def __init__(self, document_type: str, reason: str):
        super().__init__(
            f"Failed to parse {document_type}: {reason}",
            {"document_type": document_type, "reason": reason},
        )


class ChunkingError(ProcessingError):
    """Error during document chunking."""

    pass


class DeduplicationError(ProcessingError):
    """Error during deduplication."""

    pass


# =============================================================================
# Extraction Exceptions
# =============================================================================


class ExtractionError(LidarResearchError):
    """Base exception for extraction errors."""

    pass


class EntityExtractionError(ExtractionError):
    """Error during entity extraction."""

    pass


class RelationshipExtractionError(ExtractionError):
    """Error during relationship extraction."""

    pass


class EntityResolutionError(ExtractionError):
    """Error during entity resolution."""

    pass


class ClaimParsingError(ExtractionError):
    """Error parsing patent claims."""

    def __init__(self, patent_number: str, reason: str):
        super().__init__(
            f"Failed to parse claims for {patent_number}: {reason}",
            {"patent_number": patent_number, "reason": reason},
        )


# =============================================================================
# Claim Chart Exceptions
# =============================================================================


class ClaimChartError(LidarResearchError):
    """Base exception for claim chart errors."""

    pass


class PatentNotFoundError(ClaimChartError):
    """Patent not found in database."""

    def __init__(self, patent_id: str):
        super().__init__(
            f"Patent not found: {patent_id}",
            {"patent_id": patent_id},
        )


class ClaimsNotParsedError(ClaimChartError):
    """Patent claims have not been parsed."""

    def __init__(self, patent_id: str):
        super().__init__(
            f"Claims not parsed for patent: {patent_id}",
            {"patent_id": patent_id},
        )


class InsufficientEvidenceError(ClaimChartError):
    """Insufficient evidence to generate claim chart."""

    def __init__(self, patent_id: str, product_id: str | None = None):
        super().__init__(
            f"Insufficient evidence for patent {patent_id}",
            {"patent_id": patent_id, "product_id": product_id},
        )


# =============================================================================
# Crawl Exceptions
# =============================================================================


class CrawlError(LidarResearchError):
    """Base exception for crawling errors."""

    pass


class RateLimitError(CrawlError):
    """Rate limit exceeded."""

    def __init__(self, domain: str, retry_after: int | None = None):
        message = f"Rate limited for domain: {domain}"
        if retry_after:
            message += f" (retry after {retry_after}s)"
        super().__init__(message, {"domain": domain, "retry_after": retry_after})


class RobotsTxtError(CrawlError):
    """URL blocked by robots.txt."""

    def __init__(self, url: str):
        super().__init__(
            f"Blocked by robots.txt: {url}",
            {"url": url},
        )


# =============================================================================
# Agent Exceptions
# =============================================================================


class AgentError(LidarResearchError):
    """Base exception for agent errors."""

    pass


class SessionNotFoundError(AgentError):
    """Research session not found."""

    def __init__(self, session_id: str):
        super().__init__(
            f"Session not found: {session_id}",
            {"session_id": session_id},
        )


class TaskExecutionError(AgentError):
    """Error executing agent task."""

    def __init__(self, task_type: str, reason: str):
        super().__init__(
            f"Task execution failed ({task_type}): {reason}",
            {"task_type": task_type, "reason": reason},
        )


class ToolExecutionError(AgentError):
    """Error executing agent tool."""

    def __init__(self, tool_name: str, reason: str):
        super().__init__(
            f"Tool execution failed ({tool_name}): {reason}",
            {"tool_name": tool_name, "reason": reason},
        )


# =============================================================================
# API Exceptions
# =============================================================================


class APIError(LidarResearchError):
    """Base exception for API errors."""

    pass


class ValidationError(APIError):
    """Request validation error."""

    pass


class AuthenticationError(APIError):
    """Authentication failed."""

    pass


class AuthorizationError(APIError):
    """Insufficient permissions."""

    pass
