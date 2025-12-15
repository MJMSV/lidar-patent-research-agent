#!/usr/bin/env python3
"""
Evidence of Use (EoU) Chart Generation Test

Generates EoU claim charts mapping patent claims to discovered products.
Uses the existing ClaimChartService with LLM-enhanced analysis.
"""

import asyncio
import json
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()


async def generate_eou_charts(patent_number: str = "US11199850B2"):
    """Generate EoU charts for all discovered products."""

    print(f"\n{'#'*70}")
    print(f"  EVIDENCE OF USE (EoU) CHART GENERATION")
    print(f"  Patent: {patent_number}")
    print(f"  Started: {datetime.now().isoformat()}")
    print(f"{'#'*70}\n")

    # Step 1: Initialize services
    print("=" * 70)
    print("[1/5] INITIALIZING SERVICES")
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

    # Step 2: Load patent claims
    print("\n" + "=" * 70)
    print("[2/5] LOADING PATENT CLAIMS")
    print("=" * 70)

    async with pool.acquire() as conn:
        # Get patent ID
        patent_row = await conn.fetchrow(
            "SELECT id FROM patents WHERE patent_number = $1",
            patent_number,
        )

        if not patent_row:
            print(f"  ✗ Patent {patent_number} not found in database")
            return None

        patent_id = patent_row["id"]
        print(f"  ✓ Patent ID: {patent_id}")

        # Get claims
        claims = await conn.fetch(
            """
            SELECT claim_number, claim_type, full_text
            FROM patent_claims
            WHERE patent_id = $1
            ORDER BY claim_number
            """,
            patent_id,
        )

        print(f"  ✓ Found {len(claims)} claims")
        for claim in claims[:3]:
            preview = claim["full_text"][:80] + "..." if claim["full_text"] else "N/A"
            print(f"    - Claim {claim['claim_number']} ({claim['claim_type']}): {preview}")

    # Step 3: Load discovered products
    print("\n" + "=" * 70)
    print("[3/5] LOADING DISCOVERED PRODUCTS")
    print("=" * 70)

    # Load from full_research_results.json
    results_file = Path("full_research_results.json")
    if results_file.exists():
        with open(results_file) as f:
            research_results = json.load(f)
        products = research_results.get("products", [])
        print(f"  ✓ Loaded {len(products)} products from research results")
    else:
        # Fallback to database
        async with pool.acquire() as conn:
            product_rows = await conn.fetch(
                "SELECT id, name, manufacturer, description FROM lidar_products LIMIT 10"
            )
        products = [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "manufacturer": row["manufacturer"],
                "description": row["description"] or "",
            }
            for row in product_rows
        ]
        print(f"  ✓ Loaded {len(products)} products from database")

    if not products:
        print("  ✗ No products found!")
        return None

    for prod in products:
        print(f"    - {prod.get('name', 'Unknown')} ({prod.get('manufacturer', 'Unknown')})")

    # Step 4: Generate EoU charts using LLM
    print("\n" + "=" * 70)
    print("[4/5] GENERATING EoU CHARTS WITH LLM ANALYSIS")
    print("=" * 70)

    from src.services.llm_client import get_llm_client

    llm = get_llm_client()

    # Get independent claim (Claim 1)
    claim_1 = next((c for c in claims if c["claim_number"] == 1), None)
    if not claim_1:
        claim_1 = claims[0] if claims else None

    if not claim_1:
        print("  ✗ No claims found")
        return None

    claim_text = claim_1["full_text"]
    print(f"\n  Analyzing Claim 1:")
    print(f"  {claim_text[:200]}...")

    eou_charts = []

    for i, product in enumerate(products, 1):
        product_name = product.get("name", "Unknown Product")
        manufacturer = product.get("manufacturer", "Unknown")

        print(f"\n  [{i}/{len(products)}] Analyzing: {product_name} ({manufacturer})")

        # Use LLM to analyze claim-product mapping
        prompt = f"""Analyze this patent claim against the LIDAR product and generate an Evidence of Use (EoU) mapping.

PATENT CLAIM (US{patent_number}, Claim 1):
{claim_text}

PRODUCT:
Name: {product_name}
Manufacturer: {manufacturer}
Source: {product.get('source_url', 'N/A')}

Instructions:
1. Break down the claim into distinct elements (E1, E2, E3, etc.)
2. For each element, identify if and how the product implements it
3. Rate evidence strength: STRONG (direct match), MODERATE (likely match), WEAK (possible match), NONE (no evidence)
4. Provide specific technical reasoning

Output as JSON:
{{
  "product_name": "{product_name}",
  "manufacturer": "{manufacturer}",
  "overall_match": "HIGH/MEDIUM/LOW/NONE",
  "overall_score": 0.0-1.0,
  "elements": [
    {{
      "element_id": "E1",
      "claim_text": "...",
      "evidence_strength": "STRONG/MODERATE/WEAK/NONE",
      "product_evidence": "...",
      "reasoning": "..."
    }}
  ],
  "summary": "..."
}}
"""

        try:
            response = await llm.generate(prompt, max_tokens=2000)
            response_text = response.content if hasattr(response, 'content') else str(response)

            # Parse JSON from response
            import re
            json_match = re.search(r'\{[\s\S]*\}', response_text)
            if json_match:
                eou_data = json.loads(json_match.group())
                eou_data["source_url"] = product.get("source_url", "")
                eou_charts.append(eou_data)

                score = eou_data.get("overall_score", 0)
                match = eou_data.get("overall_match", "UNKNOWN")
                print(f"       Score: {score:.2f} | Match: {match}")
            else:
                print(f"       ⚠ Could not parse LLM response")
                eou_charts.append({
                    "product_name": product_name,
                    "manufacturer": manufacturer,
                    "overall_match": "UNKNOWN",
                    "overall_score": 0.0,
                    "elements": [],
                    "summary": response_text[:500],
                    "parse_error": True,
                })

        except Exception as e:
            print(f"       ✗ Error: {str(e)[:50]}")
            eou_charts.append({
                "product_name": product_name,
                "manufacturer": manufacturer,
                "overall_match": "ERROR",
                "overall_score": 0.0,
                "elements": [],
                "error": str(e),
            })

    # Step 5: Generate summary report
    print("\n" + "=" * 70)
    print("[5/5] GENERATING EoU SUMMARY REPORT")
    print("=" * 70)

    # Sort by score
    eou_charts.sort(key=lambda x: x.get("overall_score", 0), reverse=True)

    # Generate markdown report
    report = f"""# Evidence of Use (EoU) Analysis Report

## Patent Information
- **Patent Number:** {patent_number}
- **Analysis Date:** {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
- **Products Analyzed:** {len(eou_charts)}

## Executive Summary

| Rank | Product | Manufacturer | Match Level | Score |
|------|---------|--------------|-------------|-------|
"""

    for i, chart in enumerate(eou_charts, 1):
        report += f"| {i} | {chart.get('product_name', 'N/A')} | {chart.get('manufacturer', 'N/A')} | {chart.get('overall_match', 'N/A')} | {chart.get('overall_score', 0):.2f} |\n"

    report += "\n---\n\n"

    # Detailed analysis for each product
    for chart in eou_charts:
        report += f"""## {chart.get('product_name', 'Unknown')} ({chart.get('manufacturer', 'Unknown')})

**Overall Match:** {chart.get('overall_match', 'N/A')}
**Score:** {chart.get('overall_score', 0):.2f}

### Claim Element Analysis

"""
        elements = chart.get("elements", [])
        if elements:
            report += "| Element | Evidence Strength | Claim Language | Product Evidence |\n"
            report += "|---------|-------------------|----------------|------------------|\n"

            for elem in elements:
                claim_preview = elem.get("claim_text", "")[:50] + "..." if elem.get("claim_text") else "N/A"
                evidence_preview = elem.get("product_evidence", "")[:50] + "..." if elem.get("product_evidence") else "N/A"
                report += f"| {elem.get('element_id', 'N/A')} | {elem.get('evidence_strength', 'N/A')} | {claim_preview} | {evidence_preview} |\n"

            report += "\n"

        if chart.get("summary"):
            report += f"**Summary:** {chart.get('summary')}\n\n"

        report += "---\n\n"

    # Save report
    report_path = Path(f"data/claim_charts/{patent_number}_eou_report.md")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report)
    print(f"\n  ✓ Report saved to: {report_path}")

    # Save JSON data
    json_path = Path(f"data/claim_charts/{patent_number}_eou_data.json")
    with open(json_path, "w") as f:
        json.dump({
            "patent_number": patent_number,
            "generated_at": datetime.now().isoformat(),
            "claim_text": claim_text,
            "products_analyzed": len(eou_charts),
            "charts": eou_charts,
        }, f, indent=2)
    print(f"  ✓ Data saved to: {json_path}")

    # Print summary
    print("\n" + "=" * 70)
    print("  EoU ANALYSIS SUMMARY")
    print("=" * 70)

    high_match = [c for c in eou_charts if c.get("overall_match") == "HIGH"]
    medium_match = [c for c in eou_charts if c.get("overall_match") == "MEDIUM"]
    low_match = [c for c in eou_charts if c.get("overall_match") == "LOW"]

    print(f"\n  HIGH likelihood of infringement: {len(high_match)}")
    for c in high_match:
        print(f"    • {c.get('product_name')} ({c.get('manufacturer')}) - Score: {c.get('overall_score', 0):.2f}")

    print(f"\n  MEDIUM likelihood: {len(medium_match)}")
    for c in medium_match:
        print(f"    • {c.get('product_name')} ({c.get('manufacturer')}) - Score: {c.get('overall_score', 0):.2f}")

    print(f"\n  LOW likelihood: {len(low_match)}")
    for c in low_match:
        print(f"    • {c.get('product_name')} ({c.get('manufacturer')}) - Score: {c.get('overall_score', 0):.2f}")

    return {
        "patent_number": patent_number,
        "products_analyzed": len(eou_charts),
        "high_match": len(high_match),
        "medium_match": len(medium_match),
        "low_match": len(low_match),
        "charts": eou_charts,
        "report_path": str(report_path),
    }


if __name__ == "__main__":
    asyncio.run(generate_eou_charts("US11199850B2"))
