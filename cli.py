#!/usr/bin/env python3
"""
LIDAR Patent Analysis CLI

Unified command-line interface for the two-phase patent analysis workflow:
- Phase 1: Deep Research (product discovery)
- Phase 2: Report Generation (EoU claim charts)

Usage:
    python cli.py research US11199850B2
    python cli.py chart US11199850B2 --product-id <uuid>
    python cli.py report US11199850B2 --product-id <uuid> --format markdown
    python cli.py full US11199850B2
"""

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

# Add project to path
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv()


async def init_services():
    """Initialize database connections and services."""
    from src.db.postgres import init_db, get_pool
    from src.db.qdrant_manager import initialize_qdrant, get_qdrant_manager

    await init_db()
    await initialize_qdrant()

    pool = await get_pool()
    qdrant = get_qdrant_manager()

    return pool, qdrant


async def cmd_research(args):
    """Run Phase 1: Deep Research for a patent."""
    print(f"\n{'='*60}")
    print(f"PHASE 1: DEEP RESEARCH")
    print(f"Patent: {args.patent}")
    print(f"{'='*60}\n")

    pool, qdrant = await init_services()

    from src.services.deep_research_supervisor import get_deep_research_supervisor

    supervisor = await get_deep_research_supervisor(pool, qdrant.client)

    print("[1/4] Creating workflow...")
    workflow = await supervisor.start_research(args.patent)

    print(f"\n[COMPLETE] Workflow ID: {workflow.id}")
    print(f"State: {workflow.state.value}")
    print(f"\nTo check status:")
    print(f"  python cli.py status {workflow.id}")

    return workflow


async def cmd_status(args):
    """Check workflow status."""
    pool, _ = await init_services()

    from src.services.patent_analysis_workflow import get_patent_workflow_service

    service = await get_patent_workflow_service(pool)
    workflow = await service.get(uuid.UUID(args.workflow_id))

    if not workflow:
        print(f"Workflow {args.workflow_id} not found")
        return

    print(f"\n{'='*60}")
    print(f"WORKFLOW STATUS")
    print(f"{'='*60}")
    print(f"ID: {workflow.id}")
    print(f"Patent: {workflow.patent_number}")
    print(f"State: {workflow.state.value}")
    print(f"Created: {workflow.created_at}")
    print(f"Updated: {workflow.updated_at}")

    if workflow.error_message:
        print(f"\nError: {workflow.error_message}")

    # Show notes summary
    if workflow.notes:
        print(f"\nNotes:")
        if workflow.notes.patent_summary:
            print(f"  - Patent Summary: {len(workflow.notes.patent_summary)} chars")
        if workflow.notes.products_discovered:
            print(f"  - Products Discovered: {len(workflow.notes.products_discovered)}")


async def cmd_chart(args):
    """Run Phase 2: Generate claim chart."""
    print(f"\n{'='*60}")
    print(f"PHASE 2: CLAIM CHART GENERATION")
    print(f"Patent: {args.patent}")
    print(f"Product: {args.product_id}")
    print(f"{'='*60}\n")

    pool, qdrant = await init_services()

    from src.services.claim_chart_service import get_claim_chart_service

    service = await get_claim_chart_service(pool, qdrant.client)

    print("[1/3] Loading claim elements...")
    print("[2/3] Searching for evidence...")
    print("[3/3] Generating chart...")

    chart = await service.generate_chart(
        patent_number=args.patent,
        product_id=uuid.UUID(args.product_id),
        claim_number=args.claim or 1,
    )

    print(f"\n[COMPLETE] Chart ID: {chart.id}")
    print(f"Product: {chart.product_name} ({chart.manufacturer})")
    print(f"Overall Score: {chart.overall_score:.2f}")
    print(f"Elements: {len(chart.elements)}")
    print(f"Evidence Mappings: {len(chart.evidence_mappings)}")

    if chart.gaps:
        print(f"\nGaps ({len(chart.gaps)}):")
        for gap in chart.gaps[:5]:
            print(f"  - {gap}")

    return chart


async def cmd_report(args):
    """Generate report in specified format."""
    print(f"\n{'='*60}")
    print(f"REPORT GENERATION")
    print(f"Patent: {args.patent}")
    print(f"Product: {args.product_id}")
    print(f"Format: {args.format}")
    print(f"{'='*60}\n")

    pool, qdrant = await init_services()

    from src.services.report_generator import get_report_generator

    generator = await get_report_generator(pool, qdrant.client)

    if args.format == "docx":
        print("[1/2] Generating Word document...")
        filepath = await generator.generate_docx(
            patent_number=args.patent,
            product_id=uuid.UUID(args.product_id),
            claim_number=args.claim or 1,
        )
        print(f"[COMPLETE] Report saved: {filepath}")

    else:  # markdown
        print("[1/2] Generating Markdown...")
        filepath = await generator.save_markdown(
            patent_number=args.patent,
            product_id=uuid.UUID(args.product_id),
            claim_number=args.claim or 1,
        )
        print(f"[COMPLETE] Report saved: {filepath}")

        if args.print:
            print(f"\n{'='*60}")
            print(filepath.read_text())

    return filepath


async def cmd_full(args):
    """Run full analysis (Phase 1 + Phase 2)."""
    print(f"\n{'='*60}")
    print(f"FULL PATENT ANALYSIS")
    print(f"Patent: {args.patent}")
    print(f"{'='*60}\n")

    # Phase 1: Research
    print("=" * 40)
    print("PHASE 1: Deep Research")
    print("=" * 40)

    pool, qdrant = await init_services()

    from src.services.deep_research_supervisor import get_deep_research_supervisor

    supervisor = await get_deep_research_supervisor(pool, qdrant.client)
    workflow = await supervisor.start_research(args.patent)

    print(f"Workflow: {workflow.id}")
    print(f"State: {workflow.state.value}")

    # Get discovered products
    from src.services.product_database_service import get_product_database_service

    product_service = await get_product_database_service(pool, qdrant.client)
    products = await product_service.get_all_products(limit=10)

    if not products:
        print("\nNo products discovered. Cannot proceed to Phase 2.")
        return

    print(f"\nDiscovered {len(products)} products")

    # Phase 2: Generate charts for top products
    print("\n" + "=" * 40)
    print("PHASE 2: Claim Charts")
    print("=" * 40)

    from src.services.claim_chart_service import get_claim_chart_service

    chart_service = await get_claim_chart_service(pool, qdrant.client)

    for i, product in enumerate(products[:3], 1):
        print(f"\n[{i}/3] Generating chart for {product.name}...")

        # Need to get product ID from database
        product_id = await product_service._check_product_exists(
            product.name, product.manufacturer
        )
        if product_id:
            chart = await chart_service.generate_chart(
                patent_number=args.patent,
                product_id=product_id,
                claim_number=1,
            )
            print(f"  Score: {chart.overall_score:.2f}")

    print("\n" + "=" * 40)
    print("COMPLETE")
    print("=" * 40)


async def cmd_products(args):
    """List products in database."""
    pool, qdrant = await init_services()

    from src.services.product_database_service import get_product_database_service

    service = await get_product_database_service(pool, qdrant.client)

    if args.search:
        matches = await service.search_products(args.search, limit=args.limit)
        print(f"\nSearch results for '{args.search}':")
        print("-" * 60)
        for match in matches:
            print(f"  {match.name} ({match.manufacturer}) - Score: {match.relevance_score:.2f}")
            print(f"    ID: {match.product_id}")
    else:
        products = await service.get_all_products(limit=args.limit)
        print(f"\nProducts in database ({len(products)}):")
        print("-" * 60)
        for prod in products:
            print(f"  {prod.name} ({prod.manufacturer})")
            if prod.scanning_type:
                print(f"    Type: {prod.scanning_type}")


async def cmd_charts(args):
    """List claim charts."""
    pool, qdrant = await init_services()

    from src.services.claim_chart_service import get_claim_chart_service

    service = await get_claim_chart_service(pool, qdrant.client)
    charts = await service.list_charts(patent_number=args.patent, limit=args.limit)

    print(f"\nClaim Charts ({len(charts)}):")
    print("-" * 60)
    for chart in charts:
        print(f"  {chart['patent_number']} vs {chart['product_name']}")
        print(f"    Score: {chart['overall_score']:.2f}")
        print(f"    ID: {chart['id']}")


def main():
    parser = argparse.ArgumentParser(
        description="LIDAR Patent Analysis CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python cli.py research US11199850B2
  python cli.py status <workflow-id>
  python cli.py products --search "velodyne"
  python cli.py chart US11199850B2 --product-id <uuid>
  python cli.py report US11199850B2 --product-id <uuid> --format markdown
  python cli.py full US11199850B2
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # Research command
    research_parser = subparsers.add_parser("research", help="Run Phase 1 deep research")
    research_parser.add_argument("patent", help="Patent number (e.g., US11199850B2)")

    # Status command
    status_parser = subparsers.add_parser("status", help="Check workflow status")
    status_parser.add_argument("workflow_id", help="Workflow UUID")

    # Chart command
    chart_parser = subparsers.add_parser("chart", help="Generate claim chart")
    chart_parser.add_argument("patent", help="Patent number")
    chart_parser.add_argument("--product-id", required=True, help="Product UUID")
    chart_parser.add_argument("--claim", type=int, help="Claim number (default: 1)")

    # Report command
    report_parser = subparsers.add_parser("report", help="Generate report")
    report_parser.add_argument("patent", help="Patent number")
    report_parser.add_argument("--product-id", required=True, help="Product UUID")
    report_parser.add_argument("--format", choices=["markdown", "docx"], default="markdown")
    report_parser.add_argument("--claim", type=int, help="Claim number (default: 1)")
    report_parser.add_argument("--print", action="store_true", help="Print markdown to console")

    # Full analysis command
    full_parser = subparsers.add_parser("full", help="Run full analysis (Phase 1 + 2)")
    full_parser.add_argument("patent", help="Patent number")

    # Products command
    products_parser = subparsers.add_parser("products", help="List products")
    products_parser.add_argument("--search", help="Search query")
    products_parser.add_argument("--limit", type=int, default=20, help="Max results")

    # Charts command
    charts_parser = subparsers.add_parser("charts", help="List claim charts")
    charts_parser.add_argument("--patent", help="Filter by patent number")
    charts_parser.add_argument("--limit", type=int, default=20, help="Max results")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    # Run the appropriate command
    commands = {
        "research": cmd_research,
        "status": cmd_status,
        "chart": cmd_chart,
        "report": cmd_report,
        "full": cmd_full,
        "products": cmd_products,
        "charts": cmd_charts,
    }

    try:
        asyncio.run(commands[args.command](args))
    except KeyboardInterrupt:
        print("\nCancelled.")
    except Exception as e:
        print(f"\nError: {e}")
        raise


if __name__ == "__main__":
    main()
