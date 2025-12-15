"""
Celery application configuration for LIDAR Research Agent.

Defines task queues, routing, and schedules for:
- Document crawling
- Content processing
- Embedding generation
- Entity extraction
"""

from celery import Celery
from celery.schedules import crontab

from src.core.config import settings

# Create Celery app
celery_app = Celery(
    "lidar_research",
    broker=settings.celery.broker_url,
    backend=settings.celery.result_backend,
)

# Configure Celery
celery_app.conf.update(
    task_serializer=settings.celery.task_serializer,
    result_serializer=settings.celery.result_serializer,
    accept_content=settings.celery.accept_content,
    timezone=settings.celery.timezone,
    task_acks_late=settings.celery.task_acks_late,
    task_reject_on_worker_lost=settings.celery.task_reject_on_worker_lost,
    worker_prefetch_multiplier=settings.celery.worker_prefetch_multiplier,

    # Task routes
    task_routes={
        "src.tasks.crawl_tasks.*": {"queue": "crawl"},
        "src.tasks.process_tasks.*": {"queue": "process"},
        "src.tasks.embed_tasks.*": {"queue": "embed"},
    },

    # Rate limits
    task_annotations={
        "src.tasks.crawl_tasks.crawl_url": {"rate_limit": "10/s"},
        "src.tasks.crawl_tasks.crawl_academic": {"rate_limit": "1/3s"},
        "src.tasks.embed_tasks.embed_batch": {"rate_limit": "100/m"},
    },

    # Result expiration
    result_expires=86400,  # 24 hours

    # Worker settings
    worker_concurrency=4,
    worker_max_tasks_per_child=1000,
)

# Beat schedule (periodic tasks)
celery_app.conf.beat_schedule = {
    # Crawl manufacturer sites daily
    "crawl-manufacturers-daily": {
        "task": "src.tasks.crawl_tasks.crawl_source_category",
        "schedule": crontab(hour=2, minute=0),  # 2 AM
        "args": ("manufacturers",),
    },

    # Crawl patent databases daily
    "crawl-patents-daily": {
        "task": "src.tasks.crawl_tasks.crawl_source_category",
        "schedule": crontab(hour=3, minute=0),  # 3 AM
        "args": ("patents",),
    },

    # Crawl news every 6 hours
    "crawl-news-periodic": {
        "task": "src.tasks.crawl_tasks.crawl_source_category",
        "schedule": crontab(hour="*/6", minute=30),
        "args": ("news",),
    },

    # Crawl academic sources weekly
    "crawl-academic-weekly": {
        "task": "src.tasks.crawl_tasks.crawl_source_category",
        "schedule": crontab(hour=4, minute=0, day_of_week=0),  # Sunday 4 AM
        "args": ("academic",),
    },

    # Process pending documents every 15 minutes
    "process-pending-documents": {
        "task": "src.tasks.process_tasks.process_pending_documents",
        "schedule": crontab(minute="*/15"),
    },

    # Update confidence scores daily
    "update-confidence-scores": {
        "task": "src.tasks.process_tasks.update_confidence_scores",
        "schedule": crontab(hour=5, minute=0),  # 5 AM
    },

    # Cleanup old tasks weekly
    "cleanup-old-tasks": {
        "task": "src.tasks.process_tasks.cleanup_old_data",
        "schedule": crontab(hour=6, minute=0, day_of_week=6),  # Saturday 6 AM
    },
}

# Auto-discover tasks
celery_app.autodiscover_tasks([
    "src.tasks.crawl_tasks",
    "src.tasks.process_tasks",
    "src.tasks.embed_tasks",
])
