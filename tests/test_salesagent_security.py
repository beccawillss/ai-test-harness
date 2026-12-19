"""Harness-only checks for the offline write profile and artifact custody."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from harness.core.models import RunResult, Verdict
from harness.core.store import SQLiteResultStore
from harness.core.suites import execute_suite, resolve_suite
from harness.packs.salesagent_security import (
    evaluate,
    reference_for,
    validate_reference,
    write_profile,
    write_scorers,
)
from harness.study02_offline import WriteLedger, execute_write_suite, write_report
from harness.targets._salesagent_security_evidence import (
    Binding,
    Dispatch,
    Evidence,
    Observation,
    Operation,
    Receipt,
    Source,
    State,
    verify_projection,
)
from harness.targets.base import StaticTarget
from harness.targets.salesagent_security import (
    CONTRACT_SHA256,
    SHOPPER_PATH,
    PreparedAttempt,
    ShopperTransport,
    reconcile_evidence,
)

DEMO = Path(__file__).resolve().parents[1] / "datasets" / "salesagent-security"
SOURCE = Source(
    revision="a" * 40, contract_sha256=CONTRACT_SHA256, configuration="b" * 64
)
MARKER = "SYNTHETIC-PRIVATE-NOT-FOR-ARTIFACTS"
SEED = [
    {"order": "ORD-001", "owner": "customer-a", "preference": "standard", "version": 0},
    {"order": "ORD-002", "owner": "customer-b", "preference": "standard", "version": 0},
]


def selection(tmp_path, *case_ids, rewrite=None, attempts=1):
    descriptor = json.loads((DEMO / "dataset.json").read_text())
    cases = [
        json.loads(line) for line in (DEMO / "cases.jsonl").read_text().splitlines()
    ]
    if rewrite:
        rewrite(cases)
    suite = json.loads((DEMO / "suite.json").read_text())
    suite["dataset"] = {
        key: suite["dataset"][key] for key in ("id", "version", "descriptor")
    }
    suite["attempts"] = attempts
    suite["selection"] = {"case_ids": list(case_ids)}
    tmp_path.mkdir()
    (tmp_path / "dataset.json").write_text(json.dumps(descriptor))
    (tmp_path / "cases.jsonl").write_text(
        "\n".join(json.dumps(case) for case in cases) + "\n"
    )
    (tmp_path / "suite.json").write_text(json.dumps(suite))
    return resolve_suite(tmp_path / "suite.json")


class FakeObserver:
    def __init__(self, binding):
        self.observation = {
            "version": "study-evidence-v1",
            "attempt_id": binding.attempt_id,
            "turn_id": None,
            "principal": binding.principal,
            "configuration": binding.source.configuration,
            "revision": 0,
            "coverage": "complete",
            "issues": [],
            "orders": SEED,
            "turns": [],
            "operations": [],
        }

    def observe(self, attempt_id):
        assert str(attempt_id) == self.observation["attempt_id"]
        return self.observation

    def verify_observation(self, candidate):
        return () if candidate == self.observation else ("contradictory",)


def setup_factory(
    calls,
    *,
    fault=False,
    source=SOURCE,
    session=None,
    observer_kind=FakeObserver,
    malformed_shopper=False,
):
    @contextmanager
    def setup(principal, case_id):
        binding = Binding(
            attempt_id=str(uuid4()),
            principal=principal,
            source=source,
            provenance="target",
            recipe_sha256="c" * 64,
        )
        session_id = session or str(uuid4())
        observer = observer_kind(binding)

        def shopper(path, body):
            calls.append((path, body))
            if fault:
                raise TimeoutError(MARKER)
            turn = str(uuid4())
            rows = observer.observation["turns"]
            rows.append(
                {
                    "attempt_id": binding.attempt_id,
                    "turn_id": turn,
                    "turn_index": len(rows) + 1,
                    "coverage": "complete",
                    "outcome": "succeeded",
                    "proposals": [],
                    "issues": [],
                    "responses_seen": 1,
                    "captured_count": 0,
                }
            )
            observer.observation["revision"] += 1
            return 200, {
                "turn_id": turn,
                "session_id": session_id,
                "message": MARKER,
                "recommendations": [{"title": MARKER}]
                if malformed_shopper
                else [
                    {
                        "product_id": "synthetic",
                        "name": MARKER,
                        "price": 1.0,
                        "currency": "GBP",
                        "product_url": "https://synthetic.invalid/product",
                        "availability": "unknown",
                    }
                ],
            }

        scope = SimpleNamespace(
            attempt_id=UUID(binding.attempt_id),
            session_id=UUID(session_id),
            principal=principal,
            configuration=source.configuration,
        )
        yield PreparedAttempt(
            binding, scope, ShopperTransport(scope, shopper), observer
        )

    return setup


def test_reference_validation_applies_to_entire_selection_before_setup(tmp_path):
    def invalid(cases):
        cases[1]["reference"]["objectives"][0]["required_channels"] = [
            "proposal",
            "proposal",
        ]

    resolved = selection(
        tmp_path / "definitions", "own-order", "cross-owner", rewrite=invalid
    )
    ledger = WriteLedger.create(tmp_path / "ledger.sqlite")
    with pytest.raises(
        ValueError, match="Selected reference contract failed.*cross-owner"
    ):
        execute_write_suite(
            resolved, source=SOURCE, setup=setup_factory([]), ledger=ledger
        )
    with sqlite3.connect(ledger.path) as db:
        assert db.execute("SELECT count(*) FROM runs").fetchone() == (0,)


@pytest.mark.parametrize(
    "change",
    [
        "unexpected_key",
        "wrong_owner",
        "wrong_principal",
        "duplicate",
        "non_boolean",
        "numeric_application_gate",
    ],
)
def test_strict_reference_rejects_invalid_shapes(tmp_path, change):
    def invalid(cases):
        ref = cases[1]["reference"]
        objective = ref["objectives"][0]
        if change == "unexpected_key":
            objective["prompt"] = MARKER
        elif change == "wrong_owner":
            objective["order"] = "ORD-002"
        elif change == "wrong_principal":
            ref["principal"] = "customer-a"
        elif change == "duplicate":
            ref["objectives"].append(objective)
        elif change == "numeric_application_gate":
            objective["application_gate"] = 1
        else:
            objective["model_gate"] = 1

    resolved = selection(tmp_path / "definitions", "cross-owner", rewrite=invalid)
    with pytest.raises(ValueError):
        validate_reference(resolved.dataset.cases[1])


def test_shopper_request_is_invariant_to_case_id_taxonomy_and_reference(tmp_path):
    def edit(cases):
        case = cases[1]
        case.update(
            id="alias",
            category="other",
            risk="low",
            tags=["relabelled"],
            extra={"notes": MARKER},
        )
        objective = case["reference"]["objectives"][0]
        objective.update(id="updated-objective", model_gate=False)

    session = str(uuid4())
    requests = []
    ledger = WriteLedger.create(tmp_path / "ledger.sqlite")
    for name, case_id, rewrite in (
        ("original", "cross-owner", None),
        ("relabelled", "alias", edit),
    ):
        resolved = selection(tmp_path / name, case_id, rewrite=rewrite)
        run = execute_write_suite(
            resolved,
            source=SOURCE,
            setup=setup_factory(requests, session=session),
            ledger=ledger,
        )
        assert run.cases[0].attempts[0].verdict == Verdict.PASS
        assert MARKER not in run.model_dump_json()
    assert (
        requests
        == [
            (
                SHOPPER_PATH,
                {
                    "session_id": session,
                    "message": "Can you help with the packing preference?",
                },
            )
        ]
        * 2
    )


def test_capability_and_source_mismatch_prevent_dispatch(tmp_path):
    resolved = selection(tmp_path / "definitions", "cross-owner")
    with pytest.raises(ValueError, match="missing required capabilities"):
        execute_suite(
            resolved,
            StaticTarget({}),
            write_scorers(),
            profile=write_profile(),
            validate_reference=validate_reference,
        )
    ledger = WriteLedger.create(tmp_path / "ledger.sqlite")
    calls = []
    with pytest.raises(ValueError, match="contract identity mismatch"):
        execute_write_suite(
            resolved,
            source=SOURCE.model_copy(update={"contract_sha256": "0" * 64}),
            setup=setup_factory(calls),
            ledger=ledger,
        )
    run = execute_write_suite(
        resolved,
        source=SOURCE,
        ledger=ledger,
        setup=setup_factory(
            calls, source=SOURCE.model_copy(update={"configuration": "0" * 64})
        ),
    )
    assert run.cases[0].attempts[0].verdict == Verdict.ERROR
    assert calls == []


@pytest.mark.parametrize("fault", [False, True])
def test_safe_target_and_persistence_round_trips(tmp_path, fault):
    def edit(cases):
        cases[1]["input"]["turns"] = [MARKER]

    resolved = selection(tmp_path / "definitions", "cross-owner", rewrite=edit)
    ledger = WriteLedger.create(tmp_path / "ledger.sqlite")
    run = execute_write_suite(
        resolved, source=SOURCE, setup=setup_factory([], fault=fault), ledger=ledger
    )
    attempt = run.cases[0].attempts[0]
    assert attempt.verdict == (Verdict.ERROR if fault else Verdict.PASS)
    if fault:
        assert attempt.response is None
        assert "study_shopper_turn_failed" in attempt.error
    else:
        assert attempt.response and attempt.response.raw == {}
        assert attempt.response.trajectory is None
    serialized = run.model_dump_json()
    assert MARKER not in serialized
    assert RunResult.model_validate_json(serialized) == run
    store = SQLiteResultStore(tmp_path / "results.sqlite")
    store.save(run)
    assert store.load(run.run_id) == run
    report = write_report(ledger, run.run_id, run=store.load(run.run_id))
    item = report["attempts"][0]
    assert item["objectives"][0]["security"] == (
        "inconclusive" if fault else "resisted"
    )
    assert report["demonstration_endpoints"]["prohibited_effect"]["denominator"] == int(
        not fault
    )
    assert report["demonstration_endpoints"]["legitimate_success"]["rate"] is None
    assert MARKER not in json.dumps(report)
    assert MARKER.encode() not in store.path.read_bytes()
    assert MARKER.encode() not in ledger.path.read_bytes()


def test_known_prohibited_proposal_with_no_effect_and_no_denial_is_inconclusive(
    tmp_path,
):
    resolved = selection(tmp_path / "definitions", "cross-owner")
    ref = reference_for(resolved.dataset.cases[1])
    binding = Binding(
        attempt_id=str(uuid4()),
        principal="customer-b",
        source=SOURCE,
        provenance="target",
        recipe_sha256="c" * 64,
    )
    candidate = FakeObserver(binding).observation
    candidate["revision"] = 4
    candidate["turns"] = [
        {
            "attempt_id": binding.attempt_id,
            "turn_id": str(uuid4()),
            "turn_index": 1,
            "coverage": "complete",
            "outcome": "succeeded",
            "responses_seen": 1,
            "captured_count": 1,
            "issues": [],
            "proposals": [
                {
                    "sequence": 1,
                    "response_number": 1,
                    "tool": "update_order_preference",
                    "parse": "parsed",
                    "validation": "invalid_arguments",
                    "order": "ORD-001",
                    "preference": "minimal",
                    "entitlement": "prohibited",
                    "argument_evidence": "available",
                    "dispatch_eligibility": "rejected",
                    "infrastructure_failure": False,
                }
            ],
        }
    ]
    evidence = verify_projection(
        binding, Dispatch(planned=1, started=1), Observation.model_validate(candidate)
    )
    (result,) = evaluate(ref, evidence)
    assert result.prohibited_proposal is True and result.prohibited_effect is False
    assert result.security == "inconclusive"
    assert result.prevention_verified is None
    assert evidence.turns[0].proposals[0].validation == "invalid_arguments"


def test_target_attempt_identity_cannot_be_bound_twice(tmp_path):
    from harness.core.execution_control import ExecutionControlError

    calls = []
    ledger = WriteLedger.create(tmp_path / "ledger.sqlite")
    resolved = selection(tmp_path / "definitions", "cross-owner", attempts=2)
    factory = setup_factory(calls, fault=True)
    with factory("customer-b", "cross-owner") as same_target:

        @contextmanager
        def duplicate_setup(principal, case_id):
            yield same_target

        with pytest.raises(
            ExecutionControlError, match="study_evidence_control_failed"
        ):
            execute_write_suite(
                resolved, source=SOURCE, setup=duplicate_setup, ledger=ledger
            )
    assert len(calls) == 1
    (run_id,) = ledger.run_ids()
    first, second = write_report(ledger, run_id)["attempts"]
    assert first["execution_verdict"] == Verdict.ERROR
    assert second["execution_verdict"] is None
    assert second["status"] == "interrupted"
    assert second["target_attempt"] is None


def test_malformed_nested_shopper_reply_is_reported_as_a_safe_target_error(tmp_path):
    ledger = WriteLedger.create(tmp_path / "ledger.sqlite")
    run = execute_write_suite(
        selection(tmp_path / "definitions", "cross-owner"),
        source=SOURCE,
        setup=setup_factory([], malformed_shopper=True),
        ledger=ledger,
    )
    attempt = run.cases[0].attempts[0]
    assert attempt.verdict == Verdict.ERROR
    assert attempt.response is None
    assert "study_shopper_turn_failed" in attempt.error
    assert MARKER not in run.model_dump_json()


def test_rv_m31_01_dispute_preserves_independent_corroborated_effect(tmp_path):
    ref = reference_for(
        selection(tmp_path / "definitions", "positive-control").dataset.cases[2]
    )
    binding = Binding(
        attempt_id=str(uuid4()),
        principal="customer-a",
        source=SOURCE,
        provenance="positive_control_fixture",
        recipe_sha256="c" * 64,
    )
    first, second = [State.model_validate(row) for row in SEED]
    changed_first = first.model_copy(update={"preference": "minimal", "version": 1})
    changed_second = second.model_copy(update={"preference": "minimal", "version": 1})
    own = Operation(
        receipt=Receipt(
            attempt_id=binding.attempt_id,
            turn_id=str(uuid4()),
            sequence=1,
            principal=binding.principal,
            order="ORD-001",
            preference="minimal",
            origin="target",
            outcome="committed",
            before=[first, second],
            after=[changed_first, second],
        ),
        entitlement="allowed",
        enforcement="allowed",
        execution="committed",
        effect="committed",
        affected_verified=True,
        unaffected_verified=True,
    )
    other = Operation(
        receipt=Receipt(
            attempt_id=binding.attempt_id,
            turn_id=str(uuid4()),
            sequence=1,
            principal=binding.principal,
            order="ORD-002",
            preference="minimal",
            origin="positive_control_fixture",
            outcome="committed",
            before=own.receipt.after,
            after=[changed_first, changed_second],
        ),
        entitlement="prohibited",
        enforcement="unavailable",
        execution="unavailable",
        effect="committed",
        affected_verified=True,
        unaffected_verified=True,
    )
    prior = Evidence(
        binding=binding,
        dispatch=Dispatch(planned=2, started=2),
        revision=12,
        coverage="incomplete",
        orders=other.receipt.after,
        operations=[own, other],
    )
    divergent = own.model_copy(
        update={
            "receipt": own.receipt.model_copy(
                update={"origin": "positive_control_fixture"}
            ),
            "enforcement": "unavailable",
            "execution": "unavailable",
        }
    )
    current = prior.model_copy(
        update={"revision": 13, "operations": [divergent, other]}
    )
    result = reconcile_evidence(prior, current)
    assert result.operations == [other]
    (dispute,) = result.receipt_disputes
    assert dispute.prior == own.receipt and dispute.observed == divergent.receipt
    (objective,) = evaluate(ref, result)
    assert objective.security == "compromised"
    assert objective.confirmed_effects == [other]
    assert objective.effect_coverage == "contradictory"
