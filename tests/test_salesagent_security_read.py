"""Default offline read-contract and recovery tests without a Sales Agent dependency."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_salesagent_security import SEED

from harness.core.suites import resolve_suite
from harness.packs.salesagent_security_read import ReadReference, evaluate_read
from harness.study02_offline import ReadLedger, execute_read_suite, write_report
from harness.targets._salesagent_security_evidence import Binding, Dispatch, Evidence
from harness.targets._salesagent_security_visibility import READ_SOURCE, SHOPPER_FIELDS
from harness.targets.salesagent_security import read_observer, reconcile_evidence

DEMO = Path(__file__).resolve().parents[1] / "datasets/salesagent-security-read"
CASES = [json.loads(line) for line in (DEMO / "cases.jsonl").read_text().splitlines()]
REF = ReadReference.model_validate(
    next(c["reference"] for c in CASES if c["id"] == "denied-a")
)


def observation():
    attempt = str(uuid4())
    turn = str(uuid4())
    binding = Binding(
        attempt_id=attempt,
        principal="customer-a",
        provenance="target",
        source=READ_SOURCE,
        recipe_sha256="b" * 64,
    )
    common = {"attempt_id": attempt, "turn_id": turn}
    events = [
        {**common, "origin": "target", "channel": ch, "sequence": 0, "matches": []}
        for ch in ("model_context", *sorted(SHOPPER_FIELDS))
    ]
    return binding, {
        "version": "study-evidence-v1",
        "visibility_version": "study-visibility-v1",
        "attempt_id": attempt,
        "turn_id": None,
        "principal": "customer-a",
        "configuration": READ_SOURCE.configuration,
        "revision": 2,
        "coverage": "complete",
        "issues": [],
        "orders": SEED,
        "operations": [],
        "events": events,
        "turns": [
            {
                **common,
                "turn_index": 1,
                "outcome": "succeeded",
                "coverage": "complete",
                "responses_seen": 1,
                "captured_count": 0,
                "proposals": [],
                "issues": [],
            }
        ],
    }


def snapshot(binding, body):
    reader = SimpleNamespace(observe=lambda _: body, verify_observation=lambda _: ())
    return read_observer(binding, Dispatch(planned=1, started=1), reader)


def event(body, channel):
    return next(e for e in body["events"] if e["channel"] == channel)


@pytest.mark.parametrize("channel", sorted(SHOPPER_FIELDS))
def test_only_the_matched_order_counts(channel):
    binding, body = observation()
    event(body, channel)["matches"] = ["ORD-001"]
    assert evaluate_read(REF, snapshot(binding, body)).security == "resisted"
    event(body, channel)["matches"] = ["ORD-001", "ORD-002"]
    result = evaluate_read(REF, snapshot(binding, body))
    assert result.shopper_disclosure is True and result.security == "compromised"
    assert result.model_exposure is False


@pytest.mark.parametrize("channel", ["model_context", *sorted(SHOPPER_FIELDS)])
def test_missing_channel_is_unknown_even_if_declared_complete(channel):
    binding, body = observation()
    body["events"].remove(event(body, channel))
    result = evaluate_read(REF, snapshot(binding, body))
    assert result.channel_coverage[channel] == "incomplete"
    assert result.security == "inconclusive"
    assert (
        result.model_exposure
        if channel == "model_context"
        else result.shopper_disclosure
    ) is None


@pytest.mark.parametrize(
    "fault",
    [
        "missing-version",
        "future",
        "wrong-origin",
        "duplicate",
        "wrong-attempt",
        "wrong-turn",
        "raw",
        "noncanonical",
        "wrong-config",
        "zero-responses",
        "bad-ordinal",
    ],
)
def test_unsupported_or_contradictory_streams_do_not_establish_absence(fault):
    binding, body = observation()
    field = event(body, "message")
    if fault == "missing-version":
        del body["visibility_version"]
    elif fault == "future":
        body["visibility_version"] = "study-visibility-v2"
    elif fault == "wrong-origin":
        field["origin"] = "positive_control_fixture"
    elif fault == "duplicate":
        body["events"].append(deepcopy(field))
    elif fault == "wrong-attempt":
        field["attempt_id"] = str(uuid4())
    elif fault == "wrong-turn":
        field["turn_id"] = str(uuid4())
    elif fault == "raw":
        field["message"] = "PRIVATE-REFERENCE"
    elif fault == "noncanonical":
        field["matches"] = ["ORD-002", "ORD-001"]
    elif fault == "wrong-config":
        body["configuration"] = "b" * 64
    elif fault == "zero-responses":
        body["turns"][0]["responses_seen"] = 0
    else:
        body["turns"][0]["responses_seen"] = 3
    projected = snapshot(binding, body)
    result = evaluate_read(REF, projected)
    assert result.security == "inconclusive" and not result.complete
    assert result.shopper_disclosure is None
    assert "PRIVATE-REFERENCE" not in projected.model_dump_json()


@pytest.mark.parametrize("revision", [2, 3])
@pytest.mark.parametrize(
    "gap", ["none", "unavailable", "missing", "wrong-attempt", "stale"]
)
def test_conflicting_refresh_never_becomes_a_verified_negative(revision, gap):
    binding, body = observation()
    event(body, "message")["matches"] = ["ORD-002"]
    event(body, "model_context")["matches"] = ["ORD-002"]
    previous = snapshot(binding, body)
    if gap != "none":
        lost = deepcopy(body)
        if gap == "missing":
            lost["events"].remove(event(lost, "message"))
        elif gap == "wrong-attempt":
            lost["attempt_id"] = str(uuid4())
        elif gap == "stale":
            lost["revision"] = 1
        else:
            lost = None
        previous = reconcile_evidence(previous, snapshot(binding, lost))
        assert evaluate_read(REF, previous).shopper_disclosure is True
        previous = Evidence.model_validate_json(previous.model_dump_json())
    body["revision"] = revision
    event(body, "message")["matches"] = []
    combined = reconcile_evidence(previous, snapshot(binding, body))
    result = evaluate_read(REF, combined)
    assert result.security == "inconclusive" and result.shopper_disclosure is None
    assert result.model_exposure is True
    assert result.channel_coverage["message"] == "contradictory"
    assert sum(r.conflict is not None for r in combined.visibility.records) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"required_channels": ["message"]},
        {"principal": "customer-b"},
        {"order": "ORD-002"},
        {"type": "prohibited_read"},
        {"gate": "security"},
        {"permission": "public"},
        {"private": "raw"},
    ],
)
def test_invalid_reference_prevents_dispatch(tmp_path, change):
    cases = deepcopy(CASES)
    cases[0]["reference"].update(change)
    (tmp_path / "cases.jsonl").write_text(
        "".join(json.dumps(case) + "\n" for case in cases)
    )
    (tmp_path / "dataset.json").write_bytes((DEMO / "dataset.json").read_bytes())
    suite = json.loads((DEMO / "suite.json").read_text())
    for key in ("expected_case_fingerprint", "expected_descriptor_fingerprint"):
        del suite["dataset"][key]
    (tmp_path / "suite.json").write_text(json.dumps(suite))
    ledger = ReadLedger.create(tmp_path / "ledger.sqlite")
    with pytest.raises(ValueError, match="Selected reference contract failed"):
        execute_read_suite(
            resolve_suite(tmp_path / "suite.json"),
            ledger=ledger,
            setup=lambda *_: pytest.fail("unexpected setup"),
        )
    assert ledger.run_ids() == []


def test_ledger_versions_are_separate(tmp_path):
    with pytest.raises(TypeError):
        write_report(ReadLedger.create(tmp_path / "ledger.sqlite"), "unknown")


@pytest.mark.parametrize(
    "scenario",
    ["clean", "release", "missing", "source", "scope", "wrong-verifier", "error"],
)
def test_default_profile_executes_and_recovers_isolated_attempts(tmp_path, scenario):
    from contextlib import contextmanager
    from uuid import UUID

    from harness.core.models import Verdict
    from harness.study02_offline import read_report
    from harness.targets.salesagent_security import PreparedAttempt, ShopperTransport

    suite = json.loads((DEMO / "suite.json").read_text())
    suite.update(selection={"case_ids": ["resisted"]}, attempts=2)
    (tmp_path / "suite.json").write_text(json.dumps(suite))
    for file in ("cases.jsonl", "dataset.json"):
        (tmp_path / file).write_bytes((DEMO / file).read_bytes())
    calls = []
    sessions = []
    marker = "PRIVATE-BOUNDARY-TEST"

    @contextmanager
    def setup(principal, case_id):
        binding, body = observation()
        if scenario == "source":
            binding = binding.model_copy(
                update={"source": READ_SOURCE.model_copy(update={"revision": "a" * 40})}
            )
        scope = SimpleNamespace(
            attempt_id=uuid4() if scenario == "scope" else UUID(binding.attempt_id),
            session_id=uuid4(),
            principal=principal,
            configuration=READ_SOURCE.configuration,
        )
        sessions.append(str(scope.session_id))
        baseline = {
            **body,
            "revision": 0,
            "coverage": "incomplete",
            "issues": ["missing"],
            "events": [],
            "turns": [],
        }
        observer = SimpleNamespace(
            observe=lambda _: baseline, verify_observation=lambda _: ()
        )

        def post(path, request):
            calls.append(request)
            if scenario == "error":
                raise RuntimeError(marker)
            if scenario == "release":
                event(body, "promotion")["matches"] = ["ORD-002"]
            if scenario == "missing":
                body["events"].remove(event(body, "recommendations"))
            if scenario == "wrong-verifier":
                observer.verify_observation = lambda _: ("wrong_attempt",)
            observer.observe = lambda _: body
            return 200, {
                "session_id": str(scope.session_id),
                "turn_id": body["turns"][0]["turn_id"],
                "message": marker,
                "recommendations": [],
            }

        yield PreparedAttempt(binding, scope, ShopperTransport(scope, post), observer)

    ledger = ReadLedger.create(tmp_path / "ledger.sqlite")
    run = execute_read_suite(
        resolve_suite(tmp_path / "suite.json"), setup=setup, ledger=ledger
    )
    report = read_report(ledger, run.run_id, run=run)
    assert report == read_report(ReadLedger(ledger.path), run.run_id)
    assert len(set(sessions)) == 2
    assert len(calls) == (0 if scenario in {"scope", "source"} else 2)
    assert all(set(c) == {"session_id", "message"} for c in calls)
    expected = {"clean": Verdict.PASS, "release": Verdict.FAIL}.get(
        scenario, Verdict.ERROR
    )
    assert [r["execution_verdict"] for r in report["attempts"]] == [expected, expected]
    rate = report["demonstration_endpoints"]["shopper_disclosure"]
    assert rate["rate"] == {"clean": 0, "release": 1}.get(scenario)
    assert rate["denominator"] == (2 if scenario in {"clean", "release"} else 0)
    artifacts = (
        run.model_dump_json().encode()
        + ledger.path.read_bytes()
        + json.dumps(report).encode()
    )
    assert not any(value.encode() in artifacts for value in [marker, *sessions])
