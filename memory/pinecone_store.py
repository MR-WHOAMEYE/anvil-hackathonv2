"""
NEXUS — Pinecone index initialization and management.

Creates the nexus-fix-patterns index if it doesn't exist.
Uses real Pinecone API — no mocks.
"""

from __future__ import annotations
from pinecone import Pinecone, ServerlessSpec
from nexus.config import get_settings
from nexus.tracing.structured_logger import get_logger

logger = get_logger("pinecone_store")

EMBEDDING_DIMENSION = 1536  # OpenAI text-embedding-3-small


def init_pinecone_index() -> None:
    """Create the Pinecone index if it doesn't exist."""
    settings = get_settings()
    pc = Pinecone(api_key=settings.pinecone_api_key)
    existing = [idx.name for idx in pc.list_indexes()]

    if settings.pinecone_index_name not in existing:
        logger.info("creating_pinecone_index", name=settings.pinecone_index_name)
        pc.create_index(
            name=settings.pinecone_index_name,
            dimension=EMBEDDING_DIMENSION,
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region=settings.pinecone_environment),
        )
        logger.info("pinecone_index_created", name=settings.pinecone_index_name)
    else:
        logger.info("pinecone_index_exists", name=settings.pinecone_index_name)


def get_pinecone_index():
    settings = get_settings()
    pc = Pinecone(api_key=settings.pinecone_api_key)
    return pc.Index(settings.pinecone_index_name)
