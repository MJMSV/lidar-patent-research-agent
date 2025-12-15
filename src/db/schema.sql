-- LIDAR Research Agent Database Schema
-- PostgreSQL 16+ required for advanced JSON features

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";  -- For fuzzy text search

-- =============================================================================
-- ENUMS
-- =============================================================================

CREATE TYPE document_status AS ENUM (
    'pending', 'processing', 'processed', 'failed', 'archived'
);

CREATE TYPE source_type AS ENUM (
    'web_page', 'pdf', 'academic_paper', 'patent', 'github_repo',
    'news_article', 'press_release', 'technical_spec', 'datasheet',
    'regulatory_doc', 'dataset_readme', 'video_transcript'
);

CREATE TYPE entity_type AS ENUM (
    'lidar_product', 'automotive_company', 'lidar_manufacturer',
    'technology', 'specification', 'use_case', 'standard',
    'person', 'location', 'date', 'measurement'
);

CREATE TYPE relationship_type AS ENUM (
    'uses_product', 'manufactures', 'partners_with', 'supplies_to',
    'competes_with', 'acquired_by', 'invests_in', 'licenses_from',
    'integrates_with', 'replaces', 'based_on'
);

CREATE TYPE relationship_status AS ENUM (
    'active', 'announced', 'rumored', 'discontinued', 'historical'
);

CREATE TYPE confidence_level AS ENUM (
    'very_high', 'high', 'medium', 'low', 'very_low'
);

CREATE TYPE claim_type AS ENUM (
    'independent', 'dependent'
);

CREATE TYPE crawl_status AS ENUM (
    'pending', 'in_progress', 'completed', 'failed', 'rate_limited'
);

-- =============================================================================
-- CORE TABLES
-- =============================================================================

-- Data sources for crawling
CREATE TABLE data_sources (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) NOT NULL,
    base_url TEXT NOT NULL,
    source_type source_type NOT NULL,

    -- Crawl configuration
    crawl_frequency_hours INTEGER DEFAULT 24,
    rate_limit_requests_per_second DECIMAL(5,2) DEFAULT 1.0,
    respect_robots_txt BOOLEAN DEFAULT TRUE,
    requires_javascript BOOLEAN DEFAULT FALSE,

    -- Reliability scoring
    reliability_score DECIMAL(3,2) DEFAULT 0.5,  -- 0.0 to 1.0

    -- Status
    is_active BOOLEAN DEFAULT TRUE,
    last_crawled_at TIMESTAMP,
    next_crawl_at TIMESTAMP,

    -- Metadata
    notes TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Documents table (raw source documents)
CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_id UUID REFERENCES data_sources(id),

    -- Content identification
    url TEXT NOT NULL,
    url_hash VARCHAR(64) NOT NULL,  -- SHA-256 of normalized URL
    content_hash VARCHAR(64),        -- SHA-256 of content
    simhash BIGINT,                  -- 64-bit SimHash for near-duplicates

    -- Document metadata
    title TEXT,
    source_type source_type NOT NULL,
    language VARCHAR(10) DEFAULT 'en',

    -- Content
    raw_content TEXT,
    processed_content TEXT,
    content_length INTEGER,

    -- Processing status
    status document_status DEFAULT 'pending',
    processing_error TEXT,

    -- Timestamps
    publication_date DATE,
    fetch_date TIMESTAMP DEFAULT NOW(),
    last_modified_at TIMESTAMP,
    processed_at TIMESTAMP,

    -- Deduplication
    is_duplicate BOOLEAN DEFAULT FALSE,
    canonical_doc_id UUID REFERENCES documents(id),

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_url_hash UNIQUE (url_hash)
);

-- Document chunks for embedding
CREATE TABLE chunks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,

    -- Chunk content
    content TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,

    -- Position in document
    chunk_index INTEGER NOT NULL,
    start_char INTEGER,
    end_char INTEGER,

    -- Chunk metadata
    token_count INTEGER,
    section_title TEXT,
    chunk_type VARCHAR(50),  -- 'text', 'table', 'code', 'list', 'heading'

    -- Vector reference (stored in Qdrant)
    qdrant_point_id UUID,
    embedding_model VARCHAR(100) DEFAULT 'qwen3-embedding',

    created_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_chunk UNIQUE (document_id, chunk_index)
);

-- =============================================================================
-- ENTITY TABLES
-- =============================================================================

-- Base entities table
CREATE TABLE entities (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    entity_type entity_type NOT NULL,

    -- Naming
    canonical_name VARCHAR(500) NOT NULL,
    normalized_name VARCHAR(500) NOT NULL,  -- Lowercase, stripped
    display_name VARCHAR(500),

    -- Attributes (flexible JSON storage)
    attributes JSONB DEFAULT '{}',

    -- Linking
    external_ids JSONB DEFAULT '{}',  -- {"wikidata": "Q123", "lei": "..."}

    -- Embedding reference for entity resolution
    qdrant_point_id UUID,

    -- Metadata
    description TEXT,
    is_verified BOOLEAN DEFAULT FALSE,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Entity aliases for resolution
CREATE TABLE entity_aliases (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    alias VARCHAR(500) NOT NULL,
    alias_normalized VARCHAR(500) NOT NULL,
    alias_type VARCHAR(50),  -- 'abbreviation', 'former_name', 'trademark', 'misspelling'
    is_primary BOOLEAN DEFAULT FALSE,

    created_at TIMESTAMP DEFAULT NOW()
);

-- LIDAR Products (specialized entity)
CREATE TABLE lidar_products (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    manufacturer_id UUID REFERENCES entities(id),

    -- Product details
    product_name VARCHAR(500) NOT NULL,
    product_family VARCHAR(255),
    model_number VARCHAR(255),

    -- Technical specifications
    lidar_type VARCHAR(100),  -- 'mechanical', 'solid-state', 'MEMS', 'OPA', 'Flash'
    wavelength_nm INTEGER,     -- 905, 1550
    range_meters INTEGER,
    fov_horizontal DECIMAL(5,2),
    fov_vertical DECIMAL(5,2),
    points_per_second BIGINT,
    angular_resolution DECIMAL(5,3),

    -- Additional specs as JSON
    specifications JSONB DEFAULT '{}',

    -- Market info
    target_market VARCHAR(100),  -- 'automotive', 'robotics', 'mapping', 'industrial'
    price_usd DECIMAL(12,2),
    availability_status VARCHAR(50),

    -- Lifecycle
    announced_date DATE,
    release_date DATE,
    discontinue_date DATE,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Automotive Companies (specialized entity)
CREATE TABLE automotive_companies (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,

    -- Company details
    company_name VARCHAR(500) NOT NULL,
    company_type VARCHAR(100),  -- 'OEM', 'Tier1', 'Tier2', 'tech_provider', 'startup'

    -- Headquarters
    headquarters_country VARCHAR(100),
    headquarters_city VARCHAR(255),

    -- Market info
    stock_ticker VARCHAR(20),
    market_cap_usd BIGINT,

    -- LIDAR focus
    adas_program_name VARCHAR(255),
    autonomy_level VARCHAR(50),  -- 'L2', 'L2+', 'L3', 'L4', 'L5'

    -- Additional data
    metadata JSONB DEFAULT '{}',

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- =============================================================================
-- RELATIONSHIP & EVIDENCE TABLES
-- =============================================================================

-- Entity relationships
CREATE TABLE entity_relationships (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),

    -- Relationship endpoints
    source_entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    target_entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    relationship_type relationship_type NOT NULL,

    -- Relationship details
    relationship_status relationship_status DEFAULT 'active',
    description TEXT,

    -- Temporal bounds
    start_date DATE,
    end_date DATE,

    -- Confidence
    confidence_score DECIMAL(3,2) NOT NULL DEFAULT 0.5,
    confidence_level confidence_level,

    -- Evidence count
    evidence_count INTEGER DEFAULT 0,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Evidence documents linking (which docs support which claims)
CREATE TABLE evidence_documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,

    -- What this evidence supports
    relationship_id UUID REFERENCES entity_relationships(id) ON DELETE SET NULL,
    entity_id UUID REFERENCES entities(id) ON DELETE SET NULL,

    -- Evidence quality
    relevance_score DECIMAL(3,2),

    created_at TIMESTAMP DEFAULT NOW()
);

-- Extracted evidence (specific quotes/facts from documents)
CREATE TABLE evidence_extractions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    chunk_id UUID NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,

    -- Extracted content
    extracted_text TEXT NOT NULL,
    extraction_context TEXT,  -- Surrounding text for context

    -- What was extracted
    extraction_type VARCHAR(100),  -- 'fact', 'claim', 'specification', 'relationship'

    -- Linked entities
    entity_ids UUID[] DEFAULT '{}',
    relationship_id UUID REFERENCES entity_relationships(id) ON DELETE SET NULL,

    -- Quality metrics
    confidence_score DECIMAL(3,2) NOT NULL,
    confidence_level confidence_level,
    extraction_model VARCHAR(100),  -- 'qwen3', 'gpt-oss'

    -- Verification
    is_verified BOOLEAN DEFAULT FALSE,
    verified_by VARCHAR(255),
    verification_notes TEXT,

    -- Vector reference for similarity search
    qdrant_point_id UUID,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Evidence supporting relationships
CREATE TABLE relationship_evidence (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    relationship_id UUID NOT NULL REFERENCES entity_relationships(id) ON DELETE CASCADE,
    evidence_id UUID NOT NULL REFERENCES evidence_extractions(id) ON DELETE CASCADE,

    -- How this evidence supports the relationship
    support_type VARCHAR(50),  -- 'direct', 'indirect', 'corroborating'
    contribution_score DECIMAL(3,2),  -- How much this evidence contributes

    created_at TIMESTAMP DEFAULT NOW()
);

-- =============================================================================
-- PATENT & CLAIM CHART TABLES
-- =============================================================================

-- Patents table
CREATE TABLE patents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    entity_id UUID REFERENCES entities(id),  -- Link to entity system

    -- Patent identification
    patent_number VARCHAR(50) NOT NULL,
    patent_office VARCHAR(20) NOT NULL,  -- 'USPTO', 'EPO', 'WIPO', 'JPO', 'CNIPA'
    application_number VARCHAR(50),

    -- Patent details
    title TEXT NOT NULL,
    abstract TEXT,

    -- Dates
    filing_date DATE,
    publication_date DATE,
    grant_date DATE,
    expiration_date DATE,

    -- Classification
    cpc_codes TEXT[],
    ipc_codes TEXT[],

    -- Parties
    assignee_names TEXT[],
    inventor_names TEXT[],

    -- Related documents
    document_id UUID REFERENCES documents(id),

    -- Status
    status VARCHAR(50),  -- 'pending', 'granted', 'expired', 'abandoned'

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_patent UNIQUE (patent_number, patent_office)
);

-- Patent claims (parsed from patent documents)
CREATE TABLE patent_claims (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    patent_id UUID NOT NULL REFERENCES patents(id) ON DELETE CASCADE,

    -- Claim identification
    claim_number INTEGER NOT NULL,
    claim_type claim_type NOT NULL,
    depends_on INTEGER[],  -- Array of claim numbers this depends on

    -- Claim content
    full_text TEXT NOT NULL,
    preamble TEXT,  -- "A LIDAR system comprising..."

    -- Parsing status
    is_parsed BOOLEAN DEFAULT FALSE,
    parsing_model VARCHAR(100),

    created_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_claim UNIQUE (patent_id, claim_number)
);

-- Claim elements (broken down claim language for mapping)
CREATE TABLE claim_elements (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    claim_id UUID NOT NULL REFERENCES patent_claims(id) ON DELETE CASCADE,

    -- Element identification
    element_number VARCHAR(20) NOT NULL,  -- '1a', '1b', '2', etc.
    element_order INTEGER NOT NULL,

    -- Element content
    element_text TEXT NOT NULL,

    -- Key terms for matching
    key_terms TEXT[] DEFAULT '{}',

    -- Vector reference for semantic matching
    qdrant_point_id UUID,
    embedding_model VARCHAR(100) DEFAULT 'qwen3-embedding',

    created_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_element UNIQUE (claim_id, element_number)
);

-- Claim to evidence mappings (for claim charts)
CREATE TABLE claim_evidence_mappings (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),

    -- What we're mapping
    claim_element_id UUID NOT NULL REFERENCES claim_elements(id) ON DELETE CASCADE,
    evidence_id UUID NOT NULL REFERENCES evidence_extractions(id) ON DELETE CASCADE,

    -- Target product/company
    product_id UUID REFERENCES lidar_products(id) ON DELETE SET NULL,
    company_id UUID REFERENCES automotive_companies(id) ON DELETE SET NULL,

    -- Mapping quality scores
    relevance_score DECIMAL(3,2) NOT NULL,   -- How relevant is evidence to element
    coverage_score DECIMAL(3,2) NOT NULL,    -- How much of element is covered
    confidence_score DECIMAL(3,2) NOT NULL,  -- Overall confidence

    -- Mapping details
    mapping_rationale TEXT,     -- LLM explanation of why this maps
    matched_terms TEXT[],       -- Terms that matched between element and evidence

    -- Generation info
    mapping_model VARCHAR(100),  -- Model that created this mapping

    -- Review status
    is_reviewed BOOLEAN DEFAULT FALSE,
    reviewed_by VARCHAR(255),
    review_notes TEXT,
    reviewed_at TIMESTAMP,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Pre-computed claim charts
CREATE TABLE claim_charts (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),

    -- What this chart covers
    patent_id UUID NOT NULL REFERENCES patents(id) ON DELETE CASCADE,
    target_product_id UUID REFERENCES lidar_products(id) ON DELETE SET NULL,
    target_company_id UUID REFERENCES automotive_companies(id) ON DELETE SET NULL,

    -- Chart metadata
    chart_title VARCHAR(500),
    chart_version INTEGER DEFAULT 1,

    -- Chart content (full structured data)
    chart_data JSONB NOT NULL,

    -- Summary
    executive_summary TEXT,

    -- Statistics
    total_claims INTEGER,
    claims_with_evidence INTEGER,
    avg_confidence DECIMAL(3,2),
    coverage_percentage DECIMAL(5,2),

    -- Generation metadata
    generated_by VARCHAR(100),  -- Agent ID
    generation_model VARCHAR(100),
    generation_prompt TEXT,

    -- Status
    status VARCHAR(50) DEFAULT 'draft',  -- 'draft', 'review', 'final'

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- =============================================================================
-- CRAWL MANAGEMENT TABLES
-- =============================================================================

-- URL registry for crawl management
CREATE TABLE url_registry (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_id UUID REFERENCES data_sources(id),

    -- URL info
    url TEXT NOT NULL,
    url_hash VARCHAR(64) NOT NULL,

    -- Crawl priority (higher = more important)
    priority INTEGER DEFAULT 50,
    depth INTEGER DEFAULT 0,  -- Depth from seed URL

    -- Status
    status crawl_status DEFAULT 'pending',

    -- Timing
    discovered_at TIMESTAMP DEFAULT NOW(),
    last_crawled_at TIMESTAMP,
    next_crawl_at TIMESTAMP,

    -- Results
    last_status_code INTEGER,
    last_content_hash VARCHAR(64),
    content_changed BOOLEAN,

    -- Error tracking
    consecutive_failures INTEGER DEFAULT 0,
    last_error TEXT,

    CONSTRAINT unique_url_registry UNIQUE (url_hash)
);

-- Crawl jobs for tracking
CREATE TABLE crawl_jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_id UUID REFERENCES data_sources(id),

    -- Job type
    job_type VARCHAR(50) NOT NULL,  -- 'full_crawl', 'incremental', 'single_url'

    -- Status
    status crawl_status DEFAULT 'pending',

    -- Progress
    urls_total INTEGER DEFAULT 0,
    urls_processed INTEGER DEFAULT 0,
    urls_failed INTEGER DEFAULT 0,
    documents_created INTEGER DEFAULT 0,

    -- Timing
    started_at TIMESTAMP,
    completed_at TIMESTAMP,

    -- Error info
    error_message TEXT,

    -- Celery task reference
    celery_task_id VARCHAR(255),

    created_at TIMESTAMP DEFAULT NOW()
);

-- =============================================================================
-- CONFIDENCE SCORING TABLES
-- =============================================================================

-- Source reliability scores (per source)
CREATE TABLE source_reliability_scores (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_id UUID NOT NULL REFERENCES data_sources(id) ON DELETE CASCADE,

    -- Score components
    base_reliability DECIMAL(3,2) NOT NULL,  -- Based on source type
    historical_accuracy DECIMAL(3,2),         -- Based on past verifications
    update_frequency DECIMAL(3,2),            -- How often content is updated
    citation_score DECIMAL(3,2),              -- How often cited by others

    -- Composite score
    composite_score DECIMAL(3,2) NOT NULL,

    -- Calculation metadata
    calculated_at TIMESTAMP DEFAULT NOW(),
    sample_size INTEGER
);

-- =============================================================================
-- RESEARCH SESSION TABLES
-- =============================================================================

-- Research sessions (for agent tracking)
CREATE TABLE research_sessions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),

    -- Session info
    session_name VARCHAR(255),
    research_query TEXT NOT NULL,

    -- Configuration
    config JSONB DEFAULT '{}',

    -- Status
    status VARCHAR(50) DEFAULT 'active',  -- 'active', 'paused', 'completed', 'failed'

    -- Progress
    phase VARCHAR(50),  -- 'scoping', 'research', 'synthesis', 'reporting'
    progress_percentage INTEGER DEFAULT 0,

    -- Results
    results JSONB,
    report_document_id UUID REFERENCES documents(id),

    -- Agent info
    agent_id VARCHAR(100),
    model_used VARCHAR(100),

    -- Timing
    started_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP,

    -- Context (for session notes)
    session_notes TEXT,
    context_summary TEXT,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Agent tasks within sessions
CREATE TABLE agent_tasks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id UUID NOT NULL REFERENCES research_sessions(id) ON DELETE CASCADE,
    parent_task_id UUID REFERENCES agent_tasks(id),

    -- Task info
    task_type VARCHAR(100) NOT NULL,  -- 'search', 'extract', 'synthesize', 'verify'
    task_description TEXT,

    -- Status
    status VARCHAR(50) DEFAULT 'pending',

    -- Input/Output
    input_data JSONB,
    output_data JSONB,

    -- Execution
    model_used VARCHAR(100),
    tokens_used INTEGER,

    -- Timing
    started_at TIMESTAMP,
    completed_at TIMESTAMP,

    -- Error handling
    error_message TEXT,
    retry_count INTEGER DEFAULT 0,

    created_at TIMESTAMP DEFAULT NOW()
);

-- =============================================================================
-- INDEXES
-- =============================================================================

-- Documents indexes
CREATE INDEX idx_documents_url_hash ON documents(url_hash);
CREATE INDEX idx_documents_content_hash ON documents(content_hash);
CREATE INDEX idx_documents_simhash ON documents(simhash);
CREATE INDEX idx_documents_status ON documents(status);
CREATE INDEX idx_documents_source_type ON documents(source_type);
CREATE INDEX idx_documents_publication_date ON documents(publication_date);

-- Chunks indexes
CREATE INDEX idx_chunks_document_id ON chunks(document_id);
CREATE INDEX idx_chunks_qdrant_point_id ON chunks(qdrant_point_id);

-- Entities indexes
CREATE INDEX idx_entities_type ON entities(entity_type);
CREATE INDEX idx_entities_normalized_name ON entities(normalized_name);
CREATE INDEX idx_entity_aliases_normalized ON entity_aliases(alias_normalized);
CREATE INDEX idx_entity_aliases_entity_id ON entity_aliases(entity_id);

-- LIDAR products indexes
CREATE INDEX idx_lidar_products_manufacturer ON lidar_products(manufacturer_id);
CREATE INDEX idx_lidar_products_type ON lidar_products(lidar_type);

-- Relationships indexes
CREATE INDEX idx_relationships_source ON entity_relationships(source_entity_id);
CREATE INDEX idx_relationships_target ON entity_relationships(target_entity_id);
CREATE INDEX idx_relationships_type ON entity_relationships(relationship_type);

-- Evidence indexes
CREATE INDEX idx_evidence_document ON evidence_documents(document_id);
CREATE INDEX idx_evidence_extractions_chunk ON evidence_extractions(chunk_id);
CREATE INDEX idx_evidence_extractions_entities ON evidence_extractions USING GIN(entity_ids);
CREATE INDEX idx_evidence_extractions_confidence ON evidence_extractions(confidence_score);

-- Patent indexes
CREATE INDEX idx_patents_number ON patents(patent_number);
CREATE INDEX idx_patent_claims_patent ON patent_claims(patent_id);
CREATE INDEX idx_claim_elements_claim ON claim_elements(claim_id);
CREATE INDEX idx_claim_elements_qdrant ON claim_elements(qdrant_point_id);

-- Claim mapping indexes
CREATE INDEX idx_claim_mappings_element ON claim_evidence_mappings(claim_element_id);
CREATE INDEX idx_claim_mappings_evidence ON claim_evidence_mappings(evidence_id);
CREATE INDEX idx_claim_mappings_product ON claim_evidence_mappings(product_id);
CREATE INDEX idx_claim_mappings_confidence ON claim_evidence_mappings(confidence_score);

-- Claim charts indexes
CREATE INDEX idx_claim_charts_patent ON claim_charts(patent_id);
CREATE INDEX idx_claim_charts_product ON claim_charts(target_product_id);

-- Crawl indexes
CREATE INDEX idx_url_registry_status ON url_registry(status);
CREATE INDEX idx_url_registry_next_crawl ON url_registry(next_crawl_at);
CREATE INDEX idx_crawl_jobs_status ON crawl_jobs(status);

-- Research session indexes
CREATE INDEX idx_research_sessions_status ON research_sessions(status);
CREATE INDEX idx_agent_tasks_session ON agent_tasks(session_id);
CREATE INDEX idx_agent_tasks_status ON agent_tasks(status);

-- Full-text search indexes
CREATE INDEX idx_documents_title_fts ON documents USING GIN(to_tsvector('english', title));
CREATE INDEX idx_entities_name_fts ON entities USING GIN(to_tsvector('english', canonical_name));
CREATE INDEX idx_patents_title_fts ON patents USING GIN(to_tsvector('english', title));

-- Trigram indexes for fuzzy matching
CREATE INDEX idx_entities_name_trgm ON entities USING GIN(canonical_name gin_trgm_ops);
CREATE INDEX idx_entity_aliases_trgm ON entity_aliases USING GIN(alias gin_trgm_ops);

-- =============================================================================
-- FUNCTIONS & TRIGGERS
-- =============================================================================

-- Function to update updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Apply updated_at trigger to relevant tables
CREATE TRIGGER update_documents_updated_at BEFORE UPDATE ON documents
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_entities_updated_at BEFORE UPDATE ON entities
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_lidar_products_updated_at BEFORE UPDATE ON lidar_products
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_automotive_companies_updated_at BEFORE UPDATE ON automotive_companies
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_entity_relationships_updated_at BEFORE UPDATE ON entity_relationships
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_evidence_extractions_updated_at BEFORE UPDATE ON evidence_extractions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_patents_updated_at BEFORE UPDATE ON patents
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_claim_evidence_mappings_updated_at BEFORE UPDATE ON claim_evidence_mappings
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_claim_charts_updated_at BEFORE UPDATE ON claim_charts
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_research_sessions_updated_at BEFORE UPDATE ON research_sessions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_data_sources_updated_at BEFORE UPDATE ON data_sources
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Function to update evidence count on relationships
CREATE OR REPLACE FUNCTION update_relationship_evidence_count()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE entity_relationships
        SET evidence_count = evidence_count + 1
        WHERE id = NEW.relationship_id;
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE entity_relationships
        SET evidence_count = evidence_count - 1
        WHERE id = OLD.relationship_id;
    END IF;
    RETURN NULL;
END;
$$ language 'plpgsql';

CREATE TRIGGER update_evidence_count
AFTER INSERT OR DELETE ON relationship_evidence
FOR EACH ROW EXECUTE FUNCTION update_relationship_evidence_count();

-- Function to calculate confidence level from score
CREATE OR REPLACE FUNCTION calculate_confidence_level(score DECIMAL)
RETURNS confidence_level AS $$
BEGIN
    IF score >= 0.80 THEN RETURN 'very_high';
    ELSIF score >= 0.60 THEN RETURN 'high';
    ELSIF score >= 0.40 THEN RETURN 'medium';
    ELSIF score >= 0.20 THEN RETURN 'low';
    ELSE RETURN 'very_low';
    END IF;
END;
$$ language 'plpgsql';

-- =============================================================================
-- VIEWS
-- =============================================================================

-- View for product evidence summary
CREATE VIEW product_evidence_summary AS
SELECT
    lp.id AS product_id,
    lp.product_name,
    e.canonical_name AS manufacturer_name,
    COUNT(DISTINCT ee.id) AS evidence_count,
    AVG(ee.confidence_score) AS avg_confidence,
    MAX(d.publication_date) AS latest_evidence_date
FROM lidar_products lp
JOIN entities e ON lp.manufacturer_id = e.id
LEFT JOIN evidence_extractions ee ON lp.entity_id = ANY(ee.entity_ids)
LEFT JOIN documents d ON ee.document_id = d.id
GROUP BY lp.id, lp.product_name, e.canonical_name;

-- View for claim chart summary
CREATE VIEW claim_chart_summary AS
SELECT
    cc.id AS chart_id,
    p.patent_number,
    p.title AS patent_title,
    lp.product_name AS target_product,
    ac.company_name AS target_company,
    cc.total_claims,
    cc.claims_with_evidence,
    cc.avg_confidence,
    cc.coverage_percentage,
    cc.status,
    cc.created_at
FROM claim_charts cc
JOIN patents p ON cc.patent_id = p.id
LEFT JOIN lidar_products lp ON cc.target_product_id = lp.id
LEFT JOIN automotive_companies ac ON cc.target_company_id = ac.id;

-- View for relationship evidence chain
CREATE VIEW relationship_evidence_chain AS
SELECT
    er.id AS relationship_id,
    se.canonical_name AS source_entity,
    te.canonical_name AS target_entity,
    er.relationship_type,
    er.relationship_status,
    er.confidence_score,
    ee.extracted_text,
    ee.confidence_score AS evidence_confidence,
    d.title AS source_document,
    d.url AS source_url,
    d.publication_date
FROM entity_relationships er
JOIN entities se ON er.source_entity_id = se.id
JOIN entities te ON er.target_entity_id = te.id
JOIN relationship_evidence re ON er.id = re.relationship_id
JOIN evidence_extractions ee ON re.evidence_id = ee.id
JOIN documents d ON ee.document_id = d.id
ORDER BY er.confidence_score DESC, ee.confidence_score DESC;

-- =============================================================================
-- ENHANCED RESEARCH WORKFLOW TABLES
-- =============================================================================

-- New enums for enhanced research workflow
CREATE TYPE research_category AS ENUM (
    'oem_products', 'tier1_suppliers', 'regulatory_standards'
);

CREATE TYPE research_plan_task_status AS ENUM (
    'pending', 'in_progress', 'completed', 'failed', 'skipped'
);

CREATE TYPE research_task_type_extended AS ENUM (
    'DB_SEARCH', 'WEB_SEARCH', 'DOCUMENT_EXTRACTION', 'PRODUCT_DISCOVERY',
    'WEBSITE_EXTRACTION', 'PDF_EXTRACTION', 'REGULATORY_SEARCH',
    'OEM_VEHICLE_SEARCH', 'FILE_WRITING', 'FILE_READING', 'EVIDENCE_SYNTHESIS'
);

-- Research plans table
CREATE TABLE research_plans (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    workflow_id UUID NOT NULL REFERENCES patent_analysis_workflows(id) ON DELETE CASCADE,

    -- Plan metadata
    patent_number VARCHAR(50) NOT NULL,
    plan_status VARCHAR(20) DEFAULT 'active',  -- active, completed, failed

    -- Progress tracking
    total_tasks INTEGER DEFAULT 0,
    completed_tasks INTEGER DEFAULT 0,

    -- Timing
    started_at TIMESTAMP,
    completed_at TIMESTAMP,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Research plan tasks table
CREATE TABLE research_plan_tasks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    plan_id UUID NOT NULL REFERENCES research_plans(id) ON DELETE CASCADE,

    -- Task identification
    task_id VARCHAR(100) NOT NULL,
    description TEXT NOT NULL,
    task_type research_task_type_extended NOT NULL,
    category research_category NOT NULL,

    -- Status tracking
    status research_plan_task_status DEFAULT 'pending',
    started_at TIMESTAMP,
    completed_at TIMESTAMP,

    -- Results
    result_summary TEXT,
    sources_found INTEGER DEFAULT 0,
    error_message TEXT,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_task_in_plan UNIQUE (plan_id, task_id)
);

-- Research category instances table
CREATE TABLE research_category_instances (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    workflow_id UUID NOT NULL REFERENCES patent_analysis_workflows(id) ON DELETE CASCADE,

    -- Category info
    category research_category NOT NULL,
    status VARCHAR(20) DEFAULT 'pending',  -- pending, in_progress, completed, failed

    -- Statistics
    findings_count INTEGER DEFAULT 0,
    sources_count INTEGER DEFAULT 0,

    -- Timing
    started_at TIMESTAMP,
    completed_at TIMESTAMP,

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_category_per_workflow UNIQUE (workflow_id, category)
);

-- Category findings table
CREATE TABLE category_findings (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    category_id UUID NOT NULL REFERENCES research_category_instances(id) ON DELETE CASCADE,

    -- Finding details
    category research_category NOT NULL,
    finding_type VARCHAR(50) NOT NULL,  -- product, company, specification, standard
    title VARCHAR(500) NOT NULL,
    content TEXT NOT NULL,

    -- Quality
    confidence DECIMAL(3,2) DEFAULT 0.5,

    -- Metadata
    metadata JSONB DEFAULT '{}',
    source_ids UUID[] DEFAULT '{}',

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Source claim links table (linking sources to claim elements)
CREATE TABLE source_claim_links (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_id UUID NOT NULL,  -- References document_references or similar
    claim_element_id UUID NOT NULL REFERENCES claim_elements(id) ON DELETE CASCADE,

    -- Link details
    evidence_text TEXT,
    confidence_score DECIMAL(3,2) DEFAULT 0.5,

    created_at TIMESTAMP DEFAULT NOW(),

    CONSTRAINT unique_source_claim_link UNIQUE (source_id, claim_element_id)
);

-- Source finding links table (linking sources to findings)
CREATE TABLE source_finding_links (
    source_id UUID NOT NULL,
    finding_id UUID NOT NULL REFERENCES category_findings(id) ON DELETE CASCADE,

    created_at TIMESTAMP DEFAULT NOW(),

    PRIMARY KEY (source_id, finding_id)
);

-- Evidence mappings table (for multi-source evidence synthesis)
CREATE TABLE enhanced_evidence_mappings (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),

    -- What we're mapping
    element_id VARCHAR(20) NOT NULL,
    finding_id UUID REFERENCES category_findings(id) ON DELETE SET NULL,

    -- Evidence details
    evidence_text TEXT NOT NULL,
    evidence_type VARCHAR(20) NOT NULL,  -- EXPLICIT, IMPLICIT, INFERENCE
    evidence_strength VARCHAR(20) NOT NULL,  -- STRONG, MODERATE, WEAK

    -- Quality metrics
    combined_reliability DECIMAL(3,2) NOT NULL,
    confidence_score DECIMAL(3,2) NOT NULL,

    -- Mapping details
    mapping_rationale TEXT,
    matched_keywords TEXT[],
    source_ids UUID[] DEFAULT '{}',

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Synthesis results table
CREATE TABLE synthesis_results (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    workflow_id UUID NOT NULL REFERENCES patent_analysis_workflows(id) ON DELETE CASCADE,
    product_id UUID,

    -- Product info
    product_name VARCHAR(500) NOT NULL,

    -- Coverage analysis
    total_elements INTEGER NOT NULL,
    covered_elements INTEGER NOT NULL,
    coverage_percentage DECIMAL(5,2) NOT NULL,

    -- Source statistics
    total_sources INTEGER DEFAULT 0,
    sources_by_tier JSONB DEFAULT '{}',

    -- Overall assessment
    overall_score DECIMAL(3,2) NOT NULL,
    gaps TEXT[] DEFAULT '{}',
    recommendations TEXT[] DEFAULT '{}',

    -- Element mappings (full data)
    element_mappings JSONB DEFAULT '[]',

    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Indexes for enhanced research workflow tables
CREATE INDEX idx_research_plans_workflow ON research_plans(workflow_id);
CREATE INDEX idx_research_plans_status ON research_plans(plan_status);
CREATE INDEX idx_research_plan_tasks_plan ON research_plan_tasks(plan_id);
CREATE INDEX idx_research_plan_tasks_status ON research_plan_tasks(status);
CREATE INDEX idx_research_plan_tasks_category ON research_plan_tasks(category);
CREATE INDEX idx_research_category_instances_workflow ON research_category_instances(workflow_id);
CREATE INDEX idx_research_category_instances_category ON research_category_instances(category);
CREATE INDEX idx_category_findings_category_id ON category_findings(category_id);
CREATE INDEX idx_category_findings_type ON category_findings(finding_type);
CREATE INDEX idx_source_claim_links_claim ON source_claim_links(claim_element_id);
CREATE INDEX idx_source_finding_links_finding ON source_finding_links(finding_id);
CREATE INDEX idx_enhanced_evidence_mappings_element ON enhanced_evidence_mappings(element_id);
CREATE INDEX idx_synthesis_results_workflow ON synthesis_results(workflow_id);
CREATE INDEX idx_synthesis_results_product ON synthesis_results(product_id);

-- Triggers for enhanced research workflow tables
CREATE TRIGGER update_research_plans_updated_at BEFORE UPDATE ON research_plans
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_research_plan_tasks_updated_at BEFORE UPDATE ON research_plan_tasks
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_research_category_instances_updated_at BEFORE UPDATE ON research_category_instances
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_category_findings_updated_at BEFORE UPDATE ON category_findings
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_enhanced_evidence_mappings_updated_at BEFORE UPDATE ON enhanced_evidence_mappings
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_synthesis_results_updated_at BEFORE UPDATE ON synthesis_results
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- View for research plan progress
CREATE VIEW research_plan_progress AS
SELECT
    rp.id AS plan_id,
    rp.workflow_id,
    rp.patent_number,
    rp.plan_status,
    rp.total_tasks,
    rp.completed_tasks,
    CASE
        WHEN rp.total_tasks > 0
        THEN ROUND((rp.completed_tasks::DECIMAL / rp.total_tasks) * 100, 2)
        ELSE 0
    END AS progress_percentage,
    COUNT(CASE WHEN rpt.status = 'in_progress' THEN 1 END) AS tasks_in_progress,
    COUNT(CASE WHEN rpt.status = 'failed' THEN 1 END) AS tasks_failed,
    rp.created_at,
    rp.started_at,
    rp.completed_at
FROM research_plans rp
LEFT JOIN research_plan_tasks rpt ON rp.id = rpt.plan_id
GROUP BY rp.id;

-- View for category research summary
CREATE VIEW category_research_summary AS
SELECT
    rci.id AS category_instance_id,
    rci.workflow_id,
    rci.category,
    rci.status,
    rci.findings_count,
    rci.sources_count,
    COUNT(cf.id) AS actual_findings,
    AVG(cf.confidence) AS avg_confidence,
    rci.started_at,
    rci.completed_at
FROM research_category_instances rci
LEFT JOIN category_findings cf ON rci.id = cf.category_id
GROUP BY rci.id;

-- =============================================================================
-- INITIAL DATA
-- =============================================================================

-- Insert default data sources
INSERT INTO data_sources (name, base_url, source_type, reliability_score, crawl_frequency_hours) VALUES
('Velodyne Lidar', 'https://velodynelidar.com', 'technical_spec', 0.90, 24),
('Luminar Technologies', 'https://www.luminartech.com', 'technical_spec', 0.90, 24),
('Hesai Technology', 'https://www.hesaitech.com', 'technical_spec', 0.90, 24),
('Ouster', 'https://ouster.com', 'technical_spec', 0.90, 24),
('Innoviz Technologies', 'https://innoviz.tech', 'technical_spec', 0.90, 24),
('USPTO Patents', 'https://patents.google.com', 'patent', 0.95, 168),
('arXiv LIDAR Papers', 'https://arxiv.org/list/cs.RO', 'academic_paper', 0.85, 24),
('IEEE Xplore', 'https://ieeexplore.ieee.org', 'academic_paper', 0.90, 168),
('SAE International', 'https://www.sae.org', 'technical_spec', 0.90, 168),
('Automotive News', 'https://www.autonews.com', 'news_article', 0.70, 6);
