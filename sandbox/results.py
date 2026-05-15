"""
NEXUS — Sandbox test result parser.

Parses real test output from pytest, jest, go test.
"""

from __future__ import annotations
import re


def parse_pytest_output(output: str) -> dict:
    """Parse real pytest output."""
    passed = failed = errors = 0
    match = re.search(r"(\d+) passed", output)
    if match:
        passed = int(match.group(1))
    match = re.search(r"(\d+) failed", output)
    if match:
        failed = int(match.group(1))
    match = re.search(r"(\d+) error", output)
    if match:
        errors = int(match.group(1))
    duration_match = re.search(r"in ([\d.]+)s", output)
    duration = float(duration_match.group(1)) if duration_match else 0
    return {
        "framework": "pytest", "passed": passed, "failed": failed,
        "errors": errors, "total": passed + failed + errors,
        "duration_seconds": duration, "all_passed": failed == 0 and errors == 0,
    }


def parse_jest_output(output: str) -> dict:
    """Parse real Jest/npm test output."""
    match = re.search(r"Tests:\s+(\d+) passed,?\s*(\d+)?\s*(?:failed)?", output)
    passed = int(match.group(1)) if match else 0
    failed = int(match.group(2)) if match and match.group(2) else 0
    return {
        "framework": "jest", "passed": passed, "failed": failed,
        "errors": 0, "total": passed + failed,
        "all_passed": failed == 0,
    }


def parse_go_test_output(output: str) -> dict:
    """Parse real go test output."""
    passed = len(re.findall(r"--- PASS:", output))
    failed = len(re.findall(r"--- FAIL:", output))
    return {
        "framework": "go_test", "passed": passed, "failed": failed,
        "errors": 0, "total": passed + failed,
        "all_passed": failed == 0 and "FAIL" not in output.split("\n")[-2:],
    }


def parse_test_output(output: str, language: str) -> dict:
    """Auto-detect and parse test output based on language."""
    parsers = {
        "python": parse_pytest_output,
        "javascript": parse_jest_output,
        "typescript": parse_jest_output,
        "go": parse_go_test_output,
    }
    parser = parsers.get(language.lower(), parse_pytest_output)
    return parser(output)
