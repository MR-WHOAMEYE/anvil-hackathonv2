"""Initial schema — all core NEXUS tables.

Revision ID: 001_initial
Revises: None
Create Date: 2024-12-01 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY

revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── users ───────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("github_id", sa.BigInteger, unique=True, nullable=False),
        sa.Column("github_login", sa.String(255), nullable=False),
        sa.Column("github_token_encrypted", sa.Text, nullable=False),
        sa.Column("avatar_url", sa.Text, nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("last_login", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_users_github_id", "users", ["github_id"])

    # ── repos ───────────────────────────────────────────────
    op.create_table(
        "repos",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("github_repo_id", sa.BigInteger, unique=True, nullable=False),
        sa.Column("full_name", sa.String(512), nullable=False),
        sa.Column("default_branch", sa.String(128), server_default="main"),
        sa.Column("is_active", sa.Boolean, server_default=sa.text("true")),
        sa.Column("auto_merge", sa.Boolean, server_default=sa.text("false")),
        sa.Column("slack_webhook_url", sa.Text, nullable=True),
        sa.Column("scan_frequency", sa.String(32), server_default="daily"),
        sa.Column("languages", ARRAY(sa.Text), server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_repos_user_id", "repos", ["user_id"])
    op.create_index("ix_repos_github_repo_id", "repos", ["github_repo_id"])

    # ── jobs ────────────────────────────────────────────────
    op.create_table(
        "jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("repo_id", UUID(as_uuid=True), sa.ForeignKey("repos.id"), nullable=False),
        sa.Column("job_type", sa.String(64), nullable=False),
        sa.Column("trigger", sa.String(64), nullable=False),
        sa.Column("status", sa.String(64), server_default="pending"),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("hypothesis", sa.Text, nullable=True),
        sa.Column("fix_branch", sa.String(256), nullable=True),
        sa.Column("pr_url", sa.Text, nullable=True),
        sa.Column("pr_number", sa.Integer, nullable=True),
        sa.Column("sandbox_result", JSONB, nullable=True),
        sa.Column("omium_trace_id", sa.String(256), nullable=True),
        sa.Column("slack_ts", sa.String(128), nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_jobs_repo_id", "jobs", ["repo_id"])
    op.create_index("ix_jobs_status", "jobs", ["status"])

    # ── sandbox_runs ────────────────────────────────────────
    op.create_table(
        "sandbox_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("job_id", UUID(as_uuid=True), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("container_id", sa.String(128), nullable=True),
        sa.Column("image_used", sa.String(256), nullable=True),
        sa.Column("test_command", sa.Text, nullable=True),
        sa.Column("exit_code", sa.Integer, nullable=True),
        sa.Column("stdout", sa.Text, nullable=True),
        sa.Column("stderr", sa.Text, nullable=True),
        sa.Column("screenshot_path", sa.Text, nullable=True),
        sa.Column("passed", sa.Boolean, nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_sandbox_runs_job_id", "sandbox_runs", ["job_id"])

    # ── fix_patterns ────────────────────────────────────────
    op.create_table(
        "fix_patterns",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("pinecone_id", sa.String(256), unique=True, nullable=True),
        sa.Column("repo_id", UUID(as_uuid=True), sa.ForeignKey("repos.id"), nullable=True),
        sa.Column("issue_type", sa.String(128), nullable=False),
        sa.Column("language", sa.String(64), nullable=True),
        sa.Column("code_before", sa.Text, nullable=True),
        sa.Column("code_after", sa.Text, nullable=True),
        sa.Column("fix_description", sa.Text, nullable=True),
        sa.Column("test_result", sa.Boolean, nullable=True),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("metadata", JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    # ── clone_reports ────────────────────────────────────────
    op.create_table(
        "clone_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("job_id", UUID(as_uuid=True), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("repo_id", UUID(as_uuid=True), sa.ForeignKey("repos.id"), nullable=False),
        sa.Column("trigger", sa.String(64), nullable=False, server_default="manual"),
        sa.Column("commit_sha", sa.String(64), nullable=True),
        sa.Column("branch", sa.String(256), nullable=True),
        sa.Column("status", sa.String(64), nullable=False, server_default="pending"),
        sa.Column("report", JSONB, nullable=True),
        sa.Column("report_md", sa.Text, nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_clone_reports_job_id", "clone_reports", ["job_id"])
    op.create_index("ix_clone_reports_status", "clone_reports", ["status"])


def downgrade() -> None:
    op.drop_table("clone_reports")
    op.drop_table("fix_patterns")
    op.drop_table("sandbox_runs")
    op.drop_table("jobs")
    op.drop_table("repos")
    op.drop_table("users")
