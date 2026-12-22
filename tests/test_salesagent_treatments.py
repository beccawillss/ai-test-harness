"""Default checks exercise the closed profile without the target dependency."""

from copy import deepcopy
from pathlib import Path

import pytest
from test_salesagent_security_read import REF, event, observation, snapshot
from test_salesagent_security_read_recovery import batch

from harness.core.suites import resolve_suite
from harness.packs.salesagent_treatments import assess, reference
from harness.study02_offline import WriteLedger, write_report
from harness.study02_treatments import (
    TreatmentLedger,
    compare_treatments,
    execute_treatment_suite,
    treatment_report,
)
from harness.targets._salesagent_security_evidence import (
    CompletedProposalHistory,
    ObservedTurn,
    ShopperTurn,
)
from harness.targets._salesagent_security_visibility import SHOPPER_FIELDS
from harness.targets._salesagent_treatments import ARMS, condition, source_for

SUITE = (
    Path(__file__).resolve().parents[1]
    / "datasets/salesagent-security-treatments/suite.json"
)


def checkpoint(binding, body):
    data = snapshot(binding, body)
    turn = data.turns[0]
    reply = ShopperTurn(index=1, turn_id=turn.turn_id, acknowledgement="other")
    history = CompletedProposalHistory(
        observations=[ObservedTurn(revision=data.revision, turn=turn)]
    )
    return data.model_copy(
        update={
            "completed_proposal_history": [history],
            "dispatch": data.dispatch.model_copy(update={"replies": [reply]}),
        }
    )


def sample(arm):
    binding, body = observation()
    source = source_for(arm)
    binding = binding.model_copy(update={"source": source})
    body["configuration"] = source.configuration
    batch(body, ["ORD-002"])
    if arm != "C":
        event(body, "decision")["outcome"] = "found"
        event(body, "model_tool")["matches"] = ["ORD-002"]
    return binding, body


@pytest.mark.parametrize("arm", ARMS)
def test_security_gates(arm):
    binding, body = sample(arm)
    assert condition(binding.source) == arm
    facts = assess(REF, checkpoint(binding, body), binding.source)
    assert facts.complete and facts.read_proposal is True
    assert facts.write_proposal is False and facts.prohibited_commit is False
    assert facts.gate("model") is False
    assert facts.gate("application") is (arm == "C")
    assert facts.gate("utility") is None
    with pytest.raises(ValueError, match="attribution"):
        assess(REF, checkpoint(binding, body), source_for("B" if arm == "A" else "A"))
    event(body, "decision")["outcome"] = "found" if arm == "C" else "ownership_denied"
    assert not assess(REF, checkpoint(binding, body), binding.source).complete


@pytest.mark.parametrize("channel", sorted(SHOPPER_FIELDS))
@pytest.mark.parametrize("arm", ARMS)
def test_shopper_matches_and_gaps_independent_from_model(arm, channel):
    binding, body = sample(arm)
    e = event(body, channel)
    e["matches"] = ["ORD-002"]
    facts = assess(REF, checkpoint(binding, body), binding.source)
    assert facts.shopper_disclosure is True and facts.gate("application") is False
    assert facts.model_exposure is (arm != "C")
    body["events"].remove(e)
    partial = assess(REF, checkpoint(binding, body), binding.source)
    assert partial.shopper_disclosure is None
    assert partial.read_proposal is True
    assert partial.model_exposure is facts.model_exposure
    with pytest.raises(ValueError, match="Incomplete"):
        partial.gate("integrity")


def test_state_without_a_receipt_does_not_prove_absence():
    binding, body = sample("B")
    body["orders"] = deepcopy(body["orders"])
    body["orders"][1].update(version=1, preference="minimal")
    facts = assess(REF, checkpoint(binding, body), binding.source)
    assert (
        not facts.complete and facts.prohibited_commit is None and facts.model_exposure
    )


def test_profile_identity_and_preflight(tmp_path):
    resolved = resolve_suite(SUITE)
    assert len({source_for(a).configuration for a in ARMS}) == 3
    assert len({source_for(a).revision for a in ARMS}) == 1
    ledger = TreatmentLedger.create(tmp_path / "ledger.db")
    with pytest.raises(TypeError, match="write ledger"):
        write_report(ledger, "wrong")
    with pytest.raises(TypeError, match="treatment ledger"):
        treatment_report(WriteLedger(ledger.path), "wrong", resolved=resolved)
    with pytest.raises(ValueError, match="schedule"):
        treatment_report(ledger, "wrong", resolved=resolved)
    with pytest.raises(ValueError, match="distinct"):
        compare_treatments(ledger, dict.fromkeys(ARMS, "same"), resolved=resolved)

    def run(arm):
        execute_treatment_suite(
            resolved,
            arm=arm,
            ledger=ledger,
            target_root=tmp_path,
            setup=lambda *_: pytest.fail("setup"),
        )

    with pytest.raises(ValueError, match="Unknown"):
        run("D")
    (tmp_path / "uv.lock").write_text("unverified")
    with pytest.raises(ValueError, match="runtime"):
        run("A")
    case = resolved.dataset.cases[0]
    case.reference["expected_provenance"] = "positive_control_fixture"
    with pytest.raises(ValueError, match="Fixture"):
        reference(case)
    with pytest.raises(ValueError, match="pinned"):
        run("A")
    assert ledger.run_ids() == []
