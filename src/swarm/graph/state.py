"""Loop state: a thin view over the ledger.

Nodes carry only artifact ids and counters; every node re-reads the data
through LedgerView. The ledger is the data plane — state never holds
artifact copies that could go stale.
"""

from __future__ import annotations

from typing import TypedDict


class LoopState(TypedDict, total=False):
    ledger_path: str
    mandate_id: str
    hypothesis_id: str | None
    prereg_id: str | None
    patch_id: str | None
    result_id: str | None
    claim_id: str | None
    iteration: int
    max_iterations: int
    prereg_attempts: int
    max_prereg_attempts: int
    verdict: str | None  # final outcome reported by the CLI
