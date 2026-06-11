"""Bundled offline demo: a planted bug, a scripted swarm, a full trail.

The scenario deliberately tries a *wrong* hypothesis first, so the demo
trail exhibits the falsification loop — the wrong patch is killed by
execution, not by anyone's opinion — before the rival hypothesis is
corroborated, replicated, and canonized.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from swarm.artifacts import (
    CommandCriterion,
    FileEdit,
    Objection,
    TestCriterion,
)
from swarm.functions.schemas import (
    AttackDraft,
    HypothesisDraft,
    HypothesisPair,
    ObservationDraft,
    PatchDraft,
    PreregDraft,
)
from swarm.providers.scripted import ScriptedProvider

_EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "buggy_calc" / "pkg"


def materialize_target(dest: Path) -> tuple[Path, str]:
    """Copy the demo package into `dest` and git-init it; return (repo, base_sha)."""
    if not _EXAMPLES.exists():
        raise FileNotFoundError(
            f"demo target not found at {_EXAMPLES}; run from a source checkout"
        )
    repo = dest / "target"
    shutil.copytree(_EXAMPLES, repo)

    def git(*args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60
        )
        if proc.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")
        return proc.stdout.strip()

    git("init", "--quiet", "-b", "main")
    git("config", "user.email", "swarm@local")
    git("config", "user.name", "swarm")
    git("config", "commit.gpgsign", "false")
    git("add", "-A")
    git("commit", "--quiet", "-m", "demo target: buggy_calc")
    return repo, git("rev-parse", "HEAD")


_WRONG_PATCH = '''"""Tiny statistics helpers."""


def mean(xs):
    """Arithmetic mean of a non-empty sequence."""
    return sum(xs) / (len(xs) - 1)


def total(xs):
    """Sum of a sequence."""
    result = 0
    for x in xs:
        result += x
    return result
'''

_CORRECT_PATCH = '''"""Tiny statistics helpers."""


def mean(xs):
    """Arithmetic mean of a non-empty sequence."""
    return sum(xs) / len(xs)


def total(xs):
    """Sum of a sequence."""
    return sum(xs)
'''

_CRITERIA = [
    TestCriterion(node_id="tests/test_stats.py::test_mean_of_known_values"),
    CommandCriterion(
        argv=["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"], expect_exit=0
    ),
]


def scripted_scenario() -> ScriptedProvider:
    return ScriptedProvider(
        {
            ObservationDraft: [
                ObservationDraft(
                    statements=[
                        "tests/test_stats.py::test_mean_of_known_values fails: "
                        "mean([2, 4, 6]) returns 6.0 where 4 was expected",
                        "tests/test_stats.py::test_total passes",
                    ]
                )
            ],
            HypothesisPair: [
                HypothesisPair(
                    hypotheses=[
                        HypothesisDraft(
                            claim=(
                                "total() accumulates incorrectly, feeding mean() a bad "
                                "sum; rewriting the accumulation fixes the failing test"
                            ),
                            prior=0.35,
                        ),
                        HypothesisDraft(
                            claim=(
                                "mean() divides by len(xs) - 1 instead of len(xs); "
                                "correcting the denominator fixes the failing test"
                            ),
                            prior=0.65,
                        ),
                    ]
                )
            ],
            PreregDraft: [
                PreregDraft(criteria=_CRITERIA, rationale="the failing node must pass and the suite must be green"),
                PreregDraft(criteria=_CRITERIA, rationale="same discriminating criteria apply to the rival"),
            ],
            AttackDraft: [
                AttackDraft(
                    objections=[
                        Objection(
                            category="gameable",
                            description=(
                                "a patch could special-case the test inputs; the full-suite "
                                "criterion mitigates but does not eliminate this"
                            ),
                            blocking=False,
                        )
                    ]
                ),
                AttackDraft(objections=[]),
            ],
            PatchDraft: [
                PatchDraft(
                    edits=[FileEdit(path="buggy_calc/stats.py", new_content=_WRONG_PATCH)],
                    rationale="rewrite total()'s accumulation",
                ),
                PatchDraft(
                    edits=[FileEdit(path="buggy_calc/stats.py", new_content=_CORRECT_PATCH)],
                    rationale="fix mean()'s denominator",
                ),
            ],
        }
    )
