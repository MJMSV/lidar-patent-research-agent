"""
Patent Analysis Workflow Service

Manages persistent workflow state for each patent analysis.
Implements context engineering principles from Anthropic.
"""

import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Optional
from dataclasses import dataclass, field, asdict
import json

import asyncpg


class WorkflowState(str, Enum):
    """Workflow states for patent analysis."""
    CREATED = "CREATED"
    RESEARCHING = "RESEARCHING"
    MAPPING = "MAPPING"
    REPORTING = "REPORTING"
    COMPLETE = "COMPLETE"
    ERROR = "ERROR"


@dataclass
class WorkflowNotes:
    """Structured notes for context engineering."""
    patent_summary: str = ""
    algorithm_findings: list[dict] = field(default_factory=list)
    products_discovered: list[dict] = field(default_factory=list)
    evidence_collected: list[dict] = field(default_factory=list)
    gaps_identified: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "WorkflowNotes":
        return cls(**data) if data else cls()


@dataclass
class WorkflowProgress:
    """Progress tracking for workflow."""
    phase: str = ""
    step: str = ""
    percentage: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "WorkflowProgress":
        return cls(**data) if data else cls()


@dataclass
class Workflow:
    """Patent analysis workflow entity."""
    id: uuid.UUID
    patent_number: str
    state: WorkflowState
    progress: WorkflowProgress
    notes: WorkflowNotes
    agent_results: dict[str, str]  # agent_type -> compressed summary
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "patent_number": self.patent_number,
            "state": self.state.value,
            "progress": self.progress.to_dict(),
            "notes": self.notes.to_dict(),
            "agent_results": self.agent_results,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "error_message": self.error_message,
        }


class PatentAnalysisWorkflow:
    """
    Manages persistent workflow state for each patent analysis.

    Implements context engineering principles:
    - Structured note-taking for cross-session persistence
    - Compressed agent summaries (1-2k tokens max)
    - Context generation for workflow resumption
    """

    # SQL for creating the table (run once during setup)
    CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS patent_analysis_workflows (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        patent_number VARCHAR(50) NOT NULL,
        state VARCHAR(20) NOT NULL DEFAULT 'CREATED',
        progress JSONB DEFAULT '{}',
        notes JSONB DEFAULT '{}',
        agent_results JSONB DEFAULT '{}',
        created_at TIMESTAMP DEFAULT NOW(),
        updated_at TIMESTAMP DEFAULT NOW(),
        completed_at TIMESTAMP,
        error_message TEXT
    );

    CREATE INDEX IF NOT EXISTS idx_patent_workflows_patent_number
        ON patent_analysis_workflows(patent_number);
    CREATE INDEX IF NOT EXISTS idx_patent_workflows_state
        ON patent_analysis_workflows(state);
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def ensure_table(self) -> None:
        """Create the table if it doesn't exist."""
        async with self.pool.acquire() as conn:
            await conn.execute(self.CREATE_TABLE_SQL)

    async def create(self, patent_number: str) -> Workflow:
        """
        Create a new workflow for patent analysis.

        Args:
            patent_number: Patent number (e.g., "US11199850B2")

        Returns:
            Newly created Workflow instance
        """
        workflow_id = uuid.uuid4()
        now = datetime.utcnow()

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO patent_analysis_workflows
                (id, patent_number, state, progress, notes, agent_results, created_at, updated_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                """,
                workflow_id,
                patent_number,
                WorkflowState.CREATED.value,
                json.dumps({}),
                json.dumps({}),
                json.dumps({}),
                now,
                now,
            )

        return Workflow(
            id=workflow_id,
            patent_number=patent_number,
            state=WorkflowState.CREATED,
            progress=WorkflowProgress(),
            notes=WorkflowNotes(),
            agent_results={},
            created_at=now,
            updated_at=now,
        )

    async def get(self, workflow_id: uuid.UUID) -> Optional[Workflow]:
        """
        Retrieve a workflow by ID.

        Args:
            workflow_id: UUID of the workflow

        Returns:
            Workflow instance or None if not found
        """
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, patent_number, state, progress, notes, agent_results,
                       created_at, updated_at, completed_at, error_message
                FROM patent_analysis_workflows
                WHERE id = $1
                """,
                workflow_id,
            )

        if not row:
            return None

        return self._row_to_workflow(row)

    async def get_by_patent(self, patent_number: str) -> list[Workflow]:
        """
        Get all workflows for a patent number.

        Args:
            patent_number: Patent number

        Returns:
            List of Workflow instances
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, patent_number, state, progress, notes, agent_results,
                       created_at, updated_at, completed_at, error_message
                FROM patent_analysis_workflows
                WHERE patent_number = $1
                ORDER BY created_at DESC
                """,
                patent_number,
            )

        return [self._row_to_workflow(row) for row in rows]

    async def update_state(self, workflow_id: uuid.UUID, state: WorkflowState) -> None:
        """
        Transition workflow to a new state.

        Args:
            workflow_id: UUID of the workflow
            state: New WorkflowState
        """
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET state = $2::text, updated_at = NOW(),
                    completed_at = CASE WHEN $2::text IN ('COMPLETE', 'ERROR') THEN NOW() ELSE completed_at END
                WHERE id = $1
                """,
                workflow_id,
                state.value,
            )

    async def add_note(self, workflow_id: uuid.UUID, key: str, value: Any) -> None:
        """
        Add or update a structured note.

        Notes are stored in JSONB for flexibility. Examples:
        - "patent_summary": str
        - "algorithm_findings": list[dict]
        - "products_discovered": list[dict]

        Args:
            workflow_id: UUID of the workflow
            key: Note key (e.g., "patent_summary", "products_discovered")
            value: Note value (must be JSON-serializable)
        """
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET notes = notes || $2::jsonb,
                    updated_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
                json.dumps({key: value}),
            )

    async def get_notes(self, workflow_id: uuid.UUID) -> WorkflowNotes:
        """
        Retrieve all structured notes for a workflow.

        Args:
            workflow_id: UUID of the workflow

        Returns:
            WorkflowNotes instance
        """
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT notes FROM patent_analysis_workflows WHERE id = $1",
                workflow_id,
            )

        if not row:
            return WorkflowNotes()

        notes_data = row["notes"] if isinstance(row["notes"], dict) else json.loads(row["notes"] or "{}")
        return WorkflowNotes.from_dict(notes_data)

    async def add_agent_result(
        self,
        workflow_id: uuid.UUID,
        agent_type: str,
        summary: str,
        max_tokens: int = 2000
    ) -> None:
        """
        Store a COMPRESSED agent summary (1-2k tokens max).

        Context engineering principle: Sub-agents return only compressed
        summaries, not full tool outputs.

        Args:
            workflow_id: UUID of the workflow
            agent_type: Type of agent (e.g., "db_search", "web_search", "document")
            summary: Compressed summary (should be 1-2k tokens max)
            max_tokens: Maximum allowed tokens (default 2000)
        """
        # Rough token count (4 chars per token)
        estimated_tokens = len(summary) // 4
        if estimated_tokens > max_tokens:
            # Truncate if too long (in production, should properly summarize)
            summary = summary[:max_tokens * 4] + "... [truncated]"

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET agent_results = agent_results || $2::jsonb,
                    updated_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
                json.dumps({agent_type: summary}),
            )

    async def get_context_for_resume(self, workflow_id: uuid.UUID) -> str:
        """
        Generate compact context for resuming a workflow.

        Context engineering principle: Generate minimal but sufficient
        context for continuing work after session interruption.

        Args:
            workflow_id: UUID of the workflow

        Returns:
            Compact context string suitable for LLM prompt
        """
        workflow = await self.get(workflow_id)
        if not workflow:
            return ""

        context_parts = [
            f"## Workflow Resume Context",
            f"Patent: {workflow.patent_number}",
            f"State: {workflow.state.value}",
            f"Progress: {workflow.progress.phase} - {workflow.progress.step} ({workflow.progress.percentage:.0f}%)",
        ]

        # Add key notes if available
        notes = workflow.notes
        if notes.patent_summary:
            context_parts.append(f"\n### Patent Summary\n{notes.patent_summary}")

        if notes.algorithm_findings:
            context_parts.append(f"\n### Algorithm Findings\n{len(notes.algorithm_findings)} algorithms identified")
            for alg in notes.algorithm_findings[:3]:  # Top 3 only
                context_parts.append(f"- {alg.get('name', 'Unknown')}: {alg.get('description', '')[:100]}")

        if notes.products_discovered:
            context_parts.append(f"\n### Products Discovered\n{len(notes.products_discovered)} products found")
            for prod in notes.products_discovered[:5]:  # Top 5 only
                context_parts.append(f"- {prod.get('name', 'Unknown')} ({prod.get('manufacturer', 'Unknown')})")

        if notes.gaps_identified:
            context_parts.append(f"\n### Gaps Identified\n{len(notes.gaps_identified)} gaps to address")

        # Add agent summaries (already compressed)
        if workflow.agent_results:
            context_parts.append("\n### Agent Results Summary")
            for agent_type, summary in workflow.agent_results.items():
                # Include first 500 chars of each summary
                context_parts.append(f"- {agent_type}: {summary[:500]}...")

        return "\n".join(context_parts)

    async def list_workflows(
        self,
        state: Optional[WorkflowState] = None,
        limit: int = 50
    ) -> list[Workflow]:
        """
        List all workflows, optionally filtered by state.

        Args:
            state: Optional state filter
            limit: Maximum number of results

        Returns:
            List of Workflow instances
        """
        async with self.pool.acquire() as conn:
            if state:
                rows = await conn.fetch(
                    """
                    SELECT id, patent_number, state, progress, notes, agent_results,
                           created_at, updated_at, completed_at, error_message
                    FROM patent_analysis_workflows
                    WHERE state = $1
                    ORDER BY created_at DESC
                    LIMIT $2
                    """,
                    state.value,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT id, patent_number, state, progress, notes, agent_results,
                           created_at, updated_at, completed_at, error_message
                    FROM patent_analysis_workflows
                    ORDER BY created_at DESC
                    LIMIT $1
                    """,
                    limit,
                )

        return [self._row_to_workflow(row) for row in rows]

    async def set_error(self, workflow_id: uuid.UUID, error_message: str) -> None:
        """
        Mark workflow as errored with error message.

        Args:
            workflow_id: UUID of the workflow
            error_message: Error description
        """
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET state = 'ERROR', error_message = $2,
                    updated_at = NOW(), completed_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
                error_message,
            )

    async def update_progress(
        self,
        workflow_id: uuid.UUID,
        phase: str,
        step: str,
        percentage: float
    ) -> None:
        """
        Update workflow progress.

        Args:
            workflow_id: UUID of the workflow
            phase: Current phase (e.g., "RESEARCHING", "MAPPING")
            step: Current step description
            percentage: Progress percentage (0-100)
        """
        progress = {"phase": phase, "step": step, "percentage": percentage}

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET progress = $2::jsonb, updated_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
                json.dumps(progress),
            )

    def _row_to_workflow(self, row: asyncpg.Record) -> Workflow:
        """Convert database row to Workflow instance."""
        progress_data = row["progress"] if isinstance(row["progress"], dict) else json.loads(row["progress"] or "{}")
        notes_data = row["notes"] if isinstance(row["notes"], dict) else json.loads(row["notes"] or "{}")
        agent_results = row["agent_results"] if isinstance(row["agent_results"], dict) else json.loads(row["agent_results"] or "{}")

        return Workflow(
            id=row["id"],
            patent_number=row["patent_number"],
            state=WorkflowState(row["state"]),
            progress=WorkflowProgress.from_dict(progress_data),
            notes=WorkflowNotes.from_dict(notes_data),
            agent_results=agent_results,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            error_message=row["error_message"],
        )


# Factory function for convenience
async def get_patent_workflow_service(pool: asyncpg.Pool) -> PatentAnalysisWorkflow:
    """
    Get a PatentAnalysisWorkflow service instance.

    Args:
        pool: asyncpg connection pool

    Returns:
        PatentAnalysisWorkflow instance with table ensured
    """
    service = PatentAnalysisWorkflow(pool)
    await service.ensure_table()
    return service
