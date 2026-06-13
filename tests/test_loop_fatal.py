"""Runner infrastructure failures surface as clean fatal verdicts, not
tracebacks escaping graph.invoke()."""

from swarm.demo import materialize_target, scripted_scenario
from swarm.execution.envspec import EnvSpec
from swarm.execution.runner import RunnerUnavailable, TreeMismatchError
from swarm.execution.subprocess_runner import SubprocessRunner
from swarm.graph.loop import build_loop, file_mandate, initial_state
from swarm.ledger import Ledger


class _BrokenRunner:
    name = "subprocess"

    def __init__(self, error: Exception):
        self._error = error

    def available(self):
        return True

    def run(self, prereg, patch, workspace, signer, replication_of=None):
        raise self._error


def _run_with(tmp_path, runner):
    repo, _ = materialize_target(tmp_path)
    ledger = Ledger(tmp_path / "ledger")
    env = EnvSpec(timeout_s=120)
    mandate_id = file_mandate(ledger, "fix the failing test in buggy_calc", repo)
    graph = build_loop(ledger, scripted_scenario(), runner, ledger.signer(), repo, env)
    return ledger, graph.invoke(
        initial_state(ledger, mandate_id), config={"recursion_limit": 100}
    )


def test_runner_unavailable_is_fatal_verdict(tmp_path):
    ledger, state = _run_with(
        tmp_path, _BrokenRunner(RunnerUnavailable("image build failed: no daemon"))
    )
    assert state["verdict"].startswith("fatal:")
    assert "image build failed" in state["verdict"]
    assert state.get("claim_id") is None
    ledger.verify_chain()  # the partial trail is still consistent


def test_tree_mismatch_is_fatal_verdict(tmp_path):
    _, state = _run_with(
        tmp_path, _BrokenRunner(TreeMismatchError("patch tree abc not reproduced"))
    )
    assert state["verdict"].startswith("fatal:")
    assert "not reproduced" in state["verdict"]


class _FatalOnReplication:
    """Real first run; the clean-room replication blows up."""

    name = "subprocess"

    def __init__(self):
        self._inner = SubprocessRunner()

    def available(self):
        return True

    def run(self, prereg, patch, workspace, signer, replication_of=None):
        if replication_of is not None:
            raise RunnerUnavailable("replication container vanished")
        return self._inner.run(prereg, patch, workspace, signer, replication_of)


def test_fatal_during_replication(tmp_path):
    _, state = _run_with(tmp_path, _FatalOnReplication())
    assert state["verdict"].startswith("fatal:")
    assert "replication container vanished" in state["verdict"]
