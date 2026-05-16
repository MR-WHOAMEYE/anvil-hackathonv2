"""
NEXUS — Fix pattern embedding and indexing.

Uses NVIDIA NV-Embed via OpenAI-compatible API for real vector embeddings.
Stores/queries via real Pinecone index.
"""

from __future__ import annotations
from openai import OpenAI
from nexus.config import get_settings
from nexus.tools.pinecone_tools import PineconeTools
from nexus.tracing.structured_logger import get_logger

logger = get_logger("pattern_index")


class PatternIndex:
    def __init__(self):
        settings = get_settings()
        self.client = OpenAI(
            base_url=settings.nvidia_base_url,
            api_key=settings.nvidia_api_key,
        )
        self.embed_model = settings.nvidia_embed_model
        self.pinecone = PineconeTools()

    def _embed(self, text: str) -> list[float]:
        """Generate a real embedding via NVIDIA NV-Embed API."""
        try:
            response = self.client.embeddings.create(
                input=[text],
                model=self.embed_model,
                encoding_format="float",
                extra_body={"input_type": "query", "truncate": "NONE"},
            )
            if not response.data or len(response.data) == 0:
                logger.error("embedding_empty_response", text=text[:100])
                # Return zero vector as fallback (4096 dims to match NVIDIA nv-embed-v1)
                return [0.0] * 4096
            return response.data[0].embedding
        except Exception as e:
            logger.error("embedding_generation_failed", error=str(e), text=text[:100])
            # Return zero vector as fallback to prevent activity failure (4096 dims to match NVIDIA nv-embed-v1)
            return [0.0] * 4096

    def store_fix(self, job_id: str, repo_name: str, issue_type: str,
                  language: str, fix_description: str, confidence: float,
                  sandbox_passed: bool) -> None:
        """Embed and store a fix pattern in Pinecone."""
        text = f"{issue_type} {language} {fix_description}"
        embedding = self._embed(text)
        self.pinecone.store_pattern(
            job_id=job_id, embedding=embedding,
            metadata={
                "repo": repo_name, "issue_type": issue_type,
                "language": language, "fix_description": fix_description,
                "confidence": confidence, "test_passed": sandbox_passed,
            },
        )
        logger.info("pattern_stored", job_id=job_id, issue_type=issue_type)

    def find_similar(self, issue_type: str, language: str,
                     description: str, top_k: int = 3) -> list[dict]:
        """Find similar past fixes from Pinecone memory."""
        text = f"{issue_type} {language} {description}"
        embedding = self._embed(text)
        return self.pinecone.query_similar(embedding, language=language, top_k=top_k)

    def store_failure(self, job_id: str, repo_name: str, issue_type: str,
                      language: str, description: str) -> None:
        """Store a failed fix pattern (test_passed=False) to learn from failures."""
        text = f"FAILED: {issue_type} {language} {description}"
        embedding = self._embed(text)
        self.pinecone.store_pattern(
            job_id=f"{job_id}-fail", embedding=embedding,
            metadata={
                "repo": repo_name, "issue_type": issue_type,
                "language": language, "fix_description": description,
                "confidence": 0.0, "test_passed": False,
            },
        )
