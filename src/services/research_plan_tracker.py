"""
Research Plan Tracker Service

Generates and updates research plan .md files with status tracking.
Implements status patterns like [ ] -> [IN PROGRESS] -> [COMPLETED]
for tracking research progress in a human-readable format.
"""

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import structlog
from asyncpg import Pool

from src.core.models import (
    ResearchCategory,
    ResearchPlanTaskStatus,
    ResearchTaskTypeExtended,
)

logger = structlog.get_logger(__name__)


# =============================================================================
# DATA CLASSES
# =============================================================================


class ResearchTask:
    """Individual research task with status tracking."""

    def __init__(
        self,
        task_id: str,
        description: str,
        task_type: ResearchTaskTypeExtended,
        category: ResearchCategory,
        status: ResearchPlanTaskStatus = ResearchPlanTaskStatus.PENDING,
        started_at: Optional[datetime] = None,
        completed_at: Optional[datetime] = None,
        result_summary: str = "",
        sources_found: int = 0,
        error_message: Optional[str] = None,
    ):
        self.task_id = task_id
        self.description = description
        self.task_type = task_type
        self.category = category
        self.status = status
        self.started_at = started_at
        self.completed_at = completed_at
        self.result_summary = result_summary
        self.sources_found = sources_found
        self.error_message = error_message

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "task_id": self.task_id,
            "description": self.description,
            "task_type": self.task_type.value,
            "category": self.category.value,
            "status": self.status.value,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result_summary": self.result_summary,
            "sources_found": self.sources_found,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ResearchTask":
        """Create from dictionary."""
        return cls(
            task_id=data["task_id"],
            description=data["description"],
            task_type=ResearchTaskTypeExtended(data["task_type"]),
            category=ResearchCategory(data["category"]),
            status=ResearchPlanTaskStatus(data["status"]),
            started_at=datetime.fromisoformat(data["started_at"]) if data.get("started_at") else None,
            completed_at=datetime.fromisoformat(data["completed_at"]) if data.get("completed_at") else None,
            result_summary=data.get("result_summary", ""),
            sources_found=data.get("sources_found", 0),
            error_message=data.get("error_message"),
        )


class ResearchPlanDocument:
    """Complete research plan document."""

    def __init__(
        self,
        plan_id: uuid.UUID,
        workflow_id: uuid.UUID,
        patent_number: str,
        created_at: datetime,
        tasks: list[ResearchTask],
        plan_status: str = "active",
    ):
        self.plan_id = plan_id
        self.workflow_id = workflow_id
        self.patent_number = patent_number
        self.created_at = created_at
        self.tasks = tasks
        self.plan_status = plan_status

    @property
    def total_tasks(self) -> int:
        return len(self.tasks)

    @property
    def completed_tasks(self) -> int:
        return sum(1 for t in self.tasks if t.status == ResearchPlanTaskStatus.COMPLETED)

    @property
    def progress_percentage(self) -> float:
        if self.total_tasks == 0:
            return 0.0
        return (self.completed_tasks / self.total_tasks) * 100

    def get_tasks_by_category(self, category: ResearchCategory) -> list[ResearchTask]:
        """Get tasks filtered by category."""
        return [t for t in self.tasks if t.category == category]


# =============================================================================
# CATEGORY CONFIGURATIONS
# =============================================================================

CATEGORY_TASK_TEMPLATES = {
    ResearchCategory.OEM_PRODUCTS: [
        ("oem_web_search", "Web Search: automotive LiDAR vehicles", ResearchTaskTypeExtended.WEB_SEARCH),
        ("oem_company_search_1", "Web Search: Mercedes-Benz Drive Pilot LiDAR specs", ResearchTaskTypeExtended.WEB_SEARCH),
        ("oem_company_search_2", "Web Search: BMW iX 7 Series LiDAR specs", ResearchTaskTypeExtended.WEB_SEARCH),
        ("oem_company_search_3", "Web Search: Volvo EX90 Ride Pilot LiDAR specs", ResearchTaskTypeExtended.WEB_SEARCH),
        ("oem_company_search_4", "Web Search: NIO ET7 LiDAR specs", ResearchTaskTypeExtended.WEB_SEARCH),
        ("oem_company_search_5", "Web Search: Li Auto L9 LiDAR specs", ResearchTaskTypeExtended.WEB_SEARCH),
        ("oem_pdf_extract", "Extract PDF Key Info: OEM vehicle specifications", ResearchTaskTypeExtended.PDF_EXTRACTION),
        ("oem_website_extract", "Extract Website Content: manufacturer product pages", ResearchTaskTypeExtended.WEBSITE_EXTRACTION),
        ("oem_file_write", "File Writing: OEM findings summary", ResearchTaskTypeExtended.FILE_WRITING),
    ],
    ResearchCategory.TIER1_SUPPLIERS: [
        ("tier1_web_search", "Web Search: LiDAR manufacturers specifications", ResearchTaskTypeExtended.WEB_SEARCH),
        ("tier1_hesai_search", "Web Search: Hesai AT128 specifications", ResearchTaskTypeExtended.WEB_SEARCH),
        ("tier1_luminar_search", "Web Search: Luminar Iris Halo specifications", ResearchTaskTypeExtended.WEB_SEARCH),
        ("tier1_velodyne_search", "Web Search: Velodyne Puck Alpha Prime specifications", ResearchTaskTypeExtended.WEB_SEARCH),
        ("tier1_innoviz_search", "Web Search: InnovizOne InnovizTwo specifications", ResearchTaskTypeExtended.WEB_SEARCH),
        ("tier1_ouster_search", "Web Search: Ouster OS series specifications", ResearchTaskTypeExtended.WEB_SEARCH),
        ("tier1_pdf_extract", "Extract PDF Key Info: LiDAR datasheets", ResearchTaskTypeExtended.PDF_EXTRACTION),
        ("tier1_website_extract", "Extract Website Content: supplier product pages", ResearchTaskTypeExtended.WEBSITE_EXTRACTION),
        ("tier1_file_write", "File Writing: Tier-1 findings summary", ResearchTaskTypeExtended.FILE_WRITING),
    ],
    ResearchCategory.REGULATORY_STANDARDS: [
        ("reg_iec_search", "Web Search: IEC 60825 laser safety standards", ResearchTaskTypeExtended.REGULATORY_SEARCH),
        ("reg_iso_search", "Web Search: ISO 26262 functional safety automotive", ResearchTaskTypeExtended.REGULATORY_SEARCH),
        ("reg_unece_search", "Web Search: UN ECE R79 R157 automated driving", ResearchTaskTypeExtended.REGULATORY_SEARCH),
        ("reg_ncap_search", "Web Search: Euro NCAP ANCAP LiDAR requirements", ResearchTaskTypeExtended.REGULATORY_SEARCH),
        ("reg_pdf_extract", "Extract PDF Key Info: regulatory documents", ResearchTaskTypeExtended.PDF_EXTRACTION),
        ("reg_file_write", "File Writing: Regulatory findings summary", ResearchTaskTypeExtended.FILE_WRITING),
    ],
}

SYNTHESIS_TASKS = [
    ("synthesis_claim_mapping", "Claim element mapping", ResearchTaskTypeExtended.EVIDENCE_SYNTHESIS),
    ("synthesis_source_linking", "Source linking", ResearchTaskTypeExtended.EVIDENCE_SYNTHESIS),
    ("synthesis_gap_analysis", "Gap analysis", ResearchTaskTypeExtended.EVIDENCE_SYNTHESIS),
]

REPORT_TASKS = [
    ("report_markdown", "Generate EoU report (Markdown)", ResearchTaskTypeExtended.FILE_WRITING),
    ("report_docx", "Generate EoU report (DOCX)", ResearchTaskTypeExtended.FILE_WRITING),
]


# =============================================================================
# RESEARCH PLAN TRACKER SERVICE
# =============================================================================


class ResearchPlanTracker:
    """
    Tracks research progress and generates .md plan files.

    Generates status-tracked research plans with format:
    - [ ] Pending task
    - [IN PROGRESS] Running task
    - [COMPLETED] Finished task
    - [FAILED] Failed task
    """

    PLANS_DIR = Path("data/research_plans")

    def __init__(self, pool: Pool):
        self.pool = pool
        self.PLANS_DIR.mkdir(parents=True, exist_ok=True)

    async def create_plan(
        self,
        workflow_id: uuid.UUID,
        patent_number: str,
        categories: Optional[list[ResearchCategory]] = None,
    ) -> ResearchPlanDocument:
        """
        Create a new research plan with tasks for specified categories.

        Args:
            workflow_id: UUID of the parent workflow
            patent_number: Patent being researched
            categories: Categories to include (default: all)

        Returns:
            ResearchPlanDocument with all tasks
        """
        if categories is None:
            categories = list(ResearchCategory)

        plan_id = uuid.uuid4()
        created_at = datetime.now(timezone.utc)

        # Build tasks from templates
        tasks = []
        for category in categories:
            template_tasks = CATEGORY_TASK_TEMPLATES.get(category, [])
            for task_id, description, task_type in template_tasks:
                tasks.append(ResearchTask(
                    task_id=task_id,
                    description=description,
                    task_type=task_type,
                    category=category,
                ))

        # Add synthesis and report tasks (use first category as placeholder)
        synthesis_category = categories[0] if categories else ResearchCategory.OEM_PRODUCTS
        for task_id, description, task_type in SYNTHESIS_TASKS:
            tasks.append(ResearchTask(
                task_id=task_id,
                description=description,
                task_type=task_type,
                category=synthesis_category,  # Cross-category
            ))

        for task_id, description, task_type in REPORT_TASKS:
            tasks.append(ResearchTask(
                task_id=task_id,
                description=description,
                task_type=task_type,
                category=synthesis_category,  # Cross-category
            ))

        plan = ResearchPlanDocument(
            plan_id=plan_id,
            workflow_id=workflow_id,
            patent_number=patent_number,
            created_at=created_at,
            tasks=tasks,
        )

        # Save to database
        await self._save_plan_to_db(plan)

        # Generate and save markdown file
        await self.save_plan_markdown(plan)

        logger.info(
            "Research plan created",
            plan_id=str(plan_id),
            workflow_id=str(workflow_id),
            patent_number=patent_number,
            total_tasks=len(tasks),
        )

        return plan

    async def _save_plan_to_db(self, plan: ResearchPlanDocument) -> None:
        """Save plan and tasks to database."""
        async with self.pool.acquire() as conn:
            # Insert plan
            await conn.execute(
                """
                INSERT INTO research_plans (id, workflow_id, patent_number, plan_status, total_tasks, completed_tasks)
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (id) DO UPDATE SET
                    plan_status = EXCLUDED.plan_status,
                    total_tasks = EXCLUDED.total_tasks,
                    completed_tasks = EXCLUDED.completed_tasks,
                    updated_at = NOW()
                """,
                plan.plan_id,
                plan.workflow_id,
                plan.patent_number,
                plan.plan_status,
                plan.total_tasks,
                plan.completed_tasks,
            )

            # Insert tasks
            for task in plan.tasks:
                await conn.execute(
                    """
                    INSERT INTO research_plan_tasks (
                        plan_id, task_id, description, task_type, category, status,
                        started_at, completed_at, result_summary, sources_found, error_message
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                    ON CONFLICT (plan_id, task_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        started_at = EXCLUDED.started_at,
                        completed_at = EXCLUDED.completed_at,
                        result_summary = EXCLUDED.result_summary,
                        sources_found = EXCLUDED.sources_found,
                        error_message = EXCLUDED.error_message,
                        updated_at = NOW()
                    """,
                    plan.plan_id,
                    task.task_id,
                    task.description,
                    task.task_type.value,
                    task.category.value,
                    task.status.value,
                    task.started_at,
                    task.completed_at,
                    task.result_summary,
                    task.sources_found,
                    task.error_message,
                )

    async def update_task_status(
        self,
        plan_id: uuid.UUID,
        task_id: str,
        status: ResearchPlanTaskStatus,
        result_summary: str = "",
        sources_found: int = 0,
        error_message: Optional[str] = None,
    ) -> None:
        """
        Update the status of a task and regenerate the plan markdown.

        Args:
            plan_id: UUID of the plan
            task_id: ID of the task to update
            status: New status
            result_summary: Summary of task results
            sources_found: Number of sources found
            error_message: Error message if failed
        """
        # Use naive datetime for PostgreSQL TIMESTAMP columns
        now = datetime.now(timezone.utc).replace(tzinfo=None)

        async with self.pool.acquire() as conn:
            # Get current task status
            current = await conn.fetchrow(
                "SELECT status, started_at FROM research_plan_tasks WHERE plan_id = $1 AND task_id = $2",
                plan_id, task_id
            )

            started_at = current["started_at"] if current else None
            completed_at = None

            if status == ResearchPlanTaskStatus.IN_PROGRESS and not started_at:
                started_at = now
            elif status in (ResearchPlanTaskStatus.COMPLETED, ResearchPlanTaskStatus.FAILED):
                completed_at = now
                # Also set started_at if not already set (task completed without starting)
                if not started_at:
                    started_at = now

            # Update task
            await conn.execute(
                """
                UPDATE research_plan_tasks
                SET status = $3, started_at = $4, completed_at = $5,
                    result_summary = $6, sources_found = $7, error_message = $8,
                    updated_at = NOW()
                WHERE plan_id = $1 AND task_id = $2
                """,
                plan_id, task_id, status.value, started_at, completed_at,
                result_summary, sources_found, error_message,
            )

            # Update plan completed count
            completed_count = await conn.fetchval(
                "SELECT COUNT(*) FROM research_plan_tasks WHERE plan_id = $1 AND status = 'completed'",
                plan_id
            )

            await conn.execute(
                "UPDATE research_plans SET completed_tasks = $2, updated_at = NOW() WHERE id = $1",
                plan_id, completed_count
            )

        # Reload plan and regenerate markdown
        plan = await self.get_plan(plan_id)
        if plan:
            await self.save_plan_markdown(plan)

        logger.info(
            "Task status updated",
            plan_id=str(plan_id),
            task_id=task_id,
            status=status.value,
            sources_found=sources_found,
        )

    async def mark_task_started(self, plan_id: uuid.UUID, task_id: str) -> None:
        """Mark a task as in progress."""
        await self.update_task_status(plan_id, task_id, ResearchPlanTaskStatus.IN_PROGRESS)

    async def mark_task_completed(
        self,
        plan_id: uuid.UUID,
        task_id: str,
        result_summary: str = "",
        sources_found: int = 0,
    ) -> None:
        """Mark a task as completed."""
        await self.update_task_status(
            plan_id, task_id, ResearchPlanTaskStatus.COMPLETED,
            result_summary=result_summary, sources_found=sources_found
        )

    async def mark_task_failed(
        self,
        plan_id: uuid.UUID,
        task_id: str,
        error_message: str,
    ) -> None:
        """Mark a task as failed."""
        await self.update_task_status(
            plan_id, task_id, ResearchPlanTaskStatus.FAILED,
            error_message=error_message
        )

    async def update_task_by_name(
        self,
        plan: "ResearchPlanDocument",
        category: ResearchCategory,
        task_name: str,
        status: ResearchPlanTaskStatus,
        details: str = "",
        sources_found: int = 0,
    ) -> None:
        """
        Update task status by category and task name (coordinator-friendly API).

        Maps task_name to task_id based on category:
        - "Web Search" -> {category_prefix}_web_search
        - "Website Extraction" -> {category_prefix}_website_extract
        - "PDF Extraction" -> {category_prefix}_pdf_extract
        - "File Writing" -> {category_prefix}_file_write
        """
        # Map category to prefix
        category_prefix = {
            ResearchCategory.OEM_PRODUCTS: "oem",
            ResearchCategory.TIER1_SUPPLIERS: "tier1",
            ResearchCategory.REGULATORY_STANDARDS: "reg",
        }.get(category, "oem")

        # Map task name to task_id suffix
        task_suffix = {
            "Web Search": "web_search",
            "Website Extraction": "website_extract",
            "PDF Extraction": "pdf_extract",
            "File Writing": "file_write",
        }.get(task_name, task_name.lower().replace(" ", "_"))

        task_id = f"{category_prefix}_{task_suffix}"

        await self.update_task_status(
            plan_id=plan.plan_id,
            task_id=task_id,
            status=status,
            result_summary=details,
            sources_found=sources_found,
        )

    async def get_plan(self, plan_id: uuid.UUID) -> Optional[ResearchPlanDocument]:
        """Load a plan from database."""
        async with self.pool.acquire() as conn:
            plan_row = await conn.fetchrow(
                "SELECT * FROM research_plans WHERE id = $1",
                plan_id
            )
            if not plan_row:
                return None

            task_rows = await conn.fetch(
                "SELECT * FROM research_plan_tasks WHERE plan_id = $1 ORDER BY created_at",
                plan_id
            )

            tasks = []
            for row in task_rows:
                tasks.append(ResearchTask(
                    task_id=row["task_id"],
                    description=row["description"],
                    task_type=ResearchTaskTypeExtended(row["task_type"]),
                    category=ResearchCategory(row["category"]),
                    status=ResearchPlanTaskStatus(row["status"]),
                    started_at=row["started_at"],
                    completed_at=row["completed_at"],
                    result_summary=row["result_summary"] or "",
                    sources_found=row["sources_found"] or 0,
                    error_message=row["error_message"],
                ))

            return ResearchPlanDocument(
                plan_id=plan_row["id"],
                workflow_id=plan_row["workflow_id"],
                patent_number=plan_row["patent_number"],
                created_at=plan_row["created_at"],
                tasks=tasks,
                plan_status=plan_row["plan_status"],
            )

    async def get_plan_by_workflow(self, workflow_id: uuid.UUID) -> Optional[ResearchPlanDocument]:
        """Get plan by workflow ID."""
        async with self.pool.acquire() as conn:
            plan_row = await conn.fetchrow(
                "SELECT id FROM research_plans WHERE workflow_id = $1 ORDER BY created_at DESC LIMIT 1",
                workflow_id
            )
            if not plan_row:
                return None
            return await self.get_plan(plan_row["id"])

    def generate_markdown(self, plan: ResearchPlanDocument) -> str:
        """
        Generate markdown content for the research plan.

        Format:
        # Research Plan: US11199850B2

        ## OEM Products Research
        - [COMPLETED] Web Search: automotive LiDAR vehicles
        - [IN PROGRESS] Extract PDF Key Info: Volvo EX90 specifications
        - [ ] File Writing: OEM findings summary
        """
        lines = [
            f"# Research Plan: {plan.patent_number}",
            "",
            f"**Created:** {plan.created_at.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            f"**Status:** {plan.plan_status}",
            f"**Progress:** {plan.completed_tasks}/{plan.total_tasks} tasks ({plan.progress_percentage:.1f}%)",
            "",
            "---",
            "",
        ]

        # Group tasks by category
        category_names = {
            ResearchCategory.OEM_PRODUCTS: "OEM Products Research",
            ResearchCategory.TIER1_SUPPLIERS: "Tier-1 Suppliers Research",
            ResearchCategory.REGULATORY_STANDARDS: "Regulatory Standards Research",
        }

        for category in ResearchCategory:
            category_tasks = plan.get_tasks_by_category(category)
            if not category_tasks:
                continue

            lines.append(f"## {category_names.get(category, category.value)}")
            lines.append("")

            for task in category_tasks:
                status_display = task.status.to_display()
                task_line = f"- {status_display} {task.description}"

                # Add result summary if completed
                if task.status == ResearchPlanTaskStatus.COMPLETED and task.sources_found > 0:
                    task_line += f" ({task.sources_found} sources)"
                elif task.status == ResearchPlanTaskStatus.FAILED and task.error_message:
                    task_line += f" - Error: {task.error_message[:50]}..."

                lines.append(task_line)

            lines.append("")

        # Add synthesis section (separate from categories)
        synthesis_tasks = [t for t in plan.tasks if t.task_type == ResearchTaskTypeExtended.EVIDENCE_SYNTHESIS]
        if synthesis_tasks:
            lines.append("## Evidence Synthesis")
            lines.append("")
            for task in synthesis_tasks:
                status_display = task.status.to_display()
                lines.append(f"- {status_display} {task.description}")
            lines.append("")

        # Add report section
        report_tasks = [t for t in plan.tasks if "report" in t.task_id.lower()]
        if report_tasks:
            lines.append("## Report Generation")
            lines.append("")
            for task in report_tasks:
                status_display = task.status.to_display()
                lines.append(f"- {status_display} {task.description}")
            lines.append("")

        return "\n".join(lines)

    async def save_plan_markdown(self, plan: ResearchPlanDocument) -> Path:
        """Save plan as markdown file."""
        markdown = self.generate_markdown(plan)
        file_path = self.PLANS_DIR / f"{plan.patent_number}_research_plan.md"
        file_path.write_text(markdown)

        logger.debug(
            "Research plan markdown saved",
            file_path=str(file_path),
            plan_id=str(plan.plan_id),
        )

        return file_path

    async def complete_plan(self, plan_id: uuid.UUID) -> None:
        """Mark the entire plan as completed."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE research_plans
                SET plan_status = 'completed', completed_at = NOW(), updated_at = NOW()
                WHERE id = $1
                """,
                plan_id
            )

        plan = await self.get_plan(plan_id)
        if plan:
            plan.plan_status = "completed"
            await self.save_plan_markdown(plan)

        logger.info("Research plan completed", plan_id=str(plan_id))


# =============================================================================
# SERVICE FACTORY
# =============================================================================

_tracker_instance: Optional[ResearchPlanTracker] = None


async def get_research_plan_tracker(pool: Pool) -> ResearchPlanTracker:
    """Get or create the research plan tracker instance."""
    global _tracker_instance
    if _tracker_instance is None:
        _tracker_instance = ResearchPlanTracker(pool)
    return _tracker_instance
