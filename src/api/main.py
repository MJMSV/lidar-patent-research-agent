"""
FastAPI application for LIDAR Research Agent.

Provides REST API for:
- Research sessions
- Entity and evidence queries
- Claim chart generation
- Search operations
"""

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.core.config import settings
from src.db.postgres import close_db, init_db
from src.db.qdrant_manager import initialize_qdrant
from src.db.redis_client import close_redis, get_redis

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    logger.info("Starting LIDAR Research Agent API")

    try:
        # Initialize databases
        await init_db()
        logger.info("PostgreSQL connected")

        await initialize_qdrant()
        logger.info("Qdrant initialized")

        await get_redis()
        logger.info("Redis connected")

    except Exception as e:
        logger.error("Startup failed", error=str(e))
        raise

    yield

    # Shutdown
    logger.info("Shutting down LIDAR Research Agent API")
    await close_db()
    await close_redis()


# Create FastAPI app
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Deep research agent for LIDAR automotive domain with patent claim chart generation",
    lifespan=lifespan,
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.api.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Routes
# =============================================================================

# Import routes after app creation to avoid circular imports
from src.api.routes import agent, claim_charts, patents, research, search, patent_analysis


# Include routers
app.include_router(search.router, prefix="/api/v1/search", tags=["Search"])
app.include_router(research.router, prefix="/api/v1/research", tags=["Research"])
app.include_router(claim_charts.router, prefix="/api/v1/claim-charts", tags=["Claim Charts"])
app.include_router(patents.router, prefix="/api/v1/patents", tags=["Patents"])
app.include_router(agent.router, prefix="/api/v1/agent", tags=["Agent"])
app.include_router(patent_analysis.router, prefix="/api/v1/patent-analysis", tags=["Patent Analysis"])


# =============================================================================
# Health Check
# =============================================================================


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": settings.app_name,
        "version": settings.app_version,
    }


@app.get("/health/detailed")
async def detailed_health_check():
    """Detailed health check with component status."""
    from src.services.llm_client import check_llm_ready, get_active_provider, get_provider_info

    status = {
        "status": "healthy",
        "service": settings.app_name,
        "version": settings.app_version,
        "components": {},
    }

    # Check PostgreSQL
    try:
        from src.db.postgres import get_session_context

        async with get_session_context() as session:
            await session.execute("SELECT 1")
        status["components"]["postgresql"] = "connected"
    except Exception as e:
        status["components"]["postgresql"] = f"error: {e}"
        status["status"] = "degraded"

    # Check Qdrant
    try:
        from src.db.qdrant_manager import get_qdrant_manager

        manager = get_qdrant_manager()
        collections = manager.client.get_collections()
        status["components"]["qdrant"] = f"connected ({len(collections.collections)} collections)"
    except Exception as e:
        status["components"]["qdrant"] = f"error: {e}"
        status["status"] = "degraded"

    # Check Redis
    try:
        redis = await get_redis()
        await redis.ping()
        status["components"]["redis"] = "connected"
    except Exception as e:
        status["components"]["redis"] = f"error: {e}"
        status["status"] = "degraded"

    # Check LLM provider (Ollama or OpenRouter)
    try:
        provider = get_active_provider()
        llm_ready = await check_llm_ready()
        provider_info = get_provider_info()
        status["components"]["llm"] = {
            "provider": provider,
            "status": "ready" if llm_ready else "not ready",
            "supervisor_model": provider_info["supervisor_model"],
            "worker_model": provider_info["worker_model"],
        }
        if not llm_ready:
            status["status"] = "degraded"
    except Exception as e:
        status["components"]["llm"] = f"error: {e}"
        status["status"] = "degraded"

    return status


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "LIDAR Research Agent API",
        "version": settings.app_version,
        "docs": "/docs",
        "health": "/health",
    }
