"""
Services module for LIDAR Research Agent.

Contains:
- LLM clients (Ollama/OpenRouter)
- Embedding service
- Patent analysis workflow services (Phase 1 & Phase 2)
- Document processing and reference tracking
"""

# Unified LLM client factory (recommended)
from src.services.llm_client import (
    LLMClientProtocol,
    get_llm_client,
    check_llm_ready,
    get_active_provider,
    get_provider_info,
)

# Direct client imports (for specific provider usage)
from src.services.ollama_client import OllamaClient, get_ollama_client
from src.services.openrouter_client import OpenRouterClient, get_openrouter_client
from src.services.embedding_service import EmbeddingService, get_embedding_service

# Patent Analysis Workflow Services
from src.services.patent_analysis_workflow import (
    PatentAnalysisWorkflow,
    WorkflowState,
    WorkflowNotes,
    WorkflowProgress,
    Workflow,
    get_patent_workflow_service,
)

from src.services.workflow_tracker import (
    WorkflowTracker,
    Progress,
    WorkflowError,
    get_workflow_tracker,
)

# Document Processing
from src.services.document_processor import (
    DocumentProcessor,
    SourceType,
    PDFResult,
    ImageResult,
    HTMLResult,
    get_document_processor,
)

from src.services.reference_tracker import (
    ReferenceTracker,
    DocumentReference,
    CitationStyle,
    get_reference_tracker,
)

# Context Management (Mini-Agent patterns)
from src.services.context_manager import (
    ContextManager,
    NoteCategory,
    SessionNote,
    ExecutionBlock,
    get_context_manager,
)

# Reflection Service (Open Deep Research pattern)
from src.services.reflection_service import (
    ReflectionService,
    ReflectionType,
    ReflectionDecision,
    ThinkResult,
    ReflectionContext,
    get_reflection_service,
)

# Artifact Storage (Anthropic/DeepAgents pattern)
from src.services.artifact_storage import (
    ArtifactStorage,
    ArtifactType,
    Artifact,
    get_artifact_storage,
)

# Web Search (Tavily)
from src.services.tavily_search import (
    TavilySearchService,
    SearchResult,
    SearchResponse,
    get_tavily_search,
)

# Phase 1: Deep Research
from src.services.research_sub_agent import (
    ResearchSubAgent,
    ResearchTask,
    ResearchTaskType,
    CompressedResult,
    get_research_sub_agent,
)

from src.services.deep_research_supervisor import (
    DeepResearchSupervisor,
    ResearchPhase,
    ResearchPlan,
    AlgorithmFinding,
    CoverageReport,
    get_deep_research_supervisor,
)

from src.services.product_database_service import (
    ProductDatabaseService,
    ProductSpec,
    ProductMatch,
    get_product_database_service,
)

# Phase 2: Claim Charts & Reports
from src.services.claim_chart_service import (
    ClaimChartService,
    ClaimChart,
    ClaimElement,
    ElementEvidence,
    EvidenceType,
    EvidenceStrength,
    GapAnalysis,
    get_claim_chart_service,
)

from src.services.report_generator import (
    ReportGenerator,
    get_report_generator,
)


__all__ = [
    # Unified LLM interface (preferred)
    "LLMClientProtocol",
    "get_llm_client",
    "check_llm_ready",
    "get_active_provider",
    "get_provider_info",
    # Direct clients (backward compatible)
    "OllamaClient",
    "get_ollama_client",
    "OpenRouterClient",
    "get_openrouter_client",
    # Embedding service
    "EmbeddingService",
    "get_embedding_service",
    # Patent Analysis Workflow
    "PatentAnalysisWorkflow",
    "WorkflowState",
    "WorkflowNotes",
    "WorkflowProgress",
    "Workflow",
    "get_patent_workflow_service",
    "WorkflowTracker",
    "Progress",
    "WorkflowError",
    "get_workflow_tracker",
    # Document Processing
    "DocumentProcessor",
    "SourceType",
    "PDFResult",
    "ImageResult",
    "HTMLResult",
    "get_document_processor",
    "ReferenceTracker",
    "DocumentReference",
    "CitationStyle",
    "get_reference_tracker",
    # Context Management (Mini-Agent patterns)
    "ContextManager",
    "NoteCategory",
    "SessionNote",
    "ExecutionBlock",
    "get_context_manager",
    # Reflection Service (Open Deep Research pattern)
    "ReflectionService",
    "ReflectionType",
    "ReflectionDecision",
    "ThinkResult",
    "ReflectionContext",
    "get_reflection_service",
    # Artifact Storage (Anthropic/DeepAgents pattern)
    "ArtifactStorage",
    "ArtifactType",
    "Artifact",
    "get_artifact_storage",
    # Web Search (Tavily)
    "TavilySearchService",
    "SearchResult",
    "SearchResponse",
    "get_tavily_search",
    # Phase 1: Deep Research
    "ResearchSubAgent",
    "ResearchTask",
    "ResearchTaskType",
    "CompressedResult",
    "get_research_sub_agent",
    "DeepResearchSupervisor",
    "ResearchPhase",
    "ResearchPlan",
    "AlgorithmFinding",
    "CoverageReport",
    "get_deep_research_supervisor",
    "ProductDatabaseService",
    "ProductSpec",
    "ProductMatch",
    "get_product_database_service",
    # Phase 2: Claim Charts & Reports
    "ClaimChartService",
    "ClaimChart",
    "ClaimElement",
    "ElementEvidence",
    "EvidenceType",
    "EvidenceStrength",
    "GapAnalysis",
    "get_claim_chart_service",
    "ReportGenerator",
    "get_report_generator",
]
