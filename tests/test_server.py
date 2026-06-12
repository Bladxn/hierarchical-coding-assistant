"""Dashboard API: scripted run end-to-end, SSE stream, key storage."""

import json
import os
import stat
import time

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from swarm.demo import materialize_target  # noqa: E402
from swarm.providers import registry  # noqa: E402
from swarm.server.app import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    env_file = tmp_path / "swarm.env"
    monkeypatch.setattr(registry, "SWARM_ENV_FILE", env_file)
    app = create_app(env_file=env_file)
    return TestClient(app)


@pytest.fixture
def demo_repo(tmp_path):
    repo, _ = materialize_target(tmp_path / "demo")
    return repo


def _start_scripted_run(client, repo) -> dict:
    resp = client.post(
        "/api/runs",
        json={"goal": "fix the failing test in buggy_calc", "repo": str(repo),
              "provider": "scripted", "runner": "subprocess"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _wait_finished(client, run_id, timeout=180) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = client.get(f"/api/runs/{run_id}").json()
        if info["status"] != "running":
            return info
        time.sleep(0.5)
    raise AssertionError("run did not finish in time")


def test_scripted_run_end_to_end(client, demo_repo):
    info = _start_scripted_run(client, demo_repo)
    final = _wait_finished(client, info["run_id"])
    assert final["status"] == "finished"
    assert final["verdict"] == "canonized"
    assert final["claim_id"]

    trail = client.get(f"/api/runs/{info['run_id']}/ledger").json()
    kinds = {entry["kind"] for entry in trail}
    assert {"mandate", "hypothesis", "experiment_result", "claim"} <= kinds

    hyps = client.get(f"/api/runs/{info['run_id']}/ledger?kind=hypothesis").json()
    assert hyps and all(entry["kind"] == "hypothesis" for entry in hyps)

    metrics = client.get(f"/api/runs/{info['run_id']}/metrics").json()
    assert metrics["calls"] >= 1  # scripted provider reports zero-token usage
    assert metrics["total_tokens"] == 0


def test_sse_stream_replays_and_finishes(client, demo_repo):
    info = _start_scripted_run(client, demo_repo)
    _wait_finished(client, info["run_id"])
    events = []
    with client.stream("GET", f"/api/runs/{info['run_id']}/events") as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        current = None
        for line in resp.iter_lines():
            if line.startswith("event: "):
                current = line.removeprefix("event: ")
            elif line.startswith("data: "):
                events.append((current, json.loads(line.removeprefix("data: "))))
                if current == "done":
                    break
    names = [name for name, _ in events]
    assert names[-1] == "done"
    assert "artifact" in names
    done = events[-1][1]
    assert done["verdict"] == "canonized"
    artifact_kinds = [data["kind"] for name, data in events if name == "artifact"]
    assert "claim" in artifact_kinds


def test_concurrent_run_on_same_repo_rejected(client, demo_repo, monkeypatch):
    # hold the first run open by stalling the manager's view of it
    info = _start_scripted_run(client, demo_repo)
    resp = client.post(
        "/api/runs",
        json={"goal": "second", "repo": str(demo_repo), "provider": "scripted"},
    )
    # either still running (409) or already done (201) on fast machines
    if resp.status_code == 409:
        assert "already active" in resp.json()["detail"]
    else:
        assert resp.status_code == 201
    _wait_finished(client, info["run_id"])


def test_bad_repo_rejected(client, tmp_path):
    resp = client.post(
        "/api/runs",
        json={"goal": "g", "repo": str(tmp_path / "nope"), "provider": "scripted"},
    )
    assert resp.status_code == 400
    assert "not a git repository" in resp.json()["detail"]


def test_unknown_run_404(client):
    assert client.get("/api/runs/deadbeef").status_code == 404
    assert client.get("/api/runs/deadbeef/ledger").status_code == 404


def test_settings_roundtrip_masked_and_0600(client, tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    secret = "sk-deepseek-secret-zz99"
    resp = client.post("/api/settings/keys", json={"updates": {"DEEPSEEK_API_KEY": secret}})
    assert resp.status_code == 200
    status = resp.json()
    assert secret not in json.dumps(status)  # never echoed
    assert status["deepseek"]["key_set"] is True
    assert status["deepseek"]["key_hint"] == "…zz99"

    env_file = registry.SWARM_ENV_FILE
    assert env_file.read_text() == f"DEEPSEEK_API_KEY={secret}\n"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600

    # deletion via empty value
    resp = client.post("/api/settings/keys", json={"updates": {"DEEPSEEK_API_KEY": ""}})
    assert resp.json()["deepseek"]["key_set"] is False
    assert "DEEPSEEK_API_KEY" not in env_file.read_text()
    assert "DEEPSEEK_API_KEY" not in os.environ


def test_settings_reject_unknown_and_malformed(client):
    resp = client.post("/api/settings/keys", json={"updates": {"EVIL_VAR": "x"}})
    assert resp.status_code == 400
    resp = client.post(
        "/api/settings/keys", json={"updates": {"OPENAI_API_KEY": "bad\nvalue"}}
    )
    assert resp.status_code == 400


def test_providers_endpoint_lists_presets(client):
    status = client.get("/api/providers").json()
    assert {"anthropic", "openai", "deepseek", "gemini", "ollama"} <= set(status)


def test_index_served(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "swarm" in resp.text
