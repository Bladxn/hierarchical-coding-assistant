import json

import pytest

from swarm.artifacts import Hypothesis, Mandate
from swarm.ledger import Ledger, LedgerTamperedError


def _mandate(goal="g"):
    return Mandate(stated_goal=goal, target_repo="/r", base_ref="abc")


def test_append_and_get_round_trip(ledger):
    mid = ledger.append(_mandate())
    assert ledger.get(mid) == _mandate()
    assert mid in ledger


def test_append_is_idempotent_for_identical_content(ledger):
    a = ledger.append(_mandate())
    b = ledger.append(_mandate())
    assert a == b
    assert len(ledger.trail()) == 1


def test_ledger_has_no_update_or_delete_api(ledger):
    assert not hasattr(ledger, "update")
    assert not hasattr(ledger, "delete")


def test_reload_preserves_artifacts(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    mid = ledger.append(_mandate())
    hid = ledger.append(Hypothesis(claim="c", mandate=mid))
    reloaded = Ledger(tmp_path / "ledger")
    assert reloaded.get(mid) == _mandate()
    assert reloaded.get(hid).claim == "c"
    assert reloaded.verify_chain()


def test_chain_detects_hand_edited_payload(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    mid = ledger.append(_mandate())
    ledger.append(Hypothesis(claim="c", mandate=mid))

    events_file = tmp_path / "ledger" / "events.jsonl"
    lines = events_file.read_text().splitlines()
    doctored = json.loads(lines[0])
    doctored["payload"]["stated_goal"] = "doctored goal"
    lines[0] = json.dumps(doctored)
    events_file.write_text("\n".join(lines) + "\n")

    fresh = Ledger(tmp_path / "ledger")
    with pytest.raises(LedgerTamperedError):
        fresh.get(mid)


def test_chain_detects_reordered_envelopes(tmp_path):
    ledger = Ledger(tmp_path / "ledger")
    mid = ledger.append(_mandate())
    ledger.append(Hypothesis(claim="c", mandate=mid))

    events_file = tmp_path / "ledger" / "events.jsonl"
    lines = events_file.read_text().splitlines()
    events_file.write_text("\n".join(reversed(lines)) + "\n")

    with pytest.raises(LedgerTamperedError):
        Ledger(tmp_path / "ledger")


def test_view_queries(ledger):
    mid = ledger.append(_mandate())
    h1 = ledger.append(Hypothesis(claim="first", mandate=mid))
    h2 = ledger.append(Hypothesis(claim="second", rivals=[h1], mandate=mid))
    view = ledger.view()
    assert view.mandate().stated_goal == "g"
    assert [h.claim for h in view.hypotheses()] == ["first", "second"]
    assert {h.artifact_id for h in view.untried_hypotheses()} == {h1, h2}
    assert view.get(h2).rivals == [h1]


def test_view_mandate_raises_when_empty(ledger):
    with pytest.raises(LookupError):
        ledger.view().mandate()
