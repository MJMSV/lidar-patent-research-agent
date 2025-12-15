"""
Artifact Storage Service

Implements the artifact storage pattern from Anthropic's multi-agent system:
"Subagent outputs bypass the lead agent, storing results directly to filesystem
to minimize the 'game of telephone'"

Also implements LangChain DeepAgents FilesystemMiddleware pattern:
"Context offloading automatically saves large results (>20K tokens) to files
to prevent context overflow"

Key benefits:
- Prevents context bloat from large tool results
- Enables parallel sub-agents to share findings without supervisor mediation
- Provides persistent storage for long-running research
- Supports resumption after context limits exceeded
"""

import uuid
import json
import hashlib
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Union, Any
from dataclasses import dataclass, field
from enum import Enum

import asyncpg


class ArtifactType(str, Enum):
    """Types of artifacts."""
    RESEARCH_RESULT = "research_result"  # Sub-agent research findings
    PRODUCT_DATA = "product_data"  # Product specifications
    DOCUMENT_CONTENT = "document_content"  # Extracted document text
    CLAIM_CHART = "claim_chart"  # Generated claim charts
    REPORT = "report"  # Generated reports
    SUMMARY = "summary"  # Compressed summaries
    PLAN = "plan"  # Research plans (saved at 200K threshold)
    RAW_DATA = "raw_data"  # Raw scraped data
    IMAGE = "image"  # Screenshots or diagrams


@dataclass
class Artifact:
    """
    Stored artifact with metadata.

    Artifacts are stored outside the agent's context to:
    1. Prevent token bloat
    2. Enable direct sub-agent → storage writes
    3. Support research resumption
    """
    id: uuid.UUID
    workflow_id: uuid.UUID
    artifact_type: ArtifactType
    name: str
    content: str  # The actual content (or path to file)
    content_hash: str
    token_count: int
    is_file: bool  # True if content is stored in filesystem
    file_path: Optional[str] = None
    metadata: dict = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)
    created_by: str = "system"  # Agent that created this

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "workflow_id": str(self.workflow_id),
            "artifact_type": self.artifact_type.value,
            "name": self.name,
            "content_hash": self.content_hash,
            "token_count": self.token_count,
            "is_file": self.is_file,
            "file_path": self.file_path,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
        }

    def get_summary(self, max_length: int = 200) -> str:
        """Get a summary of the artifact for context."""
        if self.is_file:
            return f"[ARTIFACT:{self.artifact_type.value}] {self.name} (saved to file, {self.token_count} tokens)"
        elif len(self.content) > max_length:
            return f"[ARTIFACT:{self.artifact_type.value}] {self.name}: {self.content[:max_length]}..."
        else:
            return f"[ARTIFACT:{self.artifact_type.value}] {self.name}: {self.content}"


class ArtifactStorage:
    """
    Manages artifact storage for research workflows.

    Implements two key patterns:

    1. Anthropic Pattern - Direct Sub-agent Storage:
       Sub-agents write results directly to storage without going through
       the lead agent's context. The lead agent only receives a reference.

    2. DeepAgents Pattern - Context Offloading:
       Results exceeding TOKEN_THRESHOLD are automatically saved to files,
       with only a reference kept in context.

    Storage locations:
    - Small artifacts (<20K tokens): PostgreSQL
    - Large artifacts (>=20K tokens): Filesystem + PostgreSQL metadata
    """

    # Token threshold for file storage (LangChain DeepAgents pattern)
    TOKEN_THRESHOLD = 20_000

    # Anthropic memory persistence threshold
    PLAN_SAVE_THRESHOLD = 200_000

    # Base directory for file storage
    ARTIFACTS_DIR = Path("artifacts")

    CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS artifacts (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        workflow_id UUID NOT NULL,
        artifact_type VARCHAR(50) NOT NULL,
        name VARCHAR(255) NOT NULL,
        content TEXT,
        content_hash VARCHAR(64),
        token_count INT DEFAULT 0,
        is_file BOOLEAN DEFAULT FALSE,
        file_path VARCHAR(500),
        metadata JSONB DEFAULT '{}',
        created_by VARCHAR(100),
        created_at TIMESTAMP DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_artifacts_workflow ON artifacts(workflow_id);
    CREATE INDEX IF NOT EXISTS idx_artifacts_type ON artifacts(artifact_type);
    CREATE INDEX IF NOT EXISTS idx_artifacts_hash ON artifacts(content_hash);
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        # Ensure artifacts directory exists
        self.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    async def ensure_tables(self) -> None:
        """Create tables if they don't exist."""
        async with self.pool.acquire() as conn:
            await conn.execute(self.CREATE_TABLE_SQL)

    def _count_tokens(self, text: str) -> int:
        """Estimate token count."""
        try:
            import tiktoken
            encoder = tiktoken.get_encoding("cl100k_base")
            return len(encoder.encode(text))
        except ImportError:
            # Fallback: ~4 characters per token
            return len(text) // 4

    def _hash_content(self, content: str) -> str:
        """Generate content hash."""
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    async def store(
        self,
        workflow_id: uuid.UUID,
        artifact_type: ArtifactType,
        name: str,
        content: Union[str, dict, list],
        created_by: str = "system",
        metadata: Optional[dict] = None,
        force_file: bool = False,
    ) -> Artifact:
        """
        Store an artifact.

        Implements context offloading: if content exceeds TOKEN_THRESHOLD,
        automatically saves to filesystem.

        This is the key pattern from Anthropic's multi-agent system:
        "Subagent outputs bypass the lead agent, storing results directly"

        Args:
            workflow_id: Workflow UUID
            artifact_type: Type of artifact
            name: Human-readable name
            content: Content to store (str, dict, or list)
            created_by: Agent/component that created this
            metadata: Additional metadata
            force_file: Force filesystem storage regardless of size

        Returns:
            Artifact with storage details
        """
        await self.ensure_tables()

        # Convert content to string
        if isinstance(content, (dict, list)):
            content_str = json.dumps(content, indent=2)
        else:
            content_str = str(content)

        token_count = self._count_tokens(content_str)
        content_hash = self._hash_content(content_str)

        # Check for duplicate
        existing = await self._get_by_hash(workflow_id, content_hash)
        if existing:
            return existing

        # Decide storage location
        is_file = force_file or token_count >= self.TOKEN_THRESHOLD
        file_path = None

        if is_file:
            # Store in filesystem
            file_path = self._save_to_file(workflow_id, artifact_type, name, content_str)
            stored_content = f"[Stored in file: {file_path}]"
        else:
            stored_content = content_str

        # Create artifact
        artifact = Artifact(
            id=uuid.uuid4(),
            workflow_id=workflow_id,
            artifact_type=artifact_type,
            name=name,
            content=stored_content if not is_file else "",
            content_hash=content_hash,
            token_count=token_count,
            is_file=is_file,
            file_path=file_path,
            metadata=metadata or {},
            created_at=datetime.utcnow(),
            created_by=created_by,
        )

        # Store metadata in database
        await self._save_to_db(artifact, stored_content if not is_file else None)

        return artifact

    def _save_to_file(
        self,
        workflow_id: uuid.UUID,
        artifact_type: ArtifactType,
        name: str,
        content: str,
    ) -> str:
        """Save content to filesystem."""
        # Create workflow directory
        workflow_dir = self.ARTIFACTS_DIR / str(workflow_id)
        workflow_dir.mkdir(parents=True, exist_ok=True)

        # Generate filename
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:50]
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"{artifact_type.value}_{safe_name}_{timestamp}.json"

        file_path = workflow_dir / filename

        # Save content
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)

        return str(file_path)

    async def _save_to_db(self, artifact: Artifact, content: Optional[str]) -> None:
        """Save artifact metadata to database."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO artifacts
                (id, workflow_id, artifact_type, name, content, content_hash,
                 token_count, is_file, file_path, metadata, created_by, created_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
                """,
                artifact.id,
                artifact.workflow_id,
                artifact.artifact_type.value,
                artifact.name,
                content,
                artifact.content_hash,
                artifact.token_count,
                artifact.is_file,
                artifact.file_path,
                json.dumps(artifact.metadata),
                artifact.created_by,
                artifact.created_at,
            )

    async def _get_by_hash(
        self,
        workflow_id: uuid.UUID,
        content_hash: str,
    ) -> Optional[Artifact]:
        """Check for existing artifact by hash."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM artifacts
                WHERE workflow_id = $1 AND content_hash = $2
                """,
                workflow_id,
                content_hash,
            )

        if row:
            return self._row_to_artifact(row)
        return None

    async def get(self, artifact_id: uuid.UUID) -> Optional[Artifact]:
        """Get artifact by ID."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM artifacts WHERE id = $1",
                artifact_id,
            )

        if row:
            return self._row_to_artifact(row)
        return None

    async def get_content(self, artifact_id: uuid.UUID) -> Optional[str]:
        """
        Get full artifact content.

        Loads from filesystem if stored there.
        """
        artifact = await self.get(artifact_id)
        if not artifact:
            return None

        if artifact.is_file and artifact.file_path:
            return self._load_from_file(artifact.file_path)
        else:
            return artifact.content

    def _load_from_file(self, file_path: str) -> str:
        """Load content from filesystem."""
        path = Path(file_path)
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        return ""

    def _row_to_artifact(self, row: asyncpg.Record) -> Artifact:
        """Convert database row to Artifact."""
        metadata = row.get("metadata", {})
        if isinstance(metadata, str):
            metadata = json.loads(metadata)

        return Artifact(
            id=row["id"],
            workflow_id=row["workflow_id"],
            artifact_type=ArtifactType(row["artifact_type"]),
            name=row["name"],
            content=row.get("content", ""),
            content_hash=row["content_hash"],
            token_count=row["token_count"] or 0,
            is_file=row["is_file"],
            file_path=row.get("file_path"),
            metadata=metadata,
            created_at=row["created_at"],
            created_by=row.get("created_by", "system"),
        )

    async def list_artifacts(
        self,
        workflow_id: uuid.UUID,
        artifact_type: Optional[ArtifactType] = None,
        limit: int = 100,
    ) -> list[Artifact]:
        """List artifacts for a workflow."""
        async with self.pool.acquire() as conn:
            if artifact_type:
                rows = await conn.fetch(
                    """
                    SELECT * FROM artifacts
                    WHERE workflow_id = $1 AND artifact_type = $2
                    ORDER BY created_at DESC
                    LIMIT $3
                    """,
                    workflow_id,
                    artifact_type.value,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT * FROM artifacts
                    WHERE workflow_id = $1
                    ORDER BY created_at DESC
                    LIMIT $2
                    """,
                    workflow_id,
                    limit,
                )

        return [self._row_to_artifact(row) for row in rows]

    async def get_artifact_references(
        self,
        workflow_id: uuid.UUID,
        artifact_type: Optional[ArtifactType] = None,
    ) -> str:
        """
        Get compact references to artifacts for context injection.

        Instead of including full content, returns summaries that the
        agent can use to request specific artifacts if needed.
        """
        artifacts = await self.list_artifacts(workflow_id, artifact_type)

        if not artifacts:
            return "No artifacts stored."

        lines = ["## Available Artifacts"]
        for artifact in artifacts:
            lines.append(
                f"- [{artifact.artifact_type.value}] {artifact.name} "
                f"({artifact.token_count} tokens) - ID: {artifact.id}"
            )

        return "\n".join(lines)

    async def save_research_plan(
        self,
        workflow_id: uuid.UUID,
        plan: dict,
        current_tokens: int,
    ) -> Optional[Artifact]:
        """
        Save research plan when approaching token limit.

        Implements Anthropic pattern:
        "The lead agent saves its research plan to external memory
        before context limits are exceeded (200,000 token threshold)"

        Args:
            workflow_id: Workflow UUID
            plan: Research plan to save
            current_tokens: Current token usage

        Returns:
            Artifact if plan was saved, None otherwise
        """
        if current_tokens >= self.PLAN_SAVE_THRESHOLD:
            return await self.store(
                workflow_id=workflow_id,
                artifact_type=ArtifactType.PLAN,
                name=f"research_plan_{datetime.utcnow().strftime('%H%M%S')}",
                content=plan,
                created_by="supervisor",
                metadata={
                    "token_threshold_trigger": current_tokens,
                    "reason": "approaching_context_limit",
                },
                force_file=True,
            )
        return None

    async def store_subagent_result(
        self,
        workflow_id: uuid.UUID,
        agent_name: str,
        result: Union[str, dict],
        compress: bool = True,
    ) -> Artifact:
        """
        Store sub-agent result directly (bypass supervisor context).

        Implements Anthropic pattern:
        "Subagent outputs bypass the lead agent, storing results directly
        to filesystem to minimize the 'game of telephone'"

        Args:
            workflow_id: Workflow UUID
            agent_name: Name of the sub-agent
            result: Result to store
            compress: Whether to compress the result

        Returns:
            Artifact reference (supervisor receives this, not full content)
        """
        # Compress if needed
        if compress and isinstance(result, str) and len(result) > 2000:
            # Store full result as artifact
            full_artifact = await self.store(
                workflow_id=workflow_id,
                artifact_type=ArtifactType.RESEARCH_RESULT,
                name=f"{agent_name}_full_result",
                content=result,
                created_by=agent_name,
                force_file=True,
            )

            # Create compressed summary for supervisor
            summary = result[:1500] + f"... [Full result: {full_artifact.id}]"
            return await self.store(
                workflow_id=workflow_id,
                artifact_type=ArtifactType.SUMMARY,
                name=f"{agent_name}_summary",
                content=summary,
                created_by=agent_name,
                metadata={"full_result_id": str(full_artifact.id)},
            )
        else:
            return await self.store(
                workflow_id=workflow_id,
                artifact_type=ArtifactType.RESEARCH_RESULT,
                name=f"{agent_name}_result",
                content=result,
                created_by=agent_name,
            )

    async def get_stats(self, workflow_id: uuid.UUID) -> dict:
        """Get artifact statistics for a workflow."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT artifact_type, COUNT(*) as count,
                       SUM(token_count) as total_tokens,
                       SUM(CASE WHEN is_file THEN 1 ELSE 0 END) as files_count
                FROM artifacts
                WHERE workflow_id = $1
                GROUP BY artifact_type
                """,
                workflow_id,
            )

        stats = {
            "workflow_id": str(workflow_id),
            "by_type": {},
            "total_artifacts": 0,
            "total_tokens": 0,
            "files_count": 0,
        }

        for row in rows:
            stats["by_type"][row["artifact_type"]] = {
                "count": row["count"],
                "tokens": row["total_tokens"] or 0,
                "files": row["files_count"],
            }
            stats["total_artifacts"] += row["count"]
            stats["total_tokens"] += row["total_tokens"] or 0
            stats["files_count"] += row["files_count"]

        return stats


# Factory function
async def get_artifact_storage(pool: asyncpg.Pool) -> ArtifactStorage:
    """Get an ArtifactStorage instance."""
    storage = ArtifactStorage(pool)
    await storage.ensure_tables()
    return storage
