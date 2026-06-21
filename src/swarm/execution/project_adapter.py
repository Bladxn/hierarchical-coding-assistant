"""Python/pytest project helpers."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from swarm.artifacts import (
    CommandCriterion,
    Criterion,
    CriterionOutcome,
    Evidence,
    TestCriterion,
)
from swarm.execution.envspec import EnvSpec
from swarm.execution.workspace import Workspace
from swarm.textutil import head_tail


_MAX_CONTEXT_FILES = 8
_MAX_FILE_CHARS = 8000


def scrubbed_env(env: EnvSpec, workspace: Workspace) -> dict[str, str]:
    """Allowlist environment for child processes."""

    allow = (
        "PATH",
        "HOME",
        "USERPROFILE",
        "LANG",
        "TMPDIR",
        "TMP",
        "TEMP",
        "SystemRoot",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
    )
    child = {k: os.environ[k] for k in allow if k in os.environ}
    child["PYTHONDONTWRITEBYTECODE"] = "1"
    child["PYTHONPATH"] = str(workspace.path)
    child.update(env.env)
    return child


def parse_junit(xml_path: Path) -> tuple[int, int, int]:
    """Return (tests, failures, errors) summed over all testsuites."""

    root = ET.parse(xml_path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    tests = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    return tests, failures, errors


def gather_baseline_evidence(workspace: Workspace, env: EnvSpec) -> list[Evidence]:
    evidence = [
        _capture(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "--rootdir",
                str(workspace.path),
            ],
            workspace,
            env,
        ),
        _capture(["git", "log", "-1", "--oneline"], workspace, env),
    ]
    evidence.append(
        Evidence(
            command="rglob *.py",
            cwd=str(workspace.path),
            output_excerpt=_python_file_listing(workspace),
        )
    )
    return evidence


def evaluate_criterion(
    index: int, criterion: Criterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    if isinstance(criterion, TestCriterion):
        return _evaluate_test(index, criterion, workspace, env)
    if isinstance(criterion, CommandCriterion):
        return _evaluate_command(index, criterion, workspace, env)
    raise TypeError(f"unknown criterion: {criterion!r}")


def implementation_context(workspace: Workspace, evidence: list[Evidence]) -> str:
    files = _select_context_files(workspace, evidence)
    chunks = ["Repository Python files:\n" + _python_file_listing(workspace)]
    for path in files:
        rel = path.relative_to(workspace.path).as_posix()
        line = _mentioned_line(rel, evidence)
        chunks.append(f"--- {rel} ---\n{_source_excerpt(path, line)}")
    return "\n\n".join(chunks)


def _run(
    argv: list[str], workspace: Workspace, env: EnvSpec
) -> tuple[subprocess.CompletedProcess | None, str]:
    try:
        proc = subprocess.run(
            argv,
            cwd=workspace.path,
            env=scrubbed_env(env, workspace),
            capture_output=True,
            text=True,
            timeout=env.timeout_s,
        )
        return proc, ""
    except subprocess.TimeoutExpired:
        return None, f"timed out after {env.timeout_s}s"


def _capture(argv: list[str], workspace: Workspace, env: EnvSpec) -> Evidence:
    proc, timeout_detail = _run(argv, workspace, env)
    if proc is None:
        return Evidence(
            command=" ".join(argv),
            cwd=str(workspace.path),
            output_excerpt=timeout_detail,
        )
    return Evidence(
        command=" ".join(argv),
        cwd=str(workspace.path),
        exit_code=proc.returncode,
        output_excerpt=head_tail(proc.stdout + proc.stderr),
    )


def _evaluate_test(
    index: int, criterion: TestCriterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        argv = [
            sys.executable,
            "-m",
            "pytest",
            criterion.node_id,
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junit-xml={junit}",
            "--rootdir",
            str(workspace.path),
        ]
        proc, timeout_detail = _run(argv, workspace, env)
        if proc is None:
            outcome = CriterionOutcome(
                criterion_index=index,
                passed=False,
                detail=timeout_detail,
                infra_error=True,
            )
            evidence = Evidence(
                command=" ".join(argv),
                cwd=str(workspace.path),
                output_excerpt=timeout_detail,
            )
            return outcome, evidence

        excerpt = head_tail(proc.stdout + proc.stderr, 1000, 1000)
        evidence = Evidence(
            command=" ".join(argv),
            cwd=str(workspace.path),
            exit_code=proc.returncode,
            output_excerpt=excerpt,
        )
        if proc.returncode not in (0, 1) or not junit.exists():
            return (
                CriterionOutcome(
                    criterion_index=index,
                    passed=False,
                    detail=f"pytest exited {proc.returncode} (infrastructure error)",
                    infra_error=True,
                ),
                evidence,
            )
        tests, failures, errors = parse_junit(junit)
        if tests == 0:
            return (
                CriterionOutcome(
                    criterion_index=index,
                    passed=False,
                    detail=f"no tests collected for {criterion.node_id}",
                    infra_error=True,
                ),
                evidence,
            )
        passed = proc.returncode == 0 and failures == 0 and errors == 0
        detail = (
            f"{criterion.node_id}: {tests} test(s), "
            f"{failures} failure(s), {errors} error(s)"
        )
        outcome = CriterionOutcome(
            criterion_index=index, passed=passed, detail=detail
        )
        return outcome, evidence


def _evaluate_command(
    index: int, criterion: CommandCriterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    argv = list(criterion.argv)
    if argv[0] == "python":
        argv[0] = sys.executable
    proc, timeout_detail = _run(argv, workspace, env)
    if proc is None:
        return (
            CriterionOutcome(
                criterion_index=index,
                passed=False,
                detail=timeout_detail,
                infra_error=True,
            ),
            Evidence(
                command=" ".join(argv),
                cwd=str(workspace.path),
                output_excerpt=timeout_detail,
            ),
        )
    evidence = Evidence(
        command=" ".join(argv),
        cwd=str(workspace.path),
        exit_code=proc.returncode,
        output_excerpt=head_tail(proc.stdout + proc.stderr, 1000, 1000),
    )
    passed = proc.returncode == criterion.expect_exit
    detail = f"exit {proc.returncode} (expected {criterion.expect_exit})"
    outcome = CriterionOutcome(criterion_index=index, passed=passed, detail=detail)
    return outcome, evidence


def _python_files(workspace: Workspace) -> list[Path]:
    return [
        path
        for path in sorted(workspace.path.rglob("*.py"))
        if ".git" not in path.parts and path.is_file()
    ]


def _python_file_listing(workspace: Workspace) -> str:
    return "\n".join(
        path.relative_to(workspace.path).as_posix()
        for path in _python_files(workspace)
    )


def _select_context_files(workspace: Workspace, evidence: list[Evidence]) -> list[Path]:
    mentioned: list[Path] = []
    workspace_path = workspace.path.resolve()
    for rel, _ in _mentioned_python_paths(evidence):
        path = (workspace.path / rel).resolve()
        if (
            path.is_file()
            and path.suffix == ".py"
            and path.is_relative_to(workspace_path)
            and path not in mentioned
        ):
            mentioned.append(path)
    if mentioned:
        return mentioned[:_MAX_CONTEXT_FILES]
    return _python_files(workspace)[:_MAX_CONTEXT_FILES]


def _mentioned_python_paths(evidence: list[Evidence]) -> list[tuple[Path, int | None]]:
    found: list[tuple[Path, int | None]] = []
    pattern = re.compile(r"((?:[\w.-]+[\\/])*[\w.-]+\.py)(?::(\d+))?")
    for item in evidence:
        for haystack in (item.command, item.output_excerpt, item.file_ref):
            for match in pattern.finditer(haystack):
                raw = match.group(1).replace("\\", "/")
                if raw.startswith("<") or raw.startswith("-"):
                    continue
                line = int(match.group(2)) if match.group(2) else None
                candidate = Path(raw)
                if not candidate.is_absolute() and (candidate, line) not in found:
                    found.append((candidate, line))
    return found


def _mentioned_line(rel: str, evidence: list[Evidence]) -> int | None:
    normalized = rel.replace("\\", "/")
    for path, line in _mentioned_python_paths(evidence):
        if path.as_posix() == normalized and line is not None:
            return line
    return None


def _source_excerpt(path: Path, line: int | None) -> str:
    text = path.read_text(encoding="utf-8")
    if line is None:
        return head_tail(text, _MAX_FILE_CHARS - 2000, 2000)
    lines = text.splitlines()
    start = max(line - 20, 0)
    end = min(line + 20, len(lines))
    excerpt = "\n".join(f"{idx + 1}: {lines[idx]}" for idx in range(start, end))
    return head_tail(excerpt, _MAX_FILE_CHARS - 2000, 2000)
