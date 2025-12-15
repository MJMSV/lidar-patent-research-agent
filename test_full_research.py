#!/usr/bin/env python3
"""
Full Deep Research Test

Runs the complete research loop with all iterations to demonstrate
full system capabilities:
- Multi-source patent download (EPO, USPTO, Google Patents)
- Iterative research (up to 5 iterations)
- Product discovery with LLM analysis
- Coverage evaluation
- Gap identification and filling
"""

import asyncio
import time
import json
from datetime import datetime

from dotenv import load_dotenv
load_dotenv()


async def run_full_research(patent_number: str = "US11199850B2"):
    """Run complete deep research workflow."""

    print(f"\n{'#'*70}")
    print(f"  FULL DEEP RESEARCH - ALL CAPABILITIES")
    print(f"  Patent: {patent_number}")
    print(f"  Started: {datetime.now().isoformat()}")
    print(f"{'#'*70}\n")

    start_time = time.time()

    # Step 1: Initialize all services
    print("=" * 70)
    print("[1/4] INITIALIZING SERVICES")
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

    # Step 2: Create Deep Research Supervisor
    print("\n" + "=" * 70)
    print("[2/4] CREATING RESEARCH SUPERVISOR")
    print("=" * 70)

    from src.services.deep_research_supervisor import get_deep_research_supervisor

    supervisor = await get_deep_research_supervisor(pool, qdrant.client)
    print("  ✓ Deep Research Supervisor initialized")
    print(f"  • Max iterations: {supervisor.MAX_ITERATIONS}")
    print(f"  • Min products required: {supervisor.MIN_PRODUCTS}")
    print(f"  • Min companies required: {supervisor.MIN_COMPANIES}")

    # Step 3: Run Full Research
    print("\n" + "=" * 70)
    print("[3/4] STARTING FULL RESEARCH LOOP")
    print("=" * 70)
    print(f"\nThis will run up to {supervisor.MAX_ITERATIONS} iterations:")
    print("  1. Download & parse patent (EPO + USPTO + Google)")
    print("  2. Extract algorithms and keywords")
    print("  3. Spawn parallel research sub-agents")
    print("  4. Discover products via web search")
    print("  5. Evaluate coverage")
    print("  6. Identify gaps and repeat if needed")
    print("\n" + "-" * 70)

    research_start = time.time()

    try:
        # This runs the complete research loop
        workflow = await supervisor.start_research(patent_number)

        research_time = time.time() - research_start

        print("\n" + "-" * 70)
        print(f"  ✓ Research complete in {research_time:.1f}s")

    except Exception as e:
        print(f"\n  ✗ Research failed: {e}")
        import traceback
        traceback.print_exc()
        return None

    # Step 4: Retrieve and Display Results
    print("\n" + "=" * 70)
    print("[4/4] RESEARCH RESULTS")
    print("=" * 70)

    # Get workflow details
    from src.services.patent_analysis_workflow import get_patent_workflow_service
    workflow_service = await get_patent_workflow_service(pool)

    final_workflow = await workflow_service.get(workflow.id)
    notes = final_workflow.notes

    print(f"\n  Workflow ID: {workflow.id}")
    print(f"  State: {final_workflow.state.value}")

    # Patent Summary
    print("\n  --- PATENT DATA ---")
    if notes and notes.patent_summary:
        summary_lines = notes.patent_summary.split('\n')[:10]
        for line in summary_lines:
            if line.strip():
                print(f"  {line[:80]}")

    # Algorithm Findings
    print("\n  --- ALGORITHMS DETECTED ---")
    if notes and notes.algorithm_findings:
        for i, algo in enumerate(notes.algorithm_findings[:5], 1):
            if isinstance(algo, dict):
                print(f"  {i}. {algo.get('name', 'Unknown')[:60]}")
            else:
                print(f"  {i}. {str(algo)[:60]}")

    # Products Discovered
    print("\n  --- PRODUCTS DISCOVERED ---")
    products = []
    if notes and notes.products_discovered:
        products = notes.products_discovered
        for i, prod in enumerate(products[:10], 1):
            if isinstance(prod, dict):
                name = prod.get('name', 'Unknown')
                mfr = prod.get('manufacturer', 'Unknown')
                rel = prod.get('relevance', 0)
                print(f"  {i}. {name} ({mfr}) - relevance: {rel:.2f}")
            else:
                print(f"  {i}. {prod}")

    if not products:
        print("  No products found yet")

    # Gaps Identified
    print("\n  --- RESEARCH GAPS ---")
    if notes and notes.gaps_identified:
        for i, gap in enumerate(notes.gaps_identified[:5], 1):
            if isinstance(gap, dict):
                print(f"  {i}. {gap.get('gap', str(gap))[:60]}")
            else:
                print(f"  {i}. {str(gap)[:60]}")

    # Final Summary
    total_time = time.time() - start_time

    print("\n" + "=" * 70)
    print("  SUMMARY")
    print("=" * 70)
    print(f"  Total time: {total_time:.1f}s")
    print(f"  Research time: {research_time:.1f}s")
    print(f"  Products found: {len(products)}")
    print(f"  Workflow state: {final_workflow.state.value}")

    # Save detailed results
    results = {
        "patent_number": patent_number,
        "workflow_id": str(workflow.id),
        "timestamp": datetime.now().isoformat(),
        "total_time": total_time,
        "research_time": research_time,
        "state": final_workflow.state.value,
        "products_count": len(products),
        "products": products[:20] if products else [],
        "algorithms": notes.algorithm_findings[:10] if notes and notes.algorithm_findings else [],
        "gaps": notes.gaps_identified[:10] if notes and notes.gaps_identified else [],
    }

    with open("full_research_results.json", "w") as f:
        json.dump(results, f, indent=2, default=str)

    print(f"\n  ✓ Results saved to full_research_results.json")

    return results


if __name__ == "__main__":
    asyncio.run(run_full_research("US11199850B2"))
