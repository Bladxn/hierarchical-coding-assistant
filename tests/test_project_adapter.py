from swarm.artifacts import CommandCriterion, TestCriterion
from swarm.artifacts import Evidence
from swarm.execution import project_adapter
from swarm.execution.runner import evaluate_criterion
from swarm.execution.workspace import Workspace


def test_default_adapter_reproduces_scout_baseline_evidence(target_repo, envspec):
    repo, base_sha = target_repo
    with Workspace.create(repo, base_sha) as ws:
        evidence = project_adapter.gather_baseline_evidence(ws, envspec)

    commands = [item.command for item in evidence]
    assert any("pytest" in command for command in commands)
    assert any(command == "git log -1 --oneline" for command in commands)
    assert any(command == "rglob *.py" for command in commands)
    assert any("test_mean_of_known_values" in item.output_excerpt for item in evidence)


def test_adapter_evaluates_test_criterion_like_runner(target_repo, envspec):
    repo, base_sha = target_repo
    criterion = TestCriterion(node_id="tests/test_stats.py::test_mean_of_known_values")
    with Workspace.create(repo, base_sha) as ws:
        adapter_outcome, _ = project_adapter.evaluate_criterion(
            0, criterion, ws, envspec
        )
    with Workspace.create(repo, base_sha) as ws:
        runner_outcome, _ = evaluate_criterion(0, criterion, ws, envspec)

    assert adapter_outcome == runner_outcome


def test_adapter_evaluates_command_criterion_like_runner(target_repo, envspec):
    repo, base_sha = target_repo
    criterion = CommandCriterion(argv=["python", "-c", "print('ok')"], expect_exit=0)
    with Workspace.create(repo, base_sha) as ws:
        adapter_outcome, _ = project_adapter.evaluate_criterion(
            0, criterion, ws, envspec
        )
    with Workspace.create(repo, base_sha) as ws:
        runner_outcome, _ = evaluate_criterion(0, criterion, ws, envspec)

    assert adapter_outcome == runner_outcome


def test_adapter_targets_context_files_mentioned_by_evidence(target_repo, envspec):
    repo, base_sha = target_repo
    with Workspace.create(repo, base_sha) as ws:
        (ws.path / "unrelated.py").write_text("SHOULD_NOT_BE_DUMPED = True\n")
        evidence = [
            Evidence(
                command="pytest tests/test_stats.py::test_mean_of_known_values",
                output_excerpt="buggy_calc/stats.py:4: assertion failed",
            )
        ]
        context = project_adapter.implementation_context(ws, evidence)

    assert "--- buggy_calc/stats.py ---" in context
    assert "SHOULD_NOT_BE_DUMPED" not in context
