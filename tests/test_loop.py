"""The full epistemic loop, end to end, offline."""

from swarm.demo import materialize_target, scripted_scenario
from swarm.execution.envspec import EnvSpec
from swarm.execution.subprocess_runner import SubprocessRunner
from swarm.graph.loop import build_loop, file_mandate, initial_state
from swarm.ledger import Ledger


def _run_demo_loop(tmp_path):
    repo, base_sha = materialize_target(tmp_path)
    ledger = Ledger(tmp_path / "ledger")
    provider = scripted_scenario()
    runner = SubprocessRunner()
    env = EnvSpec(timeout_s=120)
    mandate_id = file_mandate(ledger, "fix the failing test in buggy_calc", repo)
    graph = build_loop(ledger, provider, runner, ledger.signer(), repo, env)
    state = graph.invoke(
        initial_state(ledger, mandate_id), config={"recursion_limit": 100}
    )
    return repo, ledger, state


def test_loop_reaches_canonization(tmp_path):
    repo, ledger, state = _run_demo_loop(tmp_path)
    assert state["verdict"] == "canonized"
    assert state["claim_id"] is not None
    claim = ledger.get(state["claim_id"])
    assert claim.status == "satisfied"
    # the planted bug is actually fixed on the target's main line
    assert "len(xs) - 1" not in (repo / "buggy_calc" / "stats.py").read_text()


def test_loop_takes_the_falsification_path_once(tmp_path):
    _, ledger, _ = _run_demo_loop(tmp_path)
    kinds = [env.kind for env in ledger.trail()]
    results = [
        ledger.get(env.artifact_id)
        for env in ledger.trail()
        if env.kind == "experiment_result"
    ]
    originals = [r for r in results if r.replication_of is None]
    replications = [r for r in results if r.replication_of is not None]
    assert [r.verdict for r in originals] == ["falsified", "corroborated"]
    assert len(replications) == 1 and replications[0].verdict == "corroborated"
    # two rival hypotheses were on the table before anything was tried
    assert kinds.count("hypothesis") == 2


def test_trail_proves_prereg_before_implementation(tmp_path):
    _, ledger, _ = _run_demo_loop(tmp_path)
    trail = ledger.trail()
    seq_of = lambda kind: [e.seq for e in trail if e.kind == kind]
    prereg_seqs, patch_seqs = seq_of("preregistration"), seq_of("patch")
    assert len(prereg_seqs) == len(patch_seqs) == 2
    for prereg_seq, patch_seq in zip(prereg_seqs, patch_seqs):
        assert prereg_seq < patch_seq
    # and every preregistration was attacked before its patch existed
    attack_seqs = seq_of("attack")
    for attack_seq, patch_seq in zip(attack_seqs, patch_seqs):
        assert attack_seq < patch_seq


def test_ledger_chain_verifies_after_full_run(tmp_path):
    _, ledger, _ = _run_demo_loop(tmp_path)
    fresh = Ledger(ledger.path)
    assert fresh.verify_chain()
    assert len(fresh.trail()) == len(ledger.trail())
