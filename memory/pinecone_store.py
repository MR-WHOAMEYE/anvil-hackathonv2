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

EMBEDDING_DIMENSION = 4096  # NVIDIA nv-embed-v1


def init_pinecone_index() -> None:
    """Create/recreate the Pinecone index with correct dimensions."""
    settings = get_settings()
    pc = Pinecone(api_key=settings.pinecone_api_key)
    existing = {idx.name: idx for idx in pc.list_indexes()}

    if settings.pinecone_index_name in existing:
        # Check if existing index has correct dimension
        idx = existing[settings.pinecone_index_name]
        if idx.dimension != EMBEDDING_DIMENSION:
            logger.warning(
                "dimension_mismatch_recreating",
                name=settings.pinecone_index_name,
                existing_dim=idx.dimension,
                required_dim=EMBEDDING_DIMENSION,
            )
            # Delete old index and recreate with correct dimensions
            pc.delete_index(settings.pinecone_index_name)
            pc.create_index(
                name=settings.pinecone_index_name,
                dimension=EMBEDDING_DIMENSION,
                metric="cosine",
                spec=ServerlessSpec(cloud="aws", region=settings.pinecone_environment),
            )
            logger.info("pinecone_index_recreated", name=settings.pinecone_index_name, dimension=EMBEDDING_DIMENSION)
        else:
            logger.info("pinecone_index_exists", name=settings.pinecone_index_name, dimension=EMBEDDING_DIMENSION)
    else:
        logger.info("creating_pinecone_index", name=settings.pinecone_index_name, dimension=EMBEDDING_DIMENSION)
        pc.create_index(
            name=settings.pinecone_index_name,
            dimension=EMBEDDING_DIMENSION,
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region=settings.pinecone_environment),
        )
        logger.info("pinecone_index_created", name=settings.pinecone_index_name, dimension=EMBEDDING_DIMENSION)


def get_pinecone_index():
    settings = get_settings()
    pc = Pinecone(api_key=settings.pinecone_api_key)
    return pc.Index(settings.pinecone_index_name)
