"""
NEXUS — Temporal activities.

Each activity is a unit of work that Temporal can retry independently.
Activities use real APIs — zero mocks.
"""

from __future__ import annotations
from datetime import datetime, timezone
from temporalio import activity
from nexus.tracing.structured_logger import get_logger
from nexus.tracing.omium_client import OmiumSpan

# ── Compatibility patch ─────────────────────────────────────
# langchain-core 0.3.x internally reads `langchain.debug` via get_debug().
# langchain 1.x removed this attribute. Patch it back so the callback
# manager doesn't crash when omium wraps LangGraph stream/invoke calls.
import importlib
try:
    import langchain as _lc
    if not hasattr(_lc, "debug"):
        _lc.debug = False
    if not hasattr(_lc, "verbose"):
        _lc.verbose = False
except ImportError:
    pass

logger = get_logger("activities")


@activity.defn
async def investigate_activity(job_id: str, repo_name: str, default_branch: str,
                               github_token: str, job_type: str, context: dict) -> dict:
    """Phase 1: Investigate the issue using the appropriate agent."""
    from nexus.agents.bug_fix_agent import BugFixAgent
    from nexus.agents.security_agent import SecurityAgent
    from nexus.agents.dependency_agent import DependencyAgent

    logger.info("investigate_start", job_id=job_id, repo=repo_name, job_type=job_type)

    try:
        ctx = {
            "github_token": github_token,
            "default_branch": default_branch,
            "language": context.get("language", "python"),
            "issue_title": context.get("issue_title", f"Automated {job_type}"),
            "issue_body": context.get("issue_body", ""),
        }

        agents = {
            "bug_fix": BugFixAgent,
            "security": SecurityAgent,
            "dependency": DependencyAgent,
        }

        agent_cls = agents.get(job_type, BugFixAgent)
        agent = agent_cls(job_id=job_id, repo_name=repo_name)
        result = await agent.run(ctx)

        logger.info("investigate_complete", job_id=job_id, status=result.get("status"))
        return result
    except KeyError as e:
        logger.error("investigate_missing_context", job_id=job_id, missing_key=str(e))
        return {"status": "failed", "error": f"Missing context key: {e}"}
    except Exception as e:
        logger.error("investigate_activity_failed", job_id=job_id, error=str(e), error_type=type(e).__name__)
        return {"status": "failed", "error": str(e)}


@activity.defn
async def update_job_status_activity(job_id: str, status: str,
                                     extra: dict | None = None) -> None:
    """Update job status in PostgreSQL."""
    from nexus.models.database import SessionLocal
    from nexus.models.job import Job

    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job:
            job.status = status
            job.updated_at = datetime.now(timezone.utc)
            if extra:
                if "confidence" in extra:
                    job.confidence = extra["confidence"]
                if "pr_url" in extra:
                    job.pr_url = extra["pr_url"]
                if "pr_number" in extra:
                    job.pr_number = extra["pr_number"]
                if "fix_branch" in extra:
                    job.fix_branch = extra["fix_branch"]
                if "sandbox_result" in extra:
                    job.sandbox_result = extra["sandbox_result"]
                if "error_message" in extra:
                    job.error_message = extra["error_message"]
                if "hypothesis" in extra:
                    job.hypothesis = extra["hypothesis"]
                if "omium_trace_id" in extra:
                    job.omium_trace_id = extra["omium_trace_id"]
            if status in ("merged", "failed", "escalated"):
                job.resolved_at = datetime.now(timezone.utc)
            db.commit()
            logger.info("job_status_updated", job_id=job_id, status=status)
    finally:
        db.close()


@activity.defn
async def notify_activity(job_id: str, repo_name: str, webhook_url: str | None,
                          pr_data: dict, job_type: str, confidence: float,
                          sandbox_passed: bool) -> None:
    """Send real Slack notification."""
    from nexus.tools.slack_tools import SlackTools

    try:
        slack = SlackTools()
        slack.post_pr_notification(
            webhook_url=webhook_url,
            repo_name=repo_name,
            job_type=job_type,
            pr_url=pr_data.get("url", ""),
            pr_number=pr_data.get("number", 0),
            confidence=confidence,
            sandbox_passed=sandbox_passed,
            branch_name=pr_data.get("branch", "nexus/fix"),
        )
        logger.info("slack_notification_sent", job_id=job_id)
    except Exception as e:
        logger.warning("slack_notification_failed", job_id=job_id, error=str(e))
        # Don't fail the workflow — notification is non-critical
        pass


@activity.defn
async def get_repo_config_activity(repo_id: str) -> dict:
    """Fetch repo config from PostgreSQL."""
    from nexus.models.database import SessionLocal
    from nexus.models.repo import Repo

    db = SessionLocal()
    try:
        repo = db.query(Repo).filter(Repo.id == repo_id).first()
        if repo:
            return {
                "auto_merge": repo.auto_merge,
                "slack_webhook_url": repo.slack_webhook_url,
                "full_name": repo.full_name,
                "default_branch": repo.default_branch,
            }
        return {}
    finally:
        db.close()


@activity.defn
async def merge_pr_activity(repo_name: str, pr_number: int, github_token: str) -> bool:
    """Merge a real PR on GitHub (only if auto_merge is enabled)."""
    from nexus.tools.github_tools import GitHubTools

    try:
        gh = GitHubTools(github_token)
        result = gh.merge_pr(repo_name, pr_number)
        logger.info("pr_merged", repo=repo_name, pr_number=pr_number, success=result)
        return result
    except Exception as e:
        logger.error("merge_pr_failed", repo=repo_name, pr_number=pr_number, error=str(e))
        raise


@activity.defn
async def store_pattern_activity(job_id: str, repo_name: str, issue_type: str,
                                 language: str, fix_description: str,
                                 confidence: float, sandbox_passed: bool) -> None:
    """Store fix pattern in Pinecone memory."""
    from nexus.memory.pattern_index import PatternIndex

    try:
        idx = PatternIndex()
        if sandbox_passed:
            idx.store_fix(job_id, repo_name, issue_type, language,
                          fix_description, confidence, sandbox_passed)
        else:
            idx.store_failure(job_id, repo_name, issue_type, language, fix_description)
        logger.info("pattern_stored", job_id=job_id, issue_type=issue_type)
    except Exception as e:
        logger.error("store_pattern_failed", job_id=job_id, error=str(e), error_type=type(e).__name__)
        # Don't fail the workflow — pattern storage is non-critical
        pass


# ─── Clone & Analysis Activities ────────────────────────────────────────────

@activity.defn
async def clone_repo_activity(
    job_id: str, repo_id: str, repo_name: str,
    default_branch: str, github_token: str, trigger: str
) -> dict:
    """
    Phase 0-A: Shallow-clone the repo and create a CloneReport row.
    Returns clone metadata: clone_path, commit_sha, branch, report_id.
    Non-fatal — returns error dict on failure so the job can continue.
    """
    import os
    import tempfile
    import subprocess
    from datetime import datetime, timezone
    from nexus.models.database import SessionLocal
    from nexus.models.clone_report import CloneReport

    db = SessionLocal()
    report = None
    with OmiumSpan("clone_repo", {"job_id": job_id, "repo": repo_name}):
        try:
            # Create the report row
            report = CloneReport(
                job_id=job_id,
                repo_id=repo_id,
                trigger=trigger,
                status="cloning",
            )
            db.add(report)
            db.commit()
            db.refresh(report)
            report_id = str(report.id)

            clone_dir = tempfile.mkdtemp(prefix=f"nexus_clone_{job_id[:8]}_")
            clone_url = f"https://x-access-token:{github_token}@github.com/{repo_name}.git"

            logger.info("clone_start", job_id=job_id, repo=repo_name, dest=clone_dir)

            result = subprocess.run(
                ["git", "clone", "--depth", "50", "--branch", default_branch,
                 clone_url, clone_dir],
                capture_output=True, text=True, timeout=120,
            )

            if result.returncode != 0:
                raise RuntimeError(f"git clone failed: {result.stderr[:500]}")

            # Get HEAD commit SHA
            sha_result = subprocess.run(
                ["git", "-C", clone_dir, "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=10,
            )
            commit_sha = sha_result.stdout.strip() if sha_result.returncode == 0 else "unknown"

            logger.info("clone_done", job_id=job_id, sha=commit_sha[:8])
            return {
                "clone_path": clone_dir,
                "commit_sha": commit_sha,
                "branch": default_branch,
                "report_id": report_id,
                "error": None,
            }

        except Exception as e:
            logger.warning("clone_failed_non_fatal", job_id=job_id, error=str(e))
            if report:
                try:
                    report.status = "failed"
                    report.error_message = str(e)[:1000]
                    report.completed_at = datetime.now(timezone.utc)
                    db.commit()
                except Exception:
                    pass
            return {
                "clone_path": None,
                "commit_sha": None,
                "branch": default_branch,
                "report_id": str(report.id) if report else None,
                "error": str(e),
            }
        finally:
            db.close()


@activity.defn
async def analyze_repo_activity(job_id: str, clone_data: dict) -> dict:
    """
    Phase 0-B: Walk the cloned directory, detect languages, read manifests,
    collect recent git log + diff stat.
    Non-fatal — returns partial analysis if something fails.
    """
    import os
    import subprocess
    from nexus.models.database import SessionLocal
    from nexus.models.clone_report import CloneReport

    clone_path = clone_data.get("clone_path")
    report_id = clone_data.get("report_id")
    commit_sha = clone_data.get("commit_sha")
    branch = clone_data.get("branch")

    # If clone already failed, skip analysis
    if not clone_path or clone_data.get("error"):
        logger.info("analyze_skipped_clone_failed", job_id=job_id)
        return {"skipped": True, "report_id": report_id}

    db = SessionLocal()
    with OmiumSpan("analyze_repo", {"job_id": job_id}):
        try:
            # Update status
            report = db.query(CloneReport).filter(CloneReport.id == report_id).first()
            if report:
                report.status = "analyzing"
                report.commit_sha = commit_sha
                report.branch = branch
                db.commit()

            # ── Walk file tree ─────────────────────────────────────
            ext_counts: dict[str, int] = {}
            total_files = 0
            tree_lines: list[str] = []
            skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv",
                         "dist", "build", ".mypy_cache", ".pytest_cache"}

            for root, dirs, files in os.walk(clone_path):
                dirs[:] = [d for d in dirs if d not in skip_dirs]
                rel_root = os.path.relpath(root, clone_path)
                depth = rel_root.count(os.sep)
                indent = "  " * depth
                if rel_root != ".":
                    tree_lines.append(f"{indent}📁 {os.path.basename(root)}/")
                for fname in sorted(files):
                    total_files += 1
                    tree_lines.append(f"{'  ' * (depth + 1)}📄 {fname}")
                    ext = os.path.splitext(fname)[1].lower()
                    if ext:
                        ext_counts[ext] = ext_counts.get(ext, 0) + 1

            # Map extensions → language names
            EXT_LANG = {
                ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
                ".jsx": "JavaScript", ".tsx": "TypeScript", ".go": "Go",
                ".rs": "Rust", ".java": "Java", ".rb": "Ruby", ".php": "PHP",
                ".cs": "C#", ".cpp": "C++", ".c": "C", ".swift": "Swift",
                ".kt": "Kotlin", ".scala": "Scala", ".sh": "Shell",
                ".yaml": "YAML", ".yml": "YAML", ".json": "JSON",
                ".html": "HTML", ".css": "CSS", ".md": "Markdown",
            }
            lang_counts: dict[str, int] = {}
            for ext, cnt in ext_counts.items():
                lang = EXT_LANG.get(ext, ext.lstrip(".").upper() or "Other")
                lang_counts[lang] = lang_counts.get(lang, 0) + cnt

            # ── Dependency manifests ───────────────────────────────
            dependencies: dict[str, list[str]] = {}
            manifest_files = {
                "requirements.txt": "python",
                "package.json": "node",
                "go.mod": "go",
                "Cargo.toml": "rust",
                "Gemfile": "ruby",
                "pom.xml": "java",
            }
            for fname, ecosystem in manifest_files.items():
                fpath = os.path.join(clone_path, fname)
                if os.path.exists(fpath):
                    try:
                        with open(fpath, encoding="utf-8", errors="ignore") as f:
                            raw = f.read(4096)
                        lines = [l.strip() for l in raw.splitlines()
                                 if l.strip() and not l.startswith("#")]
                        dependencies[ecosystem] = lines[:50]
                    except Exception:
                        pass

            # ── Git log + diff stat ────────────────────────────────
            git_log = ""
            git_diff_stat = ""
            try:
                log_r = subprocess.run(
                    ["git", "-C", clone_path, "log", "--oneline", "-15"],
                    capture_output=True, text=True, timeout=10,
                )
                git_log = log_r.stdout.strip()
            except Exception:
                pass
            try:
                diff_r = subprocess.run(
                    ["git", "-C", clone_path, "diff", "HEAD~5..HEAD", "--stat"],
                    capture_output=True, text=True, timeout=15,
                )
                git_diff_stat = diff_r.stdout.strip()
            except Exception:
                pass

            # ── File tree (capped at 200 lines for readability) ────
            tree_str = "\n".join(tree_lines[:200])
            if len(tree_lines) > 200:
                tree_str += f"\n  ... and {len(tree_lines) - 200} more files"

            analysis = {
                "total_files": total_files,
                "languages": lang_counts,
                "dependencies": dependencies,
                "git_log": git_log,
                "diff_stat": git_diff_stat,
                "file_tree": tree_str,
                "commit_sha": commit_sha,
                "branch": branch,
            }

            logger.info("analyze_done", job_id=job_id, total_files=total_files,
                        languages=list(lang_counts.keys()))
            return {"analysis": analysis, "report_id": report_id, "skipped": False}

        except Exception as e:
            logger.warning("analyze_failed_non_fatal", job_id=job_id, error=str(e))
            return {"analysis": {}, "report_id": report_id, "skipped": False, "error": str(e)}
        finally:
            db.close()


@activity.defn
async def save_clone_report_activity(job_id: str, analysis_data: dict) -> str | None:
    """
    Phase 0-C: Build the markdown report, persist to clone_reports,
    then delete the temp clone directory.
    Returns report_id on success, None if skipped.
    Non-fatal.
    """
    import os
    import shutil
    from datetime import datetime, timezone
    from nexus.models.database import SessionLocal
    from nexus.models.clone_report import CloneReport

    report_id = analysis_data.get("report_id")
    if not report_id:
        return None

    db = SessionLocal()
    with OmiumSpan("save_clone_report", {"job_id": job_id}):
        try:
            report = db.query(CloneReport).filter(CloneReport.id == report_id).first()
            if not report:
                return None

            analysis = analysis_data.get("analysis", {})
            skipped = analysis_data.get("skipped", False)
            error = analysis_data.get("error")

            if skipped or not analysis:
                # Clone failed earlier — just mark as failed
                report.status = "failed"
                report.error_message = error or "Clone phase failed"
                report.completed_at = datetime.now(timezone.utc)
                db.commit()
                return report_id

            # ── Build markdown report ──────────────────────────────
            commit_sha = analysis.get("commit_sha", "unknown")
            branch = analysis.get("branch", "unknown")
            total_files = analysis.get("total_files", 0)
            languages = analysis.get("languages", {})
            dependencies = analysis.get("dependencies", {})
            git_log = analysis.get("git_log", "")
            diff_stat = analysis.get("diff_stat", "")
            file_tree = analysis.get("file_tree", "")

            # Language breakdown as sorted bar
            lang_sorted = sorted(languages.items(), key=lambda x: x[1], reverse=True)
            lang_table = "\n".join(
                f"| {lang} | {cnt} files |"
                for lang, cnt in lang_sorted[:15]
            )

            # Dependencies section
            dep_sections = ""
            for ecosystem, deps in dependencies.items():
                dep_sections += f"\n### {ecosystem.capitalize()} (`{ecosystem}`)\n```\n"
                dep_sections += "\n".join(deps[:30])
                dep_sections += "\n```\n"

            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            report_md = f"""# 📦 Repo Clone Analysis Report

**Job ID:** `{job_id}`
**Branch:** `{branch}`
**Commit SHA:** `{commit_sha[:12] if commit_sha else 'unknown'}`
**Total Files:** {total_files}
**Generated:** {now_str}

---

## 🌐 Language Breakdown

| Language | Files |
|---|---|
{lang_table}

---

## 📋 Recent Commits (last 15)

```
{git_log or 'No commits found'}
```

---

## 📊 Diff Stat (HEAD~5..HEAD)

```
{diff_stat or 'No recent changes detected'}
```

---

## 📦 Detected Dependencies
{dep_sections or '_No manifest files found_'}

---

## 🗂️ File Tree (top 200 entries)

```
{file_tree or 'Empty repository'}
```
"""

            # ── Persist ───────────────────────────────────────────
            report.report = {
                "commit_sha": commit_sha,
                "branch": branch,
                "total_files": total_files,
                "languages": lang_sorted,
                "dependencies": {k: v[:10] for k, v in dependencies.items()},
                "git_log": git_log[:2000],
                "diff_stat": diff_stat[:2000],
            }
            report.report_md = report_md
            report.status = "done"
            report.completed_at = datetime.now(timezone.utc)
            db.commit()

            logger.info("clone_report_saved", job_id=job_id, report_id=report_id)

        except Exception as e:
            logger.warning("save_clone_report_failed", job_id=job_id, error=str(e))
            try:
                if report:
                    report.status = "failed"
                    report.error_message = str(e)[:1000]
                    report.completed_at = datetime.now(timezone.utc)
                    db.commit()
            except Exception:
                pass
        finally:
            db.close()

    # ── Clean up temp directory ────────────────────────────────
    # (best effort — don't fail if cleanup errors)
    try:
        clone_path = analysis_data.get("clone_path")
        if clone_path and os.path.isdir(clone_path):
            shutil.rmtree(clone_path, ignore_errors=True)
            logger.info("clone_dir_cleaned", path=clone_path)
    except Exception:
        pass

    return report_id

