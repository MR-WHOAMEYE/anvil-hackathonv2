"""
NEXUS — User ORM model.

GitHub tokens are encrypted at rest using Fernet symmetric encryption.
Tokens are NEVER logged or returned in API responses.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, BigInteger, DateTime, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from cryptography.fernet import Fernet

from nexus.models.database import Base
from nexus.config import get_settings


def _get_fernet() -> Fernet:
    return Fernet(get_settings().encryption_key.encode())


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    github_id = Column(BigInteger, unique=True, nullable=False, index=True)
    github_login = Column(String(255), nullable=False)
    github_token_encrypted = Column(Text, nullable=False)  # Fernet-encrypted
    avatar_url = Column(Text, nullable=True)
    email = Column(String(320), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_login = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Relationships
    repos = relationship("Repo", back_populates="user", cascade="all, delete-orphan")

    # ── Token encryption helpers ────────────────────────────
    @staticmethod
    def encrypt_token(plain_token: str) -> str:
        """Encrypt a GitHub token for storage."""
        return _get_fernet().encrypt(plain_token.encode()).decode()

    @staticmethod
    def decrypt_token(encrypted_token: str) -> str:
        """Decrypt a stored GitHub token for API calls."""
        return _get_fernet().decrypt(encrypted_token.encode()).decode()

    @property
    def github_token(self) -> str:
        """Convenience property — decrypts on read."""
        return self.decrypt_token(self.github_token_encrypted)

    @github_token.setter
    def github_token(self, plain_token: str) -> None:
        """Convenience setter — encrypts on write."""
        self.github_token_encrypted = self.encrypt_token(plain_token)

    def __repr__(self) -> str:
        return f"<User {self.github_login} (id={self.id})>"
