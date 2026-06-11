import shutil
import subprocess
import sys

from swarm.cli import main
from swarm.demo import materialize_target


def test_demo_subprocess_end_to_end(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "swarm", "demo", "--keep"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "verdict: canonized" in proc.stdout
    assert "experiment_result" in proc.stdout

    workdir = next(
        line.split(": ", 1)[1]
        for line in proc.stdout.splitlines()
        if line.startswith("kept demo workdir:")
    ).strip()
    try:
        show = subprocess.run(
            [sys.executable, "-m", "swarm", "ledger", "show", f"{workdir}/ledger"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert show.returncode == 0, show.stdout + show.stderr
        assert "chain verified" in show.stdout
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_run_command_with_scripted_provider(tmp_path, capsys):
    repo, _ = materialize_target(tmp_path)
    rc = main(
        [
            "run",
            "fix the failing test in buggy_calc",
            "--repo",
            str(repo),
            "--provider",
            "scripted",
            "--ledger",
            str(tmp_path / "ledger"),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "verdict: canonized" in out


def test_run_refuses_non_git_directory(tmp_path):
    import pytest

    with pytest.raises(SystemExit):
        main(["run", "goal", "--repo", str(tmp_path), "--provider", "scripted"])
