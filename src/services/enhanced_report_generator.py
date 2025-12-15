"""
Enhanced Report Generator Service

Generates comprehensive multi-category EoU reports with:
- Research plan summary with status tracking
- Category findings (OEM Products, Tier-1 Suppliers, Regulatory Standards)
- Evidence synthesis and claim charts
- Source bibliography with citations
- Export to Markdown and DOCX formats

Implements professional patent litigation EoU report structure.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class ReportSection:
    """A section of the report."""
    title: str
    content: str
    subsections: list["ReportSection"] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    level: int = 1


@dataclass
class EnhancedReport:
    """Complete enhanced EoU report."""
    patent_number: str
    generated_at: datetime
    title: str
    sections: list[ReportSection]
    metadata: dict = field(default_factory=dict)
    bibliography: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "patent_number": self.patent_number,
            "generated_at": self.generated_at.isoformat(),
            "title": self.title,
            "sections_count": len(self.sections),
            "bibliography_count": len(self.bibliography),
            "metadata": self.metadata,
        }


class EnhancedReportGenerator:
    """
    Generates comprehensive EoU reports combining all research findings.

    Report structure:
    1. Executive Summary
    2. Patent Overview
    3. Research Plan Summary
    4. Category Findings
       - OEM Products
       - Tier-1 Suppliers
       - Regulatory Standards
    5. Evidence Synthesis
    6. Claim Charts
    7. Gap Analysis
    8. Conclusions
    9. Bibliography
    """

    def __init__(
        self,
        output_dir: str = "data/reports",
    ):
        """
        Initialize the report generator.

        Args:
            output_dir: Directory for output files
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    async def generate_report(
        self,
        patent_number: str,
        patent_data: dict,
        research_plan: Optional[dict] = None,
        category_results: Optional[dict] = None,
        synthesis_result: Optional[dict] = None,
        claim_charts: Optional[list[dict]] = None,
        sources: Optional[list[dict]] = None,
    ) -> EnhancedReport:
        """
        Generate a comprehensive EoU report.

        Args:
            patent_number: Patent number
            patent_data: Patent information (title, abstract, claims)
            research_plan: Research plan with status tracking
            category_results: Results from category research
            synthesis_result: Evidence synthesis result
            claim_charts: Generated claim charts
            sources: Source documents for bibliography

        Returns:
            EnhancedReport instance
        """
        logger.info(f"Generating enhanced report for {patent_number}")

        sections = []

        # 1. Executive Summary
        sections.append(await self._generate_executive_summary(
            patent_number=patent_number,
            synthesis_result=synthesis_result,
            category_results=category_results,
        ))

        # 2. Patent Overview
        sections.append(await self._generate_patent_overview(
            patent_data=patent_data,
        ))

        # 3. Research Plan Summary
        if research_plan:
            sections.append(await self._generate_research_plan_section(
                research_plan=research_plan,
            ))

        # 4. Category Findings
        if category_results:
            sections.append(await self._generate_category_findings_section(
                category_results=category_results,
            ))

        # 5. Evidence Synthesis
        if synthesis_result:
            sections.append(await self._generate_synthesis_section(
                synthesis_result=synthesis_result,
            ))

        # 6. Claim Charts
        if claim_charts:
            sections.append(await self._generate_claim_charts_section(
                claim_charts=claim_charts,
            ))

        # 7. Gap Analysis
        sections.append(await self._generate_gap_analysis_section(
            synthesis_result=synthesis_result,
            claim_charts=claim_charts,
        ))

        # 8. Conclusions
        sections.append(await self._generate_conclusions_section(
            synthesis_result=synthesis_result,
            category_results=category_results,
        ))

        # 9. Bibliography
        bibliography = await self._generate_bibliography(sources or [])

        report = EnhancedReport(
            patent_number=patent_number,
            generated_at=datetime.now(),
            title=f"Evidence of Use Analysis Report: {patent_number}",
            sections=sections,
            metadata={
                "products_analyzed": len(claim_charts) if claim_charts else 0,
                "sources_count": len(sources) if sources else 0,
                "categories_researched": list(category_results.keys()) if category_results else [],
            },
            bibliography=bibliography,
        )

        # Save report
        await self._save_report(report)

        return report

    async def _generate_executive_summary(
        self,
        patent_number: str,
        synthesis_result: Optional[dict],
        category_results: Optional[dict],
    ) -> ReportSection:
        """Generate executive summary section."""
        content_parts = [
            f"This report presents a comprehensive Evidence of Use (EoU) analysis "
            f"for patent **{patent_number}**.",
            "",
        ]

        # Add key findings
        if synthesis_result:
            best_matches = synthesis_result.get("best_matches", [])
            if best_matches:
                content_parts.append("### Key Findings")
                content_parts.append("")
                for i, match in enumerate(best_matches[:3], 1):
                    content_parts.append(
                        f"{i}. **{match.get('product', 'Unknown')}** "
                        f"({match.get('manufacturer', 'Unknown')}) - "
                        f"Match Score: {match.get('score', 0):.2f} "
                        f"({match.get('match_level', 'N/A')})"
                    )
                content_parts.append("")

        # Add research statistics
        if category_results:
            content_parts.append("### Research Coverage")
            content_parts.append("")
            total_products = 0
            total_sources = 0
            for cat, result in category_results.items():
                cat_products = len(result.get("products_discovered", []))
                cat_sources = result.get("sources_count", 0)
                total_products += cat_products
                total_sources += cat_sources
                content_parts.append(
                    f"- **{cat}**: {cat_products} products, {cat_sources} sources"
                )
            content_parts.append("")
            content_parts.append(
                f"**Total**: {total_products} products analyzed from {total_sources} sources"
            )

        return ReportSection(
            title="Executive Summary",
            content="\n".join(content_parts),
            level=1,
        )

    async def _generate_patent_overview(
        self,
        patent_data: dict,
    ) -> ReportSection:
        """Generate patent overview section."""
        content_parts = [
            f"**Patent Number:** {patent_data.get('patent_number', 'N/A')}",
            f"**Title:** {patent_data.get('title', 'N/A')}",
            "",
        ]

        # Add abstract
        abstract = patent_data.get("abstract", "")
        if abstract:
            content_parts.append("### Abstract")
            content_parts.append("")
            content_parts.append(abstract[:500] + "..." if len(abstract) > 500 else abstract)
            content_parts.append("")

        # Add key claims summary
        claims = patent_data.get("claims", [])
        if claims:
            content_parts.append("### Key Claims")
            content_parts.append("")
            for claim in claims[:3]:
                if isinstance(claim, dict):
                    claim_num = claim.get("number", "?")
                    claim_text = claim.get("text", "")[:200]
                    content_parts.append(f"**Claim {claim_num}:** {claim_text}...")
                else:
                    content_parts.append(f"- {str(claim)[:200]}...")
            content_parts.append("")

        return ReportSection(
            title="Patent Overview",
            content="\n".join(content_parts),
            level=1,
        )

    async def _generate_research_plan_section(
        self,
        research_plan: dict,
    ) -> ReportSection:
        """Generate research plan summary section."""
        content_parts = [
            "The following research activities were conducted:",
            "",
        ]

        # Parse research plan categories
        categories = research_plan.get("categories", [])
        for category in categories:
            cat_name = category.get("name", "Unknown Category")
            content_parts.append(f"### {cat_name}")
            content_parts.append("")

            tasks = category.get("tasks", [])
            for task in tasks:
                status = task.get("status", "pending")
                status_marker = {
                    "completed": "[COMPLETED]",
                    "in_progress": "[IN PROGRESS]",
                    "pending": "[ ]",
                    "failed": "[FAILED]",
                }.get(status, "[ ]")

                task_name = task.get("name", "Unknown Task")
                content_parts.append(f"- {status_marker} {task_name}")

            content_parts.append("")

        return ReportSection(
            title="Research Plan Summary",
            content="\n".join(content_parts),
            level=1,
        )

    async def _generate_category_findings_section(
        self,
        category_results: dict,
    ) -> ReportSection:
        """Generate category findings section with subsections."""
        subsections = []

        for category, results in category_results.items():
            cat_content_parts = []

            # Products discovered
            products = results.get("products_discovered", [])
            if products:
                cat_content_parts.append(f"**Products Found:** {len(products)}")
                cat_content_parts.append("")
                cat_content_parts.append("| Product | Manufacturer | Source |")
                cat_content_parts.append("|---------|--------------|--------|")

                for prod in products[:10]:
                    name = prod.get("name", "N/A")
                    manufacturer = prod.get("manufacturer", "N/A")
                    source = prod.get("source_url", "")[:30]
                    cat_content_parts.append(f"| {name} | {manufacturer} | {source}... |")

                cat_content_parts.append("")

            # Specifications
            specs = results.get("specifications_extracted", [])
            if specs:
                cat_content_parts.append(f"**Specifications Extracted:** {len(specs)}")
                cat_content_parts.append("")

            # Status
            status = results.get("status", "N/A")
            duration = results.get("duration_seconds", 0)
            cat_content_parts.append(f"**Status:** {status}")
            cat_content_parts.append(f"**Duration:** {duration:.1f} seconds")

            subsections.append(ReportSection(
                title=category.replace("_", " ").title(),
                content="\n".join(cat_content_parts),
                level=2,
            ))

        return ReportSection(
            title="Category Research Findings",
            content="Detailed findings from each research category:",
            subsections=subsections,
            level=1,
        )

    async def _generate_synthesis_section(
        self,
        synthesis_result: dict,
    ) -> ReportSection:
        """Generate evidence synthesis section."""
        content_parts = []

        # Coverage summary
        coverage = synthesis_result.get("coverage_summary", {})
        if coverage:
            content_parts.append("### Coverage Analysis")
            content_parts.append("")
            content_parts.append(f"**Total Elements:** {coverage.get('total_elements', 0)}")
            content_parts.append(f"**Products Analyzed:** {coverage.get('products_analyzed', 0)}")
            content_parts.append("")

        # Best matches
        best_matches = synthesis_result.get("best_matches", [])
        if best_matches:
            content_parts.append("### Best Matching Products")
            content_parts.append("")
            content_parts.append("| Rank | Product | Manufacturer | Score | Match Level |")
            content_parts.append("|------|---------|--------------|-------|-------------|")

            for i, match in enumerate(best_matches, 1):
                content_parts.append(
                    f"| {i} | {match.get('product', 'N/A')} | "
                    f"{match.get('manufacturer', 'N/A')} | "
                    f"{match.get('score', 0):.2f} | {match.get('match_level', 'N/A')} |"
                )
            content_parts.append("")

        # Element coverage
        element_coverage = coverage.get("element_coverage", {})
        if element_coverage:
            content_parts.append("### Element Coverage Analysis")
            content_parts.append("")
            content_parts.append("| Element | Average Score | Max Score |")
            content_parts.append("|---------|---------------|-----------|")

            for elem_id, elem_data in list(element_coverage.items())[:10]:
                content_parts.append(
                    f"| {elem_id} | {elem_data.get('average_score', 0):.2f} | "
                    f"{elem_data.get('max_score', 0):.2f} |"
                )
            content_parts.append("")

        return ReportSection(
            title="Evidence Synthesis",
            content="\n".join(content_parts),
            level=1,
        )

    async def _generate_claim_charts_section(
        self,
        claim_charts: list[dict],
    ) -> ReportSection:
        """Generate claim charts section."""
        subsections = []

        for chart in claim_charts[:10]:  # Limit to top 10
            product_name = chart.get("product_name", "Unknown Product")
            manufacturer = chart.get("manufacturer", "Unknown")
            overall_score = chart.get("overall_score", 0)

            chart_content_parts = [
                f"**Overall Score:** {overall_score:.2f}",
                "",
                "| Element | Evidence Strength | Confidence | Evidence |",
                "|---------|-------------------|------------|----------|",
            ]

            evidence_mappings = chart.get("evidence_mappings", [])
            for mapping in evidence_mappings[:15]:
                elem_id = mapping.get("element_id", "N/A")
                strength = mapping.get("evidence_strength", "N/A")
                confidence = mapping.get("reliability_score", 0)
                evidence = mapping.get("evidence_text", "")[:40]
                chart_content_parts.append(
                    f"| {elem_id} | {strength} | {confidence:.2f} | {evidence}... |"
                )

            chart_content_parts.append("")

            # Gaps
            gaps = chart.get("gaps", [])
            if gaps:
                chart_content_parts.append("**Identified Gaps:**")
                for gap in gaps[:5]:
                    chart_content_parts.append(f"- {gap}")
                chart_content_parts.append("")

            subsections.append(ReportSection(
                title=f"{product_name} ({manufacturer})",
                content="\n".join(chart_content_parts),
                level=2,
            ))

        return ReportSection(
            title="Claim Charts",
            content=f"Detailed claim charts for {len(claim_charts)} analyzed products:",
            subsections=subsections,
            level=1,
        )

    async def _generate_gap_analysis_section(
        self,
        synthesis_result: Optional[dict],
        claim_charts: Optional[list[dict]],
    ) -> ReportSection:
        """Generate gap analysis section."""
        content_parts = [
            "This section identifies gaps in evidence coverage that may require "
            "additional research or clarification.",
            "",
        ]

        all_gaps = []

        # Collect gaps from synthesis
        if synthesis_result:
            coverage = synthesis_result.get("coverage_summary", {})
            worst_elements = coverage.get("worst_covered_elements", [])
            if worst_elements:
                content_parts.append("### Weakly Covered Elements")
                content_parts.append("")
                for elem in worst_elements:
                    content_parts.append(f"- {elem}")
                content_parts.append("")

        # Collect gaps from claim charts
        if claim_charts:
            for chart in claim_charts:
                gaps = chart.get("gaps", [])
                all_gaps.extend(gaps)

            if all_gaps:
                content_parts.append("### Evidence Gaps by Product")
                content_parts.append("")
                unique_gaps = list(set(all_gaps))[:10]
                for gap in unique_gaps:
                    content_parts.append(f"- {gap}")
                content_parts.append("")

        # Recommendations
        content_parts.append("### Recommendations")
        content_parts.append("")
        content_parts.append("1. Seek official manufacturer documentation for weakly covered elements")
        content_parts.append("2. Review regulatory filings for additional evidence")
        content_parts.append("3. Consider product teardown analysis for direct evidence")
        content_parts.append("4. Search academic papers and patents for technical confirmation")

        return ReportSection(
            title="Gap Analysis",
            content="\n".join(content_parts),
            level=1,
        )

    async def _generate_conclusions_section(
        self,
        synthesis_result: Optional[dict],
        category_results: Optional[dict],
    ) -> ReportSection:
        """Generate conclusions section."""
        content_parts = []

        # Summary of findings
        if synthesis_result:
            best_matches = synthesis_result.get("best_matches", [])
            if best_matches:
                high_matches = [m for m in best_matches if m.get("match_level") == "HIGH"]
                medium_matches = [m for m in best_matches if m.get("match_level") == "MEDIUM"]

                content_parts.append("### Summary of Findings")
                content_parts.append("")

                if high_matches:
                    content_parts.append(
                        f"**{len(high_matches)} products** show HIGH likelihood of infringement:"
                    )
                    for match in high_matches:
                        content_parts.append(
                            f"- {match.get('product', 'Unknown')} ({match.get('manufacturer', 'Unknown')})"
                        )
                    content_parts.append("")

                if medium_matches:
                    content_parts.append(
                        f"**{len(medium_matches)} products** show MEDIUM likelihood of infringement:"
                    )
                    for match in medium_matches[:5]:
                        content_parts.append(
                            f"- {match.get('product', 'Unknown')} ({match.get('manufacturer', 'Unknown')})"
                        )
                    content_parts.append("")

        # Research coverage
        if category_results:
            total_products = sum(
                len(r.get("products_discovered", []))
                for r in category_results.values()
            )
            content_parts.append("### Research Coverage")
            content_parts.append("")
            content_parts.append(
                f"This analysis examined **{total_products} products** across "
                f"**{len(category_results)} research categories**."
            )
            content_parts.append("")

        # Next steps
        content_parts.append("### Recommended Next Steps")
        content_parts.append("")
        content_parts.append("1. Conduct detailed technical review of HIGH-match products")
        content_parts.append("2. Obtain official product documentation for evidence verification")
        content_parts.append("3. Assess commercial significance of identified products")
        content_parts.append("4. Prepare formal claim charts for legal review")

        return ReportSection(
            title="Conclusions",
            content="\n".join(content_parts),
            level=1,
        )

    async def _generate_bibliography(
        self,
        sources: list[dict],
    ) -> list[dict]:
        """Generate bibliography from sources."""
        bibliography = []

        for i, source in enumerate(sources, 1):
            bibliography.append({
                "number": i,
                "title": source.get("title", "Unknown Title"),
                "url": source.get("url", ""),
                "source_type": source.get("source_type", "other"),
                "access_date": source.get("access_date", datetime.now().isoformat()),
            })

        return bibliography

    async def _save_report(
        self,
        report: EnhancedReport,
    ) -> dict[str, str]:
        """
        Save report to Markdown and optionally DOCX.

        Returns:
            Dict with output file paths
        """
        output_paths = {}

        # Generate and save Markdown
        md_content = self._generate_markdown(report)
        md_path = self.output_dir / f"{report.patent_number}_eou_report.md"
        md_path.write_text(md_content)
        output_paths["markdown"] = str(md_path)

        # Save JSON data
        json_path = self.output_dir / f"{report.patent_number}_eou_report.json"
        with open(json_path, "w") as f:
            json.dump(report.to_dict(), f, indent=2)
        output_paths["json"] = str(json_path)

        # Try to generate DOCX if python-docx is available
        try:
            docx_path = await self._generate_docx(report)
            output_paths["docx"] = docx_path
        except ImportError:
            logger.debug("python-docx not available, skipping DOCX generation")
        except Exception as e:
            logger.warning(f"DOCX generation failed: {e}")

        logger.info(
            f"Report saved",
            patent_number=report.patent_number,
            formats=list(output_paths.keys()),
        )

        return output_paths

    def _generate_markdown(self, report: EnhancedReport) -> str:
        """Generate Markdown content from report."""
        lines = [
            f"# {report.title}",
            "",
            f"**Generated:** {report.generated_at.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "---",
            "",
        ]

        # Table of contents
        lines.append("## Table of Contents")
        lines.append("")
        for i, section in enumerate(report.sections, 1):
            lines.append(f"{i}. [{section.title}](#{section.title.lower().replace(' ', '-')})")
        lines.append(f"{len(report.sections) + 1}. [Bibliography](#bibliography)")
        lines.append("")
        lines.append("---")
        lines.append("")

        # Sections
        for section in report.sections:
            lines.extend(self._section_to_markdown(section))

        # Bibliography
        lines.append("## Bibliography")
        lines.append("")
        for entry in report.bibliography:
            lines.append(
                f"[{entry['number']}] {entry['title']}. "
                f"{entry['url']}. [{entry['source_type']}]. "
                f"Accessed: {entry['access_date'][:10]}"
            )
        lines.append("")

        return "\n".join(lines)

    def _section_to_markdown(self, section: ReportSection) -> list[str]:
        """Convert section to Markdown lines."""
        lines = []
        heading = "#" * (section.level + 1)

        lines.append(f"{heading} {section.title}")
        lines.append("")
        lines.append(section.content)
        lines.append("")

        for subsection in section.subsections:
            lines.extend(self._section_to_markdown(subsection))

        return lines

    async def _generate_docx(self, report: EnhancedReport) -> str:
        """Generate DOCX document from report."""
        from docx import Document
        from docx.shared import Inches, Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        doc = Document()

        # Title
        title = doc.add_heading(report.title, 0)
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # Metadata
        doc.add_paragraph(f"Generated: {report.generated_at.strftime('%Y-%m-%d %H:%M:%S')}")
        doc.add_paragraph("")

        # Sections
        for section in report.sections:
            self._add_section_to_docx(doc, section)

        # Bibliography
        doc.add_heading("Bibliography", 1)
        for entry in report.bibliography:
            p = doc.add_paragraph()
            p.add_run(f"[{entry['number']}] ").bold = True
            p.add_run(f"{entry['title']}. {entry['url']}")

        # Save
        docx_path = self.output_dir / f"{report.patent_number}_eou_report.docx"
        doc.save(str(docx_path))

        return str(docx_path)

    def _add_section_to_docx(self, doc, section: ReportSection) -> None:
        """Add section to DOCX document."""
        doc.add_heading(section.title, section.level)

        # Add content paragraphs
        for para in section.content.split("\n\n"):
            if para.strip():
                # Check for tables
                if para.startswith("|"):
                    self._add_table_to_docx(doc, para)
                else:
                    doc.add_paragraph(para)

        # Add subsections
        for subsection in section.subsections:
            self._add_section_to_docx(doc, subsection)

    def _add_table_to_docx(self, doc, table_text: str) -> None:
        """Parse markdown table and add to DOCX."""
        lines = [l.strip() for l in table_text.split("\n") if l.strip() and not l.startswith("|-")]

        if len(lines) < 2:
            return

        # Parse header
        headers = [c.strip() for c in lines[0].split("|") if c.strip()]

        # Create table
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"

        # Add headers
        header_row = table.rows[0].cells
        for i, header in enumerate(headers):
            header_row[i].text = header

        # Add data rows
        for line in lines[1:]:
            cells = [c.strip() for c in line.split("|") if c.strip()]
            if len(cells) == len(headers):
                row = table.add_row().cells
                for i, cell in enumerate(cells):
                    row[i].text = cell


# Factory function
async def get_enhanced_report_generator(
    output_dir: str = "data/reports",
) -> EnhancedReportGenerator:
    """
    Get an EnhancedReportGenerator instance.

    Args:
        output_dir: Output directory for reports

    Returns:
        EnhancedReportGenerator instance
    """
    return EnhancedReportGenerator(output_dir=output_dir)
