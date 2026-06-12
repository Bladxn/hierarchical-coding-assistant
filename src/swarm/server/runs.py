"""Run lifecycle for the dashboard.

A run reuses the exact CLI pipeline (ledger -> provider -> MeteredProvider
-> mandate -> loop) on a background thread; the loop is synchronous, so a
thread per run is the right shape. One active run per repo path:
canonization commits to the target's HEAD, so concurrent runs on the same
repo would race each other.
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class RunSpec(BaseModel):
    goal: str
    repo: str
    provider: str = "auto"
    model: str | None = None
    runner: str = "auto"
    max_iterations: int = 3
    timeout_s: int = 120
    budget_usd: float | None = None
    budget_tokens: int | None = None


class RunInfo(BaseModel):
    run_id: str
    spec: RunSpec
    status: Literal["running", "finished", "error"]
    verdict: str | None = None
    claim_id: str | None = None
    ledger_dir: str
    started: datetime
    finished: datetime | None = None


class RunRejected(ValueError):
    """The run cannot start (bad repo, repo busy, unknown provider...)."""


class RunManager:
    def __init__(self):
        self._runs: dict[str, RunInfo] = {}
        self._lock = threading.Lock()

    # -- queries -------------------------------------------------------

    def get(self, run_id: str) -> RunInfo:
        return self._runs[run_id]  # KeyError surfaces unknown ids

    def list(self) -> list[RunInfo]:
        return sorted(self._runs.values(), key=lambda r: r.started, reverse=True)

    def _repo_busy(self, repo: Path) -> bool:
        return any(
            r.status == "running" and Path(r.spec.repo) == repo
            for r in self._runs.values()
        )

    # -- lifecycle -----------------------------------------------------

    def start(self, spec: RunSpec) -> RunInfo:
        from swarm.providers.base import ProviderRefusal
        from swarm.providers.registry import PRESETS, build_provider, resolve_auto

        repo = Path(spec.repo).resolve()
        if not (repo / ".git").exists():
            raise RunRejected(f"{repo} is not a git repository")
        try:
            provider_name = resolve_auto() if spec.provider == "auto" else spec.provider
            provider = build_provider(provider_name, spec.model)
        except ProviderRefusal as refusal:
            raise RunRejected(str(refusal)) from refusal
        model = spec.model or PRESETS[provider_name].default_model

        with self._lock:
            if self._repo_busy(repo):
                raise RunRejected(f"a run is already active on {repo}")
            run_id = uuid.uuid4().hex[:12]
            info = RunInfo(
                run_id=run_id,
                spec=spec.model_copy(update={"repo": str(repo)}),
                status="running",
                ledger_dir=str(repo / ".swarm-ledger"),
                started=datetime.now(timezone.utc),
            )
            self._runs[run_id] = info

        thread = threading.Thread(
            target=self._execute,
            args=(run_id, provider, provider_name, model),
            daemon=True,
            name=f"swarm-run-{run_id}",
        )
        thread.start()
        return info

    def _execute(self, run_id: str, provider, provider_name: str, model: str) -> None:
        from swarm.cli import _select_runner
        from swarm.execution.envspec import EnvSpec
        from swarm.graph.loop import build_loop, file_mandate, initial_state
        from swarm.ledger import Ledger
        from swarm.metrics import BudgetExceeded, MeteredProvider, RunMeter

        info = self._runs[run_id]
        spec = info.spec
        status: str = "finished"
        verdict: str | None = None
        claim_id: str | None = None
        try:
            ledger = Ledger(info.ledger_dir)
            runner = _select_runner(spec.runner)
            env = EnvSpec(runner=runner.name, timeout_s=spec.timeout_s)
            meter = RunMeter(
                ledger.path / "metrics.jsonl",
                max_usd=spec.budget_usd,
                max_tokens=spec.budget_tokens,
            )
            metered = MeteredProvider(
                provider, meter, provider_name=provider_name, model=model
            )
            mandate_id = file_mandate(ledger, spec.goal, spec.repo)
            graph = build_loop(ledger, metered, runner, ledger.signer(), spec.repo, env)
            state = graph.invoke(
                initial_state(ledger, mandate_id, max_iterations=spec.max_iterations),
                config={"recursion_limit": 100},
            )
            verdict = state.get("verdict") or "no verdict"
            claim_id = state.get("claim_id")
        except BudgetExceeded as exceeded:
            verdict = f"halted: {exceeded}"
        except SystemExit as bail:  # _select_runner exits on a missing daemon
            status, verdict = "error", str(bail)
        except Exception as err:  # noqa: BLE001 - background thread boundary
            status, verdict = "error", f"{type(err).__name__}: {err}"
        with self._lock:
            self._runs[run_id] = info.model_copy(
                update={
                    "status": status,
                    "verdict": verdict,
                    "claim_id": claim_id,
                    "finished": datetime.now(timezone.utc),
                }
            )
