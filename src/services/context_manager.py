"""
Context Manager Service

Implements Mini-Agent patterns for intelligent context management:
1. Token-aware summarization - Auto-summarize when approaching limits
2. Structured session notes - Category, timestamp, content format
3. Execution block summarization - Summarize between phases
4. Intent preservation - Keep user intent while compressing execution history

Based on: https://github.com/MiniMax-AI/Mini-Agent
"""

import json
import uuid
import hashlib
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field, asdict
from enum import Enum

import asyncpg

# Try to use tiktoken for accurate token counting
try:
    import tiktoken
    _ENCODER = tiktoken.get_encoding("cl100k_base")
    HAS_TIKTOKEN = True
except ImportError:
    HAS_TIKTOKEN = False


class NoteCategory(str, Enum):
    """Categories for structured notes (Mini-Agent pattern)."""
    INTENT = "intent"  # User goals and requirements (preserved)
    EXECUTION = "execution"  # Tool execution results (summarizable)
    FINDING = "finding"  # Research findings (important)
    ALGORITHM = "algorithm"  # Algorithm analysis results
    PRODUCT = "product"  # Product discovery notes
    GAP = "gap"  # Identified gaps in research
    SUMMARY = "summary"  # Auto-generated summaries
    GENERAL = "general"  # General notes


@dataclass
class SessionNote:
    """
    Structured note with category and timestamp.

    Mini-Agent pattern: Notes stored as objects with metadata
    for filtering and summarization.
    """
    id: uuid.UUID
    timestamp: datetime
    category: NoteCategory
    content: str
    metadata: dict = field(default_factory=dict)
    token_count: int = 0

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "timestamp": self.timestamp.isoformat(),
            "category": self.category.value,
            "content": self.content,
            "metadata": self.metadata,
            "token_count": self.token_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SessionNote":
        return cls(
            id=uuid.UUID(data["id"]),
            timestamp=datetime.fromisoformat(data["timestamp"]),
            category=NoteCategory(data["category"]),
            content=data["content"],
            metadata=data.get("metadata", {}),
            token_count=data.get("token_count", 0),
        )


@dataclass
class ExecutionBlock:
    """
    Block of execution history between user interactions.

    Mini-Agent pattern: Group tool executions for batch summarization.
    """
    start_time: datetime
    end_time: Optional[datetime]
    phase: str
    tool_calls: list[dict] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    summary: Optional[str] = None
    token_count: int = 0

    def add_tool_call(self, tool_name: str, args: dict, result: str, success: bool):
        """Add a tool execution to this block."""
        self.tool_calls.append({
            "timestamp": datetime.utcnow().isoformat(),
            "tool": tool_name,
            "args": args,
            "success": success,
        })
        self.results.append({
            "tool": tool_name,
            "result": result[:500],  # Truncate for storage
            "success": success,
        })

    def to_dict(self) -> dict:
        return {
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "phase": self.phase,
            "tool_calls": self.tool_calls,
            "results": self.results,
            "summary": self.summary,
            "token_count": self.token_count,
        }


class ContextManager:
    """
    Intelligent context management with token-aware summarization.

    Implements Mini-Agent patterns:
    - Track token usage across conversation
    - Trigger summarization when approaching TOKEN_LIMIT
    - Preserve user intent (INTENT category notes)
    - Compress execution history into summaries
    - Maintain structured notes for resumption

    Token Budget:
    - TOKEN_LIMIT: 80,000 tokens (configurable)
    - SUMMARY_THRESHOLD: 60,000 tokens (trigger point)
    - TARGET_AFTER_SUMMARY: 30,000 tokens
    """

    TOKEN_LIMIT = 80_000
    SUMMARY_THRESHOLD = 60_000
    TARGET_AFTER_SUMMARY = 30_000

    # Categories that should NOT be summarized (preserved)
    PRESERVED_CATEGORIES = {
        NoteCategory.INTENT,
        NoteCategory.FINDING,
        NoteCategory.ALGORITHM,
    }

    CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS context_sessions (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        workflow_id UUID NOT NULL,
        total_tokens INT DEFAULT 0,
        notes JSONB DEFAULT '[]',
        execution_blocks JSONB DEFAULT '[]',
        summaries JSONB DEFAULT '[]',
        created_at TIMESTAMP DEFAULT NOW(),
        updated_at TIMESTAMP DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_context_workflow ON context_sessions(workflow_id);
    """

    def __init__(self, pool: asyncpg.Pool, workflow_id: uuid.UUID):
        self.pool = pool
        self.workflow_id = workflow_id
        self.session_id: Optional[uuid.UUID] = None
        self.notes: list[SessionNote] = []
        self.execution_blocks: list[ExecutionBlock] = []
        self.summaries: list[str] = []
        self.total_tokens = 0
        self._current_block: Optional[ExecutionBlock] = None

    async def initialize(self) -> None:
        """Initialize context session in database."""
        async with self.pool.acquire() as conn:
            await conn.execute(self.CREATE_TABLE_SQL)

            # Check for existing session
            row = await conn.fetchrow(
                "SELECT * FROM context_sessions WHERE workflow_id = $1",
                self.workflow_id,
            )

            if row:
                self.session_id = row["id"]
                self.total_tokens = row["total_tokens"] or 0
                self._load_from_row(row)
            else:
                # Create new session
                self.session_id = uuid.uuid4()
                await conn.execute(
                    """
                    INSERT INTO context_sessions (id, workflow_id, created_at)
                    VALUES ($1, $2, NOW())
                    """,
                    self.session_id,
                    self.workflow_id,
                )

    def _load_from_row(self, row: asyncpg.Record) -> None:
        """Load state from database row."""
        notes_data = row.get("notes")
        if notes_data:
            if isinstance(notes_data, str):
                notes_data = json.loads(notes_data)
            self.notes = [SessionNote.from_dict(n) for n in notes_data]

        blocks_data = row.get("execution_blocks")
        if blocks_data:
            if isinstance(blocks_data, str):
                blocks_data = json.loads(blocks_data)
            # Load execution blocks (simplified)

        summaries_data = row.get("summaries")
        if summaries_data:
            if isinstance(summaries_data, str):
                summaries_data = json.loads(summaries_data)
            self.summaries = summaries_data

    # =========================================================================
    # Token Counting (Mini-Agent pattern)
    # =========================================================================

    def count_tokens(self, text: str) -> int:
        """
        Count tokens in text.

        Uses tiktoken if available, falls back to character estimation.
        """
        if HAS_TIKTOKEN:
            return len(_ENCODER.encode(text))
        else:
            # Fallback: ~4 characters per token
            return len(text) // 4

    def check_needs_summarization(self) -> bool:
        """Check if context needs summarization."""
        return self.total_tokens >= self.SUMMARY_THRESHOLD

    # =========================================================================
    # Note Management (Mini-Agent pattern)
    # =========================================================================

    async def add_note(
        self,
        content: str,
        category: NoteCategory = NoteCategory.GENERAL,
        metadata: Optional[dict] = None,
    ) -> SessionNote:
        """
        Add a structured note.

        Args:
            content: Note content
            category: Note category for filtering/summarization
            metadata: Additional metadata

        Returns:
            Created SessionNote
        """
        token_count = self.count_tokens(content)

        note = SessionNote(
            id=uuid.uuid4(),
            timestamp=datetime.utcnow(),
            category=category,
            content=content,
            metadata=metadata or {},
            token_count=token_count,
        )

        self.notes.append(note)
        self.total_tokens += token_count

        # Check if summarization needed
        if self.check_needs_summarization():
            await self._trigger_summarization()

        # Persist
        await self._save()

        return note

    async def get_notes(
        self,
        category: Optional[NoteCategory] = None,
        limit: int = 100,
    ) -> list[SessionNote]:
        """
        Get notes, optionally filtered by category.

        Args:
            category: Filter by category
            limit: Maximum notes to return

        Returns:
            List of SessionNote
        """
        if category:
            filtered = [n for n in self.notes if n.category == category]
        else:
            filtered = self.notes

        return filtered[-limit:]

    def get_notes_formatted(
        self,
        category: Optional[NoteCategory] = None,
    ) -> str:
        """
        Get notes formatted for display/context.

        Mini-Agent pattern: Format with numbering, category, timestamp.
        """
        notes = self.get_notes_sync(category)
        if not notes:
            return "No notes recorded."

        lines = []
        for i, note in enumerate(notes, 1):
            lines.append(
                f"{i}. [{note.category.value}] {note.timestamp.strftime('%H:%M')} - "
                f"{note.content[:200]}{'...' if len(note.content) > 200 else ''}"
            )

        return "\n".join(lines)

    def get_notes_sync(
        self,
        category: Optional[NoteCategory] = None,
    ) -> list[SessionNote]:
        """Synchronous version of get_notes."""
        if category:
            return [n for n in self.notes if n.category == category]
        return self.notes

    # =========================================================================
    # Execution Block Management (Mini-Agent pattern)
    # =========================================================================

    def start_execution_block(self, phase: str) -> ExecutionBlock:
        """
        Start a new execution block.

        Mini-Agent pattern: Group tool executions between user interactions.
        """
        if self._current_block and not self._current_block.end_time:
            self._current_block.end_time = datetime.utcnow()
            self.execution_blocks.append(self._current_block)

        self._current_block = ExecutionBlock(
            start_time=datetime.utcnow(),
            end_time=None,
            phase=phase,
        )
        return self._current_block

    def record_tool_execution(
        self,
        tool_name: str,
        args: dict,
        result: str,
        success: bool = True,
    ) -> None:
        """
        Record a tool execution in the current block.

        Args:
            tool_name: Name of the tool
            args: Tool arguments
            result: Tool result (truncated)
            success: Whether execution succeeded
        """
        if not self._current_block:
            self._current_block = ExecutionBlock(
                start_time=datetime.utcnow(),
                end_time=None,
                phase="unknown",
            )

        self._current_block.add_tool_call(tool_name, args, result, success)
        self.total_tokens += self.count_tokens(result[:500])

    def end_execution_block(self) -> Optional[ExecutionBlock]:
        """End the current execution block."""
        if self._current_block:
            self._current_block.end_time = datetime.utcnow()
            self.execution_blocks.append(self._current_block)
            block = self._current_block
            self._current_block = None
            return block
        return None

    # =========================================================================
    # Summarization (Mini-Agent pattern)
    # =========================================================================

    async def _trigger_summarization(self) -> None:
        """
        Trigger context summarization.

        Mini-Agent pattern:
        1. Preserve INTENT/FINDING/ALGORITHM notes
        2. Summarize EXECUTION/GENERAL notes
        3. Rebuild context to TARGET_AFTER_SUMMARY tokens
        """
        # Separate preserved and summarizable notes
        preserved = []
        summarizable = []

        for note in self.notes:
            if note.category in self.PRESERVED_CATEGORIES:
                preserved.append(note)
            else:
                summarizable.append(note)

        # Generate summary of summarizable notes
        if summarizable:
            summary_text = await self._generate_summary(summarizable)
            summary_note = SessionNote(
                id=uuid.uuid4(),
                timestamp=datetime.utcnow(),
                category=NoteCategory.SUMMARY,
                content=summary_text,
                metadata={"summarized_count": len(summarizable)},
                token_count=self.count_tokens(summary_text),
            )

            # Replace summarizable notes with summary
            self.notes = preserved + [summary_note]
            self.summaries.append(summary_text)

        # Summarize execution blocks
        if self.execution_blocks:
            block_summary = self._summarize_execution_blocks()
            self.execution_blocks = []  # Clear blocks after summarization

            await self.add_note(
                content=block_summary,
                category=NoteCategory.SUMMARY,
                metadata={"type": "execution_blocks"},
            )

        # Recalculate token count
        self.total_tokens = sum(n.token_count for n in self.notes)

    async def _generate_summary(self, notes: list[SessionNote]) -> str:
        """
        Generate summary of notes using LLM.

        Falls back to simple concatenation if LLM unavailable.
        """
        # Build text to summarize
        text_parts = []
        for note in notes:
            text_parts.append(f"[{note.category.value}] {note.content}")

        full_text = "\n".join(text_parts)

        # Try to use LLM for summarization
        try:
            from src.services.llm_client import get_llm_client

            llm = await get_llm_client()
            prompt = f"""Summarize the following research notes concisely.
Focus on: completed tasks, key findings, tool usage patterns, and important discoveries.
Keep the summary under 500 words.

Notes:
{full_text[:10000]}

Summary:"""

            summary = await llm.generate(prompt, max_tokens=1000)
            return summary.strip()

        except Exception:
            # Fallback: Simple truncation
            return f"Summary of {len(notes)} notes: {full_text[:1000]}..."

    def _summarize_execution_blocks(self) -> str:
        """Summarize execution blocks into compact text."""
        if not self.execution_blocks:
            return "No execution blocks to summarize."

        lines = ["## Execution History Summary"]

        for block in self.execution_blocks:
            success_count = sum(1 for r in block.results if r.get("success", True))
            total_count = len(block.results)

            lines.append(f"\n### Phase: {block.phase}")
            lines.append(f"- Duration: {block.start_time.strftime('%H:%M')} - {block.end_time.strftime('%H:%M') if block.end_time else 'ongoing'}")
            lines.append(f"- Tool calls: {total_count} ({success_count} successful)")

            # List unique tools used
            tools_used = set(tc["tool"] for tc in block.tool_calls)
            lines.append(f"- Tools: {', '.join(tools_used)}")

        return "\n".join(lines)

    # =========================================================================
    # Context Generation
    # =========================================================================

    def get_compact_context(self, max_tokens: int = 4000) -> str:
        """
        Get compact context for LLM consumption.

        Prioritizes:
        1. Intent notes (user goals)
        2. Recent findings
        3. Latest summary
        4. Recent execution results
        """
        parts = []
        current_tokens = 0

        # 1. Intent notes (always included)
        intent_notes = self.get_notes_sync(NoteCategory.INTENT)
        for note in intent_notes[-3:]:  # Last 3 intents
            if current_tokens + note.token_count < max_tokens:
                parts.append(f"## Intent\n{note.content}")
                current_tokens += note.token_count

        # 2. Algorithm findings
        algo_notes = self.get_notes_sync(NoteCategory.ALGORITHM)
        for note in algo_notes[-2:]:
            if current_tokens + note.token_count < max_tokens:
                parts.append(f"## Algorithm Analysis\n{note.content}")
                current_tokens += note.token_count

        # 3. Product findings
        product_notes = self.get_notes_sync(NoteCategory.PRODUCT)
        for note in product_notes[-3:]:
            if current_tokens + note.token_count < max_tokens:
                parts.append(f"## Product Discovery\n{note.content}")
                current_tokens += note.token_count

        # 4. Latest summary
        if self.summaries:
            summary = self.summaries[-1]
            summary_tokens = self.count_tokens(summary)
            if current_tokens + summary_tokens < max_tokens:
                parts.append(f"## Previous Summary\n{summary}")
                current_tokens += summary_tokens

        # 5. Gaps identified
        gap_notes = self.get_notes_sync(NoteCategory.GAP)
        for note in gap_notes[-2:]:
            if current_tokens + note.token_count < max_tokens:
                parts.append(f"## Gap\n{note.content}")
                current_tokens += note.token_count

        return "\n\n".join(parts)

    # =========================================================================
    # Persistence
    # =========================================================================

    async def _save(self) -> None:
        """Save context state to database."""
        if not self.session_id:
            return

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE context_sessions SET
                    total_tokens = $2,
                    notes = $3,
                    execution_blocks = $4,
                    summaries = $5,
                    updated_at = NOW()
                WHERE id = $1
                """,
                self.session_id,
                self.total_tokens,
                json.dumps([n.to_dict() for n in self.notes]),
                json.dumps([b.to_dict() for b in self.execution_blocks]),
                json.dumps(self.summaries),
            )

    async def get_stats(self) -> dict:
        """Get context statistics."""
        return {
            "session_id": str(self.session_id),
            "workflow_id": str(self.workflow_id),
            "total_tokens": self.total_tokens,
            "token_limit": self.TOKEN_LIMIT,
            "utilization": f"{(self.total_tokens / self.TOKEN_LIMIT) * 100:.1f}%",
            "notes_count": len(self.notes),
            "notes_by_category": {
                cat.value: len([n for n in self.notes if n.category == cat])
                for cat in NoteCategory
            },
            "execution_blocks": len(self.execution_blocks),
            "summaries_generated": len(self.summaries),
            "needs_summarization": self.check_needs_summarization(),
        }


# Factory function
async def get_context_manager(
    pool: asyncpg.Pool,
    workflow_id: uuid.UUID,
) -> ContextManager:
    """
    Get a ContextManager instance.

    Args:
        pool: asyncpg connection pool
        workflow_id: Workflow UUID to manage context for

    Returns:
        Initialized ContextManager
    """
    manager = ContextManager(pool, workflow_id)
    await manager.initialize()
    return manager
