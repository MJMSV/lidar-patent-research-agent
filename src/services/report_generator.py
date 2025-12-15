"""
Report Generator Service

Generates EoU reports in multiple formats (.docx and .md).
Follows EoU standards for claim charts and citations.

Report Structure:
1. Executive Summary
2. Patent Information
3. Claim 1 - Exact Text
4. Normalized Elements
5. Target Product Information
6. Claim Chart Table
7. Gap Analysis
8. Bibliography
9. Appendix
"""

import uuid
import io
from datetime import datetime
from pathlib import Path
from typing import Optional

import asyncpg
from qdrant_client import AsyncQdrantClient

from src.services.claim_chart_service import (
    ClaimChartService,
    ClaimChart,
    GapAnalysis,
    EvidenceType,
    EvidenceStrength,
)
from src.services.reference_tracker import ReferenceTracker, CitationStyle
from src.services.product_database_service import ProductDatabaseService

# Optional: docx generation
try:
    from docx import Document
    from docx.shared import Inches, Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False


class ReportGenerator:
    """
    Generates EoU reports in multiple formats.

    Supports:
    - .docx (Microsoft Word)
    - .md (Markdown)

    Report naming: EOU_{PatentNumber}_{Product}_{YYYYMMDD}.docx
    """

    REPORTS_DIR = Path("reports")

    def __init__(
        self,
        pool: asyncpg.Pool,
        chart_service: ClaimChartService,
        ref_tracker: ReferenceTracker,
        product_service: ProductDatabaseService,
    ):
        self.pool = pool
        self.chart_service = chart_service
        self.ref_tracker = ref_tracker
        self.product_service = product_service

        # Ensure reports directory exists
        self.REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    async def generate_docx(
        self,
        patent_number: str,
        product_id: uuid.UUID,
        claim_number: int = 1,
    ) -> Path:
        """
        Generate Word document report.

        Args:
            patent_number: Patent number
            product_id: Product UUID
            claim_number: Claim number

        Returns:
            Path to generated .docx file
        """
        if not HAS_DOCX:
            raise ImportError("python-docx is required for .docx generation")

        # Get or generate claim chart
        chart = await self._get_or_generate_chart(patent_number, product_id, claim_number)
        gap_analysis = await self.chart_service.analyze_gaps(patent_number, product_id)

        # Get patent info
        patent_info = await self._get_patent_info(patent_number)

        # Get references for bibliography
        references = await self._get_chart_references(chart)

        # Create document
        doc = Document()

        # Title
        title = doc.add_heading(f"Evidence of Use Analysis", 0)
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        doc.add_paragraph(f"Patent: {patent_number}")
        doc.add_paragraph(f"Product: {chart.product_name} ({chart.manufacturer})")
        doc.add_paragraph(f"Date: {datetime.now().strftime('%Y-%m-%d')}")

        # 1. Executive Summary
        doc.add_heading("1. Executive Summary", level=1)
        summary = self._generate_executive_summary(chart, gap_analysis)
        doc.add_paragraph(summary)

        # 2. Patent Information
        doc.add_heading("2. Patent Information", level=1)
        self._add_patent_info_section(doc, patent_info)

        # 3. Claim Text
        doc.add_heading("3. Claim Text", level=1)
        if chart.elements:
            full_claim = " ".join(e.claim_text for e in chart.elements)
            doc.add_paragraph(full_claim)

        # 4. Normalized Elements
        doc.add_heading("4. Normalized Claim Elements", level=1)
        self._add_elements_table(doc, chart)

        # 5. Target Product Information
        doc.add_heading("5. Target Product Information", level=1)
        product = await self.product_service.get_product(product_id)
        if product:
            self._add_product_info_section(doc, product)

        # 6. Claim Chart
        doc.add_heading("6. Claim Chart", level=1)
        self._add_claim_chart_table(doc, chart)

        # 7. Gap Analysis
        doc.add_heading("7. Gap Analysis", level=1)
        self._add_gap_analysis_section(doc, gap_analysis)

        # 8. Bibliography
        doc.add_heading("8. Bibliography", level=1)
        self._add_bibliography_section(doc, references)

        # 9. Appendix
        doc.add_heading("9. Appendix", level=1)
        doc.add_paragraph("Screenshots and supporting documents attached separately.")

        # Save document
        filename = self._generate_filename(patent_number, chart.product_name, "docx")
        filepath = self.REPORTS_DIR / filename
        doc.save(str(filepath))

        return filepath

    async def generate_markdown(
        self,
        patent_number: str,
        product_id: uuid.UUID,
        claim_number: int = 1,
    ) -> str:
        """
        Generate Markdown report.

        Args:
            patent_number: Patent number
            product_id: Product UUID
            claim_number: Claim number

        Returns:
            Markdown string
        """
        # Get or generate claim chart
        chart = await self._get_or_generate_chart(patent_number, product_id, claim_number)
        gap_analysis = await self.chart_service.analyze_gaps(patent_number, product_id)

        # Get patent info
        patent_info = await self._get_patent_info(patent_number)

        # Get references for bibliography
        references = await self._get_chart_references(chart)

        # Get product info
        product = await self.product_service.get_product(product_id)

        # Build markdown
        lines = []

        # Title
        lines.append("# Evidence of Use Analysis\n")
        lines.append(f"**Patent:** {patent_number}  ")
        lines.append(f"**Product:** {chart.product_name} ({chart.manufacturer})  ")
        lines.append(f"**Date:** {datetime.now().strftime('%Y-%m-%d')}  ")
        lines.append(f"**Overall Score:** {chart.overall_score:.2f}\n")

        # 1. Executive Summary
        lines.append("## 1. Executive Summary\n")
        lines.append(self._generate_executive_summary(chart, gap_analysis))
        lines.append("")

        # 2. Patent Information
        lines.append("## 2. Patent Information\n")
        if patent_info:
            lines.append(f"- **Title:** {patent_info.get('title', 'N/A')}")
            lines.append(f"- **Assignee:** {patent_info.get('assignee', 'N/A')}")
            lines.append(f"- **Filing Date:** {patent_info.get('filing_date', 'N/A')}")
            lines.append(f"- **Publication Date:** {patent_info.get('publication_date', 'N/A')}")
        lines.append("")

        # 3. Claim Text
        lines.append("## 3. Claim Text\n")
        if chart.elements:
            full_claim = " ".join(e.claim_text for e in chart.elements)
            lines.append(f"> {full_claim}\n")

        # 4. Normalized Elements
        lines.append("## 4. Normalized Claim Elements\n")
        lines.append("| Element | Claim Language | Keywords |")
        lines.append("|---------|---------------|----------|")
        for element in chart.elements:
            keywords = ", ".join(element.keywords[:5])
            claim_text = element.claim_text[:100] + "..." if len(element.claim_text) > 100 else element.claim_text
            lines.append(f"| {element.element_id} | {claim_text} | {keywords} |")
        lines.append("")

        # 5. Target Product Information
        lines.append("## 5. Target Product Information\n")
        if product:
            lines.append(f"- **Name:** {product.name}")
            lines.append(f"- **Manufacturer:** {product.manufacturer}")
            lines.append(f"- **Description:** {product.description[:200]}...")
            if product.range_m:
                lines.append(f"- **Range:** {product.range_m}m")
            if product.fov_horizontal:
                lines.append(f"- **Horizontal FoV:** {product.fov_horizontal}°")
            if product.wavelength_nm:
                lines.append(f"- **Wavelength:** {product.wavelength_nm}nm")
            if product.scanning_type:
                lines.append(f"- **Scanning Type:** {product.scanning_type}")
        lines.append("")

        # 6. Claim Chart
        lines.append("## 6. Claim Chart\n")
        lines.append("| Element | Claim Language | Evidence | Type | Strength | Citation |")
        lines.append("|---------|---------------|----------|------|----------|----------|")
        for element in chart.elements:
            mapping = next(
                (m for m in chart.evidence_mappings if m.element_id == element.element_id),
                None,
            )
            if mapping:
                claim_text = element.claim_text[:50] + "..."
                evidence = mapping.evidence_text[:50] + "..." if len(mapping.evidence_text) > 50 else mapping.evidence_text
                lines.append(
                    f"| {element.element_id} | {claim_text} | {evidence} | "
                    f"{mapping.evidence_type.value} | {mapping.evidence_strength.value} | {mapping.citation[:30]}... |"
                )
            else:
                claim_text = element.claim_text[:50] + "..."
                lines.append(
                    f"| {element.element_id} | {claim_text} | *No evidence* | - | - | - |"
                )
        lines.append("")

        # 7. Gap Analysis
        lines.append("## 7. Gap Analysis\n")
        lines.append(f"- **Total Elements:** {gap_analysis.total_elements}")
        lines.append(f"- **Covered Elements:** {gap_analysis.covered_elements}")
        lines.append(f"- **Coverage:** {gap_analysis.coverage_percentage:.1f}%")
        lines.append(f"- **Strong Evidence:** {gap_analysis.strong_evidence}")
        lines.append(f"- **Moderate Evidence:** {gap_analysis.moderate_evidence}")
        lines.append(f"- **Weak Evidence:** {gap_analysis.weak_evidence}")
        lines.append("")
        if gap_analysis.missing_elements:
            lines.append("### Missing Elements")
            for elem in gap_analysis.missing_elements:
                lines.append(f"- {elem}")
        lines.append("")
        if gap_analysis.recommendations:
            lines.append("### Recommendations")
            for rec in gap_analysis.recommendations:
                lines.append(f"- {rec}")
        lines.append("")

        # 8. Bibliography
        lines.append("## 8. Bibliography\n")
        if references:
            for ref in references:
                citation = ref.to_citation(CitationStyle.SIMPLE)
                lines.append(f"- {citation}")
        else:
            lines.append("*No references recorded*")
        lines.append("")

        # 9. Appendix
        lines.append("## 9. Appendix\n")
        lines.append("Screenshots and supporting documents attached separately.\n")

        # Footer
        lines.append("---")
        lines.append(f"*Generated by LIDAR Patent Analysis System on {datetime.now().isoformat()}*")

        return "\n".join(lines)

    async def save_markdown(
        self,
        patent_number: str,
        product_id: uuid.UUID,
        claim_number: int = 1,
    ) -> Path:
        """
        Generate and save Markdown report to file.

        Args:
            patent_number: Patent number
            product_id: Product UUID
            claim_number: Claim number

        Returns:
            Path to generated .md file
        """
        markdown = await self.generate_markdown(patent_number, product_id, claim_number)

        # Get product name for filename
        product = await self.product_service.get_product(product_id)
        product_name = product.name if product else "Unknown"

        filename = self._generate_filename(patent_number, product_name, "md")
        filepath = self.REPORTS_DIR / filename

        filepath.write_text(markdown, encoding="utf-8")

        return filepath

    async def generate_summary(self, patent_number: str) -> str:
        """
        Generate executive summary comparing all products for a patent.

        Args:
            patent_number: Patent number

        Returns:
            Summary markdown string
        """
        # Get all charts for this patent
        charts_list = await self.chart_service.list_charts(patent_number)

        lines = []
        lines.append(f"# Patent {patent_number} - Analysis Summary\n")
        lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

        lines.append("## Product Comparison\n")
        lines.append("| Product | Manufacturer | Score | Strong | Moderate | Weak | Gaps |")
        lines.append("|---------|-------------|-------|--------|----------|------|------|")

        for chart_info in charts_list:
            product_id = uuid.UUID(chart_info["id"])
            try:
                gap = await self.chart_service.analyze_gaps(
                    patent_number, uuid.UUID(str(chart_info.get("product_id", chart_info["id"])))
                )
                lines.append(
                    f"| {chart_info['product_name']} | {chart_info['manufacturer']} | "
                    f"{chart_info['overall_score']:.2f} | {gap.strong_evidence} | "
                    f"{gap.moderate_evidence} | {gap.weak_evidence} | {len(gap.missing_elements)} |"
                )
            except Exception:
                lines.append(
                    f"| {chart_info['product_name']} | {chart_info['manufacturer']} | "
                    f"{chart_info['overall_score']:.2f} | - | - | - | - |"
                )

        lines.append("")

        # Top candidates
        if charts_list:
            sorted_charts = sorted(
                charts_list, key=lambda c: c.get("overall_score", 0), reverse=True
            )
            lines.append("## Top Candidates\n")
            for i, chart in enumerate(sorted_charts[:3], 1):
                lines.append(
                    f"{i}. **{chart['product_name']}** ({chart['manufacturer']}) - "
                    f"Score: {chart['overall_score']:.2f}"
                )

        return "\n".join(lines)

    async def _get_or_generate_chart(
        self,
        patent_number: str,
        product_id: uuid.UUID,
        claim_number: int,
    ) -> ClaimChart:
        """Get existing chart or generate new one."""
        # Check for existing chart
        charts = await self.chart_service.list_charts(patent_number)
        for chart_info in charts:
            if str(chart_info.get("product_id")) == str(product_id):
                chart = await self.chart_service.get_chart(uuid.UUID(chart_info["id"]))
                if chart:
                    return chart

        # Generate new chart
        return await self.chart_service.generate_chart(
            patent_number, product_id, claim_number
        )

    async def _get_patent_info(self, patent_number: str) -> dict:
        """Get patent information from database."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT title, abstract, assignee, filing_date, publication_date
                FROM patents WHERE patent_number = $1
                """,
                patent_number,
            )

        if row:
            return dict(row)
        return {}

    async def _get_chart_references(self, chart: ClaimChart) -> list:
        """Get all references used in chart."""
        references = []
        seen_ids = set()

        for mapping in chart.evidence_mappings:
            if mapping.reference_id and mapping.reference_id not in seen_ids:
                ref = await self.ref_tracker.get_reference(mapping.reference_id)
                if ref:
                    references.append(ref)
                    seen_ids.add(mapping.reference_id)

        return references

    def _generate_executive_summary(
        self, chart: ClaimChart, gap_analysis: GapAnalysis
    ) -> str:
        """Generate executive summary text."""
        summary_parts = []

        # Overall assessment
        if chart.overall_score >= 0.8:
            assessment = "strong evidence of use"
        elif chart.overall_score >= 0.6:
            assessment = "moderate evidence of use"
        elif chart.overall_score >= 0.4:
            assessment = "some evidence of use"
        else:
            assessment = "limited evidence of use"

        summary_parts.append(
            f"This analysis examines patent {chart.patent_number} against "
            f"{chart.product_name} by {chart.manufacturer}. The overall assessment "
            f"indicates {assessment} with a score of {chart.overall_score:.2f}."
        )

        # Coverage
        summary_parts.append(
            f"\n\nCoverage Analysis: {gap_analysis.covered_elements} of "
            f"{gap_analysis.total_elements} claim elements "
            f"({gap_analysis.coverage_percentage:.1f}%) have supporting evidence. "
            f"{gap_analysis.strong_evidence} elements have strong evidence, "
            f"{gap_analysis.moderate_evidence} have moderate evidence, and "
            f"{gap_analysis.weak_evidence} have weak evidence."
        )

        # Gaps
        if gap_analysis.missing_elements:
            summary_parts.append(
                f"\n\nGaps: {len(gap_analysis.missing_elements)} elements lack "
                f"sufficient evidence: {', '.join(gap_analysis.missing_elements[:5])}."
            )

        return "".join(summary_parts)

    def _add_patent_info_section(self, doc, patent_info: dict) -> None:
        """Add patent information section to Word document."""
        table = doc.add_table(rows=5, cols=2)
        table.style = "Table Grid"

        fields = [
            ("Title", patent_info.get("title", "N/A")),
            ("Patent Number", patent_info.get("patent_number", "N/A")),
            ("Assignee", patent_info.get("assignee", "N/A")),
            ("Filing Date", str(patent_info.get("filing_date", "N/A"))),
            ("Publication Date", str(patent_info.get("publication_date", "N/A"))),
        ]

        for i, (label, value) in enumerate(fields):
            table.rows[i].cells[0].text = label
            table.rows[i].cells[1].text = str(value)[:100]

    def _add_elements_table(self, doc, chart: ClaimChart) -> None:
        """Add normalized elements table to Word document."""
        table = doc.add_table(rows=len(chart.elements) + 1, cols=3)
        table.style = "Table Grid"

        # Header
        headers = ["Element", "Claim Language", "Keywords"]
        for i, header in enumerate(headers):
            table.rows[0].cells[i].text = header

        # Data
        for i, element in enumerate(chart.elements, 1):
            table.rows[i].cells[0].text = element.element_id
            table.rows[i].cells[1].text = element.claim_text[:200]
            table.rows[i].cells[2].text = ", ".join(element.keywords[:5])

    def _add_product_info_section(self, doc, product) -> None:
        """Add product information section to Word document."""
        doc.add_paragraph(f"Name: {product.name}")
        doc.add_paragraph(f"Manufacturer: {product.manufacturer}")
        doc.add_paragraph(f"Description: {product.description[:300]}...")

        if product.range_m:
            doc.add_paragraph(f"Range: {product.range_m}m")
        if product.fov_horizontal:
            doc.add_paragraph(f"Horizontal FoV: {product.fov_horizontal}°")
        if product.wavelength_nm:
            doc.add_paragraph(f"Wavelength: {product.wavelength_nm}nm")
        if product.scanning_type:
            doc.add_paragraph(f"Scanning Type: {product.scanning_type}")

    def _add_claim_chart_table(self, doc, chart: ClaimChart) -> None:
        """Add claim chart table to Word document."""
        # Create table with header + data rows
        num_rows = len(chart.elements) + 1
        table = doc.add_table(rows=num_rows, cols=5)
        table.style = "Table Grid"

        # Header
        headers = ["Element", "Claim Language", "Evidence", "Type", "Citation"]
        for i, header in enumerate(headers):
            table.rows[0].cells[i].text = header

        # Data
        for i, element in enumerate(chart.elements, 1):
            mapping = next(
                (m for m in chart.evidence_mappings if m.element_id == element.element_id),
                None,
            )

            table.rows[i].cells[0].text = element.element_id
            table.rows[i].cells[1].text = element.claim_text[:100]

            if mapping:
                table.rows[i].cells[2].text = mapping.evidence_text[:100]
                table.rows[i].cells[3].text = f"{mapping.evidence_type.value}/{mapping.evidence_strength.value}"
                table.rows[i].cells[4].text = mapping.citation[:50]
            else:
                table.rows[i].cells[2].text = "No evidence"
                table.rows[i].cells[3].text = "-"
                table.rows[i].cells[4].text = "-"

    def _add_gap_analysis_section(self, doc, gap_analysis: GapAnalysis) -> None:
        """Add gap analysis section to Word document."""
        doc.add_paragraph(f"Total Elements: {gap_analysis.total_elements}")
        doc.add_paragraph(f"Covered Elements: {gap_analysis.covered_elements}")
        doc.add_paragraph(f"Coverage: {gap_analysis.coverage_percentage:.1f}%")
        doc.add_paragraph(f"Strong Evidence: {gap_analysis.strong_evidence}")
        doc.add_paragraph(f"Moderate Evidence: {gap_analysis.moderate_evidence}")
        doc.add_paragraph(f"Weak Evidence: {gap_analysis.weak_evidence}")

        if gap_analysis.missing_elements:
            doc.add_heading("Missing Elements", level=2)
            for elem in gap_analysis.missing_elements:
                doc.add_paragraph(f"• {elem}", style="List Bullet")

        if gap_analysis.recommendations:
            doc.add_heading("Recommendations", level=2)
            for rec in gap_analysis.recommendations:
                doc.add_paragraph(f"• {rec}", style="List Bullet")

    def _add_bibliography_section(self, doc, references: list) -> None:
        """Add bibliography section to Word document."""
        if not references:
            doc.add_paragraph("No references recorded.")
            return

        for ref in references:
            citation = ref.to_citation(CitationStyle.SIMPLE)
            doc.add_paragraph(f"• {citation}", style="List Bullet")

    def _generate_filename(
        self, patent_number: str, product_name: str, extension: str
    ) -> str:
        """Generate standardized filename."""
        # Sanitize product name
        safe_product = "".join(
            c if c.isalnum() or c in "-_" else "_" for c in product_name
        )[:30]

        date_str = datetime.now().strftime("%Y%m%d")

        return f"EOU_{patent_number}_{safe_product}_{date_str}.{extension}"


# Factory function
async def get_report_generator(
    pool: asyncpg.Pool,
    qdrant: AsyncQdrantClient,
) -> ReportGenerator:
    """
    Get a ReportGenerator instance.

    Args:
        pool: asyncpg connection pool
        qdrant: Qdrant client

    Returns:
        ReportGenerator instance
    """
    from src.services.claim_chart_service import get_claim_chart_service
    from src.services.reference_tracker import get_reference_tracker
    from src.services.product_database_service import get_product_database_service

    chart_service = await get_claim_chart_service(pool, qdrant)
    ref_tracker = await get_reference_tracker(pool)
    product_service = await get_product_database_service(pool, qdrant)

    return ReportGenerator(pool, chart_service, ref_tracker, product_service)
