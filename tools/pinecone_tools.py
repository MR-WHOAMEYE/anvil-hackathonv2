"""
NEXUS — Real Pinecone vector tools.

Stores and queries fix pattern embeddings in a real Pinecone index.
"""

from __future__ import annotations
from pinecone import Pinecone
from nexus.config import get_settings
from nexus.tracing.structured_logger import get_logger

logger = get_logger("pinecone_tools")


class PineconeTools:
    def __init__(self):
        settings = get_settings()
        self.pc = Pinecone(api_key=settings.pinecone_api_key)
        self.index_name = settings.pinecone_index_name
        self._index = None

    @property
    def index(self):
        if self._index is None:
            self._index = self.pc.Index(self.index_name)
        return self._index

    def store_pattern(self, job_id: str, embedding: list[float], metadata: dict) -> None:
        """Upsert a fix pattern vector into real Pinecone."""
        vector_id = f"fix-{job_id}"
        self.index.upsert(vectors=[{
            "id": vector_id,
            "values": embedding,
            "metadata": metadata,
        }])
        logger.info("pinecone_upserted", vector_id=vector_id)

    def query_similar(self, embedding: list[float], language: str | None = None,
                      top_k: int = 3) -> list[dict]:
        """Query for similar fix patterns from real Pinecone."""
        filter_dict = {"test_passed": True}
        if language:
            filter_dict["language"] = language

        results = self.index.query(
            vector=embedding, filter=filter_dict,
            top_k=top_k, include_metadata=True,
        )
        matches = []
        for m in results.get("matches", []):
            matches.append({
                "id": m["id"], "score": m["score"],
                "metadata": m.get("metadata", {}),
            })
        logger.info("pinecone_queried", matches=len(matches), language=language)
        return matches

    def delete_pattern(self, job_id: str) -> None:
        self.index.delete(ids=[f"fix-{job_id}"])
