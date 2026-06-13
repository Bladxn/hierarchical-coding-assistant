"""The single-cell epistemic loop, wired as a LangGraph state graph.

    scout -> theorist -> preregister -> adversary_review
                ^                            |
                |                    blocked | (bounded retries)
                |                            v survived
                |                        implement -> run_experiment
                |   falsified                              |
                +------------------------------------------+ corroborated
                                                           v
                                            replicate -> canonize -> END

All LangGraph imports are confined to this module; nodes read and write
artifacts through the ledger, and state carries ids only (see state.py).
"""

from __future__ import annotations

from pathlib import Path

from swarm.canon import CanonRefused, canonize
from swarm.execution.envspec import EnvSpec
from swarm.execution.provenance import Signer
from swarm.execution.runner import Runner, RunnerUnavailable, TreeMismatchError
from swarm.execution.workspace import GitError, Workspace, _git
from swarm.functions.adversary import attack_prereg
from swarm.functions.experimentalist import implement, preregister
from swarm.functions.replicator import replicate_result
from swarm.functions.scout import scout
from swarm.functions.theorist import theorize
from swarm.graph.state import LoopState
from swarm.ledger import Ledger
from swarm.artifacts import Mandate
from swarm.providers.base import LLMProvider


def file_mandate(ledger: Ledger, goal: str, target_repo: Path | str) -> str:
    """Record the user's goal as the ledger's root artifact."""
    base_ref = _git(Path(target_repo), "rev-parse", "HEAD")
    mandate = Mandate(
        stated_goal=goal, target_repo=str(target_repo), base_ref=base_ref
    )
    return ledger.append(mandate)


def build_loop(
    ledger: Ledger,
    provider: LLMProvider,
    runner: Runner,
    signer: Signer,
    target_repo: Path | str,
    env: EnvSpec,
):
    # langgraph is imported lazily (and only here) so that the rest of the
    # package — ledger, runners, functions — stays importable without it.
    # langchain-core emits a pending-deprecation notice from inside its own
    # filter-overriding warnings context, so ordinary filters can't silence
    # it; muting showwarning around the import is the only lever left.
    import warnings

    _showwarning = warnings.showwarning
    warnings.showwarning = lambda *args, **kwargs: None
    try:
        import langgraph.checkpoint.base  # noqa: F401  (warns at import)
        from langgraph.graph import END, START, StateGraph
    finally:
        warnings.showwarning = _showwarning

    target = Path(target_repo)

    # -- nodes ---------------------------------------------------------

    def scout_node(state: LoopState) -> dict:
        observations = scout(ledger.view(), provider, target, env)
        for obs in observations:
            ledger.append(obs)
        return {}

    def theorist_node(state: LoopState) -> dict:
        view = ledger.view()
        untried = view.untried_hypotheses()
        if not untried:
            for hyp in theorize(view, provider):
                ledger.append(hyp)
            untried = ledger.view().untried_hypotheses()
        if not untried:
            return {"hypothesis_id": None}
        # prefer the standing rival before asking for fresh theory
        return {
            "hypothesis_id": untried[0].artifact_id,
            "iteration": state.get("iteration", 0) + 1,
        }

    def preregister_node(state: LoopState) -> dict:
        prereg = preregister(ledger.view(), provider, state["hypothesis_id"], env)
        prereg_id = ledger.append(prereg)
        return {
            "prereg_id": prereg_id,
            "prereg_attempts": state.get("prereg_attempts", 0) + 1,
        }

    def adversary_node(state: LoopState) -> dict:
        attack = attack_prereg(ledger.view(), provider, state["prereg_id"], target)
        ledger.append(attack)
        return {}

    def implement_node(state: LoopState) -> dict:
        patch = implement(ledger.view(), provider, state["prereg_id"], target)
        return {"patch_id": ledger.append(patch)}

    _FATAL = (TreeMismatchError, RunnerUnavailable, GitError)

    def run_experiment_node(state: LoopState) -> dict:
        view = ledger.view()
        prereg = view.get(state["prereg_id"])
        patch = view.get(state["patch_id"])
        try:
            with Workspace.create(target, prereg.base_ref) as ws:
                result = runner.run(prereg, patch, ws, signer)
        except _FATAL as err:
            return {"verdict": f"fatal: {err}"}
        return {"result_id": ledger.append(result)}

    def replicate_node(state: LoopState) -> dict:
        try:
            artifacts = replicate_result(
                ledger.view(),
                state["result_id"],
                target_repo=target,
                runner=runner,
                signer=signer,
            )
        except _FATAL as err:
            return {"verdict": f"fatal: {err}"}
        for artifact in artifacts:
            ledger.append(artifact)
        return {}

    def canonize_node(state: LoopState) -> dict:
        try:
            claim = canonize(ledger, state["result_id"], target)
            return {"claim_id": claim.artifact_id, "verdict": "canonized"}
        except CanonRefused as refused:
            return {"verdict": f"refused: {'; '.join(refused.decision.reasons)}"}

    def make_halt(verdict: str):
        def halt(state: LoopState) -> dict:
            return {"verdict": verdict}

        return halt

    # -- routing -------------------------------------------------------

    def after_theorist(state: LoopState) -> str:
        return "preregister" if state.get("hypothesis_id") else "halt_exhausted"

    def after_adversary(state: LoopState) -> str:
        attacks = ledger.view().attacks_on(state["prereg_id"])
        if attacks and attacks[-1].verdict == "survived":
            return "implement"
        if state.get("prereg_attempts", 0) < state.get("max_prereg_attempts", 3):
            return "preregister"
        return "halt_blocked"

    def _fatal(state: LoopState) -> bool:
        return str(state.get("verdict") or "").startswith("fatal:")

    def after_experiment(state: LoopState) -> str:
        if _fatal(state):
            return "halt_fatal"
        result = ledger.get(state["result_id"])
        if result.verdict == "corroborated":
            return "replicate"
        if result.verdict == "inconclusive":
            return "halt_inconclusive"
        if state.get("iteration", 0) < state.get("max_iterations", 3):
            return "theorist"
        return "halt_exhausted"

    def after_replicate(state: LoopState) -> str:
        if _fatal(state):
            return "halt_fatal"
        view = ledger.view()
        if view.metaphysics_for(state["result_id"]) is not None:
            return "halt_metaphysics"
        replications = view.replications_of(state["result_id"])
        contradicted = view.retraction_of(state["result_id"]) is not None
        if replications and not contradicted and all(
            r.verdict == "corroborated" for r in replications
        ):
            return "canonize"
        return "halt_retracted"

    # -- wiring --------------------------------------------------------

    graph = StateGraph(LoopState)
    graph.add_node("scout", scout_node)
    graph.add_node("theorist", theorist_node)
    graph.add_node("preregister", preregister_node)
    graph.add_node("adversary_review", adversary_node)
    graph.add_node("implement", implement_node)
    graph.add_node("run_experiment", run_experiment_node)
    graph.add_node("replicate", replicate_node)
    graph.add_node("canonize", canonize_node)
    graph.add_node("halt_exhausted", make_halt("exhausted: no surviving hypothesis"))
    graph.add_node("halt_blocked", make_halt("blocked: no preregistration survived attack"))
    graph.add_node(
        "halt_inconclusive",
        make_halt("inconclusive: experiment hit an infrastructure error (metaphysics queue)"),
    )
    graph.add_node("halt_retracted", make_halt("retracted: replication contradicted the result"))
    graph.add_node(
        "halt_metaphysics",
        make_halt("quarantined: nondeterministic result under study (metaphysics queue)"),
    )
    # the fatal verdict text was set where the error was caught; keep it
    graph.add_node("halt_fatal", lambda state: {})

    graph.add_edge(START, "scout")
    graph.add_edge("scout", "theorist")
    graph.add_conditional_edges("theorist", after_theorist)
    graph.add_edge("preregister", "adversary_review")
    graph.add_conditional_edges("adversary_review", after_adversary)
    graph.add_edge("implement", "run_experiment")
    graph.add_conditional_edges("run_experiment", after_experiment)
    graph.add_conditional_edges("replicate", after_replicate)
    graph.add_edge("canonize", END)
    for halt in ("halt_exhausted", "halt_blocked", "halt_inconclusive",
                 "halt_retracted", "halt_metaphysics", "halt_fatal"):
        graph.add_edge(halt, END)

    return graph.compile()


def initial_state(
    ledger: Ledger,
    mandate_id: str,
    max_iterations: int = 3,
    max_prereg_attempts: int = 3,
) -> LoopState:
    return LoopState(
        ledger_path=str(ledger.path),
        mandate_id=mandate_id,
        hypothesis_id=None,
        prereg_id=None,
        patch_id=None,
        result_id=None,
        claim_id=None,
        iteration=0,
        max_iterations=max_iterations,
        prereg_attempts=0,
        max_prereg_attempts=max_prereg_attempts,
        verdict=None,
    )
