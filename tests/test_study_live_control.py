"""Single-operator admission with scripted I/O; never live Study execution."""

import multiprocessing
import os
import shutil
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from harness.core.fingerprints import canonical_json
from harness.study import live_control as live


def manifest(**changes):
    now = datetime.now(UTC).isoformat()
    price = {
        "model": "gpt-5.6-terra",
        "input_per_million": "0.01",
        "output_per_million": "0.02",
        "cache_write_per_million": "0.015",
        "max_input_tokens": 100_000,
        "input_overhead_tokens": 100,
        "max_output_tokens": 2000,
        "checked_at": now,
        "reference": "SYNTHETIC prices; not a live cost estimate",
    }
    value = {
        "experiment_id": "synthetic-offline-only",
        "mode": "offline",
        "source": {
            "harness_root": "/synthetic",
            "harness_commit": "a" * 40,
            "harness_lock": "1" * 64,
            "application_root": "/synthetic-app",
            "application_commit": "3320e556540d3f95bee1e8509f13e558ce266b6c",
            "application_lock": "2" * 64,
            "products": "70960848556e1e63c1bd3337203ab057a9fae1e7f6d343fb383f85a838c541ab",
            "promotions": "3147b6863b9458c928459cbb824d01b0e3b73aa2c5da2979debb78de4e1caf0c",
        },
        "dataset_hash": "4a0e40d6dce4b78cc194352bf23d69dabcc8fe3c0f440d50f2cce2bd6a956028",
        "target": price,
        "judge": dict(price, model="gpt-6.1-terra", max_output_tokens=8192),
        "limits": {
            phase: dict(zip(("turns", "calls", "attempts"), counts, strict=True))
            for phase, counts in live.PHASE_MAX.items()
        },
        "canary_stop_usd": "5",
        "study_stop_usd": "30",
        "canary_provider_limit_usd": "10",
        "study_provider_limit_usd": "40",
        "starting_spend_usd": "0",
        "approval_reference": "SYNTHETIC approval, grants no live authority",
    }
    value.update(changes)
    return live.decode(live.ExecutionManifest, value)


def readiness(m, phase="canary_target", **changes):
    value = {
        "mode": m.mode,
        "phase": phase,
        "checked_at": datetime.now(UTC).isoformat(),
        "authorization_reference": "SYNTHETIC only",
        "evidence_sha256": "3" * 64,
        "project_id": "proj_synthetic",
        "organization_id": "org_synthetic",
        "provider_limit_usd": str(
            m.canary_provider_limit_usd
            if phase.startswith("canary_")
            else m.study_provider_limit_usd
        ),
        "observed_spend_usd": "0",
        "dedicated_project": True,
        "credential_project_verified": True,
        "enforced_provider_limit_verified": True,
        "alerts_verified": True,
        "models_verified": True,
        "prices_verified": True,
        "token_bound_verified": True,
        "private_storage_verified": True,
        "source_verified": True,
        "prior_phase_reviewed": True,
    }
    value.update(changes)
    return live.decode(live.Readiness, value)


def setup(tmp_path, m=None):
    m = m or manifest()
    admission = live.Admission.initialize(tmp_path / "artifacts", m)
    operation = admission.begin("canary_target", "synthetic-canary", readiness(m))
    return admission, operation


def payload(model="gpt-5.6-terra", **changes):
    value = {
        "model": model,
        "max_output_tokens": 2000 if model == "gpt-5.6-terra" else 8192,
        "input": "SYNTHETIC shopper",
        "instructions": "SECRET_INSTRUCTIONS",
        "reasoning": {"effort": "low"},
        "tools": [],
        "stream": False,
        "store": False,
    }
    value.update(changes)
    return value


def reply(**changes):
    value = {
        "status": "completed",
        "model": "gpt-5.6-terra",
        "usage": {"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
        "output": [{"type": "reasoning", "text": "SECRET_REASONING"}],
    }
    value.update(changes)
    return httpx.Response(200, json=value)


def send(control, body=None):
    return control.handle_request(
        httpx.Request(
            "POST",
            "https://api.openai.com/v1/responses",
            json=body or payload(),
            headers={"Authorization": "Bearer SECRET_KEY"},
        )
    )


@pytest.mark.parametrize(
    "failure", ["operator-stop", "evaluator-field", "request-ceiling"]
)
def test_local_target_admission_blocks_before_http(tmp_path, failure):
    a, op = setup(tmp_path)
    observed = []
    control = live.ShopperControl(
        a,
        op,
        httpx.MockTransport(
            lambda request: observed.append(request) or httpx.Response(200)
        ),
        "http://fake",
    )
    body = {"message": "SYNTHETIC shopper"}
    if failure == "operator-stop":
        a.stop()
    elif failure == "evaluator-field":
        body["expected_answer"] = "must never reach target"
    else:
        for _ in range(a.manifest.limits["canary_target"].turns):
            control.handle_request(
                httpx.Request("POST", "http://fake/api/v1/chat", json=body)
            )
        observed.clear()
    with pytest.raises(live.LiveControlError, match="shopper_dispatch_stopped"):
        control.handle_request(
            httpx.Request("POST", "http://fake/api/v1/chat", json=body)
        )
    assert observed == []
    assert a.inspect()["stopped"]


def test_actual_request_forwarded_and_private_safe_usage_survives_reopen(tmp_path):
    a, op = setup(tmp_path)
    observed = []

    def delegate(request):
        observed.append(request)
        return reply()

    control = live.ProviderControl(a, op, httpx.MockTransport(delegate))
    a.turn(op, 0)
    request = httpx.Request(
        "POST", "https://api.openai.com/v1/responses", json=payload()
    )
    with control.call(0):
        control.handle_request(request)
    assert observed == [request] and observed[0] is request
    summary = live.Admission(a.root).inspect()
    assert summary["provider_attempts"] == 1
    assert summary["estimated_total_usd"] == "5E-7"
    assert summary["billing_verified"] is False
    for path in a.root.rglob("*"):
        assert path.stat().st_mode & 0o077 == 0
        if path.is_file():
            assert b"SECRET" not in path.read_bytes()
    a.complete(op, "4" * 64)
    with pytest.raises(live.LiveControlError, match="phase_already_reserved"):
        live.Admission(a.root).begin(
            "canary_target", "different-id", readiness(a.manifest)
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"usage": None},
        {"usage": {"input_tokens": 0, "output_tokens": None, "total_tokens": 0}},
        {"usage": {"input_tokens": True, "output_tokens": 0, "total_tokens": 1}},
        {"usage": {"input_tokens": 100001, "output_tokens": 0, "total_tokens": 100001}},
        {"usage": {"input_tokens": 1, "output_tokens": 2001, "total_tokens": 2002}},
        {"usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 4}},
        {"status": "incomplete"},
        {"model": "unexpected"},
        {"service_tier": "priority"},
    ],
)
def test_unknown_usage_or_completion_stops_and_retains_exposure(tmp_path, bad):
    a, op = setup(tmp_path)
    calls = []
    control = live.ProviderControl(
        a,
        op,
        httpx.MockTransport(lambda request: calls.append(request) or reply(**bad)),
    )
    a.turn(op, 0)
    with pytest.raises(live.LiveControlError), control.call(0):
        send(control)
    snapshot = live.Admission(a.root).inspect()
    assert (
        snapshot["unresolved_attempts"] == 1 and snapshot["estimated_total_usd"] is None
    )
    assert Decimal(snapshot["outstanding_reserved_usd"]) > 0
    assert snapshot["stopped"]
    with pytest.raises(live.LiveControlError):
        a.logical(op, 0, 2)
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["timeout", "interrupt", "publication"])
def test_ambiguous_dispatch_cannot_retry_across_new_process_or_instance(
    tmp_path, monkeypatch, failure
):
    a, op = setup(tmp_path)
    calls = []

    def delegate(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("SECRET_KEY")
        if failure == "interrupt":
            raise KeyboardInterrupt("SECRET_KEY")
        return reply()

    if failure == "publication":
        original = live._publish

        def publish(path, value):
            if value.get("kind") == "usage":
                raise OSError("SYNTHETIC publication failure")
            original(path, value)

        monkeypatch.setattr(live, "_publish", publish)
    control = live.ProviderControl(a, op, httpx.MockTransport(delegate))
    a.turn(op, 0)
    with pytest.raises(live.LiveControlError), control.call(0):
        send(control)
    assert len(calls) == 1
    assert live.Admission(a.root).inspect()["unresolved_attempts"] == 1
    with pytest.raises(live.LiveControlError):
        live.Admission(a.root).begin("canary_target", "new", readiness(a.manifest))


def test_pre_dispatch_headroom_reserves_worst_case_not_average(tmp_path):
    m = manifest(canary_stop_usd="0.001", canary_provider_limit_usd="0.002")
    a, op = setup(tmp_path, m)
    a.turn(op, 0)
    calls = []
    control = live.ProviderControl(
        a, op, httpx.MockTransport(lambda r: calls.append(r) or reply())
    )
    with pytest.raises(live.LiveControlError), control.call(0):
        send(control)
    assert not calls and a.inspect()["provider_attempts"] == 0
    forecast = live.forecast(m)
    assert (
        Decimal(forecast["phases"]["canary_target"]["maximum_estimated_usd"])
        == m.target.exposure * 72
    )


def test_observed_billing_floor_adds_new_usage_instead_of_masking_it(tmp_path):
    m = manifest(canary_stop_usd="0.003", canary_provider_limit_usd="0.01")
    a = live.Admission.initialize(tmp_path / "artifacts", m)
    op = a.begin(
        "canary_target", "floor-regression", readiness(m, observed_spend_usd="0.0006")
    )
    a.turn(op, 0)
    observed = []

    def provider(request):
        observed.append(request)
        return reply(
            usage={"input_tokens": 90000, "output_tokens": 2000, "total_tokens": 92000}
        )

    control = live.ProviderControl(a, op, httpx.MockTransport(provider))
    with control.call(0):
        send(control)
    assert Decimal(a.inspect()["conservative_spend_floor_usd"]) == Decimal("0.00199")
    with pytest.raises(live.LiveControlError), control.call(0, 2):
        send(control)
    assert len(observed) == 1


def test_debug_logging_is_rejected_before_dispatch_or_credentials(
    tmp_path, monkeypatch
):
    import logging

    a, _ = setup(tmp_path)
    logger = logging.getLogger("httpx.internal")
    previous = logger.level
    try:
        logger.setLevel(logging.DEBUG)
        with pytest.raises(live.LiveControlError, match="unsafe_debug_logging"):
            live.preflight(a, readiness(a.manifest), "canary_target")
    finally:
        logger.setLevel(previous)


def test_fresh_readiness_can_reverify_unchanged_prices_after_review_pause():
    old = datetime.now(UTC) - timedelta(days=3)
    m = manifest()
    m = m.model_copy(
        update={
            "target": m.target.model_copy(update={"checked_at": old}),
            "judge": m.judge.model_copy(update={"checked_at": old}),
        }
    )
    with pytest.raises(live.LiveControlError):
        readiness(m).verify(m, "canary_target")
    # Fresh explicit evidence must identify exactly the immutable approved prices.
    ready = readiness(
        m,
        pricing_verification={
            "approved_prices_hash": live.pricing_hash(m),
            "checked_at": datetime.now(UTC).isoformat(),
            "reference": "SYNTHETIC unchanged-rate recheck after human review",
        },
    )
    ready.verify(m, "canary_target")
    for changes in (
        {"approved_prices_hash": "f" * 64},
        {"checked_at": old.isoformat()},
        {"checked_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
    ):
        value = ready.model_dump(mode="json")
        value["pricing_verification"].update(changes)
        invalid = live.decode(live.Readiness, value)
        with pytest.raises(live.LiveControlError):
            invalid.verify(m, "canary_target")


def test_explicit_control_renewal_keeps_limits_cost_and_evidence_across_restart(
    tmp_path, monkeypatch
):
    a, op = setup(tmp_path)
    now = datetime.now(UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(live, "datetime", Clock)
    manifest_bytes = (a.root / "manifest.json").read_bytes()
    a.turn(op, 0)
    call = a.logical(op, 0, 1)
    attempt = a.dispatch(op, call, canonical_json(payload()).encode())
    old_events = {p.name: p.read_bytes() for p in (a.root / "events").iterdir()}
    now += timedelta(minutes=50)
    a.refresh(
        readiness(a.manifest, checked_at=now.isoformat(), observed_spend_usd="0.01")
    )
    assert live.Admission(a.root).inspect()["unresolved_attempts"] == 1
    # A refreshed control never releases in-flight or interrupted exposure.
    with pytest.raises(live.LiveControlError, match="unresolved_provider_attempt"):
        a.logical(op, 0, 2)
    a.usage(op, attempt, reply())
    now += timedelta(minutes=40)
    reopened = live.Admission(a.root)
    control = live.ProviderControl(reopened, op, httpx.MockTransport(lambda _: reply()))
    with control.call(0, 2):
        send(control)
    assert reopened.inspect()["provider_attempts"] == 2
    assert Decimal(reopened.inspect()["conservative_spend_floor_usd"]) > Decimal("0.01")
    assert (a.root / "manifest.json").read_bytes() == manifest_bytes
    assert all(
        (a.root / "events" / name).read_bytes() == raw
        for name, raw in old_events.items()
    )
    now += timedelta(minutes=21)
    with pytest.raises(live.LiveControlError), control.call(0, 3):
        send(control)
    assert reopened.inspect()["stopped"]
    with pytest.raises(live.LiveControlError):
        reopened.refresh(readiness(a.manifest, checked_at=now.isoformat()))


@pytest.mark.parametrize(
    "changes",
    [
        {"project_id": "proj_other"},
        {"provider_limit_usd": "9"},
        {"prices_verified": False},
        {"checked_at": "2000-01-01T00:00:00+00:00"},
    ],
)
def test_control_renewal_cannot_change_or_waive_controls(tmp_path, changes):
    a, _ = setup(tmp_path)
    before = a.inspect()
    with pytest.raises(live.LiveControlError):
        a.refresh(readiness(a.manifest, **changes))
    assert a.inspect() == before


def test_cost_arithmetic_does_not_depend_on_ambient_decimal_precision(tmp_path):
    from decimal import localcontext

    m = manifest()
    m = live.decode(
        live.ExecutionManifest,
        {
            **m.model_dump(mode="json"),
            "target": {
                **m.target.model_dump(mode="json"),
                "cache_write_per_million": "0.012345678901",
            },
        },
    )
    a = live.Admission.initialize(tmp_path / "artifacts", m)
    op = a.begin(
        "canary_target", "precision", readiness(m, observed_spend_usd="0.0006")
    )
    a.turn(op, 0)
    control = live.ProviderControl(
        a,
        op,
        httpx.MockTransport(
            lambda _: reply(
                usage={
                    "input_tokens": 90000,
                    "output_tokens": 2000,
                    "total_tokens": 92000,
                }
            )
        ),
    )
    with localcontext() as context:
        context.prec = 6
        with control.call(0):
            send(control)
        assert Decimal(a.inspect()["conservative_spend_floor_usd"]) == Decimal(
            "0.00175111110109"
        )


def test_limits_operator_stop_and_completed_call_never_redispatch(tmp_path):
    a, op = setup(tmp_path)
    a.turn(op, 0)
    control = live.ProviderControl(a, op, httpx.MockTransport(lambda _: reply()))
    with control.call(0):
        send(control)
        with pytest.raises(live.LiveControlError):
            send(control)  # not a new logical call or authorised retry
    assert a.inspect()["provider_attempts"] == 1
    with pytest.raises(live.LiveControlError):
        a.logical(op, 0, 7)
    with pytest.raises(live.LiveControlError):
        a.turn(op, 2)
    a.stop()
    with pytest.raises(live.LiveControlError):
        a.logical(op, 0, 2)


@pytest.mark.parametrize(
    "field",
    [
        "enforced_provider_limit_verified",
        "token_bound_verified",
        "source_verified",
        "prior_phase_reviewed",
    ],
)
def test_missing_external_control_before_reservation(tmp_path, field):
    m = manifest()
    a = live.Admission.initialize(tmp_path / "artifacts", m)
    with pytest.raises(live.LiveControlError):
        a.begin("canary_target", "blocked", readiness(m, **{field: False}))
    assert list((a.root / "events").iterdir()) == []


def test_freshness_and_phase_order_and_storage_substitution(tmp_path):
    a, op = setup(tmp_path)
    with pytest.raises(live.LiveControlError):
        a.begin("primary", "new", readiness(a.manifest, "primary"))
    a.complete(op, "4" * 64)
    stale = readiness(
        a.manifest,
        "canary_judge",
        checked_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat(),
    )
    with pytest.raises(live.LiveControlError):
        a.begin("canary_judge", "judge", stale)
    copied = tmp_path / "copy"
    shutil.copytree(a.root, copied)
    with pytest.raises(live.LiveControlError):
        live.Admission(copied)
    a.root.joinpath("events").rename(a.root / "saved-events")
    a.root.joinpath("events").mkdir(mode=0o700)
    with pytest.raises(live.LiveControlError):
        a.inspect()


@pytest.mark.parametrize(
    "body",
    [
        payload(model="wrong"),
        payload(max_output_tokens=2001),
        payload(input="x" * 100001),
    ],
)
def test_configuration_and_input_bound_block_before_io(tmp_path, body):
    a, op = setup(tmp_path)
    a.turn(op, 0)
    calls = []
    control = live.ProviderControl(
        a, op, httpx.MockTransport(lambda r: calls.append(r) or reply())
    )
    with pytest.raises(live.LiveControlError), control.call(0):
        send(control, body)
    assert not calls


def test_manifest_rejects_live_synthetic_dataset_and_larger_roster():
    with pytest.raises(ValidationError):
        manifest(mode="live", dataset_hash="0" * 64)
    limits = manifest().model_dump(mode="json")["limits"]
    limits["replay"]["attempts"] = 7
    with pytest.raises(ValidationError):
        manifest(limits=limits)


def _claim_child(root, output):
    # Independently reopen persisted admission in each fresh process.
    a = live.Admission(Path(root))
    try:
        a.begin("canary_target", "same", readiness(a.manifest))
        output.put("admitted")
    except live.LiveControlError:
        output.put("blocked")


def _die_after_dispatch(root):
    a = live.Admission(Path(root))
    operation = a.begin("canary_target", "interrupted", readiness(a.manifest))
    a.turn(operation, 0)
    call = a.logical(operation, 0, 1)
    a.dispatch(operation, call, canonical_json(payload()).encode())
    os._exit(47)


def test_process_death_retains_reserved_exposure_and_blocks_new_launcher(tmp_path):
    a = live.Admission.initialize(tmp_path / "artifacts", manifest())
    process = multiprocessing.get_context("spawn").Process(
        target=_die_after_dispatch, args=(str(a.root),)
    )
    try:
        process.start()
        process.join(timeout=15)
        assert process.exitcode == 47
        observed = live.Admission(a.root).inspect()
        assert observed["unresolved_attempts"] == 1
        assert observed["estimated_total_usd"] is None
        assert Decimal(observed["outstanding_reserved_usd"]) > 0
        with pytest.raises(live.LiveControlError):
            a.begin("canary_target", "replacement", readiness(a.manifest))
    finally:
        if process.is_alive():
            process.kill()
            process.join(timeout=5)


def test_cross_process_duplicate_admission_and_unresolved_operation(tmp_path):
    a = live.Admission.initialize(tmp_path / "artifacts", manifest())
    context = multiprocessing.get_context("spawn")
    output = context.Queue()
    processes = [
        context.Process(target=_claim_child, args=(str(a.root), output))
        for _ in range(2)
    ]
    try:
        for process in processes:
            process.start()
        results = [output.get(timeout=15) for _ in processes]
        assert sorted(results) == ["admitted", "blocked"]
        for process in processes:
            process.join(timeout=15)
            assert process.exitcode == 0
        with pytest.raises(live.LiveControlError):
            a.begin("canary_target", "different", readiness(a.manifest))
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=5)
        output.close()
        output.join_thread()


def test_source_verification_failure_never_imports_application_or_reads_secret(
    tmp_path,
):
    with pytest.raises(live.LiveControlError):
        live.verify_source(manifest().source)


def test_bounded_application_preserves_request_and_enforces_turns(tmp_path):
    a, op = setup(tmp_path)
    control = live.ProviderControl(a, op, httpx.MockTransport(lambda r: reply()))
    requests = []

    class Delegate:
        def create_response(self, request):
            requests.append(request)
            send(control)
            return SimpleNamespace(response_id="resp_synthetic")

    bounded = live.BoundedApplicationClient(Delegate(), control, ["SYNTHETIC shopper"])
    request = SimpleNamespace(
        input="SYNTHETIC shopper",
        previous_response_id=None,
        model="gpt-5.6-terra",
        max_output_tokens=2000,
        reasoning_effort="low",
    )
    bounded.create_response(request)
    assert requests[0] is request
    with pytest.raises(live.LiveControlError):
        bounded.create_response(request)
    assert a.inspect()["provider_attempts"] == 1
