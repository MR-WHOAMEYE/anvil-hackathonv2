"""
NEXUS — Optimization Agent.

Code smell detection → refactor → benchmark.
"""

from __future__ import annotations
from nexus.agents.base_agent import BaseAgent
from nexus.tools.github_tools import GitHubTools
from nexus.tools.sandbox_tools import SandboxRunner
from nexus.tracing.omium_client import OmiumSpan


class OptimizationAgent(BaseAgent):
    def __init__(self, job_id: str, repo_name: str):
        super().__init__("optimization_agent", job_id, repo_name)

    async def run(self, context: dict) -> dict:
        with OmiumSpan("optimization_agent_run", {"job_id": self.job_id}):
            self.logger.info("optimization_start")
            gh = GitHubTools(context["github_token"])
            files = gh.list_files(self.repo_name)
            file_contents = {}
            for f in files[:20]:
                if f["path"].endswith((".py", ".js", ".ts")):
                    try:
                        file_contents[f["path"]] = gh.get_file_content(self.repo_name, f["path"])
                    except Exception:
                        pass

            files_str = "\n".join(f"--- {p} ---\n{c[:2000]}" for p, c in file_contents.items())
            prompt = f"""Analyze this codebase for code smells and optimization opportunities.

{files_str}

For each issue found, provide:
1. File and location
2. Issue description
3. Suggested fix
4. Expected improvement

Format fixes as: FILE: <path>\n```\n<content>\n```"""

            response = self.llm.chat.completions.create(
                model=self.model, max_tokens=8192,
                messages=[{"role": "user", "content": prompt}],
            )
            import re
            fix_text = response.choices[0].message.content
            fix_files = {}
            blocks = re.findall(r"FILE:\s*(.+?)\n```\w*\n(.*?)```", fix_text, re.DOTALL)
            for path, content in blocks:
                fix_files[path.strip()] = content.strip()

            if not fix_files:
                return {"status": "no_issues", "analysis": fix_text}

            branch = f"nexus/optimize-{self.repo_name.split('/')[-1]}"
            if not gh.branch_exists(self.repo_name, branch):
                gh.create_branch(self.repo_name, branch, context.get("default_branch", "main"))
            for path, content in fix_files.items():
                gh.commit_file(self.repo_name, branch, path, content, "refactor: code optimization")

            runner = SandboxRunner()
            sandbox = runner.run_tests(
                repo_url=f"https://github.com/{self.repo_name}.git",
                branch=branch, language=context.get("language", "python"),
                github_token=context["github_token"],
            )

            if sandbox.get("passed"):
                pr = gh.open_pr(
                    full_name=self.repo_name, title="refactor: code optimization",
                    body=f"## 🔧 NEXUS Optimization\n\n{fix_text[:1000]}\n\n**Sandbox:** ✅ Passed",
                    head_branch=branch, base_branch=context.get("default_branch", "main"),
                )
                return {"status": "pr_opened", "pr_data": pr, "sandbox_result": sandbox}

            return {"status": "failed", "sandbox_result": sandbox}
