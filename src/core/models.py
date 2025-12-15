"""
Core Pydantic models for the LIDAR Research Agent system.

These models define the data structures used throughout the application
for documents, entities, evidence, claims, and agent tasks.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


# =============================================================================
# ENUMS
# =============================================================================


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"
    ARCHIVED = "archived"


class SourceType(str, Enum):
    WEB_PAGE = "web_page"
    PDF = "pdf"
    ACADEMIC_PAPER = "academic_paper"
    PATENT = "patent"
    GITHUB_REPO = "github_repo"
    NEWS_ARTICLE = "news_article"
    PRESS_RELEASE = "press_release"
    TECHNICAL_SPEC = "technical_spec"
    DATASHEET = "datasheet"
    REGULATORY_DOC = "regulatory_doc"
    DATASET_README = "dataset_readme"
    VIDEO_TRANSCRIPT = "video_transcript"


class EntityType(str, Enum):
    LIDAR_PRODUCT = "lidar_product"
    AUTOMOTIVE_COMPANY = "automotive_company"
    LIDAR_MANUFACTURER = "lidar_manufacturer"
    TECHNOLOGY = "technology"
    SPECIFICATION = "specification"
    USE_CASE = "use_case"
    STANDARD = "standard"
    PERSON = "person"
    LOCATION = "location"
    DATE = "date"
    MEASUREMENT = "measurement"


class RelationshipType(str, Enum):
    USES_PRODUCT = "uses_product"
    MANUFACTURES = "manufactures"
    PARTNERS_WITH = "partners_with"
    SUPPLIES_TO = "supplies_to"
    COMPETES_WITH = "competes_with"
    ACQUIRED_BY = "acquired_by"
    INVESTS_IN = "invests_in"
    LICENSES_FROM = "licenses_from"
    INTEGRATES_WITH = "integrates_with"
    REPLACES = "replaces"
    BASED_ON = "based_on"


class RelationshipStatus(str, Enum):
    ACTIVE = "active"
    ANNOUNCED = "announced"
    RUMORED = "rumored"
    DISCONTINUED = "discontinued"
    HISTORICAL = "historical"


class ConfidenceLevel(str, Enum):
    VERY_HIGH = "very_high"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    VERY_LOW = "very_low"

    @classmethod
    def from_score(cls, score: float) -> "ConfidenceLevel":
        """Convert numeric score to confidence level."""
        if score >= 0.80:
            return cls.VERY_HIGH
        elif score >= 0.60:
            return cls.HIGH
        elif score >= 0.40:
            return cls.MEDIUM
        elif score >= 0.20:
            return cls.LOW
        return cls.VERY_LOW


class ClaimType(str, Enum):
    INDEPENDENT = "independent"
    DEPENDENT = "dependent"


class CrawlStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    RATE_LIMITED = "rate_limited"


class ResearchPhase(str, Enum):
    SCOPING = "scoping"
    RESEARCH = "research"
    SYNTHESIS = "synthesis"
    REPORTING = "reporting"


class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# =============================================================================
# BASE MODELS
# =============================================================================


class BaseDBModel(BaseModel):
    """Base model with common database fields."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime | None = None


class TimestampMixin(BaseModel):
    """Mixin for created/updated timestamps."""

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime | None = None


# =============================================================================
# DOCUMENT MODELS
# =============================================================================


class DataSourceBase(BaseModel):
    """Base data source model."""

    name: str = Field(..., max_length=255)
    base_url: str
    source_type: SourceType
    crawl_frequency_hours: int = 24
    rate_limit_requests_per_second: float = 1.0
    respect_robots_txt: bool = True
    requires_javascript: bool = False
    reliability_score: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)
    is_active: bool = True
    notes: str | None = None


class DataSourceCreate(DataSourceBase):
    """Model for creating a data source."""

    pass


class DataSource(DataSourceBase, BaseDBModel):
    """Full data source model with DB fields."""

    last_crawled_at: datetime | None = None
    next_crawl_at: datetime | None = None


class DocumentBase(BaseModel):
    """Base document model."""

    url: str
    title: str | None = None
    source_type: SourceType
    language: str = "en"
    publication_date: date | None = None


class DocumentCreate(DocumentBase):
    """Model for creating a document."""

    source_id: UUID | None = None
    raw_content: str | None = None


class Document(DocumentBase, BaseDBModel):
    """Full document model."""

    source_id: UUID | None = None
    url_hash: str
    content_hash: str | None = None
    simhash: int | None = None
    raw_content: str | None = None
    processed_content: str | None = None
    content_length: int | None = None
    status: DocumentStatus = DocumentStatus.PENDING
    processing_error: str | None = None
    fetch_date: datetime
    last_modified_at: datetime | None = None
    processed_at: datetime | None = None
    is_duplicate: bool = False
    canonical_doc_id: UUID | None = None


class ChunkBase(BaseModel):
    """Base chunk model."""

    content: str
    chunk_index: int
    section_title: str | None = None
    chunk_type: str = "text"


class ChunkCreate(ChunkBase):
    """Model for creating a chunk."""

    document_id: UUID


class Chunk(ChunkBase, BaseDBModel):
    """Full chunk model."""

    document_id: UUID
    content_hash: str
    start_char: int | None = None
    end_char: int | None = None
    token_count: int | None = None
    qdrant_point_id: UUID | None = None
    embedding_model: str = "qwen3-embedding"


# =============================================================================
# ENTITY MODELS
# =============================================================================


class EntityBase(BaseModel):
    """Base entity model."""

    entity_type: EntityType
    canonical_name: str = Field(..., max_length=500)
    display_name: str | None = None
    description: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    external_ids: dict[str, str] = Field(default_factory=dict)


class EntityCreate(EntityBase):
    """Model for creating an entity."""

    pass


class Entity(EntityBase, BaseDBModel):
    """Full entity model."""

    normalized_name: str
    qdrant_point_id: UUID | None = None
    is_verified: bool = False


class EntityAliasBase(BaseModel):
    """Base entity alias model."""

    alias: str = Field(..., max_length=500)
    alias_type: str | None = None
    is_primary: bool = False


class EntityAliasCreate(EntityAliasBase):
    """Model for creating an entity alias."""

    entity_id: UUID


class EntityAlias(EntityAliasBase, BaseDBModel):
    """Full entity alias model."""

    entity_id: UUID
    alias_normalized: str


class LidarProductBase(BaseModel):
    """Base LIDAR product model."""

    product_name: str = Field(..., max_length=500)
    product_family: str | None = None
    model_number: str | None = None
    lidar_type: str | None = None
    wavelength_nm: int | None = None
    range_meters: int | None = None
    fov_horizontal: Decimal | None = None
    fov_vertical: Decimal | None = None
    points_per_second: int | None = None
    angular_resolution: Decimal | None = None
    specifications: dict[str, Any] = Field(default_factory=dict)
    target_market: str | None = None
    price_usd: Decimal | None = None
    availability_status: str | None = None
    announced_date: date | None = None
    release_date: date | None = None
    discontinue_date: date | None = None


class LidarProductCreate(LidarProductBase):
    """Model for creating a LIDAR product."""

    entity_id: UUID
    manufacturer_id: UUID | None = None


class LidarProduct(LidarProductBase, BaseDBModel):
    """Full LIDAR product model."""

    entity_id: UUID
    manufacturer_id: UUID | None = None


class AutomotiveCompanyBase(BaseModel):
    """Base automotive company model."""

    company_name: str = Field(..., max_length=500)
    company_type: str | None = None
    headquarters_country: str | None = None
    headquarters_city: str | None = None
    stock_ticker: str | None = None
    market_cap_usd: int | None = None
    adas_program_name: str | None = None
    autonomy_level: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AutomotiveCompanyCreate(AutomotiveCompanyBase):
    """Model for creating an automotive company."""

    entity_id: UUID


class AutomotiveCompany(AutomotiveCompanyBase, BaseDBModel):
    """Full automotive company model."""

    entity_id: UUID


# =============================================================================
# RELATIONSHIP & EVIDENCE MODELS
# =============================================================================


class EntityRelationshipBase(BaseModel):
    """Base entity relationship model."""

    relationship_type: RelationshipType
    relationship_status: RelationshipStatus = RelationshipStatus.ACTIVE
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    confidence_score: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)


class EntityRelationshipCreate(EntityRelationshipBase):
    """Model for creating an entity relationship."""

    source_entity_id: UUID
    target_entity_id: UUID


class EntityRelationship(EntityRelationshipBase, BaseDBModel):
    """Full entity relationship model."""

    source_entity_id: UUID
    target_entity_id: UUID
    confidence_level: ConfidenceLevel | None = None
    evidence_count: int = 0


class EvidenceExtractionBase(BaseModel):
    """Base evidence extraction model."""

    extracted_text: str
    extraction_context: str | None = None
    extraction_type: str | None = None
    confidence_score: Decimal = Field(..., ge=0, le=1)


class EvidenceExtractionCreate(EvidenceExtractionBase):
    """Model for creating an evidence extraction."""

    chunk_id: UUID
    document_id: UUID
    entity_ids: list[UUID] = Field(default_factory=list)
    relationship_id: UUID | None = None
    extraction_model: str | None = None


class EvidenceExtraction(EvidenceExtractionBase, BaseDBModel):
    """Full evidence extraction model."""

    chunk_id: UUID
    document_id: UUID
    entity_ids: list[UUID]
    relationship_id: UUID | None = None
    confidence_level: ConfidenceLevel | None = None
    extraction_model: str | None = None
    is_verified: bool = False
    verified_by: str | None = None
    verification_notes: str | None = None
    qdrant_point_id: UUID | None = None


# =============================================================================
# PATENT & CLAIM CHART MODELS
# =============================================================================


class PatentBase(BaseModel):
    """Base patent model."""

    patent_number: str = Field(..., max_length=50)
    patent_office: str = Field(..., max_length=20)
    application_number: str | None = None
    title: str
    abstract: str | None = None
    filing_date: date | None = None
    publication_date: date | None = None
    grant_date: date | None = None
    expiration_date: date | None = None
    cpc_codes: list[str] = Field(default_factory=list)
    ipc_codes: list[str] = Field(default_factory=list)
    assignee_names: list[str] = Field(default_factory=list)
    inventor_names: list[str] = Field(default_factory=list)
    status: str | None = None


class PatentCreate(PatentBase):
    """Model for creating a patent."""

    entity_id: UUID | None = None
    document_id: UUID | None = None


class Patent(PatentBase, BaseDBModel):
    """Full patent model."""

    entity_id: UUID | None = None
    document_id: UUID | None = None


class PatentClaimBase(BaseModel):
    """Base patent claim model."""

    claim_number: int
    claim_type: ClaimType
    depends_on: list[int] = Field(default_factory=list)
    full_text: str
    preamble: str | None = None


class PatentClaimCreate(PatentClaimBase):
    """Model for creating a patent claim."""

    patent_id: UUID


class PatentClaim(PatentClaimBase, BaseDBModel):
    """Full patent claim model."""

    patent_id: UUID
    is_parsed: bool = False
    parsing_model: str | None = None


class ClaimElementBase(BaseModel):
    """Base claim element model."""

    element_number: str = Field(..., max_length=20)
    element_order: int
    element_text: str
    key_terms: list[str] = Field(default_factory=list)


class ClaimElementCreate(ClaimElementBase):
    """Model for creating a claim element."""

    claim_id: UUID


class ClaimElement(ClaimElementBase, BaseDBModel):
    """Full claim element model."""

    claim_id: UUID
    qdrant_point_id: UUID | None = None
    embedding_model: str = "qwen3-embedding"


class ClaimEvidenceMappingBase(BaseModel):
    """Base claim evidence mapping model."""

    relevance_score: Decimal = Field(..., ge=0, le=1)
    coverage_score: Decimal = Field(..., ge=0, le=1)
    confidence_score: Decimal = Field(..., ge=0, le=1)
    mapping_rationale: str | None = None
    matched_terms: list[str] = Field(default_factory=list)


class ClaimEvidenceMappingCreate(ClaimEvidenceMappingBase):
    """Model for creating a claim evidence mapping."""

    claim_element_id: UUID
    evidence_id: UUID
    product_id: UUID | None = None
    company_id: UUID | None = None
    mapping_model: str | None = None


class ClaimEvidenceMapping(ClaimEvidenceMappingBase, BaseDBModel):
    """Full claim evidence mapping model."""

    claim_element_id: UUID
    evidence_id: UUID
    product_id: UUID | None = None
    company_id: UUID | None = None
    mapping_model: str | None = None
    is_reviewed: bool = False
    reviewed_by: str | None = None
    review_notes: str | None = None
    reviewed_at: datetime | None = None


class ClaimElementEvidence(BaseModel):
    """Evidence item for a claim element in a chart."""

    text: str
    source: str
    url: str | None = None
    confidence: float
    rationale: str | None = None


class ClaimElementChart(BaseModel):
    """Single claim element in a chart."""

    element_id: str
    element_text: str
    evidence: list[ClaimElementEvidence]
    coverage_score: float
    confidence_score: float


class PatentClaimChart(BaseModel):
    """Single claim in a claim chart."""

    claim_number: int
    claim_type: ClaimType
    full_text: str
    elements: list[ClaimElementChart]
    overall_confidence: float


class ClaimChartData(BaseModel):
    """Full claim chart data structure."""

    patent_id: str
    patent_number: str
    target_product: str | None = None
    target_company: str | None = None
    claims: list[PatentClaimChart]
    summary: str
    generated_at: datetime


class ClaimChartBase(BaseModel):
    """Base claim chart model."""

    chart_title: str | None = None
    chart_version: int = 1
    chart_data: ClaimChartData
    executive_summary: str | None = None
    status: str = "draft"


class ClaimChartCreate(ClaimChartBase):
    """Model for creating a claim chart."""

    patent_id: UUID
    target_product_id: UUID | None = None
    target_company_id: UUID | None = None
    generated_by: str | None = None
    generation_model: str | None = None
    generation_prompt: str | None = None


class ClaimChart(ClaimChartBase, BaseDBModel):
    """Full claim chart model."""

    patent_id: UUID
    target_product_id: UUID | None = None
    target_company_id: UUID | None = None
    total_claims: int | None = None
    claims_with_evidence: int | None = None
    avg_confidence: Decimal | None = None
    coverage_percentage: Decimal | None = None
    generated_by: str | None = None
    generation_model: str | None = None
    generation_prompt: str | None = None


# =============================================================================
# CRAWL & TASK MODELS
# =============================================================================


class UrlRegistryBase(BaseModel):
    """Base URL registry model."""

    url: str
    priority: int = 50
    depth: int = 0


class UrlRegistryCreate(UrlRegistryBase):
    """Model for creating a URL registry entry."""

    source_id: UUID | None = None


class UrlRegistry(UrlRegistryBase, BaseDBModel):
    """Full URL registry model."""

    source_id: UUID | None = None
    url_hash: str
    status: CrawlStatus = CrawlStatus.PENDING
    discovered_at: datetime
    last_crawled_at: datetime | None = None
    next_crawl_at: datetime | None = None
    last_status_code: int | None = None
    last_content_hash: str | None = None
    content_changed: bool | None = None
    consecutive_failures: int = 0
    last_error: str | None = None


class CrawlJobBase(BaseModel):
    """Base crawl job model."""

    job_type: str
    status: CrawlStatus = CrawlStatus.PENDING


class CrawlJobCreate(CrawlJobBase):
    """Model for creating a crawl job."""

    source_id: UUID | None = None


class CrawlJob(CrawlJobBase, BaseDBModel):
    """Full crawl job model."""

    source_id: UUID | None = None
    urls_total: int = 0
    urls_processed: int = 0
    urls_failed: int = 0
    documents_created: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_message: str | None = None
    celery_task_id: str | None = None


# =============================================================================
# RESEARCH SESSION MODELS
# =============================================================================


class ResearchSessionBase(BaseModel):
    """Base research session model."""

    session_name: str | None = None
    research_query: str
    config: dict[str, Any] = Field(default_factory=dict)


class ResearchSessionCreate(ResearchSessionBase):
    """Model for creating a research session."""

    agent_id: str | None = None
    model_used: str | None = None


class ResearchSession(ResearchSessionBase, BaseDBModel):
    """Full research session model."""

    status: str = "active"
    phase: ResearchPhase | None = None
    progress_percentage: int = 0
    results: dict[str, Any] | None = None
    report_document_id: UUID | None = None
    agent_id: str | None = None
    model_used: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    session_notes: str | None = None
    context_summary: str | None = None


class AgentTaskBase(BaseModel):
    """Base agent task model."""

    task_type: str
    task_description: str | None = None
    input_data: dict[str, Any] | None = None


class AgentTaskCreate(AgentTaskBase):
    """Model for creating an agent task."""

    session_id: UUID
    parent_task_id: UUID | None = None


class AgentTask(AgentTaskBase, BaseDBModel):
    """Full agent task model."""

    session_id: UUID
    parent_task_id: UUID | None = None
    status: TaskStatus = TaskStatus.PENDING
    output_data: dict[str, Any] | None = None
    model_used: str | None = None
    tokens_used: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_message: str | None = None
    retry_count: int = 0


# =============================================================================
# API REQUEST/RESPONSE MODELS
# =============================================================================


class SearchQuery(BaseModel):
    """Model for search queries."""

    query: str
    collection: str = "lidar_chunks"
    top_k: int = Field(default=10, ge=1, le=100)
    filters: dict[str, Any] = Field(default_factory=dict)
    include_metadata: bool = True


class SearchResult(BaseModel):
    """Model for search results."""

    id: UUID
    score: float
    content: str
    metadata: dict[str, Any]


class SearchResponse(BaseModel):
    """Model for search API response."""

    query: str
    results: list[SearchResult]
    total_found: int
    search_time_ms: float


class ClaimChartRequest(BaseModel):
    """Request model for generating a claim chart."""

    patent_id: UUID
    target_product_id: UUID | None = None
    target_company_id: UUID | None = None
    confidence_threshold: float = Field(default=0.5, ge=0, le=1)
    max_evidence_per_element: int = Field(default=5, ge=1, le=20)


class ClaimChartResponse(BaseModel):
    """Response model for claim chart generation."""

    chart_id: UUID
    patent_number: str
    target: str | None
    chart_data: ClaimChartData
    generation_time_ms: float


class EntityExtractionRequest(BaseModel):
    """Request model for entity extraction."""

    text: str
    entity_types: list[EntityType] | None = None
    include_relationships: bool = True


class ExtractedEntity(BaseModel):
    """Model for an extracted entity."""

    entity_type: EntityType
    text: str
    normalized_name: str
    confidence: float
    context: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class ExtractedRelationship(BaseModel):
    """Model for an extracted relationship."""

    source_entity: str
    target_entity: str
    relationship_type: RelationshipType
    confidence: float
    context: str | None = None


class EntityExtractionResponse(BaseModel):
    """Response model for entity extraction."""

    entities: list[ExtractedEntity]
    relationships: list[ExtractedRelationship]
    extraction_model: str
    extraction_time_ms: float


class AgentQueryRequest(BaseModel):
    """Request model for agent queries."""

    query: str
    session_id: UUID | None = None
    include_evidence: bool = True
    max_results: int = Field(default=10, ge=1, le=50)


class AgentQueryResponse(BaseModel):
    """Response model for agent queries."""

    answer: str
    entities: list[Entity]
    relationships: list[EntityRelationship]
    evidence: list[EvidenceExtraction]
    confidence: float
    model_used: str
    query_time_ms: float


# =============================================================================
# LLM MODELS
# =============================================================================


class OllamaModel(str, Enum):
    """Available Ollama models."""

    GPT_OSS = "gpt-oss"
    QWEN3 = "qwen3"
    QWEN3_EMBEDDING = "qwen3-embedding"
    DEEPSEEK_OCR = "deepseek-ocr:3b"


class LLMRequest(BaseModel):
    """Request model for LLM calls."""

    prompt: str
    model: OllamaModel = OllamaModel.QWEN3
    system_prompt: str | None = None
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=1, le=32768)
    stream: bool = False


class LLMResponse(BaseModel):
    """Response model for LLM calls."""

    content: str
    model: str
    tokens_used: int
    generation_time_ms: float


class EmbeddingRequest(BaseModel):
    """Request model for embedding generation."""

    texts: list[str]
    model: str = "qwen3-embedding"


class EmbeddingResponse(BaseModel):
    """Response model for embedding generation."""

    embeddings: list[list[float]]
    model: str
    dimensions: int
    generation_time_ms: float


# =============================================================================
# CONFIDENCE SCORING MODELS
# =============================================================================


class ConfidenceComponents(BaseModel):
    """Components of confidence score calculation."""

    source_reliability: float = Field(ge=0, le=1)
    extraction_confidence: float = Field(ge=0, le=1)
    corroboration_score: float = Field(ge=0, le=1)
    temporal_decay: float = Field(ge=0, le=1)


class ConfidenceScore(BaseModel):
    """Full confidence score with components."""

    composite_score: float = Field(ge=0, le=1)
    confidence_level: ConfidenceLevel
    components: ConfidenceComponents

    @classmethod
    def calculate(cls, components: ConfidenceComponents) -> "ConfidenceScore":
        """Calculate composite confidence score from components."""
        # Weights: Source 30%, Extraction 25%, Corroboration 25%, Temporal 20%
        composite = (
            components.source_reliability * 0.30
            + components.extraction_confidence * 0.25
            + components.corroboration_score * 0.25
            + components.temporal_decay * 0.20
        )
        return cls(
            composite_score=composite,
            confidence_level=ConfidenceLevel.from_score(composite),
            components=components,
        )


# =============================================================================
# ENHANCED RESEARCH WORKFLOW MODELS
# =============================================================================


class ResearchCategory(str, Enum):
    """Research categories for multi-agent workflow."""

    OEM_PRODUCTS = "oem_products"
    TIER1_SUPPLIERS = "tier1_suppliers"
    REGULATORY_STANDARDS = "regulatory_standards"


class ResearchPlanTaskStatus(str, Enum):
    """Status for research plan tasks with display format."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"

    def to_display(self) -> str:
        """Convert to display format for markdown."""
        display_map = {
            "pending": "[ ]",
            "in_progress": "[IN PROGRESS]",
            "completed": "[COMPLETED]",
            "failed": "[FAILED]",
            "skipped": "[SKIPPED]",
        }
        return display_map.get(self.value, "[ ]")


class ResearchTaskTypeExtended(str, Enum):
    """Extended research task types for enhanced workflow."""

    # Existing types
    DB_SEARCH = "DB_SEARCH"
    WEB_SEARCH = "WEB_SEARCH"
    DOCUMENT_EXTRACTION = "DOCUMENT_EXTRACTION"
    PRODUCT_DISCOVERY = "PRODUCT_DISCOVERY"
    # New types for enhanced workflow
    WEBSITE_EXTRACTION = "WEBSITE_EXTRACTION"
    PDF_EXTRACTION = "PDF_EXTRACTION"
    REGULATORY_SEARCH = "REGULATORY_SEARCH"
    OEM_VEHICLE_SEARCH = "OEM_VEHICLE_SEARCH"
    FILE_WRITING = "FILE_WRITING"
    FILE_READING = "FILE_READING"
    EVIDENCE_SYNTHESIS = "EVIDENCE_SYNTHESIS"


class CategoryConfigBase(BaseModel):
    """Configuration for each research category."""

    category: ResearchCategory
    search_queries: list[str] = Field(default_factory=list)
    target_companies: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    min_results: int = 5
    max_iterations: int = 10
    max_depth: int = 2
    priority: int = 1


# Alias for backwards compatibility
CategoryResearchConfig = CategoryConfigBase


class ResearchPlanTaskBase(BaseModel):
    """Task in a research plan."""

    task_id: str
    description: str
    task_type: ResearchTaskTypeExtended
    category: ResearchCategory
    status: ResearchPlanTaskStatus = ResearchPlanTaskStatus.PENDING
    started_at: datetime | None = None
    completed_at: datetime | None = None
    result_summary: str = ""
    sources_found: int = 0
    error_message: str | None = None


class ResearchPlanTaskCreate(ResearchPlanTaskBase):
    """Model for creating a research plan task."""

    plan_id: UUID


class ResearchPlanTask(ResearchPlanTaskBase, BaseDBModel):
    """Full research plan task model."""

    plan_id: UUID


class ResearchPlanBase(BaseModel):
    """Complete research plan with tasks."""

    patent_number: str
    plan_status: str = "active"  # active, completed, failed
    total_tasks: int = 0
    completed_tasks: int = 0


class ResearchPlanCreate(ResearchPlanBase):
    """Model for creating a research plan."""

    workflow_id: UUID


class ResearchPlan(ResearchPlanBase, BaseDBModel):
    """Full research plan model."""

    workflow_id: UUID
    started_at: datetime | None = None
    completed_at: datetime | None = None


class CategoryFindingBase(BaseModel):
    """Finding from category-specific research."""

    category: ResearchCategory
    finding_type: str  # product, company, specification, standard
    title: str
    content: str
    confidence: float = Field(ge=0, le=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CategoryFindingCreate(CategoryFindingBase):
    """Model for creating a category finding."""

    category_id: UUID
    source_ids: list[UUID] = Field(default_factory=list)


class CategoryFinding(CategoryFindingBase, BaseDBModel):
    """Full category finding model."""

    category_id: UUID
    source_ids: list[UUID] = Field(default_factory=list)


class ResearchCategoryBase(BaseModel):
    """Research category instance for a workflow."""

    category: ResearchCategory
    status: str = "pending"  # pending, in_progress, completed, failed
    findings_count: int = 0
    sources_count: int = 0


class ResearchCategoryCreate(ResearchCategoryBase):
    """Model for creating a research category instance."""

    workflow_id: UUID


class ResearchCategoryModel(ResearchCategoryBase, BaseDBModel):
    """Full research category instance model."""

    workflow_id: UUID
    started_at: datetime | None = None
    completed_at: datetime | None = None


class SourceLinkBase(BaseModel):
    """Base model for source linking."""

    evidence_text: str | None = None
    confidence_score: float = Field(default=0.5, ge=0, le=1)


class SourceClaimLinkCreate(SourceLinkBase):
    """Model for linking source to claim element."""

    source_id: UUID
    claim_element_id: UUID


class SourceClaimLink(SourceLinkBase, BaseDBModel):
    """Full source-claim link model."""

    source_id: UUID
    claim_element_id: UUID


class SourceFindingLinkCreate(BaseModel):
    """Model for linking source to finding."""

    source_id: UUID
    finding_id: UUID


class SourceFindingLink(BaseModel):
    """Full source-finding link model."""

    source_id: UUID
    finding_id: UUID
    created_at: datetime


class EvidenceMappingBase(BaseModel):
    """Mapping between finding and claim element."""

    evidence_text: str
    evidence_type: str  # EXPLICIT, IMPLICIT, INFERENCE
    evidence_strength: str  # STRONG, MODERATE, WEAK
    combined_reliability: float = Field(ge=0, le=1)
    mapping_rationale: str | None = None
    matched_keywords: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0, le=1)


class EvidenceMappingCreate(EvidenceMappingBase):
    """Model for creating an evidence mapping."""

    element_id: str
    finding_id: UUID
    source_ids: list[UUID] = Field(default_factory=list)


class EvidenceMapping(EvidenceMappingBase, BaseDBModel):
    """Full evidence mapping model."""

    element_id: str
    finding_id: UUID
    source_ids: list[UUID] = Field(default_factory=list)


class SynthesisResultBase(BaseModel):
    """Result of evidence synthesis for a product."""

    product_name: str
    total_elements: int
    covered_elements: int
    coverage_percentage: float = Field(ge=0, le=100)
    total_sources: int = 0
    overall_score: float = Field(ge=0, le=1)
    gaps: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class SynthesisResultCreate(SynthesisResultBase):
    """Model for creating a synthesis result."""

    workflow_id: UUID
    product_id: UUID
    element_mappings: list[dict] = Field(default_factory=list)


class SynthesisResult(SynthesisResultBase, BaseDBModel):
    """Full synthesis result model."""

    workflow_id: UUID
    product_id: UUID
    element_mappings: list[dict] = Field(default_factory=list)
    sources_by_tier: dict[str, int] = Field(default_factory=dict)
