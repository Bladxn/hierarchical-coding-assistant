"""Scout: what is true of this system right now?

Evidence is gathered mechanically — real commands, real output. The
provider is asked only to summarize the evidence into statements; it never
manufactures evidence. (Obligation: report observations with provenance,
never interpret.)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from swarm.artifacts import Evidence, Observation
from swarm.execution.envspec import EnvSpec
from swarm.execution.runner import scrubbed_env
from swarm.execution.workspace import Workspace
from swarm.ledger import LedgerView
from swarm.providers.base import LLMProvider
from swarm.functions.schemas import ObservationDraft
from swarm.textutil import head_tail

_SYSTEM = (
    "You are the Scout function of a scientific software swarm. You receive "
    "raw evidence captured from real command runs against the codebase. "
    "Summarize it into precise, factual statements. Never speculate about "
    "causes; never propose fixes. State only what the evidence shows."
)


def _capture(argv: list[str], workspace: Workspace, env: EnvSpec) -> Evidence:
    try:
        proc = subprocess.run(
            argv,
            cwd=workspace.path,
            env=scrubbed_env(env, workspace),
            capture_output=True,
            text=True,
            timeout=env.timeout_s,
        )
        return Evidence(
            command=" ".join(argv),
            cwd=str(workspace.path),
            exit_code=proc.returncode,
            output_excerpt=head_tail(proc.stdout + proc.stderr),
        )
    except subprocess.TimeoutExpired:
        return Evidence(
            command=" ".join(argv),
            cwd=str(workspace.path),
            output_excerpt=f"timed out after {env.timeout_s}s",
        )


def gather_evidence(workspace: Workspace, env: EnvSpec) -> list[Evidence]:
    evidence = [
        _capture(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             "--rootdir", str(workspace.path)],
            workspace,
            env,
        ),
        _capture(["git", "log", "-1", "--oneline"], workspace, env),
    ]
    listing = "\n".join(
        sorted(
            str(p.relative_to(workspace.path))
            for p in workspace.path.rglob("*.py")
            if ".git" not in p.parts
        )
    )
    evidence.append(
        Evidence(command="rglob *.py", cwd=str(workspace.path), output_excerpt=listing)
    )
    return evidence


def scout(
    view: LedgerView,
    provider: LLMProvider,
    target_repo: Path | str,
    env: EnvSpec,
) -> list[Observation]:
    mandate = view.mandate()
    with Workspace.create(target_repo, mandate.base_ref) as ws:
        evidence = gather_evidence(ws, env)
    evidence_text = "\n\n".join(
        f"$ {e.command}\n(exit {e.exit_code})\n{e.output_excerpt}" for e in evidence
    )
    draft = provider.parse(
        system=_SYSTEM,
        prompt=(
            f"Goal under investigation: {mandate.stated_goal}\n\n"
            f"Evidence captured at {mandate.base_ref}:\n{evidence_text}\n\n"
            "Summarize the evidence into factual statements."
        ),
        schema=ObservationDraft,
    )
    return [
        Observation(
            statement=statement,
            evidence=evidence,
            observed_at=mandate.base_ref,
            mandate=mandate.artifact_id,
        )
        for statement in draft.statements
    ]
