import pytest

from swarm.artifacts import Evidence, Observation
from swarm.ledger import ArtifactTooLargeError, Ledger


def _observation(size: int, mandate="mnd-0000000000000000") -> Observation:
    return Observation(
        statement="big",
        evidence=[Evidence(command="x", output_excerpt="y" * size)],
        observed_at="deadbeef",
        mandate=mandate,
    )


def test_oversized_artifact_rejected_before_write(tmp_path):
    ledger = Ledger(tmp_path / "ledger", max_artifact_bytes=10_000)
    events = ledger.path / "events.jsonl"
    before = events.read_text() if events.exists() else ""
    with pytest.raises(ArtifactTooLargeError, match="observation"):
        ledger.append(_observation(20_000))
    after = events.read_text() if events.exists() else ""
    assert before == after  # nothing reached the chain
    ledger.verify_chain()


def test_artifact_under_cap_accepted(tmp_path):
    ledger = Ledger(tmp_path / "ledger", max_artifact_bytes=10_000)
    aid = ledger.append(_observation(1_000))
    assert aid in ledger
    ledger.verify_chain()


def test_default_cap_is_generous(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    aid = ledger.append(_observation(100_000))  # well under 512 KiB
    assert aid in ledger
