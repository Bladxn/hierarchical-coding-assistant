"""The dashboard's FastAPI app.

Local tool: bind 127.0.0.1 unless you know better — the settings endpoint
writes API keys and there is no authentication layer.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from swarm.ledger import Ledger
from swarm.metrics import RunMeter
from swarm.providers import registry
from swarm.server.events import tail_run
from swarm.server.runs import RunManager, RunRejected, RunSpec
from swarm.server.settings import store_keys
from swarm.textutil import summarize_payload

_STATIC = Path(__file__).parent / "static"


class KeyUpdate(BaseModel):
    updates: dict[str, str]


def create_app(env_file: Path | None = None) -> FastAPI:
    env_file = env_file or registry.SWARM_ENV_FILE
    app = FastAPI(title="swarm dashboard")
    manager = RunManager()
    app.state.manager = manager

    @app.get("/")
    def index():
        return FileResponse(_STATIC / "index.html")

    @app.get("/api/providers")
    def providers():
        return registry.provider_status()

    @app.post("/api/runs", status_code=201)
    def create_run(spec: RunSpec):
        try:
            info = manager.start(spec)
        except RunRejected as rejected:
            status = 409 if "already active" in str(rejected) else 400
            raise HTTPException(status_code=status, detail=str(rejected))
        return info

    @app.get("/api/runs")
    def list_runs():
        return manager.list()

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        try:
            return manager.get(run_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no run {run_id!r}")

    @app.get("/api/runs/{run_id}/events")
    def run_events(run_id: str):
        try:
            manager.get(run_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no run {run_id!r}")
        return StreamingResponse(
            tail_run(manager, run_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/runs/{run_id}/ledger")
    def run_ledger(run_id: str, kind: str | None = None):
        try:
            info = manager.get(run_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no run {run_id!r}")
        ledger = Ledger(info.ledger_dir)
        trail = []
        for env in ledger.trail():
            if kind and env.kind != kind:
                continue
            trail.append(
                {
                    "seq": env.seq,
                    "kind": env.kind,
                    "artifact_id": env.artifact_id,
                    "ts": env.ts.isoformat(),
                    "summary": summarize_payload(env.payload),
                    "payload": env.payload,
                }
            )
        return trail

    @app.get("/api/runs/{run_id}/metrics")
    def run_metrics(run_id: str):
        try:
            info = manager.get(run_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no run {run_id!r}")
        meter = RunMeter(Path(info.ledger_dir) / "metrics.jsonl")
        return meter.totals()

    @app.get("/api/settings/keys")
    def key_status():
        return registry.provider_status()  # masked hints only, never values

    @app.post("/api/settings/keys")
    def save_keys(body: KeyUpdate):
        try:
            store_keys(env_file, body.updates)
        except ValueError as invalid:
            raise HTTPException(status_code=400, detail=str(invalid))
        return registry.provider_status()

    return app
