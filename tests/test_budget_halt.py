"""A hard budget halts the loop gracefully: BudgetExceeded escapes
graph.invoke(), the ledger stays consistent, and the trail shows how far
the investigation got."""

import pytest

from swarm.demo import materialize_target, scripted_scenario
from swarm.execution.envspec import EnvSpec
from swarm.execution.subprocess_runner import SubprocessRunner
from swarm.functions.schemas import ObservationDraft
from swarm.graph.loop import build_loop, file_mandate, initial_state
from swarm.ledger import Ledger
from swarm.metrics import BudgetExceeded, MeteredProvider, RunMeter
from swarm.providers.base import Usage


class _CostlyScripted:
    """Scripted responses that pretend to burn tokens."""

    def __init__(self, inner, tokens_per_call: int):
        self._inner = inner
        self._tokens = tokens_per_call
        self.last_usage: Usage | None = None

    def parse(self, **kwargs):
        out = self._inner.parse(**kwargs)
        self.last_usage = Usage(input_tokens=self._tokens)
        return out


def test_budget_halts_loop_and_ledger_survives(tmp_path):
    repo, _ = materialize_target(tmp_path)
    ledger = Ledger(tmp_path / "ledger")
    meter = RunMeter(ledger.path / "metrics.jsonl", max_tokens=150)
    provider = MeteredProvider(
        _CostlyScripted(scripted_scenario(), tokens_per_call=100),
        meter,
        provider_name="scripted",
        model="scripted",
    )
    runner = SubprocessRunner()
    mandate_id = file_mandate(ledger, "fix the failing test in buggy_calc", repo)
    graph = build_loop(ledger, provider, runner, ledger.signer(), repo, EnvSpec(timeout_s=120))

    with pytest.raises(BudgetExceeded):
        graph.invoke(initial_state(ledger, mandate_id), config={"recursion_limit": 100})

    # spending was stopped early: 2 calls crossed the 150-token line
    totals = meter.totals()
    assert totals["calls"] == 2
    assert totals["total_tokens"] == 200

    # the ledger is consistent and holds the partial investigation
    fresh = Ledger(ledger.path)
    assert fresh.verify_chain()
    kinds = {env.kind for env in fresh.trail()}
    assert "mandate" in kinds  # work started...
    assert "claim" not in kinds  # ...but nothing was canonized


def test_zero_cost_provider_never_trips_budget(tmp_path):
    repo, _ = materialize_target(tmp_path)
    ledger = Ledger(tmp_path / "ledger")
    meter = RunMeter(ledger.path / "metrics.jsonl", max_tokens=10, max_usd=0.01)
    provider = MeteredProvider(
        scripted_scenario(), meter, provider_name="scripted", model="scripted"
    )
    mandate_id = file_mandate(ledger, "fix the failing test in buggy_calc", repo)
    graph = build_loop(
        ledger, provider, SubprocessRunner(), ledger.signer(), repo, EnvSpec(timeout_s=120)
    )
    state = graph.invoke(initial_state(ledger, mandate_id), config={"recursion_limit": 100})
    assert state["verdict"] == "canonized"
