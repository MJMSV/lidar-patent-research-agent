"""
Research session API routes.

Manages research sessions for the deep research agent.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from src.core.models import ResearchPhase

logger = structlog.get_logger(__name__)
router = APIRouter()


class CreateSessionRequest(BaseModel):
    """Request to create a research session."""

    research_query: str = Field(..., min_length=5, max_length=2000)
    session_name: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class SessionResponse(BaseModel):
    """Response with session information."""

    id: UUID
    session_name: str | None
    research_query: str
    status: str
    phase: ResearchPhase | None
    progress_percentage: int
    created_at: datetime
    updated_at: datetime | None


class SessionStatusResponse(BaseModel):
    """Response with session status details."""

    id: UUID
    status: str
    phase: ResearchPhase | None
    progress_percentage: int
    current_task: str | None
    documents_processed: int
    entities_found: int
    evidence_collected: int


# In-memory storage for demo (would use PostgreSQL in production)
_sessions: dict[UUID, dict] = {}


@router.post("/sessions", response_model=SessionResponse)
async def create_research_session(request: CreateSessionRequest):
    """
    Create a new research session.

    Initiates a deep research session for the given query.
    """
    session_id = uuid4()
    now = datetime.utcnow()

    session = {
        "id": session_id,
        "session_name": request.session_name or f"Research-{session_id.hex[:8]}",
        "research_query": request.research_query,
        "config": request.config,
        "status": "active",
        "phase": ResearchPhase.SCOPING,
        "progress_percentage": 0,
        "results": None,
        "created_at": now,
        "updated_at": now,
        "documents_processed": 0,
        "entities_found": 0,
        "evidence_collected": 0,
        "current_task": "Initializing research session",
    }

    _sessions[session_id] = session

    logger.info(
        "Research session created",
        session_id=str(session_id),
        query=request.research_query[:100],
    )

    return SessionResponse(
        id=session_id,
        session_name=session["session_name"],
        research_query=session["research_query"],
        status=session["status"],
        phase=session["phase"],
        progress_percentage=session["progress_percentage"],
        created_at=session["created_at"],
        updated_at=session["updated_at"],
    )


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: UUID):
    """Get research session details."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    return SessionResponse(
        id=session["id"],
        session_name=session["session_name"],
        research_query=session["research_query"],
        status=session["status"],
        phase=session["phase"],
        progress_percentage=session["progress_percentage"],
        created_at=session["created_at"],
        updated_at=session["updated_at"],
    )


@router.get("/sessions/{session_id}/status", response_model=SessionStatusResponse)
async def get_session_status(session_id: UUID):
    """Get detailed session status."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    return SessionStatusResponse(
        id=session["id"],
        status=session["status"],
        phase=session["phase"],
        progress_percentage=session["progress_percentage"],
        current_task=session.get("current_task"),
        documents_processed=session.get("documents_processed", 0),
        entities_found=session.get("entities_found", 0),
        evidence_collected=session.get("evidence_collected", 0),
    )


@router.get("/sessions/{session_id}/results")
async def get_session_results(session_id: UUID):
    """Get research session results."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]

    if session["status"] != "completed":
        return {
            "session_id": str(session_id),
            "status": session["status"],
            "phase": session["phase"].value if session["phase"] else None,
            "progress": session["progress_percentage"],
            "message": "Research session not yet completed",
        }

    return {
        "session_id": str(session_id),
        "status": "completed",
        "results": session.get("results", {}),
        "summary": session.get("summary", ""),
        "documents_processed": session["documents_processed"],
        "entities_found": session["entities_found"],
        "evidence_collected": session["evidence_collected"],
    }


@router.post("/sessions/{session_id}/pause")
async def pause_session(session_id: UUID):
    """Pause a running research session."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    if session["status"] != "active":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot pause session with status: {session['status']}",
        )

    session["status"] = "paused"
    session["updated_at"] = datetime.utcnow()

    return {"message": "Session paused", "session_id": str(session_id)}


@router.post("/sessions/{session_id}/resume")
async def resume_session(session_id: UUID):
    """Resume a paused research session."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    if session["status"] != "paused":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot resume session with status: {session['status']}",
        )

    session["status"] = "active"
    session["updated_at"] = datetime.utcnow()

    return {"message": "Session resumed", "session_id": str(session_id)}


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: UUID):
    """Delete a research session."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    del _sessions[session_id]
    return {"message": "Session deleted", "session_id": str(session_id)}


@router.get("/sessions")
async def list_sessions(
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """List research sessions."""
    sessions = list(_sessions.values())

    # Filter by status if provided
    if status:
        sessions = [s for s in sessions if s["status"] == status]

    # Sort by created_at descending
    sessions.sort(key=lambda x: x["created_at"], reverse=True)

    # Paginate
    total = len(sessions)
    sessions = sessions[offset : offset + limit]

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "sessions": [
            SessionResponse(
                id=s["id"],
                session_name=s["session_name"],
                research_query=s["research_query"],
                status=s["status"],
                phase=s["phase"],
                progress_percentage=s["progress_percentage"],
                created_at=s["created_at"],
                updated_at=s["updated_at"],
            )
            for s in sessions
        ],
    }
