"""
NEXUS — Bug Fix LangGraph.

StateGraph: reproduce → diagnose → generate → sandbox → verify
Uses real NVIDIA API (OpenAI-compatible), Tavily, real sandbox.
"""

from __future__ import annotations
from typing import TypedDict, Literal
from langgraph.graph import StateGraph, END
from openai import OpenAI
from nexus.config import get_settings
from nexus.tools.tavily_tools import TavilyTools
from nexus.tools.github_tools import GitHubTools
from nexus.tools.sandbox_tools import SandboxRunner
from nexus.memory.pattern_index import PatternIndex
from nexus.tracing.omium_client import OmiumSpan
from nexus.tracing.structured_logger import get_logger

logger = get_logger("bug_fix_graph")


def _llm() -> tuple[OpenAI, str]:
    """Return NVIDIA OpenAI-compatible client and model name."""
    s = get_settings()
    return OpenAI(base_url=s.nvidia_base_url, api_key=s.nvidia_api_key), s.nvidia_llm_model


def _chat(prompt: str, max_tokens: int = 4096) -> str:
    """Single-shot chat completion via NVIDIA API."""
    client, model = _llm()
    response = client.chat.completions.create(
        model=model, max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.choices[0].message.content


class BugFixState(TypedDict, total=False):
    repo_name: str
    default_branch: str
    github_token: str
    issue_title: str
    issue_body: str
    language: str
    file_contents: dict[str, str]
    similar_patterns: list[dict]
    diagnosis: str
    confidence: float
    fix_files: dict[str, str]
    fix_branch: str
    sandbox_result: dict
    pr_data: dict
    status: str
    error: str


def reproduce_node(state: BugFixState) -> dict:
    """Reproduce: fetch relevant files from the repo."""
    with OmiumSpan("reproduce", {"repo": state["repo_name"]}):
        try:
            gh = GitHubTools(state["github_token"])
            files = gh.list_files(state["repo_name"])
            file_contents = {}
            relevant_extensions = {".py", ".js", ".ts", ".go", ".java", ".rb"}
            
            # Filter and sort files to prioritize actual source code or tests, gather up to a larger amount since its all files
            valid_files = [f for f in files if any(f["path"].endswith(ext) for ext in relevant_extensions)]
            
            for f in valid_files[:50]:
                try:
                    content = gh.get_file_content(state["repo_name"], f["path"])
                    file_contents[f["path"]] = content
                except Exception as e:
                    logger.warning("fetch_file_failed", path=f["path"], error=str(e))
            return {"file_contents": file_contents}
        except Exception as e:
            logger.error("reproduce_node_failed", repo=state["repo_name"], error=str(e))
            return {"file_contents": {}, "error": str(e)}


def diagnose_node(state: BugFixState) -> dict:
    """Diagnose: use NVIDIA LLM + Tavily + Pinecone to understand the bug."""
    with OmiumSpan("diagnose", {"repo": state["repo_name"]}):
        try:
            tavily = TavilyTools()

            # Pinecone memory lookup
            similar = []
            try:
                idx = PatternIndex()
                similar = idx.find_similar(
                    issue_type="bug_fix", language=state.get("language", "python"),
                    description=state.get("issue_title", ""),
                )
            except Exception as e:
                logger.warning("pinecone_lookup_failed", error=str(e))

            # Tavily search for fixes
            try:
                tavily_results = tavily.search_fix(
                    error_message=state.get("issue_title", "bug"),
                    language=state.get("language", "python"),
                )
            except Exception as e:
                logger.warning("tavily_search_failed", error=str(e))
                tavily_results = {"answer": ""}

            file_summary = "\n".join(
                f"--- {path} ---\n{content[:4000]}"
                for path, content in list(state.get("file_contents", {}).items())[:20]
            )

            prompt = f"""You are a senior software engineer diagnosing a bug.

Issue: {state.get('issue_title', 'Unknown')}
Description: {state.get('issue_body', 'No description')}
Language: {state.get('language', 'unknown')}

Repository files:
{file_summary}

Similar past fixes from memory:
{similar}

Web research results:
{tavily_results.get('answer', 'No results')}

Provide:
1. Root cause analysis
2. Confidence level (0.0 to 1.0) — state this explicitly as "Confidence: X.X"
3. Which files need to be modified
4. Brief description of the fix"""

            diagnosis = _chat(prompt)

            # Extract confidence
            import re
            conf_match = re.search(r"[Cc]onfidence[:\s]+([0-9.]+)", diagnosis)
            confidence = float(conf_match.group(1)) if conf_match else 0.8
            confidence = max(0.0, min(1.0, confidence))

            return {"diagnosis": diagnosis, "confidence": confidence, "similar_patterns": similar}
        except Exception as e:
            logger.error("diagnose_node_failed", repo=state["repo_name"], error=str(e))
            return {"diagnosis": "Diagnosis failed", "confidence": 0.0, "similar_patterns": [], "error": str(e)}


def generate_node(state: BugFixState) -> dict:
    """Generate: use NVIDIA LLM to create the actual fix."""
    with OmiumSpan("generate", {"repo": state["repo_name"]}):
        try:
            file_contents_str = "\n".join(
                f"--- {path} ---\n{content}"
                for path, content in list(state.get("file_contents", {}).items())[:20]
            )

            prompt = f"""You are an expert software engineer. Generate a fix for this bug.

Diagnosis: {state.get('diagnosis', '')}

Current files:
{file_contents_str}

Return ONLY the modified files in this exact format for each file:
FILE: <path>
```
<complete file content>
```

Only include files that need changes. Return the COMPLETE file content, not just the diff."""

            fix_text = _chat(prompt, max_tokens=8192)

            import re
            fix_files = {}
            file_blocks = re.findall(r"FILE:\s*(.+?)\n```\w*\n(.*?)```", fix_text, re.DOTALL)
            for path, content in file_blocks:
                fix_files[path.strip()] = content.strip()

            issue_hash = abs(hash(state.get("issue_title", ""))) % 10000
            branch_name = f"nexus/fix-{state.get('repo_name', 'repo').split('/')[-1]}-{issue_hash}"
            return {"fix_files": fix_files, "fix_branch": branch_name}
        except Exception as e:
            logger.error("generate_node_failed", repo=state["repo_name"], error=str(e))
            return {"fix_files": {}, "fix_branch": "nexus/fix", "error": str(e)}


def sandbox_node(state: BugFixState) -> dict:
    """Sandbox: commit fix to branch, run real tests in Docker."""
    with OmiumSpan("sandbox", {"repo": state["repo_name"]}):
        try:
            gh = GitHubTools(state["github_token"])
            repo_name = state["repo_name"]
            branch = state.get("fix_branch", "nexus/fix")

            if not gh.branch_exists(repo_name, branch):
                gh.create_branch(repo_name, branch, state.get("default_branch", "main"))

            for path, content in state.get("fix_files", {}).items():
                gh.commit_file(repo_name, branch, path, content,
                               f"fix: {state.get('issue_title', 'bug fix')}")

            runner = SandboxRunner()
            result = runner.run_tests(
                repo_url=f"https://github.com/{repo_name}.git",
                branch=branch, language=state.get("language", "python"),
                github_token=state["github_token"],
            )
            return {"sandbox_result": result}
        except Exception as e:
            logger.error("sandbox_node_failed", repo=state["repo_name"], error=str(e))
            return {"sandbox_result": {"passed": False, "error": str(e)}}


def verify_node(state: BugFixState) -> dict:
    """Verify: open PR if sandbox passed, else report failure."""
    with OmiumSpan("verify", {"repo": state["repo_name"]}):
        try:
            sandbox = state.get("sandbox_result", {})
            if not sandbox.get("passed"):
                return {"status": "failed", "error": "Sandbox tests failed"}

            gh = GitHubTools(state["github_token"])
            pr_body = f"""## NEXUS Autonomous Fix

**Diagnosis:** {state.get('diagnosis', 'N/A')[:500]}

**Confidence:** {state.get('confidence', 0):.0%}

**Sandbox Result:** Passed (exit code {sandbox.get('exit_code', 'N/A')})

**Duration:** {sandbox.get('duration_ms', 0)}ms

---
*This PR was automatically generated by NEXUS Autonomous Engineer (powered by NVIDIA NIM).*
"""
            pr = gh.open_pr(
                full_name=state["repo_name"],
                title=f"fix: {state.get('issue_title', 'automated bug fix')}",
                body=pr_body,
                head_branch=state.get("fix_branch", "nexus/fix"),
                base_branch=state.get("default_branch", "main"),
            )
            return {"pr_data": pr, "status": "pr_opened"}
        except Exception as e:
            logger.error("verify_node_failed", repo=state["repo_name"], error=str(e))
            return {"status": "failed", "error": str(e), "pr_data": {}}


def should_continue(state: BugFixState) -> Literal["generate", "escalate"]:
    if state.get("confidence", 0) < 0.7:
        return "escalate"
    return "generate"


def escalate_node(state: BugFixState) -> dict:
    return {"status": "escalated", "error": f"Confidence {state.get('confidence', 0):.0%} too low for automated fix"}


def build_bug_fix_graph() -> StateGraph:
    graph = StateGraph(BugFixState)
    graph.add_node("reproduce", reproduce_node)
    graph.add_node("diagnose", diagnose_node)
    graph.add_node("generate", generate_node)
    graph.add_node("sandbox", sandbox_node)
    graph.add_node("verify", verify_node)
    graph.add_node("escalate", escalate_node)
    graph.set_entry_point("reproduce")
    graph.add_edge("reproduce", "diagnose")
    graph.add_conditional_edges("diagnose", should_continue)
    graph.add_edge("generate", "sandbox")
    graph.add_edge("sandbox", "verify")
    graph.add_edge("verify", END)
    graph.add_edge("escalate", END)
    return graph.compile()