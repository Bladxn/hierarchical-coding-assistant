import pytest

from conftest import CORRECT_PATCH, pipeline
from swarm.execution.docker_runner import DockerRunner
from swarm.execution.envspec import EnvSpec

docker_available = DockerRunner().available()


def test_available_is_a_clean_boolean():
    assert isinstance(DockerRunner().available(), bool)


def test_image_tag_is_pinned_to_envspec_hash():
    runner = DockerRunner()
    a = runner.image_tag(EnvSpec())
    b = runner.image_tag(EnvSpec())
    c = runner.image_tag(EnvSpec(env={"X": "1"}))
    assert a == b  # identical specs share a cached image
    assert a != c
    assert a.startswith("swarm-env:")


def test_base_image_derived_from_python_version():
    runner = DockerRunner()
    assert runner.base_image(EnvSpec(python="3.12")) == "python:3.12-slim"
    assert runner.base_image(EnvSpec(image="custom:1")) == "custom:1"


@pytest.mark.skipif(not docker_available, reason="no Docker daemon in this environment")
def test_docker_run_corroborates_correct_patch(ledger, target_repo):
    env = EnvSpec(runner="docker", timeout_s=300)
    *_, result = pipeline(ledger, target_repo, env, DockerRunner(), CORRECT_PATCH)
    assert result.verdict == "corroborated"
    assert result.proof.runner == "docker"
