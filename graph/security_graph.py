"""
NEXUS — Security LangGraph.

StateGraph: scan → research → patch → sandbox → report
Uses real NVIDIA API (OpenAI-compatible), Tavily CVE search, real sandbox.
"""

from __future__ import annotations
from typing import TypedDict, Literal
from langgraph.graph import StateGraph, END
from openai import OpenAI
from nexus.config import get_settings
from nexus.tools.tavily_tools import TavilyTools
from nexus.tools.github_tools import GitHubTools
from nexus.tools.sandbox_tools import SandboxRunner
from nexus.tracing.omium_client import OmiumSpan, log_llm_call
from nexus.tracing.structured_logger import get_logger

logger = get_logger("security_graph")


def _chat(prompt: str, max_tokens: int = 4096, span_name: str = "llm_call") -> str:
    s = get_settings()
    client = OpenAI(base_url=s.nvidia_base_url, api_key=s.nvidia_api_key)
    response = client.chat.completions.create(
        model=s.nvidia_llm_model, max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    text = response.choices[0].message.content
    # Log to Omium for Replay tab — captures prompt + response
    log_llm_call(
        span_name=span_name,
        model=s.nvidia_llm_model,
        prompt=prompt,
        response=text,
        token_usage=dict(response.usage) if response.usage else {},
    )
    return text


class SecurityState(TypedDict, total=False):
    repo_name: str
    default_branch: str
    github_token: str
    language: str
    dependency_file: str
    dependency_content: str
    cve_results: list[dict]
    severity: str
    patch_files: dict[str, str]
    fix_branch: str
    sandbox_result: dict
    pr_data: dict
    status: str
    error: str


def scan_node(state: SecurityState) -> dict:
    with OmiumSpan("security_scan", {"repo": state["repo_name"]}):
        gh = GitHubTools(state["github_token"])
        dep_files = {
            "python": ["requirements.txt", "Pipfile", "pyproject.toml", "setup.py"],
            "javascript": ["package.json", "package-lock.json"],
            "go": ["go.mod"],
        }
        lang = state.get("language", "python")
        content = ""
        dep_file = ""
        for f in dep_files.get(lang, ["requirements.txt"]):
            try:
                content = gh.get_file_content(state["repo_name"], f)
                dep_file = f
                break
            except Exception:
                continue
        return {"dependency_content": content, "dependency_file": dep_file}


def research_node(state: SecurityState) -> dict:
    with OmiumSpan("security_research", {"repo": state["repo_name"]}):
        tavily = TavilyTools()
        content = state.get("dependency_content", "")
        lines = [l.strip() for l in content.split("\n") if l.strip() and not l.startswith("#")]
        all_cves = []
        for line in lines[:20]:
            pkg = line.split("==")[0].split(">=")[0].split("@")[0].strip().strip('"').strip("'")
            if len(pkg) < 2:
                continue
            try:
                results = tavily.search_cve(pkg, "latest")
                if results.get("results"):
                    all_cves.append({"package": pkg, "cves": results})
            except Exception as e:
                logger.warning("cve_search_failed", package=pkg, error=str(e))
        severity = "high" if len(all_cves) > 3 else "medium" if all_cves else "low"
        return {"cve_results": all_cves, "severity": severity}


def patch_node(state: SecurityState) -> dict:
    with OmiumSpan("security_patch", {"repo": state["repo_name"]}):
        prompt = f"""You are a security engineer. Generate a minimal patch to fix these vulnerabilities.

Dependency file ({state.get('dependency_file', 'unknown')}):
{state.get('dependency_content', '')}

CVE findings:
{state.get('cve_results', [])}

Return the patched dependency file with secure versions.
Format: FILE: <path>\n```\n<content>\n```"""

        fix_text = _chat(prompt, span_name="security_patch_llm")
        import re
        patch_files = {}
        blocks = re.findall(r"FILE:\s*(.+?)\n```\w*\n(.*?)```", fix_text, re.DOTALL)
        for path, content in blocks:
            patch_files[path.strip()] = content.strip()
        if not patch_files and state.get("dependency_file"):
            patch_files[state["dependency_file"]] = fix_text

        # Log before/after diff to Omium for the Replay diff view
        from nexus.tracing.omium_client import log_diff
        for fpath, new_content in patch_files.items():
            log_diff(
                file_path=fpath,
                before=state.get("dependency_content", ""),
                after=new_content,
                span_name="security_patch",
            )

        branch = f"nexus/security-{state['repo_name'].split('/')[-1]}"
        return {"patch_files": patch_files, "fix_branch": branch}


def sandbox_security_node(state: SecurityState) -> dict:
    with OmiumSpan("security_sandbox", {"repo": state["repo_name"]}):
        if not state.get("patch_files"):
            return {
                "sandbox_result": {
                    "passed": False,
                    "exit_code": -1,
                    "stderr": "No dependency patch generated",
                },
                "error": "no_patch_generated",
            }

        gh = GitHubTools(state["github_token"])
        branch = state.get("fix_branch", "nexus/security")
        if not gh.branch_exists(state["repo_name"], branch):
            gh.create_branch(state["repo_name"], branch, state.get("default_branch", "main"))
        for path, content in state.get("patch_files", {}).items():
            gh.commit_file(state["repo_name"], branch, path, content, "fix: security patch")
        runner = SandboxRunner()
        result = runner.run_tests(
            repo_url=f"https://github.com/{state['repo_name']}.git",
            branch=branch, language=state.get("language", "python"),
            github_token=state["github_token"],
        )
        return {"sandbox_result": result}


def should_open_pr(state: SecurityState) -> Literal["report", "end_failed"]:
    sandbox = state.get("sandbox_result", {})
    if not sandbox.get("passed"):
        return "end_failed"

    if not state.get("patch_files"):
        return "end_failed"

    return "report"


def report_node(state: SecurityState) -> dict:
    with OmiumSpan("security_report", {"repo": state["repo_name"]}):
        sandbox = state.get("sandbox_result", {})
        gh = GitHubTools(state["github_token"])

        if not sandbox.get("passed"):
            return {"status": "failed", "error": "Security sandbox failed"}

        branch = state.get("fix_branch", "nexus/security")
        base = state.get("default_branch", "main")
        try:
            if not gh.has_commits_between(state["repo_name"], base, branch):
                return {"status": "failed", "error": "No commits to open PR"}
        except Exception as e:
            logger.warning("compare_branch_failed", repo=state["repo_name"], error=str(e))

        cve_summary = "\n".join(
            f"- **{c['package']}**: {len(c.get('cves', {}).get('results', []))} findings"
            for c in state.get("cve_results", [])
        )
        pr_body = f"""## 🔒 NEXUS Security Patch

**Severity:** {state.get('severity', 'unknown')}
**Sandbox:** {'✅ Passed' if sandbox.get('passed') else '❌ Failed'}

### CVE Findings
{cve_summary or 'No specific CVEs found'}

---
*Automatically generated by NEXUS Autonomous Engineer (powered by NVIDIA NIM).*
"""
        try:
            pr = gh.open_pr(
                full_name=state["repo_name"], title="fix: security vulnerability patch",
                body=pr_body, head_branch=branch,
                base_branch=base,
            )
            return {"pr_data": pr, "status": "pr_opened"}
        except Exception as e:
            logger.error("security_pr_open_failed", repo=state["repo_name"], error=str(e))
            return {"status": "failed", "error": str(e), "pr_data": {}}


def end_failed_node(state: SecurityState) -> dict:
    return {
        "status": "failed",
        "error": state.get("error") or state.get("sandbox_result", {}).get("stderr", "No valid security patch available"),
    }


def build_security_graph() -> StateGraph:
    graph = StateGraph(SecurityState)
    graph.add_node("scan", scan_node)
    graph.add_node("research", research_node)
    graph.add_node("patch", patch_node)
    graph.add_node("sandbox", sandbox_security_node)
    graph.add_node("report", report_node)
    graph.add_node("end_failed", end_failed_node)
    graph.set_entry_point("scan")
    graph.add_edge("scan", "research")
    graph.add_edge("research", "patch")
    graph.add_edge("patch", "sandbox")
    graph.add_conditional_edges("sandbox", should_open_pr)
    graph.add_edge("report", END)
    graph.add_edge("end_failed", END)
    return graph.compile()
