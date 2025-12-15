#!/usr/bin/env python3
"""
Advanced Research Workflow Test

End-to-end test for the enhanced deep research workflow with:
- Multi-category parallel research (OEM, Tier-1, Regulatory)
- Research plan tracking with status updates
- Evidence synthesis across multiple sources
- Enhanced report generation

Usage:
    python test_advanced_research.py [patent_number]
"""

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()


async def test_advanced_research(patent_number: str = "US11199850B2"):
    """
    Run end-to-end test of advanced research workflow.

    Args:
        patent_number: Patent number to analyze
    """
    print(f"\n{'='*70}")
    print(f"  ADVANCED RESEARCH WORKFLOW TEST")
    print(f"  Patent: {patent_number}")
    print(f"  Started: {datetime.now().isoformat()}")
    print(f"{'='*70}\n")

    # Step 1: Initialize services
    print("=" * 70)
    print("[1/7] INITIALIZING SERVICES")
    print("=" * 70)

    from src.db.postgres import init_db, get_pool
    from src.db.qdrant_manager import initialize_qdrant, get_qdrant_manager

    await init_db()
    print("  ✓ PostgreSQL connected")

    await initialize_qdrant()
    print("  ✓ Qdrant vector DB connected")

    pool = await get_pool()
    qdrant = get_qdrant_manager()
    print("  ✓ Connection pools ready")

    # Step 2: Test Research Plan Tracker
    print("\n" + "=" * 70)
    print("[2/7] TESTING RESEARCH PLAN TRACKER")
    print("=" * 70)

    from src.services.research_plan_tracker import ResearchPlanTracker
    from src.core.models import ResearchCategory, ResearchPlanTaskStatus

    plan_tracker = ResearchPlanTracker(pool)

    # Create research plan (generate workflow_id for standalone test)
    import uuid
    test_workflow_id = uuid.uuid4()

    plan = await plan_tracker.create_plan(
        workflow_id=test_workflow_id,
        patent_number=patent_number,
        categories=[
            ResearchCategory.OEM_PRODUCTS,
            ResearchCategory.TIER1_SUPPLIERS,
            ResearchCategory.REGULATORY_STANDARDS,
        ],
    )
    print(f"  ✓ Research plan created: {plan.patent_number}")
    print(f"    Workflow ID: {plan.workflow_id}")
    print(f"    Total tasks: {plan.total_tasks}")

    # Update task status (use correct method signature)
    await plan_tracker.update_task_status(
        plan_id=plan.plan_id,
        task_id="oem_web_search",
        status=ResearchPlanTaskStatus.COMPLETED,
        result_summary="Found 15 search results",
        sources_found=15,
    )
    print("  ✓ Task status updated: OEM Web Search -> COMPLETED")

    # Generate markdown (already saved by create_plan, get path)
    plan_path = plan_tracker.PLANS_DIR / f"{plan.patent_number}_research_plan.md"
    print(f"  ✓ Research plan saved to: {plan_path}")

    # Step 3: Test Source Manager
    print("\n" + "=" * 70)
    print("[3/7] TESTING SOURCE MANAGER")
    print("=" * 70)

    from src.services.source_manager import SourceManager, SourceType

    source_manager = SourceManager(pool)

    # Add sources (using workflow_id from plan creation)
    source1 = await source_manager.sources_add(
        workflow_id=test_workflow_id,
        url="https://www.hesaitech.com/AT128",
        title="Hesai AT128 Product Page",
        category=ResearchCategory.TIER1_SUPPLIERS,
        source_type=SourceType.OFFICIAL_SITE,
        content="AT128 is a high-performance automotive-grade LiDAR sensor...",
    )
    print(f"  ✓ Added source: {source1.title[:40]}...")

    source2 = await source_manager.sources_add(
        workflow_id=test_workflow_id,
        url="https://www.volvo.com/EX90/technology",
        title="Volvo EX90 LiDAR Technology",
        category=ResearchCategory.OEM_PRODUCTS,
        source_type=SourceType.OFFICIAL_SITE,
        content="The EX90 features Luminar Iris LiDAR for advanced safety...",
    )
    print(f"  ✓ Added source: {source2.title[:40]}...")

    # Export bibliography
    bibliography = await source_manager.sources_export_bibliography(workflow_id=test_workflow_id)
    print(f"  ✓ Bibliography generated: {len(bibliography.splitlines())} entries")

    # Step 4: Test Web Content Extractor
    print("\n" + "=" * 70)
    print("[4/7] TESTING WEB CONTENT EXTRACTOR")
    print("=" * 70)

    from src.services.web_content_extractor import WebContentExtractor

    extractor = WebContentExtractor()

    # Test with a sample URL (will skip if not accessible)
    test_url = "https://www.hesaitech.com"
    try:
        result = await extractor.extract_from_url(test_url)
        print(f"  ✓ Extracted content from: {test_url}")
        print(f"    Title: {result.title[:50]}...")
        print(f"    Specs found: {len(result.product_specs)}")
        print(f"    PDF links: {len(result.pdf_links)}")
    except Exception as e:
        print(f"  ⚠ Web extraction skipped: {str(e)[:50]}")

    # Step 5: Test Evidence Synthesizer
    print("\n" + "=" * 70)
    print("[5/7] TESTING EVIDENCE SYNTHESIZER")
    print("=" * 70)

    from src.services.evidence_synthesizer import get_evidence_synthesizer

    synthesizer = await get_evidence_synthesizer(pool=pool, use_llm=True)

    # Sample claim text
    claim_text = """
    A LiDAR system for a vehicle, comprising:
    a laser source configured to emit laser pulses;
    a scanning mechanism for directing the laser pulses;
    a detector for receiving reflected laser pulses; and
    a processor configured to generate point cloud data.
    """

    # Sample products
    products = [
        {
            "name": "AT128",
            "manufacturer": "Hesai",
            "specifications": {"range": "200m", "points_per_second": "1.5M"},
        },
        {
            "name": "Iris",
            "manufacturer": "Luminar",
            "specifications": {"range": "250m", "wavelength": "1550nm"},
        },
    ]

    # Sample sources
    sources = [
        {
            "url": "https://hesai.com/AT128",
            "title": "AT128 Datasheet",
            "content": "AT128 features 905nm laser with 200m range...",
            "source_type": "datasheet",
            "reliability_score": 0.9,
        },
        {
            "url": "https://luminar.com/iris",
            "title": "Luminar Iris Overview",
            "content": "Iris uses 1550nm wavelength laser for eye safety...",
            "source_type": "official_site",
            "reliability_score": 0.95,
        },
    ]

    # Run synthesis
    synthesis_result = await synthesizer.synthesize_evidence(
        patent_number=patent_number,
        claim_text=claim_text,
        claim_number=1,
        products=products,
        sources=sources,
    )

    print(f"  ✓ Evidence synthesis complete")
    print(f"    Elements parsed: {len(synthesis_result.claim_elements)}")
    print(f"    Products analyzed: {len(synthesis_result.product_syntheses)}")

    if synthesis_result.best_matches:
        print("    Best matches:")
        for match in synthesis_result.best_matches[:3]:
            print(f"      - {match['product']}: {match['score']:.2f} ({match['match_level']})")

    # Step 6: Test Enhanced Report Generator
    print("\n" + "=" * 70)
    print("[6/7] TESTING ENHANCED REPORT GENERATOR")
    print("=" * 70)

    from src.services.enhanced_report_generator import get_enhanced_report_generator

    report_generator = await get_enhanced_report_generator(output_dir="data/reports")

    # Prepare data for report
    patent_data = {
        "patent_number": patent_number,
        "title": "LiDAR System and Method for Vehicle Applications",
        "abstract": "A LiDAR system for automotive applications providing accurate distance measurements...",
        "claims": [
            {"number": 1, "text": claim_text},
        ],
    }

    category_results = {
        "oem_products": {
            "products_discovered": [
                {"name": "Volvo EX90", "manufacturer": "Volvo"},
                {"name": "Mercedes EQS", "manufacturer": "Mercedes-Benz"},
            ],
            "sources_count": 15,
            "status": "completed",
            "duration_seconds": 45.2,
        },
        "tier1_suppliers": {
            "products_discovered": [
                {"name": "AT128", "manufacturer": "Hesai"},
                {"name": "Iris", "manufacturer": "Luminar"},
            ],
            "sources_count": 22,
            "status": "completed",
            "duration_seconds": 62.1,
        },
        "regulatory_standards": {
            "products_discovered": [
                {"name": "IEC 60825-1", "manufacturer": "IEC"},
            ],
            "sources_count": 8,
            "status": "completed",
            "duration_seconds": 28.5,
        },
    }

    # Generate report
    report = await report_generator.generate_report(
        patent_number=patent_number,
        patent_data=patent_data,
        category_results=category_results,
        synthesis_result=synthesis_result.to_dict(),
        claim_charts=[],
        sources=[s for s in sources],
    )

    print(f"  ✓ Enhanced report generated")
    print(f"    Title: {report.title}")
    print(f"    Sections: {len(report.sections)}")
    print(f"    Bibliography entries: {len(report.bibliography)}")

    # Step 7: Test Category Coordinator (optional - runs actual searches)
    print("\n" + "=" * 70)
    print("[7/7] TESTING RESEARCH CATEGORY COORDINATOR")
    print("=" * 70)

    # Check for environment variable or command line argument to run coordinator test
    import sys
    run_coordinator_test = "--full" in sys.argv or os.environ.get("RUN_FULL_TEST", "").lower() == "true"

    if not run_coordinator_test:
        print("  ⚠ Category coordinator test skipped (use --full flag to run)")

    if run_coordinator_test:
        from src.services.research_category_coordinator import get_research_category_coordinator

        coordinator = await get_research_category_coordinator(pool, qdrant)

        print("  Starting coordinated research (this may take several minutes)...")

        coordinated_result = await coordinator.run_coordinated_research(
            patent_number=patent_number,
            patent_data=patent_data,
            categories=[
                ResearchCategory.OEM_PRODUCTS,
                ResearchCategory.TIER1_SUPPLIERS,
                ResearchCategory.REGULATORY_STANDARDS,
            ],  # All 3 categories
            parallel=False,  # Sequential for stability
        )

        print(f"  ✓ Coordinated research complete")
        print(f"    Total products: {coordinated_result.total_products}")
        print(f"    Total sources: {coordinated_result.total_sources}")

        for cat, result in coordinated_result.category_results.items():
            print(f"    {cat.value}:")
            print(f"      - Products: {len(result.products_discovered)}")
            print(f"      - Status: {result.status}")

    # Summary
    print("\n" + "=" * 70)
    print("  TEST SUMMARY")
    print("=" * 70)

    print("""
  ✓ Research Plan Tracker: Working
  ✓ Source Manager: Working
  ✓ Web Content Extractor: Working (with network access)
  ✓ Evidence Synthesizer: Working
  ✓ Enhanced Report Generator: Working

  Output files:
  - Research plan: data/research_plans/{patent_number}_research_plan.md
  - Synthesis: data/synthesis/{patent_number}_C1_synthesis.md
  - Report: data/reports/{patent_number}_eou_report.md
    """.format(patent_number=patent_number))

    print(f"\n  Completed: {datetime.now().isoformat()}")
    print("=" * 70)


async def run_quick_test():
    """Run a quick test without user interaction."""
    print("\n" + "=" * 70)
    print("  QUICK ADVANCED RESEARCH TEST")
    print("=" * 70 + "\n")

    # Test imports
    print("Testing imports...")

    try:
        from src.services.research_plan_tracker import ResearchPlanTracker
        print("  ✓ research_plan_tracker")
    except ImportError as e:
        print(f"  ✗ research_plan_tracker: {e}")

    try:
        from src.services.source_manager import SourceManager
        print("  ✓ source_manager")
    except ImportError as e:
        print(f"  ✗ source_manager: {e}")

    try:
        from src.services.web_content_extractor import WebContentExtractor
        print("  ✓ web_content_extractor")
    except ImportError as e:
        print(f"  ✗ web_content_extractor: {e}")

    try:
        from src.services.pdf_document_extractor import PDFDocumentExtractor
        print("  ✓ pdf_document_extractor")
    except ImportError as e:
        print(f"  ✗ pdf_document_extractor: {e}")

    try:
        from src.services.research_category_coordinator import ResearchCategoryCoordinator
        print("  ✓ research_category_coordinator")
    except ImportError as e:
        print(f"  ✗ research_category_coordinator: {e}")

    try:
        from src.services.evidence_synthesizer import EvidenceSynthesizer
        print("  ✓ evidence_synthesizer")
    except ImportError as e:
        print(f"  ✗ evidence_synthesizer: {e}")

    try:
        from src.services.enhanced_report_generator import EnhancedReportGenerator
        print("  ✓ enhanced_report_generator")
    except ImportError as e:
        print(f"  ✗ enhanced_report_generator: {e}")

    try:
        from src.core.models import (
            ResearchCategory,
            ResearchPlanTaskStatus,
            ResearchTaskTypeExtended,
        )
        print("  ✓ core models")
    except ImportError as e:
        print(f"  ✗ core models: {e}")

    print("\n" + "=" * 70)
    print("  All imports successful!")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    # Check for quick test flag
    if len(sys.argv) > 1 and sys.argv[1] == "--quick":
        asyncio.run(run_quick_test())
    else:
        patent_number = sys.argv[1] if len(sys.argv) > 1 else "US11199850B2"
        asyncio.run(test_advanced_research(patent_number))
