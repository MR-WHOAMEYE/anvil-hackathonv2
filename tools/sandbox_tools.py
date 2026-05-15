"""
NEXUS — Real Docker sandbox tools.

Runs actual tests in actual Docker containers with resource limits.
"""

from __future__ import annotations
import time
import docker
from docker.errors import ContainerError
from nexus.tracing.structured_logger import get_logger

logger = get_logger("sandbox_tools")

TEST_COMMANDS = {
    "python": "pip install -r requirements.txt 2>/dev/null; pytest -v --tb=short 2>&1",
    "javascript": "npm ci 2>/dev/null; npm test 2>&1",
    "typescript": "npm ci 2>/dev/null; npm test 2>&1",
    "go": "go test ./... -v 2>&1",
}

DOCKER_IMAGES = {
    "python": "python:3.11-slim",
    "javascript": "node:18-slim",
    "typescript": "node:18-slim",
    "go": "golang:1.21",
}


class SandboxRunner:
    def __init__(self):
        self.docker_client = docker.from_env()

    def run_tests(self, repo_url: str, branch: str, language: str,
                  github_token: str | None = None, test_command: str | None = None,
                  timeout: int = 600) -> dict:
        language = language.lower()
        image = DOCKER_IMAGES.get(language, "python:3.11-slim")
        cmd = test_command or TEST_COMMANDS.get(language, "echo 'No test command'")
        clone_url = repo_url
        if github_token and "github.com" in repo_url:
            clone_url = repo_url.replace("https://", f"https://{github_token}@")

        full_command = (
            f"git clone --depth 1 --branch {branch} {clone_url} /workspace/repo 2>&1 && "
            f"cd /workspace/repo && {cmd}"
        )
        container = None
        start_time = time.time()
        try:
            container = self.docker_client.containers.run(
                image=image, command=["bash", "-c", full_command], detach=True,
                mem_limit="2g", cpu_quota=100000, network_mode="bridge",
                working_dir="/workspace",
                environment={"CI": "true", "NEXUS_SANDBOX": "true"},
                labels={"nexus.sandbox": "true"},
            )
            result = container.wait(timeout=timeout)
            exit_code = result.get("StatusCode", -1)
            stdout = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")
            stderr = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")
            duration_ms = int((time.time() - start_time) * 1000)
            return {
                "passed": exit_code == 0, "exit_code": exit_code,
                "stdout": stdout[-10000:], "stderr": stderr[-5000:],
                "duration_ms": duration_ms, "container_id": container.id[:12],
                "image_used": image, "test_command": cmd,
            }
        except ContainerError as e:
            return {
                "passed": False, "exit_code": getattr(e, "exit_status", -1),
                "stdout": "", "stderr": str(e),
                "duration_ms": int((time.time() - start_time) * 1000),
                "container_id": container.id[:12] if container else "",
                "image_used": image, "test_command": cmd,
            }
        except Exception as e:
            return {
                "passed": False, "exit_code": -1, "stdout": "", "stderr": str(e),
                "duration_ms": int((time.time() - start_time) * 1000),
                "container_id": container.id[:12] if container else "",
                "image_used": image, "test_command": cmd,
            }
        finally:
            if container:
                try:
                    container.remove(force=True)
                except Exception:
                    pass

    def cleanup_old_containers(self) -> int:
        removed = 0
        for c in self.docker_client.containers.list(all=True, filters={"label": "nexus.sandbox=true"}):
            try:
                c.remove(force=True)
                removed += 1
            except Exception:
                pass
        return removed
