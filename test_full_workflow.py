#!/usr/bin/env python3
"""
Full Patent Analysis Workflow Test with Performance Monitoring

Runs complete workflow and captures timing metrics at each step.
"""

import asyncio
import time
import json
from datetime import datetime
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

# Performance tracking
@dataclass
class StepMetrics:
    step_name: str
    start_time: float = 0.0
    end_time: float = 0.0
    duration: float = 0.0
    success: bool = True
    details: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)

class PerformanceMonitor:
    def __init__(self):
        self.steps: list[StepMetrics] = []
        self.current_step: Optional[StepMetrics] = None
        self.total_start: float = 0.0

    def start_step(self, name: str):
        self.current_step = StepMetrics(step_name=name, start_time=time.time())
        print(f"\n{'='*60}")
        print(f"[STEP] {name}")
        print(f"{'='*60}")

    def end_step(self, success: bool = True, details: dict = None, notes: list = None):
        if self.current_step:
            self.current_step.end_time = time.time()
            self.current_step.duration = self.current_step.end_time - self.current_step.start_time
            self.current_step.success = success
            if details:
                self.current_step.details = details
            if notes:
                self.current_step.notes = notes

            status = "✓" if success else "✗"
            print(f"\n{status} Completed in {self.current_step.duration:.2f}s")
            if details:
                for k, v in details.items():
                    print(f"  - {k}: {v}")

            self.steps.append(self.current_step)
            self.current_step = None

    def print_summary(self):
        total_time = sum(s.duration for s in self.steps)
        print(f"\n{'='*60}")
        print("PERFORMANCE SUMMARY")
        print(f"{'='*60}")
        print(f"Total time: {total_time:.2f}s")
        print(f"\nStep breakdown:")
        for step in self.steps:
            status = "✓" if step.success else "✗"
            pct = (step.duration / total_time * 100) if total_time > 0 else 0
            print(f"  {status} {step.step_name}: {step.duration:.2f}s ({pct:.1f}%)")
            if step.notes:
                for note in step.notes:
                    print(f"      ⚠ {note}")

        # Identify bottlenecks
        print(f"\n{'='*60}")
        print("BOTTLENECK ANALYSIS")
        print(f"{'='*60}")
        sorted_steps = sorted(self.steps, key=lambda s: s.duration, reverse=True)
        for i, step in enumerate(sorted_steps[:3]):
            print(f"  {i+1}. {step.step_name}: {step.duration:.2f}s")

        # Revision notes
        print(f"\n{'='*60}")
        print("REVISION NOTES")
        print(f"{'='*60}")
        all_notes = []
        for step in self.steps:
            if step.notes:
                all_notes.extend([(step.step_name, n) for n in step.notes])
        if all_notes:
            for step_name, note in all_notes:
                print(f"  [{step_name}] {note}")
        else:
            print("  No revision notes recorded.")

        return {
            "total_time": total_time,
            "steps": [
                {
                    "name": s.step_name,
                    "duration": s.duration,
                    "success": s.success,
                    "details": s.details,
                    "notes": s.notes,
                }
                for s in self.steps
            ],
        }


async def run_full_test(patent_number: str = "US11199850B2"):
    """Run full workflow with performance monitoring."""

    monitor = PerformanceMonitor()
    results = {}

    print(f"\n{'#'*60}")
    print(f"FULL PATENT ANALYSIS TEST")
    print(f"Patent: {patent_number}")
    print(f"Started: {datetime.now().isoformat()}")
    print(f"{'#'*60}")

    # =========================================================================
    # Step 1: Initialize services
    # =========================================================================
    monitor.start_step("1. Initialize Services")
    notes = []

    try:
        from src.db.postgres import init_db, get_pool
        from src.db.qdrant_manager import initialize_qdrant, get_qdrant_manager

        await init_db()
        await initialize_qdrant()

        pool = await get_pool()
        qdrant = get_qdrant_manager()

        monitor.end_step(True, {"pool": "connected", "qdrant": "connected"})
    except Exception as e:
        notes.append(f"Service init failed: {str(e)}")
        monitor.end_step(False, notes=notes)
        return

    # =========================================================================
    # Step 2: Create workflow
    # =========================================================================
    monitor.start_step("2. Create Workflow")

    try:
        from src.services.deep_research_supervisor import get_deep_research_supervisor

        supervisor = await get_deep_research_supervisor(pool, qdrant.client)

        # Create workflow (but don't run full research yet)
        from src.services.patent_analysis_workflow import get_patent_workflow_service
        workflow_service = await get_patent_workflow_service(pool)

        workflow = await workflow_service.create(patent_number)
        results["workflow_id"] = str(workflow.id)

        monitor.end_step(True, {"workflow_id": str(workflow.id)})
    except Exception as e:
        notes.append(f"Workflow creation failed: {str(e)}")
        monitor.end_step(False, notes=notes)
        return

    # =========================================================================
    # Step 3: Download and parse patent
    # =========================================================================
    monitor.start_step("3. Download Patent")
    notes = []

    try:
        patent_data = await supervisor._download_patent(patent_number)

        title_len = len(patent_data.get("title", ""))
        abstract_len = len(patent_data.get("abstract", ""))
        claims_count = len(patent_data.get("claims", []))
        full_text_len = len(patent_data.get("full_text", ""))

        if title_len == 0:
            notes.append("REVISION: Patent title is empty - check HTML parsing")
        if abstract_len == 0:
            notes.append("REVISION: Abstract is empty - improve extraction")
        if claims_count == 0:
            notes.append("REVISION: No claims extracted - critical for EoU")
        if full_text_len < 1000:
            notes.append("REVISION: Full text too short - check source fetching")

        monitor.end_step(True, {
            "title_length": title_len,
            "abstract_length": abstract_len,
            "claims_count": claims_count,
            "full_text_length": full_text_len,
        }, notes)

        results["patent_data"] = {
            "title": patent_data.get("title", "")[:100],
            "claims_count": claims_count,
        }
    except Exception as e:
        notes.append(f"Patent download failed: {str(e)}")
        monitor.end_step(False, notes=notes)

    # =========================================================================
    # Step 4: DuckDuckGo Web Search
    # =========================================================================
    monitor.start_step("4. Web Search (DuckDuckGo)")
    notes = []

    try:
        from src.services.duckduckgo_search import get_duckduckgo_search

        search_service = get_duckduckgo_search()

        # Build search query from patent
        title = patent_data.get("title", patent_number)
        query = f"LIDAR {title[:50]} product specifications"

        search_start = time.time()
        response = await search_service.search(
            query=query,
            max_results=10,
        )
        search_time = time.time() - search_start

        results_count = len(response.results)

        if search_time > 10.0:
            notes.append(f"REVISION: Search slow ({search_time:.1f}s)")
        if results_count < 5:
            notes.append("REVISION: Few search results - try broader queries")

        monitor.end_step(True, {
            "query": query[:50],
            "results_count": results_count,
            "search_time": f"{search_time:.2f}s",
        }, notes)

        results["search"] = {
            "results_count": results_count,
            "search_time": search_time,
        }
    except Exception as e:
        notes.append(f"Web search failed: {str(e)}")
        monitor.end_step(False, notes=notes)

    # =========================================================================
    # Step 5: Product Discovery (Sub-agent)
    # =========================================================================
    monitor.start_step("5. Product Discovery")
    notes = []

    try:
        from src.services.research_sub_agent import (
            get_research_sub_agent, ResearchTask, ResearchTaskType
        )

        agent = await get_research_sub_agent(pool, qdrant.client, workflow.id)

        task = ResearchTask(
            task_type=ResearchTaskType.PRODUCT_DISCOVERY,
            query=f"LIDAR {patent_data.get('title', 'sensor')[:30]}",
            max_results=10,
        )

        discovery_start = time.time()
        result = await agent.execute(task)
        discovery_time = time.time() - discovery_start

        products_found = len(result.products_found)
        sources_crawled = result.sources_crawled

        if products_found == 0:
            notes.append("REVISION: No products found - check extraction patterns")
        elif products_found < 3:
            notes.append("REVISION: Few products - expand manufacturer list")

        if discovery_time > 30:
            notes.append(f"REVISION: Discovery slow ({discovery_time:.1f}s) - optimize parallel execution")

        monitor.end_step(True, {
            "products_found": products_found,
            "sources_crawled": sources_crawled,
            "discovery_time": f"{discovery_time:.2f}s",
            "key_findings": len(result.key_findings),
        }, notes)

        results["products"] = result.products_found[:5]
    except Exception as e:
        notes.append(f"Product discovery failed: {str(e)}")
        monitor.end_step(False, notes=notes)

    # =========================================================================
    # Step 6: LLM Product Extraction
    # =========================================================================
    monitor.start_step("6. LLM Processing")
    notes = []

    try:
        from src.services.llm_client import get_llm_client

        llm = get_llm_client()  # NOT awaited - get_llm_client() is synchronous

        prompt = f"""Analyze this patent for LIDAR technology:
Title: {patent_data.get('title', 'Unknown')}

Identify the key technical features in 3 bullet points."""

        llm_start = time.time()
        response = await llm.generate(prompt, max_tokens=500)
        llm_time = time.time() - llm_start

        # LLMResponse has .content attribute
        response_text = response.content if hasattr(response, 'content') else str(response)
        response_len = len(response_text)

        if llm_time > 10:
            notes.append(f"REVISION: LLM slow ({llm_time:.1f}s) - consider smaller model for simple tasks")
        if response_len < 50:
            notes.append("REVISION: LLM response too short - check prompt engineering")

        monitor.end_step(True, {
            "response_length": response_len,
            "llm_time": f"{llm_time:.2f}s",
            "tokens_used": response.tokens_used if hasattr(response, 'tokens_used') else 0,
        }, notes)

        results["llm_analysis"] = response_text[:200]
    except Exception as e:
        notes.append(f"LLM processing failed: {str(e)}")
        monitor.end_step(False, notes=notes)

    # =========================================================================
    # Step 7: Store results
    # =========================================================================
    monitor.start_step("7. Store Results")
    notes = []

    try:
        # Store products discovered in workflow notes
        if results.get("products"):
            await workflow_service.add_note(
                workflow.id,
                "products_discovered",
                results["products"],
            )

        # Complete workflow
        from src.services.patent_analysis_workflow import WorkflowState
        await workflow_service.update_state(workflow.id, WorkflowState.COMPLETE)

        # Verify storage
        final_workflow = await workflow_service.get(workflow.id)

        monitor.end_step(True, {
            "workflow_state": final_workflow.state.value,
            "notes_stored": bool(final_workflow.notes),
        })
    except Exception as e:
        notes.append(f"Storage failed: {str(e)}")
        monitor.end_step(False, notes=notes)

    # =========================================================================
    # Print summary
    # =========================================================================
    summary = monitor.print_summary()

    # Save results
    output = {
        "patent_number": patent_number,
        "workflow_id": results.get("workflow_id"),
        "timestamp": datetime.now().isoformat(),
        "performance": summary,
        "results": results,
    }

    with open("test_results.json", "w") as f:
        json.dump(output, f, indent=2, default=str)

    print(f"\n✓ Results saved to test_results.json")

    return output


if __name__ == "__main__":
    asyncio.run(run_full_test("US11199850B2"))
