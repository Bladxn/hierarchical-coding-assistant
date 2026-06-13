"""Live run stream: SSE over the ledger and metrics JSONL files.

Every ledger append is a single fsynced line, so tailing by byte offset is
reliable: replay what exists, then poll for growth until the run leaves
the "running" state and the files are drained.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import AsyncIterator

from swarm.textutil import summarize_payload

POLL_INTERVAL_S = 0.3


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _read_new_lines(path: Path, offset: int) -> tuple[list[str], int]:
    """Complete new lines after `offset`; a partial trailing line waits."""
    if not path.exists():
        return [], offset
    with path.open("rb") as f:
        f.seek(offset)
        chunk = f.read()
    if not chunk:
        return [], offset
    end = chunk.rfind(b"\n")
    if end == -1:
        return [], offset  # incomplete line: pick it up next poll
    complete = chunk[: end + 1]
    lines = [ln for ln in complete.decode().splitlines() if ln.strip()]
    return lines, offset + len(complete)


def _artifact_event(line: str) -> str:
    envelope = json.loads(line)
    return _sse(
        "artifact",
        {
            "seq": envelope["seq"],
            "kind": envelope["kind"],
            "artifact_id": envelope["artifact_id"],
            "ts": envelope["ts"],
            "summary": summarize_payload(envelope["payload"]),
            "payload": envelope["payload"],
        },
    )


async def tail_run(manager, run_id: str) -> AsyncIterator[str]:
    info = manager.get(run_id)
    ledger_dir = Path(info.ledger_dir)
    events_file = ledger_dir / "events.jsonl"
    metrics_file = ledger_dir / "metrics.jsonl"
    events_offset = 0
    metrics_offset = 0

    while True:
        lines, events_offset = _read_new_lines(events_file, events_offset)
        for line in lines:
            yield _artifact_event(line)
        lines, metrics_offset = _read_new_lines(metrics_file, metrics_offset)
        for line in lines:
            yield _sse("usage", json.loads(line))

        info = manager.get(run_id)
        if info.status != "running":
            # drain anything written between the last poll and the finish
            lines, events_offset = _read_new_lines(events_file, events_offset)
            for line in lines:
                yield _artifact_event(line)
            lines, metrics_offset = _read_new_lines(metrics_file, metrics_offset)
            for line in lines:
                yield _sse("usage", json.loads(line))
            yield _sse(
                "done",
                {
                    "status": info.status,
                    "verdict": info.verdict,
                    "claim_id": info.claim_id,
                },
            )
            return
        await asyncio.sleep(POLL_INTERVAL_S)
