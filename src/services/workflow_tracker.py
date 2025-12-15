"""
Workflow Tracker Service

Tracks progress and provides real-time updates via Redis pub/sub.
"""

import uuid
import json
import asyncio
from datetime import datetime
from typing import AsyncIterator, Optional
from dataclasses import dataclass, asdict

import asyncpg
import redis.asyncio as redis


@dataclass
class Progress:
    """Progress state for a workflow."""
    workflow_id: str
    phase: str
    step: str
    percentage: float
    timestamp: str
    message: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Progress":
        return cls(**data)


@dataclass
class WorkflowError:
    """Error information for a workflow."""
    workflow_id: str
    error: str
    context: dict
    timestamp: str

    def to_dict(self) -> dict:
        return asdict(self)


class WorkflowTracker:
    """
    Tracks progress and provides real-time updates.

    Uses Redis pub/sub for real-time progress streaming.
    """

    CHANNEL_PREFIX = "workflow:progress:"

    def __init__(self, pool: asyncpg.Pool, redis_client: redis.Redis):
        self.pool = pool
        self.redis = redis_client

    async def update_progress(
        self,
        workflow_id: uuid.UUID,
        phase: str,
        step: str,
        percentage: float,
        message: Optional[str] = None
    ) -> None:
        """
        Update workflow progress.

        Updates both the database and publishes to Redis for real-time updates.

        Args:
            workflow_id: UUID of the workflow
            phase: Current phase (e.g., "RESEARCHING", "MAPPING")
            step: Current step description
            percentage: Progress percentage (0-100)
            message: Optional progress message
        """
        progress_data = {
            "phase": phase,
            "step": step,
            "percentage": percentage,
        }

        # Update database
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET progress = $2::jsonb, updated_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
                json.dumps(progress_data),
            )

        # Publish to Redis for real-time updates
        progress = Progress(
            workflow_id=str(workflow_id),
            phase=phase,
            step=step,
            percentage=percentage,
            timestamp=datetime.utcnow().isoformat(),
            message=message,
        )

        channel = f"{self.CHANNEL_PREFIX}{workflow_id}"
        await self.redis.publish(channel, json.dumps(progress.to_dict()))

    async def get_progress(self, workflow_id: uuid.UUID) -> Optional[Progress]:
        """
        Get current progress for a workflow.

        Args:
            workflow_id: UUID of the workflow

        Returns:
            Progress instance or None if not found
        """
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT progress FROM patent_analysis_workflows WHERE id = $1
                """,
                workflow_id,
            )

        if not row or not row["progress"]:
            return None

        progress_data = row["progress"] if isinstance(row["progress"], dict) else json.loads(row["progress"])

        return Progress(
            workflow_id=str(workflow_id),
            phase=progress_data.get("phase", ""),
            step=progress_data.get("step", ""),
            percentage=progress_data.get("percentage", 0.0),
            timestamp=datetime.utcnow().isoformat(),
        )

    async def subscribe(
        self,
        workflow_id: uuid.UUID,
        timeout: float = 300.0
    ) -> AsyncIterator[Progress]:
        """
        Subscribe to real-time progress updates.

        Uses Redis pub/sub to stream progress updates.

        Args:
            workflow_id: UUID of the workflow
            timeout: Maximum time to wait between messages (seconds)

        Yields:
            Progress instances as they are published
        """
        channel = f"{self.CHANNEL_PREFIX}{workflow_id}"
        pubsub = self.redis.pubsub()
        await pubsub.subscribe(channel)

        try:
            while True:
                message = await asyncio.wait_for(
                    pubsub.get_message(ignore_subscribe_messages=True),
                    timeout=timeout
                )

                if message and message["type"] == "message":
                    data = json.loads(message["data"])
                    yield Progress.from_dict(data)

                    # Stop if workflow is complete
                    if data.get("percentage", 0) >= 100:
                        break

                await asyncio.sleep(0.1)  # Small delay to prevent busy loop

        except asyncio.TimeoutError:
            pass  # Normal timeout, stop iteration
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.close()

    async def log_error(
        self,
        workflow_id: uuid.UUID,
        error: str,
        context: dict
    ) -> None:
        """
        Log an error with context.

        Updates the database and publishes error notification.

        Args:
            workflow_id: UUID of the workflow
            error: Error message
            context: Error context (e.g., stack trace, input data)
        """
        # Update database
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET state = 'ERROR',
                    error_message = $2,
                    updated_at = NOW(),
                    completed_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
                error,
            )

        # Publish error to Redis
        error_data = WorkflowError(
            workflow_id=str(workflow_id),
            error=error,
            context=context,
            timestamp=datetime.utcnow().isoformat(),
        )

        channel = f"{self.CHANNEL_PREFIX}{workflow_id}"
        await self.redis.publish(
            channel,
            json.dumps({"type": "error", **error_data.to_dict()})
        )

    async def mark_complete(self, workflow_id: uuid.UUID) -> None:
        """
        Mark workflow as complete.

        Args:
            workflow_id: UUID of the workflow
        """
        await self.update_progress(
            workflow_id,
            phase="COMPLETE",
            step="Workflow completed successfully",
            percentage=100.0,
            message="All tasks completed"
        )

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE patent_analysis_workflows
                SET state = 'COMPLETE',
                    updated_at = NOW(),
                    completed_at = NOW()
                WHERE id = $1
                """,
                workflow_id,
            )

    async def get_active_workflows(self) -> list[dict]:
        """
        Get all active (non-complete, non-error) workflows.

        Returns:
            List of workflow summaries
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, patent_number, state, progress, created_at, updated_at
                FROM patent_analysis_workflows
                WHERE state NOT IN ('COMPLETE', 'ERROR')
                ORDER BY updated_at DESC
                """
            )

        return [
            {
                "id": str(row["id"]),
                "patent_number": row["patent_number"],
                "state": row["state"],
                "progress": row["progress"] if isinstance(row["progress"], dict) else json.loads(row["progress"] or "{}"),
                "created_at": row["created_at"].isoformat(),
                "updated_at": row["updated_at"].isoformat(),
            }
            for row in rows
        ]


# Factory function
async def get_workflow_tracker(
    pool: asyncpg.Pool,
    redis_url: str = "redis://localhost:6379"
) -> WorkflowTracker:
    """
    Get a WorkflowTracker service instance.

    Args:
        pool: asyncpg connection pool
        redis_url: Redis connection URL

    Returns:
        WorkflowTracker instance
    """
    redis_client = redis.from_url(redis_url)
    return WorkflowTracker(pool, redis_client)
