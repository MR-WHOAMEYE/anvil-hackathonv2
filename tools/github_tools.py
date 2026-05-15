"""
NEXUS — Real GitHub tools via PyGithub.

Every operation creates REAL branches, REAL commits, REAL pull requests
on actual GitHub repos. Zero mocks.
"""

from __future__ import annotations

import base64
from typing import Optional

from github import Github, GithubException
from github.Repository import Repository
from github.PullRequest import PullRequest
from github.ContentFile import ContentFile

from nexus.tracing.structured_logger import get_logger

logger = get_logger("github_tools")


class GitHubTools:
    """Wrapper around PyGithub for NEXUS operations."""

    def __init__(self, access_token: str):
        self.gh = Github(access_token, per_page=100)
        self._token = access_token

    # ── Repository access ───────────────────────────────────
    def get_repo(self, full_name: str) -> Repository:
        """Get a real GitHub repo by owner/name."""
        return self.gh.get_repo(full_name)

    def list_user_repos(self) -> list[dict]:
        """List all repos accessible to the authenticated user."""
        repos = []
        for repo in self.gh.get_user().get_repos(sort="updated"):
            repos.append({
                "id": repo.id,
                "full_name": repo.full_name,
                "default_branch": repo.default_branch,
                "language": repo.language,
                "private": repo.private,
                "updated_at": repo.updated_at.isoformat() if repo.updated_at else None,
            })
        return repos

    # ── File operations ─────────────────────────────────────
    def get_file_content(self, full_name: str, path: str, ref: str | None = None) -> str:
        """Read a file's content from a real repo."""
        repo = self.get_repo(full_name)
        kwargs = {"ref": ref} if ref else {}
        content: ContentFile = repo.get_contents(path, **kwargs)
        if isinstance(content, list):
            raise ValueError(f"{path} is a directory, not a file")
        return base64.b64decode(content.content).decode("utf-8")

    def list_files(self, full_name: str, path: str = "", ref: str | None = None) -> list[dict]:
        """List files in a directory of a real repo."""
        repo = self.get_repo(full_name)
        kwargs = {"ref": ref} if ref else {}
        contents = repo.get_contents(path, **kwargs)
        if not isinstance(contents, list):
            contents = [contents]
        return [
            {"path": c.path, "type": c.type, "size": c.size, "sha": c.sha}
            for c in contents
        ]

    # ── Branch operations ───────────────────────────────────
    def create_branch(self, full_name: str, branch_name: str, base_branch: str = "main") -> str:
        """Create a REAL branch on GitHub. Returns the branch ref."""
        repo = self.get_repo(full_name)
        base_ref = repo.get_branch(base_branch)
        ref = repo.create_git_ref(
            ref=f"refs/heads/{branch_name}",
            sha=base_ref.commit.sha,
        )
        logger.info("branch_created", repo=full_name, branch=branch_name, sha=base_ref.commit.sha)
        return ref.ref

    def branch_exists(self, full_name: str, branch_name: str) -> bool:
        """Check if a branch already exists (idempotency guard)."""
        repo = self.get_repo(full_name)
        try:
            repo.get_branch(branch_name)
            return True
        except GithubException:
            return False

    # ── Commit operations ───────────────────────────────────
    def commit_file(
        self,
        full_name: str,
        branch: str,
        path: str,
        content: str,
        message: str,
    ) -> str:
        """Create or update a REAL file on a REAL branch. Returns commit SHA."""
        repo = self.get_repo(full_name)
        try:
            existing = repo.get_contents(path, ref=branch)
            result = repo.update_file(
                path=path,
                message=message,
                content=content,
                sha=existing.sha,
                branch=branch,
            )
        except GithubException:
            result = repo.create_file(
                path=path,
                message=message,
                content=content,
                branch=branch,
            )
        sha = result["commit"].sha
        logger.info("file_committed", repo=full_name, path=path, branch=branch, sha=sha)
        return sha

    def commit_multiple_files(
        self,
        full_name: str,
        branch: str,
        files: dict[str, str],
        message: str,
    ) -> str:
        """Commit multiple files in separate commits. Returns last commit SHA."""
        sha = ""
        for path, content in files.items():
            sha = self.commit_file(full_name, branch, path, content, message)
        return sha

    # ── Pull Request operations ─────────────────────────────
    def check_existing_pr(self, full_name: str, head_branch: str) -> Optional[PullRequest]:
        """
        Idempotency check: return existing open PR for this branch, or None.
        Prevents duplicate PRs on re-runs.
        """
        repo = self.get_repo(full_name)
        pulls = repo.get_pulls(state="open", head=f"{repo.owner.login}:{head_branch}")
        for pr in pulls:
            return pr
        return None

    def open_pr(
        self,
        full_name: str,
        title: str,
        body: str,
        head_branch: str,
        base_branch: str = "main",
    ) -> dict:
        """
        Open a REAL pull request on GitHub.
        Returns {url, number, html_url, state}.
        Idempotent: returns existing PR if one already exists for this branch.
        """
        existing = self.check_existing_pr(full_name, head_branch)
        if existing:
            logger.info("pr_already_exists", repo=full_name, pr_number=existing.number)
            return {
                "url": existing.html_url,
                "number": existing.number,
                "html_url": existing.html_url,
                "state": existing.state,
                "created": False,
            }

        repo = self.get_repo(full_name)
        pr = repo.create_pull(
            title=title,
            body=body,
            head=head_branch,
            base=base_branch,
        )
        logger.info("pr_opened", repo=full_name, pr_number=pr.number, url=pr.html_url)
        return {
            "url": pr.html_url,
            "number": pr.number,
            "html_url": pr.html_url,
            "state": pr.state,
            "created": True,
        }

    def merge_pr(self, full_name: str, pr_number: int, merge_method: str = "squash") -> bool:
        """Merge a REAL pull request. Returns True if merged."""
        repo = self.get_repo(full_name)
        pr = repo.get_pull(pr_number)
        if pr.merged:
            logger.info("pr_already_merged", repo=full_name, pr_number=pr_number)
            return True
        try:
            pr.merge(merge_method=merge_method)
            logger.info("pr_merged", repo=full_name, pr_number=pr_number)
            return True
        except GithubException as e:
            logger.error("pr_merge_failed", repo=full_name, pr_number=pr_number, error=str(e))
            return False

    # ── Issue access ────────────────────────────────────────
    def get_issue(self, full_name: str, issue_number: int) -> dict:
        """Fetch a real GitHub issue."""
        repo = self.get_repo(full_name)
        issue = repo.get_issue(issue_number)
        return {
            "number": issue.number,
            "title": issue.title,
            "body": issue.body or "",
            "labels": [l.name for l in issue.labels],
            "state": issue.state,
            "created_at": issue.created_at.isoformat(),
        }

    def list_issues(self, full_name: str, labels: list[str] | None = None, state: str = "open") -> list[dict]:
        """List real issues, optionally filtered by labels."""
        repo = self.get_repo(full_name)
        kwargs = {"state": state}
        if labels:
            kwargs["labels"] = [repo.get_label(l) for l in labels]
        issues = repo.get_issues(**kwargs)
        return [
            {
                "number": i.number,
                "title": i.title,
                "labels": [l.name for l in i.labels],
                "created_at": i.created_at.isoformat(),
            }
            for i in issues[:50]
        ]
