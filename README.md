# LIDAR Patent Research Agent

Deep research agent for LIDAR automotive patent analysis with Evidence of Use (EoU) chart generation.

## Overview

This system performs automated patent analysis for LIDAR technology:

1. **Phase 1: Deep Research** - Downloads patents, extracts algorithms, discovers competing products
2. **Phase 2: EoU Generation** - Maps patent claims to product evidence with citations
3. **Phase 3: Report Generation** - Creates formatted claim charts (Markdown/DOCX)

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              ENTRY POINTS                                    │
│   ┌─────────┐    ┌─────────┐    ┌─────────────┐    ┌─────────────────────┐  │
│   │   CLI   │    │   API   │    │    Tests    │    │   Docker Compose    │  │
│   │ cli.py  │    │ FastAPI │    │  pytest     │    │   (All Services)    │  │
│   └────┬────┘    └────┬────┘    └──────┬──────┘    └──────────┬──────────┘  │
│        └───────────────┴───────────────┴─────────────────────┘              │
└─────────────────────────────────────┬───────────────────────────────────────┘
                                      │
                          ┌───────────▼───────────┐
                          │  DeepResearchSupervisor│
                          │    (Orchestrator)      │
                          └───────────┬───────────┘
                                      │
     ┌────────────────────────────────┼────────────────────────────────┐
     │                                │                                │
     ▼                                ▼                                ▼
┌──────────┐                   ┌─────────────┐                  ┌─────────────┐
│ PHASE 1  │                   │   PHASE 2   │                  │   PHASE 3   │
│ Research │                   │  EoU Chart  │                  │   Report    │
│ (30 iter)│                   │ Generation  │                  │  Generator  │
└──────────┘                   └─────────────┘                  └─────────────┘
```

## Technology Stack

| Component | Technology | Purpose |
|-----------|------------|---------|
| **LLM Provider** | OpenRouter (DeepSeek v3.2) | Reasoning, extraction, analysis |
| **Embeddings** | Qwen3-Embedding (4096 dims) | Semantic search |
| **Vector DB** | Qdrant | Similarity search |
| **Metadata DB** | PostgreSQL | Structured data storage |
| **Cache** | Redis | Rate limiting, caching |
| **Web Search** | DuckDuckGo | Product discovery (rate-limited) |
| **Patent APIs** | EPO OPS, USPTO, Google Patents | Multi-source patent download |
| **API Framework** | FastAPI | REST interface |

## Quick Start

### 1. Setup Environment

```bash
# Clone and enter directory
cd lidar-10122025

# Create virtual environment
python -m venv venv
source venv/bin/activate

# Install dependencies
pip install -e .

# Copy and configure environment
cp .env.example .env
# Edit .env with your credentials
```

### 2. Configure Credentials

Edit `.env` with required credentials:

```bash
# OpenRouter API (for LLM)
OPENROUTER_API_KEY=your_openrouter_key

# EPO API (European Patent Office)
EPO_CONSUMER_KEY=your_epo_key
EPO_CONSUMER_SECRET=your_epo_secret

# LLM Provider Selection
LLM_PROVIDER=openrouter  # or 'ollama' for local
```

### 3. Start Services

```bash
# Start PostgreSQL, Qdrant, Redis
docker-compose up -d

# Verify services are running
docker-compose ps
```

### 4. Run Tests

```bash
# Full workflow test
python test_full_workflow.py

# Full research loop (30 iterations)
python test_full_research.py

# EoU chart generation
python test_eou_generation.py
```

## CLI Commands

```bash
# Phase 1: Run deep research for a patent
python cli.py research US11199850B2

# Check workflow status
python cli.py status <workflow-id>

# Phase 2: Generate claim chart
python cli.py chart US11199850B2 --product-id <uuid>

# Phase 3: Generate report
python cli.py report US11199850B2 --product-id <uuid> --format markdown

# Full pipeline (Phase 1 + 2 + 3)
python cli.py full US11199850B2

# List discovered products
python cli.py products

# List generated charts
python cli.py charts --patent US11199850B2
```

## API Endpoints

### Patent Analysis

```bash
# Start research (Phase 1)
POST /api/v1/patent-analysis/phase1/research
{"patent_number": "US11199850B2"}

# Get research status
GET /api/v1/patent-analysis/phase1/status/{workflow_id}

# Generate claim chart (Phase 2)
POST /api/v1/patent-analysis/phase2/generate-chart
{"patent_number": "US11199850B2", "product_id": "uuid"}

# Generate report (Phase 3)
POST /api/v1/patent-analysis/reports
{"patent_number": "US11199850B2", "format": "markdown"}
```

### Search

```bash
# Semantic search
POST /api/v1/search/semantic
{"query": "LIDAR position estimation using landmarks"}

# Hybrid search
POST /api/v1/search/hybrid
{"query": "Velodyne automotive LIDAR specs"}
```

### Health Check

```bash
# Basic health
GET /health

# Detailed component status
GET /health/detailed
```

## Project Structure

```
lidar-10122025/
├── src/
│   ├── api/                    # FastAPI application
│   │   └── routes/             # API endpoints
│   ├── core/                   # Config, models
│   ├── db/                     # Database clients
│   │   ├── postgres.py         # PostgreSQL pool
│   │   ├── qdrant_manager.py   # Qdrant collections
│   │   └── schema.sql          # Database schema
│   ├── extraction/             # Entity & claim extraction
│   ├── ingestion/              # Document processors
│   └── services/               # Core services
│       ├── deep_research_supervisor.py  # Main orchestrator
│       ├── claim_chart_service.py       # EoU generation
│       ├── duckduckgo_search.py         # Web search
│       ├── patent_downloader.py         # Multi-source download
│       ├── llm_client.py                # LLM abstraction
│       └── ...
├── data/
│   ├── claim_charts/           # Generated EoU charts
│   ├── exports/                # Report exports
│   ├── postgres/               # PostgreSQL data
│   ├── qdrant/                 # Vector DB data
│   └── redis/                  # Cache data
├── tests/                      # Test files
├── cli.py                      # CLI interface
├── test_full_research.py       # Full research test
├── test_full_workflow.py       # Workflow test
├── test_eou_generation.py      # EoU generation test
├── docker-compose.yml          # Service definitions
└── .env                        # Configuration
```

## Key Features

### Multi-Source Patent Download

- **EPO OPS API** - European patents, bibliographic data
- **USPTO PatFT/PatentsView** - US patents with full text
- **Google Patents** - Fallback, supports CN/JP/KR with translation

### Rate-Limited Web Search

DuckDuckGo search with exponential backoff:
- Minimum 2s delay between searches
- Max 5s delay on errors
- Auto-reset after 60s of successful operation

### Iterative Research Loop

- Up to 30 iterations for comprehensive coverage
- Parallel sub-agents for product discovery
- Coverage evaluation: MIN_PRODUCTS=5, MIN_COMPANIES=3
- think_tool pattern for self-assessment

### EoU Chart Generation

- Claim parsing into normalized elements (E1, E2, E3...)
- LLM-based evidence mapping
- Evidence types: EXPLICIT, IMPLICIT, INFERENCE
- Strength scoring: STRONG, MODERATE, WEAK

## Database Schema

### PostgreSQL Tables

| Table | Purpose |
|-------|---------|
| `patents` | Patent metadata |
| `patent_claims` | Individual claims (independent/dependent) |
| `lidar_products` | Discovered LIDAR products |
| `claim_elements` | Normalized claim elements |
| `evidence_extractions` | Evidence with citations |
| `claim_charts` | Generated EoU charts |
| `patent_analysis_workflows` | Workflow state tracking |

### Qdrant Collections

| Collection | Dimensions | Purpose |
|------------|------------|---------|
| `lidar_chunks` | 4096 | Document chunks for search |
| `product_evidence` | 4096 | Product-specific evidence |
| `entity_names` | 4096 | Entity resolution |
| `claim_elements` | 4096 | Patent claim matching |

## Configuration

### Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `DATABASE_URL` | PostgreSQL connection string | Yes |
| `QDRANT_HOST` | Qdrant hostname | Yes |
| `REDIS_URL` | Redis connection string | Yes |
| `OPENROUTER_API_KEY` | OpenRouter API key | Yes* |
| `EPO_CONSUMER_KEY` | EPO OPS API key | Yes |
| `EPO_CONSUMER_SECRET` | EPO OPS API secret | Yes |
| `LLM_PROVIDER` | 'openrouter' or 'ollama' | Yes |

*Required if using OpenRouter. Use Ollama for local deployment.

## Example Output

### Research Results

```json
{
  "patent_number": "US11199850B2",
  "products_count": 5,
  "products": [
    {"name": "Velodyne LIDAR", "manufacturer": "Velodyne"},
    {"name": "Waymo LIDAR", "manufacturer": "Waymo"},
    {"name": "Ouster LIDAR", "manufacturer": "Ouster"},
    {"name": "Innoviz LIDAR", "manufacturer": "Innoviz"},
    {"name": "Quanergy LIDAR", "manufacturer": "Quanergy"}
  ],
  "algorithms": 8,
  "gaps": []
}
```

### EoU Summary

| Product | Manufacturer | Match Level | Score |
|---------|--------------|-------------|-------|
| Velodyne LIDAR | Velodyne | MEDIUM | 0.60 |
| Innoviz LIDAR | Innoviz | MEDIUM | 0.60 |
| Ouster LIDAR | Ouster | LOW | 0.30 |
| Quanergy LIDAR | Quanergy | LOW | 0.25 |
| Waymo LIDAR | Waymo | LOW | 0.20 |

## Development

### Install Dev Dependencies

```bash
pip install -e ".[dev]"
```

### Run Tests

```bash
pytest
```

### Code Formatting

```bash
black src/
ruff check src/
```

## Documentation

- [Workflow Documentation](docs/WORKFLOW.md) - Detailed system workflows
- [API Docs](http://localhost:8000/docs) - Interactive Swagger documentation

## License

Proprietary - Internal Use Only
