# LIDAR Patent Research Agent - Workflow Documentation

## System Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           SYSTEM ARCHITECTURE                                │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│   ┌──────────────────────────────────────────────────────────────────────┐  │
│   │                         ENTRY POINTS                                  │  │
│   │  ┌─────────┐  ┌─────────┐  ┌───────────────┐  ┌─────────────────┐   │  │
│   │  │   CLI   │  │   API   │  │  Test Scripts │  │  Docker Compose │   │  │
│   │  │ cli.py  │  │ FastAPI │  │  pytest       │  │  (Services)     │   │  │
│   │  └────┬────┘  └────┬────┘  └───────┬───────┘  └────────┬────────┘   │  │
│   │       └─────────────┴──────────────┴───────────────────┘            │  │
│   └────────────────────────────────┬─────────────────────────────────────┘  │
│                                    │                                         │
│                        ┌───────────▼────────────┐                           │
│                        │ DeepResearchSupervisor │                           │
│                        │    (Orchestrator)      │                           │
│                        └───────────┬────────────┘                           │
│                                    │                                         │
│    ┌───────────────────────────────┼───────────────────────────────┐        │
│    │                               │                               │        │
│    ▼                               ▼                               ▼        │
│ ┌──────────┐              ┌─────────────────┐             ┌─────────────┐   │
│ │ PHASE 1  │              │    PHASE 2      │             │   PHASE 3   │   │
│ │ Research │              │  Claim Chart    │             │   Report    │   │
│ │ (30 iter)│              │   Generation    │             │  Generator  │   │
│ └────┬─────┘              └────────┬────────┘             └──────┬──────┘   │
│      │                             │                             │          │
│      ▼                             ▼                             ▼          │
│ ┌──────────────────────────────────────────────────────────────────────┐   │
│ │                         SERVICES LAYER                                │   │
│ │                                                                       │   │
│ │ ┌────────────────┐  ┌─────────────────┐  ┌──────────────────────┐   │   │
│ │ │ LLM Client     │  │ Search Service  │  │ Reference Tracker    │   │   │
│ │ │ (OpenRouter)   │  │ (DuckDuckGo)    │  │ (Citations)          │   │   │
│ │ └────────────────┘  └─────────────────┘  └──────────────────────┘   │   │
│ │                                                                       │   │
│ │ ┌────────────────┐  ┌─────────────────┐  ┌──────────────────────┐   │   │
│ │ │ Patent         │  │ Embedding       │  │ Context Manager      │   │   │
│ │ │ Downloader     │  │ Service         │  │ (Token-aware)        │   │   │
│ │ └────────────────┘  └─────────────────┘  └──────────────────────┘   │   │
│ │                                                                       │   │
│ │ ┌────────────────┐  ┌─────────────────┐  ┌──────────────────────┐   │   │
│ │ │ Document       │  │ Workflow        │  │ Artifact Storage     │   │   │
│ │ │ Processor      │  │ Tracker         │  │ (Large Results)      │   │   │
│ │ └────────────────┘  └─────────────────┘  └──────────────────────┘   │   │
│ └───────────────────────────────────────────────────────────────────────┘   │
│                                    │                                         │
│    ┌───────────────────────────────┼───────────────────────────────┐        │
│    │                               │                               │        │
│    ▼                               ▼                               ▼        │
│ ┌──────────┐              ┌─────────────────┐             ┌─────────────┐   │
│ │PostgreSQL│              │     Qdrant      │             │    Redis    │   │
│ │ :5432    │              │     :6333       │             │    :6379    │   │
│ └──────────┘              └─────────────────┘             └─────────────┘   │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Phase 1: Deep Research Loop

### Overview

The Deep Research Supervisor orchestrates up to 30 iterations of research to discover competing products for a given patent.

```
┌────────────────────────────────────────────────────────────────────────────┐
│                      PHASE 1: DEEP RESEARCH LOOP                            │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  INPUT: Patent Number (e.g., US11199850B2)                                 │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ STEP 1: PATENT DOWNLOAD (Multi-Source)                              │   │
│  │                                                                      │   │
│  │   ┌───────────┐    ┌───────────┐    ┌─────────────┐                │   │
│  │   │  EPO OPS  │    │  USPTO    │    │   Google    │                │   │
│  │   │   API     │    │  PatFT    │    │  Patents    │                │   │
│  │   │ (OAuth2)  │    │ PatentsV  │    │ (Scraping)  │                │   │
│  │   └─────┬─────┘    └─────┬─────┘    └──────┬──────┘                │   │
│  │         │                │                 │                        │   │
│  │         └────────────────┴─────────────────┘                        │   │
│  │                          │                                          │   │
│  │                          ▼                                          │   │
│  │                 ┌─────────────────┐                                 │   │
│  │                 │ Patent Data     │                                 │   │
│  │                 │ • Title         │                                 │   │
│  │                 │ • Abstract      │                                 │   │
│  │                 │ • 9 Claims      │                                 │   │
│  │                 │ • Description   │                                 │   │
│  │                 │ • 70K chars     │                                 │   │
│  │                 └─────────────────┘                                 │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ STEP 2: ALGORITHM EXTRACTION (LLM Analysis)                         │   │
│  │                                                                      │   │
│  │   Patent Text ──► DeepSeek v3.2 ──► Algorithm Findings              │   │
│  │                                                                      │   │
│  │   Output (8 algorithms):                                            │   │
│  │   • Method: calculating absolute position of vehicle                │   │
│  │   • Process: LIDAR scan data processing                             │   │
│  │   • Process: landmark extraction                                    │   │
│  │   • Computation: Kalman filter predict/update                       │   │
│  │   • Computation: position estimation with map                       │   │
│  │   ...                                                               │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ STEP 3: ITERATIVE RESEARCH (Up to 30 iterations)                    │   │
│  │                                                                      │   │
│  │   for iteration in 1..30:                                           │   │
│  │   ┌──────────────────────────────────────────────────────────────┐  │   │
│  │   │                    1. REFLECT (think_tool)                   │  │   │
│  │   │                                                               │  │   │
│  │   │  • What products have we found so far?                       │  │   │
│  │   │  • What gaps remain in coverage?                             │  │   │
│  │   │  • Should we continue or stop?                               │  │   │
│  │   │                                                               │  │   │
│  │   │  Decision: CONTINUE / SPAWN_AGENTS / SUFFICIENT              │  │   │
│  │   └────────────────────────────┬─────────────────────────────────┘  │   │
│  │                                │                                     │   │
│  │                                ▼                                     │   │
│  │   ┌──────────────────────────────────────────────────────────────┐  │   │
│  │   │               2. SPAWN PARALLEL SUB-AGENTS                   │  │   │
│  │   │                                                               │  │   │
│  │   │  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────┐         │  │   │
│  │   │  │ Agent 1 │  │ Agent 2 │  │ Agent 3 │  │ Agent 4 │         │  │   │
│  │   │  │ DB      │  │ Web     │  │ Doc     │  │ Product │         │  │   │
│  │   │  │ Search  │  │ Search  │  │ Crawl   │  │ Mining  │         │  │   │
│  │   │  └────┬────┘  └────┬────┘  └────┬────┘  └────┬────┘         │  │   │
│  │   │       │            │            │            │                │  │   │
│  │   │       │      DuckDuckGo         │            │                │  │   │
│  │   │       │    (2s min delay)       │            │                │  │   │
│  │   │       │    (exp backoff)        │            │                │  │   │
│  │   │       │                         │            │                │  │   │
│  │   │       └────────────┬────────────┴────────────┘                │  │   │
│  │   │                    │                                          │  │   │
│  │   │                    ▼                                          │  │   │
│  │   │          Compress Results (1-2k tokens each)                  │  │   │
│  │   │          Full results → Artifact Storage                      │  │   │
│  │   └──────────────────────────────────────────────────────────────┘  │   │
│  │                                │                                     │   │
│  │                                ▼                                     │   │
│  │   ┌──────────────────────────────────────────────────────────────┐  │   │
│  │   │               3. EVALUATE COVERAGE                           │  │   │
│  │   │                                                               │  │   │
│  │   │  Requirements:                                                │  │   │
│  │   │  • MIN_PRODUCTS = 5  ✓ (found: 5)                           │  │   │
│  │   │  • MIN_COMPANIES = 3 ✓ (found: 5)                           │  │   │
│  │   │                                                               │  │   │
│  │   │  If NOT met → Loop back to REFLECT                           │  │   │
│  │   │  If met     → Exit loop, proceed to Phase 2                  │  │   │
│  │   └──────────────────────────────────────────────────────────────┘  │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  OUTPUT:                                                                    │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ • Products: Velodyne, Waymo, Ouster, Innoviz, Quanergy             │   │
│  │ • Algorithms: 8 extracted methods                                   │   │
│  │ • Gaps: [] (empty - all coverage requirements met)                 │   │
│  │ • Workflow ID: UUID for tracking                                    │   │
│  │ • Time: ~73 seconds                                                 │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
└────────────────────────────────────────────────────────────────────────────┘
```

### Patent Download Sources

| Source | Priority | Patent Types | Features |
|--------|----------|--------------|----------|
| **EPO OPS** | 1 | EP, WO, US | OAuth2 auth, Biblio data, Claims, Description |
| **USPTO PatFT** | 2 | US | Full text, Patent images |
| **USPTO PatentsView** | 2 | US | Structured data, API |
| **Google Patents** | 3 | All | Fallback, CN/JP/KR translation |

### Sub-Agent Task Types

| Task Type | Description | Output |
|-----------|-------------|--------|
| `DB_SEARCH` | Search product database | Existing product matches |
| `WEB_SEARCH` | DuckDuckGo search | Web results with URLs |
| `DOCUMENT_EXTRACTION` | Process crawled docs | Extracted content |
| `PRODUCT_DISCOVERY` | Find product mentions | New product candidates |

---

## Phase 2: Evidence of Use (EoU) Chart Generation

### Overview

Maps patent claims to discovered products with evidence and citations.

```
┌────────────────────────────────────────────────────────────────────────────┐
│                    PHASE 2: EoU CHART GENERATION                            │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  INPUT: Patent Claims + Discovered Products                                │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ STEP 1: CLAIM PARSING                                               │   │
│  │                                                                      │   │
│  │  Claim 1 Text:                                                      │   │
│  │  "An estimation device comprising: a storage medium configured      │   │
│  │   to store a program and map information; and a CPU coupled to      │   │
│  │   the storage medium and configured to execute the program..."      │   │
│  │                                                                      │   │
│  │                        │                                             │   │
│  │                        ▼                                             │   │
│  │                                                                      │   │
│  │   ┌──────────────────────────────────────────────────────────────┐  │   │
│  │   │ PARSED ELEMENTS:                                             │  │   │
│  │   │                                                               │  │   │
│  │   │ E1: "estimation device comprising"                           │  │   │
│  │   │     Keywords: [estimation, device, LIDAR]                    │  │   │
│  │   │                                                               │  │   │
│  │   │ E2: "storage medium configured to store program and map"     │  │   │
│  │   │     Keywords: [storage, program, map, information]           │  │   │
│  │   │                                                               │  │   │
│  │   │ E3: "CPU coupled to storage medium"                          │  │   │
│  │   │     Keywords: [CPU, processing, execute]                     │  │   │
│  │   │                                                               │  │   │
│  │   │ E4: "acquire first information from LIDAR"                   │  │   │
│  │   │     Keywords: [LIDAR, scan, distance, angle]                 │  │   │
│  │   │                                                               │  │   │
│  │   │ E5: "calculate estimated position using map"                 │  │   │
│  │   │     Keywords: [position, estimation, localization]           │  │   │
│  │   └──────────────────────────────────────────────────────────────┘  │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ STEP 2: EVIDENCE SEARCH (For Each Product × Element)               │   │
│  │                                                                      │   │
│  │   For each product (5 products):                                    │   │
│  │   For each element (5 elements):                                    │   │
│  │                                                                      │   │
│  │   ┌─────────────────────────────────────────────────────────────┐   │   │
│  │   │ LLM Prompt:                                                  │   │   │
│  │   │                                                              │   │   │
│  │   │ "Analyze this patent claim element against the LIDAR        │   │   │
│  │   │  product and identify if/how the product implements it.     │   │   │
│  │   │                                                              │   │   │
│  │   │  CLAIM ELEMENT: {element_text}                              │   │   │
│  │   │  PRODUCT: {product_name} by {manufacturer}                  │   │   │
│  │   │                                                              │   │   │
│  │   │  Rate evidence strength: STRONG/MODERATE/WEAK/NONE"         │   │   │
│  │   └─────────────────────────────────────────────────────────────┘   │   │
│  │                                                                      │   │
│  │   Output per element:                                               │   │
│  │   • Evidence text (what the product does)                           │   │
│  │   • Strength rating (STRONG/MODERATE/WEAK/NONE)                     │   │
│  │   • Reasoning (why it matches/doesn't match)                        │   │
│  │   • Score (0.0 - 1.0)                                               │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ STEP 3: EVIDENCE SCORING                                            │   │
│  │                                                                      │   │
│  │   Evidence Types:          Evidence Strength:                       │   │
│  │   • EXPLICIT - Direct      • STRONG   (0.8-1.0) Official docs      │   │
│  │   • IMPLICIT - Inferred    • MODERATE (0.5-0.8) Secondary source   │   │
│  │   • INFERENCE - Logical    • WEAK     (0.2-0.5) Inference needed   │   │
│  │                            • NONE     (0.0-0.2) No evidence        │   │
│  │                                                                      │   │
│  │   Example Matrix (Velodyne LIDAR):                                  │   │
│  │   ┌─────────┬──────────┬───────┬───────────────┐                   │   │
│  │   │ Element │ Strength │ Score │ Type          │                   │   │
│  │   ├─────────┼──────────┼───────┼───────────────┤                   │   │
│  │   │ E1      │ MODERATE │ 0.65  │ EXPLICIT      │                   │   │
│  │   │ E2      │ MODERATE │ 0.60  │ IMPLICIT      │                   │   │
│  │   │ E3      │ MODERATE │ 0.55  │ EXPLICIT      │                   │   │
│  │   │ E4      │ STRONG   │ 0.85  │ EXPLICIT      │                   │   │
│  │   │ E5      │ WEAK     │ 0.35  │ INFERENCE     │                   │   │
│  │   └─────────┴──────────┴───────┴───────────────┘                   │   │
│  │                                                                      │   │
│  │   Overall Score = Average(0.65, 0.60, 0.55, 0.85, 0.35) = 0.60     │   │
│  │   Match Level: MEDIUM                                               │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  OUTPUT:                                                                    │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ EoU Analysis Summary:                                               │   │
│  │                                                                      │   │
│  │ | Product         | Manufacturer | Match  | Score |                │   │
│  │ |-----------------|--------------|--------|-------|                │   │
│  │ | Velodyne LIDAR  | Velodyne     | MEDIUM | 0.60  |                │   │
│  │ | Innoviz LIDAR   | Innoviz      | MEDIUM | 0.60  |                │   │
│  │ | Ouster LIDAR    | Ouster       | LOW    | 0.30  |                │   │
│  │ | Quanergy LIDAR  | Quanergy     | LOW    | 0.25  |                │   │
│  │ | Waymo LIDAR     | Waymo        | LOW    | 0.20  |                │   │
│  │                                                                      │   │
│  │ Files Generated:                                                    │   │
│  │ • data/claim_charts/US11199850B2_eou_report.md                     │   │
│  │ • data/claim_charts/US11199850B2_eou_data.json                     │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
└────────────────────────────────────────────────────────────────────────────┘
```

### Evidence Type Definitions

| Type | Definition | Example |
|------|------------|---------|
| **EXPLICIT** | Direct statement from official documentation | "Luminar Iris uses 1550nm fiber laser" |
| **IMPLICIT** | Inferred from context/specifications | Product integrates with HD maps (implies map storage) |
| **INFERENCE** | Logical inference with reasoning | LIDAR sensors require processing (implies CPU) |

### Match Level Classification

| Level | Score Range | Interpretation |
|-------|-------------|----------------|
| **HIGH** | 0.8 - 1.0 | Strong likelihood of infringement |
| **MEDIUM** | 0.5 - 0.8 | Partial implementation, further analysis needed |
| **LOW** | 0.2 - 0.5 | Weak match, likely different implementation |
| **NONE** | 0.0 - 0.2 | No evidence of implementation |

---

## Phase 3: Report Generation

### Report Structure

```
EoU Report Structure:
├── Executive Summary
│   └── Product rankings with match levels
├── Patent Information
│   ├── Patent number, title
│   ├── Filing date, publication date
│   └── Assignee, inventors
├── Claim Analysis
│   ├── Claim 1 (independent) - full text
│   ├── Normalized elements (E1, E2, E3...)
│   └── Key terms extracted
├── Product Evidence (per product)
│   ├── Product overview
│   ├── Element-by-element mapping
│   ├── Evidence strength ratings
│   └── Reasoning/rationale
├── Gap Analysis
│   └── Elements with weak/missing evidence
└── Bibliography
    └── Source citations
```

### Output Formats

| Format | File Extension | Use Case |
|--------|----------------|----------|
| **Markdown** | `.md` | Quick review, version control |
| **JSON** | `.json` | Programmatic access, API response |
| **DOCX** | `.docx` | Formal reports, legal review |

---

## Data Flow Diagram

```
┌────────────────────────────────────────────────────────────────────────────┐
│                           COMPLETE DATA FLOW                                │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  USER INPUT                                                                │
│  ┌─────────────┐                                                           │
│  │ Patent #    │                                                           │
│  │ US11199850B2│                                                           │
│  └──────┬──────┘                                                           │
│         │                                                                   │
│         ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                    PHASE 1: DEEP RESEARCH                            │   │
│  │                                                                       │   │
│  │  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐         │   │
│  │  │ Patent       │     │ Algorithm    │     │ Product      │         │   │
│  │  │ Download     │ ──► │ Extraction   │ ──► │ Discovery    │         │   │
│  │  │ (EPO/USPTO)  │     │ (LLM)        │     │ (Web Search) │         │   │
│  │  └──────────────┘     └──────────────┘     └──────────────┘         │   │
│  │         │                    │                    │                   │   │
│  │         ▼                    ▼                    ▼                   │   │
│  │  ┌──────────────────────────────────────────────────────────────┐   │   │
│  │  │                    PostgreSQL Storage                         │   │   │
│  │  │  • patents table       • patent_claims table                 │   │   │
│  │  │  • lidar_products      • patent_analysis_workflows           │   │   │
│  │  └──────────────────────────────────────────────────────────────┘   │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│         │                                                                   │
│         ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                   PHASE 2: EoU GENERATION                            │   │
│  │                                                                       │   │
│  │  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐         │   │
│  │  │ Claim        │     │ Evidence     │     │ Score        │         │   │
│  │  │ Parsing      │ ──► │ Mapping      │ ──► │ Calculation  │         │   │
│  │  │ (Elements)   │     │ (LLM)        │     │ (Aggregate)  │         │   │
│  │  └──────────────┘     └──────────────┘     └──────────────┘         │   │
│  │         │                    │                    │                   │   │
│  │         ▼                    ▼                    ▼                   │   │
│  │  ┌──────────────────────────────────────────────────────────────┐   │   │
│  │  │                    Storage                                    │   │   │
│  │  │  • claim_elements      • evidence_extractions                │   │   │
│  │  │  • claim_charts        • Qdrant vectors                      │   │   │
│  │  └──────────────────────────────────────────────────────────────┘   │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│         │                                                                   │
│         ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                   PHASE 3: REPORT GENERATION                         │   │
│  │                                                                       │   │
│  │  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐         │   │
│  │  │ Template     │     │ Content      │     │ File         │         │   │
│  │  │ Selection    │ ──► │ Assembly     │ ──► │ Export       │         │   │
│  │  │ (MD/DOCX)    │     │              │     │              │         │   │
│  │  └──────────────┘     └──────────────┘     └──────────────┘         │   │
│  │                                                   │                   │   │
│  │                                                   ▼                   │   │
│  │                                         ┌──────────────────┐         │   │
│  │                                         │ data/claim_charts│         │   │
│  │                                         │ • _eou_report.md │         │   │
│  │                                         │ • _eou_data.json │         │   │
│  │                                         └──────────────────┘         │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## Workflow State Machine

```
┌────────────────────────────────────────────────────────────────────────────┐
│                         WORKFLOW STATE MACHINE                              │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│                              ┌─────────┐                                   │
│                              │ CREATED │                                   │
│                              └────┬────┘                                   │
│                                   │ start_research()                       │
│                                   ▼                                        │
│   ┌─────────────────────────────────────────────────────────────────┐     │
│   │                        RESEARCHING                               │     │
│   │                                                                  │     │
│   │  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────┐  │     │
│   │  │ PATENT   │ ─► │ ANALYSIS │ ─► │ ALGORITHM│ ─► │ PRODUCT  │  │     │
│   │  │ DOWNLOAD │    │          │    │ EXTRACT  │    │ DISCOVERY│  │     │
│   │  └──────────┘    └──────────┘    └──────────┘    └──────────┘  │     │
│   │                                                        │        │     │
│   │                                                        ▼        │     │
│   │                                              ┌──────────────┐   │     │
│   │                                              │   COVERAGE   │   │     │
│   │              Iterate if not met ◄────────────│  EVALUATION  │   │     │
│   │                                              └──────┬───────┘   │     │
│   │                                                     │ met       │     │
│   └─────────────────────────────────────────────────────┼───────────┘     │
│                                                         │                  │
│                                                         ▼                  │
│                                                   ┌──────────┐             │
│                                                   │ MAPPING  │             │
│                                                   │ (Phase2) │             │
│                                                   └────┬─────┘             │
│                                                        │                   │
│                                                        ▼                   │
│                                                  ┌───────────┐             │
│                                                  │ REPORTING │             │
│                                                  │ (Phase3)  │             │
│                                                  └─────┬─────┘             │
│                                                        │                   │
│                                                        ▼                   │
│                                                  ┌──────────┐              │
│                                                  │ COMPLETE │              │
│                                                  └──────────┘              │
│                                                                            │
│   At any point:  ─────────────────────────►  ┌─────────┐                  │
│                                              │  ERROR  │                  │
│                                              └─────────┘                  │
│                                                                            │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## Key Design Patterns

### 1. Multi-Agent Supervisor Pattern

```
┌─────────────────────────────────────────────────────────────────┐
│                  MULTI-AGENT SUPERVISOR                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │               SUPERVISOR (DeepResearchSupervisor)       │    │
│  │                                                          │    │
│  │  • Makes strategic decisions                            │    │
│  │  • Spawns/manages sub-agents                            │    │
│  │  • Evaluates coverage                                   │    │
│  │  • Decides when to stop                                 │    │
│  └─────────────────────────────────────────────────────────┘    │
│                          │                                       │
│          ┌───────────────┼───────────────┐                      │
│          │               │               │                      │
│          ▼               ▼               ▼                      │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐               │
│  │  SUB-AGENT  │ │  SUB-AGENT  │ │  SUB-AGENT  │               │
│  │  (Worker)   │ │  (Worker)   │ │  (Worker)   │               │
│  │             │ │             │ │             │               │
│  │ Focused task│ │ Focused task│ │ Focused task│               │
│  │ Returns 1-2k│ │ Returns 1-2k│ │ Returns 1-2k│               │
│  │ token result│ │ token result│ │ token result│               │
│  └─────────────┘ └─────────────┘ └─────────────┘               │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### 2. think_tool Pattern (Self-Assessment)

```python
# Reflection decision types
class ReflectionDecision(Enum):
    CONTINUE = "continue"       # Keep researching
    SPAWN_AGENTS = "spawn"      # Launch parallel workers
    GATHER_MORE = "gather"      # Need more data
    SUFFICIENT = "sufficient"   # Coverage met
    RETRY = "retry"            # Retry failed operation
    ESCALATE = "escalate"      # Need human input
    COMPLETE = "complete"       # Finish workflow
```

### 3. Rate Limiting with Exponential Backoff

```python
# DuckDuckGo Search Rate Limiting
MIN_DELAY = 2.0 seconds  # Minimum between searches
MAX_DELAY = 5.0 seconds  # Maximum backoff delay
RESET_AFTER = 60 seconds # Reset error count after success

# Backoff formula
delay = min(2 ** consecutive_errors, MAX_DELAY)
```

### 4. Token-Aware Context Management

```python
# Context categories
class NoteCategory(Enum):
    INTENT = "intent"           # Preserved (user goals)
    EXECUTION = "execution"     # Summarizable (tool results)
    FINDING = "finding"         # Research findings
    ALGORITHM = "algorithm"     # Algorithm analysis
    PRODUCT = "product"         # Product discoveries
    GAP = "gap"                 # Identified gaps
    SUMMARY = "summary"         # Auto-generated summaries
```

---

## Configuration Reference

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `postgresql+asyncpg://...` | PostgreSQL connection |
| `QDRANT_HOST` | `localhost` | Qdrant hostname |
| `QDRANT_PORT` | `6333` | Qdrant port |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection |
| `LLM_PROVIDER` | `openrouter` | LLM provider selection |
| `OPENROUTER_API_KEY` | - | OpenRouter API key |
| `OPENROUTER_SUPERVISOR_MODEL` | `deepseek/deepseek-v3.2` | Supervisor model |
| `OPENROUTER_WORKER_MODEL` | `deepseek/deepseek-v3.2` | Worker model |
| `OPENROUTER_EMBEDDING_MODEL` | `qwen/qwen3-embedding-8b` | Embedding model |
| `EPO_CONSUMER_KEY` | - | EPO OPS API key |
| `EPO_CONSUMER_SECRET` | - | EPO OPS API secret |

### Research Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| `MAX_ITERATIONS` | 30 | Maximum research iterations |
| `MIN_PRODUCTS` | 5 | Minimum products to discover |
| `MIN_COMPANIES` | 3 | Minimum companies to discover |
| `EMBEDDING_DIM` | 4096 | Vector embedding dimensions |

---

## Test Scripts

| Script | Purpose | Command |
|--------|---------|---------|
| `test_full_workflow.py` | Single workflow test | `python test_full_workflow.py` |
| `test_full_research.py` | Full 30-iteration research | `python test_full_research.py` |
| `test_eou_generation.py` | EoU chart generation | `python test_eou_generation.py` |

---

## Troubleshooting

### Common Issues

| Issue | Cause | Solution |
|-------|-------|----------|
| "Broken pipe" error | DuckDuckGo rate limiting | Wait 60s, rate limiter will reset |
| No products found | Search queries too narrow | Increase MAX_ITERATIONS |
| LLM timeout | Large context or slow model | Use smaller model or increase timeout |
| EPO auth failed | Invalid credentials | Check EPO_CONSUMER_KEY/SECRET |

### Health Checks

```bash
# Check all services
docker-compose ps

# Check API health
curl http://localhost:8000/health/detailed

# Check database connection
docker exec -it lidar-postgres psql -U lidar -d lidar_research -c "SELECT 1"

# Check Qdrant
curl http://localhost:6333/collections
```
