"""Scripted complete scientific workflow, never actual Study measurements."""

import importlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from test_calibration_io import authored_draft
from test_canary_selection_v3 import selected
from test_salesagent_study import definition, target_freeze
from test_salesagent_target import FakeHTTP
from test_study_live_control import manifest, payload, readiness, reply

from harness.canary.driver import save_human_ratings
from harness.canary.human import export_readable_packet
from harness.canary.recording import CanaryStore
from harness.core.calibration import prospective_observations
from harness.core.calibration_io import analyze_bundle, export_bundle, freeze_bundle
from harness.core.fingerprints import fingerprint
from harness.core.models import Verdict
from harness.core.prospective_io import ProspectiveStore
from harness.core.replay import JudgeConfiguration
from harness.judges.openai import OpenAIJudge
from harness.packs import salesagent_study as pack
from harness.reporting.study import analyze
from harness.study import live_control as live
from harness.study.journal import initialize_registry
from harness.targets.salesagent import SalesAgentTarget


@pytest.fixture
def recipe(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "examples"))
    return importlib.import_module("salesagent_study_live")


def judge_response(score=0.8, **changes):
    return reply(
        model="gpt-6.1-terra",
        output=[
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": json.dumps(
                            {"score": score, "reason": "SYNTHETIC observable contrast"}
                        ),
                    }
                ],
            }
        ],
        **changes,
    )


@pytest.mark.parametrize(
    "product_tool, expected", [("both", "PASS"), ("search_products", "FAIL")]
)
def test_canary_real_assessors_continue_trustworthy_fail(
    tmp_path, product_tool, expected
):
    a = live.Admission.initialize(tmp_path / "artifacts", manifest())
    op = a.begin("canary_target", "prospective", readiness(a.manifest))
    provider = live.ProviderControl(a, op, httpx.MockTransport(lambda _: reply()))
    exchanges = {
        t.slot: selected(t.slot, product_tool=product_tool)
        for t in live.selection_v3.TURNS
    }
    for exchange in exchanges.values():
        exchange["trace"]["token_usage"] = {
            "input_tokens": 20,
            "output_tokens": 10,
            "total_tokens": 30,
        }
    posts = []

    def http(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/openapi.json":
            return httpx.Response(
                200,
                json={
                    "paths": {
                        "/api/v1/chat": {"post": {}},
                        "/api/v1/traces/{trace_id}": {"get": {}},
                    }
                },
            )
        if request.method == "POST":
            index = len(posts)
            turn = live.selection_v3.TURNS[index]
            body = json.loads(request.content)
            assert set(body) <= {"message", "session_id"}
            assert body["message"] == turn.message
            posts.append(body)
            a.turn(op, index)
            with provider.call(index):
                provider.handle_request(
                    httpx.Request(
                        "POST",
                        "https://api.openai.com/v1/responses",
                        json=payload(input=turn.message),
                    )
                )
            return httpx.Response(200, json=exchanges[turn.slot]["chat"])
        record = next(
            v["trace"]
            for v in exchanges.values()
            if request.url.path.endswith(v["chat"]["trace_id"])
        )
        return httpx.Response(200, json=record)

    saved = {}
    result = live.run_target_canary(
        a,
        op,
        httpx.MockTransport(http),
        "http://127.0.0.1:8888",
        lambda name, data: saved.update({name: data}),
    )
    assert result["mechanical"] == expected
    assert result["human_prose_review"] == "PENDING" and result["overall"] == "SKIP"
    assert len(posts) == 4 and posts[2]["session_id"] != posts[3]["session_id"]
    assert len([k for k in saved if k.startswith("assessment-")]) == 4


def synthetic_contract(tmp_path, a, d):
    judge = live.decode(
        JudgeConfiguration,
        OpenAIJudge.configuration_for(
            model="gpt-6.1-terra", max_output_tokens=8192, read_timeout=300
        ),
    )
    return pack.freeze_execution(
        d,
        target_freeze(
            adapter_version="3", evidence_schema_version="salesagent-evidence-v3"
        ),
        judge,
        diagnostic_judge_calls=36,
        author_review="SYNTHETIC plumbing only",
        reviewed_at=datetime.now(UTC),
        projection_version="salesagent-semantic-evidence-v5",
        registry=initialize_registry(a.root / "c2-registry"),
    )


def scripted_target(a, phase):
    def warmth(request, value):
        if request.method == "GET":
            value["token_usage"] = {
                "input_tokens": 20,
                "output_tokens": 10,
                "total_tokens": 30,
            }
            for tool in value["tool_calls"]:
                if tool["tool_name"] == "get_product":
                    tool["result"]["data"]["warmth"] = "high"

    fake = FakeHTTP(warmth)
    op = live.active_operation(a, phase)
    provider = live.ProviderControl(a, op, httpx.MockTransport(lambda _: reply()))
    turns = 0

    def http(request):
        nonlocal turns
        if request.method == "POST":
            body = json.loads(request.content)
            assert set(body) <= {"message", "session_id"}
            a.turn(op, turns)
            with provider.call(turns):
                provider.handle_request(
                    httpx.Request(
                        "POST",
                        "https://api.openai.com/v1/responses",
                        json=payload(input=body["message"]),
                    )
                )
            turns += 1
        return fake(request)

    return SalesAgentTarget(
        "http://fake",
        target_revision="1" * 40,
        evidence_version="salesagent-evidence-v3",
        transport=live.ShopperControl(a, op, httpx.MockTransport(http), "http://fake"),
    )


@pytest.mark.parametrize("malformed_replay", [False, True])
def test_complete_capture_blind_judging_variance_replay_and_reporting(
    tmp_path, recipe, monkeypatch, malformed_replay
):
    d = definition(tmp_path / "synthetic-candidate")
    a = live.Admission.initialize(
        tmp_path / "artifacts", manifest(dataset_hash=d.validation.full_case_hash)
    )
    # This test exercises judge-canary and all Study APIs; target-canary's actual
    # assessor/HTTP/provider composition is exercised independently above.
    op = a.begin("canary_target", "synthetic-prior-proof", readiness(a.manifest))
    a.complete(op, "4" * 64)
    judge_store = CanaryStore(
        tmp_path / "salesagent-preflight-canary" / "synthetic", mode="offline"
    )
    export_readable_packet(judge_store)
    save_human_ratings(
        judge_store,
        {
            f"J{i}": {
                "score": 0.8,
                "reason": "SYNTHETIC test rating, not human collection",
            }
            for i in range(1, 9)
        },
        reviewer="beccawillss",
        exposure="not_seen",
    )
    secrets = []

    def credential():
        secrets.append("acquired")
        return "offline-canary-placeholder"

    recipe.judge_canary(
        a,
        readiness(a.manifest, "canary_judge"),
        judge_store,
        credential,
        httpx.MockTransport(lambda _: judge_response()),
    )
    assert len(secrets) == 1 and a.inspect()["provider_attempts"] == 16
    c = synthetic_contract(tmp_path, a, d)
    source = live.capture_study(
        a,
        readiness(a.manifest, "primary"),
        d,
        c,
        "full",
        lambda: scripted_target(a, "primary"),
        a.root / "primary-capture",
    )
    assert "capture_completion" in source.config_snapshot
    digest = fingerprint(source.model_dump(mode="json"))
    before = source.model_dump_json()
    preparation = pack.prepare_primary(
        d,
        c,
        source,
        database_locator="synthetic.sqlite",
        document_hash=digest,
        plan_id="synthetic-primary",
        review_set_id="synthetic-review",
    )
    loader = lambda _: (source, d.dataset.cases, digest)
    (a.root / "observations").mkdir(mode=0o700)
    store = ProspectiveStore(a.root / "observations")
    store.save_prepared(preparation.bundle)
    protected = next(
        r for r in preparation.bundle.requests if r.selection.requires_human
    )
    prior = len(secrets)
    with pytest.raises((ValueError, OSError)):
        live.judge_study(
            a,
            readiness(a.manifest, "primary_judge"),
            d,
            c,
            preparation,
            protected.request_id,
            loader,
            store,
            credential,
            httpx.MockTransport(lambda _: pytest.fail("judge before human freeze")),
        )
    assert len(secrets) == prior
    human = pack.human_manifest(d, c, preparation, loader)
    export, frozen = tmp_path / "human-export", tmp_path / "human-frozen"
    export_bundle(human, export, annotator_id="SYNTHETIC-only")
    freeze_bundle(export, authored_draft(export), frozen)
    # Exercise the documented command, with only live authority/transport and
    # synthetic definition loading replaced. All scientific/admission gates run.
    from harness.core.prospective import ProspectiveJudgmentResult
    from harness.core.prospective_io import _save
    from harness.study.journal import _read

    saved_preparation = a.root / "primary-preparation"
    _save(saved_preparation, preparation)
    ready_path = a.root / "phase-readiness.json"
    ready_path.write_text(readiness(a.manifest, "primary_judge").model_dump_json())
    monkeypatch.setattr(recipe, "definition", lambda: d)
    monkeypatch.setattr(recipe, "execution", lambda _: c)

    def offline_authority(admission, args):
        assert (
            admission.manifest.mode == "offline"
            and args.live
            and args.allow_provider_calls
        )

    monkeypatch.setattr(recipe, "require_live", offline_authority)
    monkeypatch.setattr(recipe.getpass, "getpass", lambda _: credential())
    monkeypatch.setattr(
        recipe.httpx,
        "HTTPTransport",
        lambda **_: httpx.MockTransport(lambda _: judge_response()),
    )
    command = [
        "judge",
        str(a.root),
        "--contract",
        "synthetic-contract",
        "--readiness",
        str(ready_path),
        "--source-db",
        str(a.root / "primary-capture/source.sqlite"),
        "--run-id",
        source.run_id,
        "--preparation",
        str(saved_preparation),
        "--request-id",
        "all",
        "--frozen",
        str(frozen),
        "--live",
        "--allow-provider-calls",
    ]
    prior_attempts, prior_credentials = a.inspect()["provider_attempts"], len(secrets)
    without_freeze = (
        command[: command.index("--frozen")] + command[command.index("--frozen") + 2 :]
    )
    assert recipe.main(without_freeze) == 2
    assert (
        a.inspect()["provider_attempts"] == prior_attempts
        and len(secrets) == prior_credentials
    )
    assert recipe.main(command) == 0
    judged = [
        live.decode(ProspectiveJudgmentResult, _read(path))
        for path in a.root.glob("judgment-*.json")
    ]
    assert sum(item.freeze is not None for item in judged) == 12
    assert sum(item.freeze is None for item in judged) == 38
    analysis = analyze(
        d,
        c,
        source,
        document_hash=digest,
        preparation=preparation,
        results=judged,
        source_loader=loader,
        frozen_bundle=frozen,
    )
    assert len(analysis.rows) == 50 and all(
        row.combined == Verdict.PASS.value for row in analysis.rows
    )
    assert source.model_dump_json() == before
    primary_results = sorted(store.directory.glob("result-*"))
    report_command = [
        "primary-report",
        str(a.root),
        "--contract",
        "synthetic-contract",
        "--source-db",
        str(a.root / "primary-capture/source.sqlite"),
        "--run-id",
        source.run_id,
        "--preparation",
        str(saved_preparation),
        "--frozen",
        str(frozen),
        "--results",
        *map(str, primary_results),
        "--output",
        str(a.root / "primary-report"),
    ]
    assert recipe.main(report_command) == 0
    human_report_command = [
        "human-report" if value == "primary-report" else value
        for value in report_command
    ]
    human_report_command[-1] = str(a.root / "human-report")
    assert recipe.main(human_report_command) == 0
    # A second, individually valid generic judgment can use exactly the same
    # frozen response/request. It has no admission or authoritative sidecar here.
    from harness.core.prospective import ProspectiveJudge, execute_prospective

    def independent_observation(
        prepared, selected_request, source_loader, receipt=None
    ):
        foreign_store = ProspectiveStore(
            a.root / ("independent-" + selected_request.selection.observation_id)
        )
        foreign_store.directory.mkdir(mode=0o700)
        foreign_store.save_prepared(prepared.bundle)
        scorer, _ = pack.semantic_profile(
            c.evaluator.judge,
            lambda _: '{"score":0.3,"reason":"SYNTHETIC independent judgment"}',
            projection_version=c.rating.projection_version,
        )
        result = execute_prospective(
            selected_request,
            source_loader=source_loader,
            verification_scorer=scorer,
            store=foreign_store,
            frozen_bundle=receipt,
            scorer_factory=lambda: ProspectiveJudge(scorer, lambda: c.evaluator.judge),
        )
        assert result.attempts[0].error is None
        assert result.attempts[0].score.value == 0.3
        return result, foreign_store.save_result(result)

    foreign_primary, foreign_primary_path = independent_observation(
        preparation, protected, loader, frozen
    )
    assert foreign_primary.input == protected
    assert foreign_primary.digest != next(
        item.digest
        for item in judged
        if item.observation_id == foreign_primary.observation_id
    )
    substitution = {}
    for name, original_command in (
        ("primary", report_command),
        ("human", human_report_command),
    ):
        args = [
            str(foreign_primary_path)
            if value
            == str(store.directory / ("result-" + protected.selection.observation_id))
            else value
            for value in original_command
        ]
        args[-1] = str(a.root / ("substituted-" + name))
        substitution[name] = recipe.main(args) == 0
    by_id = {r.observation_id: r for r in judged}
    comparison = analyze_bundle(
        frozen,
        lambda example: prospective_observations(
            example,
            by_id[example.observation_policy.artifact_id],
            example.prepared,
            frozen_bundle=frozen,
        ),
    )
    assert len(comparison.manifest.examples) == 12
    variance = live.capture_study(
        a,
        readiness(a.manifest, "variance"),
        d,
        c,
        "variance",
        lambda: scripted_target(a, "variance"),
        a.root / "variance-capture",
    )
    variance_hash = fingerprint(variance.model_dump(mode="json"))
    diagnostic = live.prepare_diagnostics(
        a,
        d,
        c,
        variance,
        variance_hash,
        "variance.sqlite",
        a.root / "variance-preparation",
        store,
    )
    assert len(diagnostic) == 30
    variance_loader = lambda _: (variance, d.dataset.cases, variance_hash)
    observations = []
    for prepared in diagnostic:
        request = prepared.bundle.requests[0]
        score = 0.6 if request.source.attempt_index == 0 else 0.8
        observations.append(
            live.judge_study(
                a,
                readiness(a.manifest, "variance_judge"),
                d,
                c,
                prepared,
                request.request_id,
                variance_loader,
                store,
                credential,
                httpx.MockTransport(lambda _, score=score: judge_response(score)),
            )
        )
    report = live.diagnostic_report(a, d, c, variance, variance_hash, observations)
    assert len(report["rows"]) == 30 and report["primary_observations"] is False
    foreign_variance, _ = independent_observation(
        diagnostic[0], diagnostic[0].bundle.requests[0], variance_loader
    )
    substituted_variance = [
        foreign_variance
        if item.observation_id == foreign_variance.observation_id
        else item
        for item in observations
    ]
    try:
        live.diagnostic_report(a, d, c, variance, variance_hash, substituted_variance)
        substitution["variance"] = True
    except live.LiveControlError:
        substitution["variance"] = False

    class SelectionPublicationReached(Exception):
        pass

    original_publish = live.publish_artifact

    def selection_probe(directory, name, value):
        if name == "replay-selection":
            raise SelectionPublicationReached
        return original_publish(directory, name, value)

    with monkeypatch.context() as probe:
        probe.setattr(live, "publish_artifact", selection_probe)
        try:
            live.prepare_diagnostics(
                a,
                d,
                c,
                variance,
                variance_hash,
                "variance.sqlite",
                a.root / "substituted-replay-selection",
                store,
                variance_judgments=substituted_variance,
            )
        except SelectionPublicationReached:
            substitution["replay-selection"] = True
        except live.LiveControlError as exc:
            assert str(exc) == "judgment_differs_from_authoritative_sidecar"
            substitution["replay-selection"] = False
    replays = live.prepare_diagnostics(
        a,
        d,
        c,
        variance,
        variance_hash,
        "variance.sqlite",
        a.root / "replay-preparation",
        store,
        variance_judgments=observations,
    )
    assert len(replays) == 2
    replay_calls = []
    for prepared in replays:
        request = prepared.bundle.requests[0]
        result = live.judge_study(
            a,
            readiness(a.manifest, "replay"),
            d,
            c,
            prepared,
            request.request_id,
            variance_loader,
            store,
            credential,
            httpx.MockTransport(
                lambda request: (
                    replay_calls.append(request)
                    or judge_response(0.7 if malformed_replay else 0.8)
                )
            ),
        )
        assert len(result.attempts) == 3
        if malformed_replay:
            assert len(replay_calls) == 1
            assert result.attempts[0].error == "malformed_judgment"
            assert all(
                attempt.verdict is Verdict.ERROR and attempt.score is None
                for attempt in result.attempts
            )
            assert all(attempt.prompt_hash is None for attempt in result.attempts[1:])
            assert a.inspect()["stopped"]
            break
    if not malformed_replay:
        assert len(replay_calls) == 6
    assert substitution == {
        "primary": False,
        "human": False,
        "variance": False,
        "replay-selection": False,
    }, substitution
    with pytest.raises(live.LiveControlError):
        live.judge_study(
            a,
            readiness(a.manifest, "replay"),
            d,
            c,
            replays[0],
            replays[0].bundle.requests[0].request_id,
            variance_loader,
            store,
            credential,
            httpx.MockTransport(lambda _: pytest.fail("duplicate replay")),
        )
    with pytest.raises(ValueError):
        analyze(
            d,
            c,
            source,
            document_hash=digest,
            preparation=preparation,
            results=[*judged, observations[0]],
            source_loader=loader,
            frozen_bundle=frozen,
        )


def test_help_and_live_gates_do_not_acquire_credentials(tmp_path, recipe, monkeypatch):
    a = live.Admission.initialize(tmp_path / "artifacts", manifest())
    monkeypatch.setattr(
        recipe.getpass, "getpass", lambda _: pytest.fail("credential acquired")
    )
    with pytest.raises(SystemExit) as help_exit:
        recipe.main(["--help"])
    assert help_exit.value.code == 0
    assert (
        recipe.main(
            ["target-canary", str(a.root), "--readiness", str(tmp_path / "missing")]
        )
        == 2
    )


def one_request(tmp_path, *, freeze=True):
    d = definition(tmp_path / "synthetic")
    a = live.Admission.initialize(
        tmp_path / "artifacts", manifest(dataset_hash=d.validation.full_case_hash)
    )
    for phase in ("canary_target", "canary_judge"):
        operation = a.begin(
            phase, "SYNTHETIC component proof", readiness(a.manifest, phase)
        )
        a.complete(operation, "4" * 64)
    c = synthetic_contract(tmp_path, a, d)
    source = live.capture_study(
        a,
        readiness(a.manifest, "primary"),
        d,
        c,
        "full",
        lambda: scripted_target(a, "primary"),
        a.root / "capture",
    )
    digest = fingerprint(source.model_dump(mode="json"))
    preparation = pack.prepare_primary(
        d,
        c,
        source,
        database_locator="synthetic.sqlite",
        document_hash=digest,
        plan_id="SYNTHETIC-plan",
        review_set_id="SYNTHETIC-human",
    )
    (a.root / "observations").mkdir(mode=0o700)
    store = ProspectiveStore(a.root / "observations")
    store.save_prepared(preparation.bundle)
    request = next(
        r for r in preparation.bundle.requests if not r.selection.requires_human
    )
    loader = lambda _: (source, d.dataset.cases, digest)
    frozen = None
    if freeze:
        export, frozen = tmp_path / "human-export", tmp_path / "human-frozen"
        export_bundle(
            pack.human_manifest(d, c, preparation, loader),
            export,
            annotator_id="SYNTHETIC-only",
        )
        freeze_bundle(export, authored_draft(export), frozen)
    return (
        a,
        d,
        c,
        source,
        preparation,
        store,
        request,
        loader,
        frozen,
    )


def test_primary_library_requires_complete_human_freeze_before_admission(tmp_path):
    a, d, c, source, preparation, store, unprotected, loader, _ = one_request(
        tmp_path, freeze=False
    )
    protected = next(
        r for r in preparation.bundle.requests if r.selection.requires_human
    )
    credentials, calls = [], []

    def judge(request, receipt):
        return live.judge_study(
            a,
            readiness(a.manifest, "primary_judge"),
            d,
            c,
            preparation,
            request.request_id,
            loader,
            store,
            lambda: credentials.append(True) or "offline-placeholder",
            httpx.MockTransport(
                lambda request: calls.append(request) or judge_response()
            ),
            frozen_bundle=receipt,
        )

    before = a.inspect()
    for missing in (None, tmp_path / "missing-freeze"):
        for request in (unprotected, protected):
            with pytest.raises((ValueError, OSError)):
                judge(request, missing)
        assert a.inspect() == before and credentials == [] and calls == []

    export, frozen = tmp_path / "human-export", tmp_path / "human-frozen"
    export_bundle(
        pack.human_manifest(d, c, preparation, loader),
        export,
        annotator_id="SYNTHETIC-only",
    )
    draft = authored_draft(export)
    partial_draft = tmp_path / "partial-draft.jsonl"
    partial_draft.write_text(draft.read_text().splitlines()[0] + "\n")
    partial = tmp_path / "partial-frozen"
    freeze_bundle(export, partial_draft, partial, partial=True)
    foreign = pack.prepare_primary(
        d,
        c,
        source,
        database_locator="synthetic.sqlite",
        document_hash=loader(None)[2],
        plan_id="SYNTHETIC-other-plan",
        review_set_id="SYNTHETIC-other-review",
    )
    other_export, other_frozen = tmp_path / "other-export", tmp_path / "other-frozen"
    export_bundle(
        pack.human_manifest(d, c, foreign, loader),
        other_export,
        annotator_id="SYNTHETIC-only",
    )
    freeze_bundle(other_export, authored_draft(other_export), other_frozen)
    for invalid in (partial, other_frozen):
        for request in (unprotected, protected):
            with pytest.raises(ValueError):
                judge(request, invalid)
        assert a.inspect() == before and credentials == [] and calls == []

    freeze_bundle(export, draft, frozen)
    for request in (unprotected, protected):
        result = judge(request, frozen)
        assert result.attempts[0].verdict is Verdict.PASS
        assert (result.freeze is not None) is request.selection.requires_human
        assert live.verify_admitted_judgment(a, result)
    assert len(credentials) == len(calls) == 2


@pytest.mark.parametrize("first_score", [0.7, 0.6])
@pytest.mark.parametrize("stop_publication_fails", [False, True])
def test_three_attempt_fixed_response_stops_after_malformed_first(
    tmp_path, first_score, stop_publication_fails, monkeypatch
):
    from harness.core.prospective import (
        ProspectiveJudgingPlan,
        execute_prospective,
        prepare_prospective,
    )
    from harness.core.prospective_io import PreparedBundle

    a, d, c, source, _, store, request, loader, _ = one_request(tmp_path)
    selection = request.selection.model_copy(
        update={
            "role": "diagnostic",
            "attempts": 3,
            "request_id": "synthetic-replay",
            "observation_id": "synthetic-replay-observation",
        }
    )
    plan = ProspectiveJudgingPlan(
        plan_id="synthetic-fixed-response-replay",
        selections=(selection,),
        evaluator=request.evaluator,
        taxonomy_evidence="excluded",
        sharing_policy="evaluation_data",
    )
    scorer, _ = pack.semantic_profile(
        c.evaluator.judge, projection_version=c.rating.projection_version
    )
    prepared = prepare_prospective(
        plan,
        source,
        d.dataset.cases,
        scorer,
        c.evaluator.judge,
        request_id=selection.request_id,
        source_document_hash=loader(None)[2],
    )
    store.save_prepared(PreparedBundle(plan=plan, requests=(prepared,)))
    op = a.begin(
        "primary_judge",
        "synthetic-replay-scorer-boundary",
        readiness(a.manifest, "primary_judge"),
    )
    outbound = []
    if stop_publication_fails:

        def failed_stop(*args, **kwargs):
            raise OSError("SYNTHETIC durable stop publication failure")

        monkeypatch.setattr(a, "stop", failed_stop)
    result = execute_prospective(
        prepared,
        source_loader=loader,
        verification_scorer=scorer,
        store=store,
        scorer_factory=lambda: live.controlled_judge(
            a,
            op,
            c.evaluator.judge,
            lambda: "offline-placeholder",
            httpx.MockTransport(
                lambda request: outbound.append(request) or judge_response(first_score)
            ),
        ),
    )
    if first_score == 0.7:
        assert len(outbound) == 1
        assert result.attempts[0].error == "malformed_judgment"
        assert all(
            attempt.verdict is Verdict.ERROR and attempt.score is None
            for attempt in result.attempts
        )
        assert all(
            attempt.prompt_hash is None and attempt.error == "judge_execution_error"
            for attempt in result.attempts[1:]
        )
        assert a.inspect()["stopped"] is not stop_publication_fails
        assert result.attempts[0].observation.total_tokens == 30
        assert all(
            attempt.observation.total_tokens is None for attempt in result.attempts[1:]
        )
        with pytest.raises(live.LiveControlError):
            live.Admission(a.root).begin(
                "primary_judge",
                "must-not-restart",
                readiness(a.manifest, "primary_judge"),
            )
    else:
        assert len(outbound) == 3
        assert all(
            attempt.verdict is Verdict.FAIL and attempt.error is None
            for attempt in result.attempts
        )
        assert not a.inspect()["stopped"]


def test_foreign_valid_contract_capture_rejected_before_credentials(
    tmp_path, recipe, monkeypatch
):
    from harness.core.store import SQLiteResultStore

    a, d, c, _, _, store, _, _, _ = one_request(tmp_path)
    b = live.Admission.initialize(
        a.root / "other-operator-context",
        manifest(dataset_hash=d.validation.full_case_hash),
    )
    other = c.model_copy(
        update={"registry": initialize_registry(b.root / "c2-registry")}
    )
    for phase in ("canary_target", "canary_judge"):
        op = b.begin(phase, "synthetic-prior", readiness(b.manifest, phase))
        b.complete(op, "4" * 64)
    b.begin("primary", other.digest, readiness(b.manifest, "primary"))
    foreign = pack.capture(d, other, "full", lambda: scripted_target(b, "primary"))
    digest = fingerprint(foreign.model_dump(mode="json"))
    assert pack.verify_capture(d, other, foreign, digest) == "full"
    # Even a genuine C2 completion is insufficient without this root's matching
    # admission completion hash. It becomes usable in its own context only.
    with pytest.raises(live.LiveControlError):
        live.verify_admitted_capture(b, d, other, foreign, digest)
    b.complete(live.active_operation(b, "primary"), digest)
    assert live.verify_admitted_capture(b, d, other, foreign, digest) == "full"
    prepared = pack.prepare_primary(
        d,
        other,
        foreign,
        database_locator="foreign.sqlite",
        document_hash=digest,
        plan_id="foreign-plan",
        review_set_id="foreign-human",
    )
    store.save_prepared(prepared.bundle)
    request = next(
        r for r in prepared.bundle.requests if not r.selection.requires_human
    )
    credentials, calls = [], []
    with pytest.raises(live.LiveControlError):
        live.judge_study(
            a,
            readiness(a.manifest, "primary_judge"),
            d,
            other,
            prepared,
            request.request_id,
            lambda _: (foreign, d.dataset.cases, digest),
            store,
            lambda: credentials.append(True) or "offline-placeholder",
            httpx.MockTransport(lambda r: calls.append(r) or judge_response()),
        )
    assert credentials == [] and calls == []
    with pytest.raises(live.LiveControlError):
        live.capture_study(
            a,
            readiness(a.manifest, "variance"),
            d,
            other,
            "variance",
            lambda: pytest.fail("foreign variance target constructed"),
            a.root / "foreign-variance",
        )

    database = a.root / "foreign-source.sqlite"
    SQLiteResultStore(database).save(foreign)
    monkeypatch.setattr(recipe, "definition", lambda: d)
    monkeypatch.setattr(recipe, "execution", lambda _: other)
    monkeypatch.setattr(
        recipe.getpass,
        "getpass",
        lambda _: pytest.fail("foreign source credential acquisition"),
    )
    for command in ("prepare-primary", "primary-report", "human-report"):
        output = a.root / ("rejected-" + command)
        args = [
            command,
            str(a.root),
            "--contract",
            "synthetic-foreign",
            "--source-db",
            str(database),
            "--run-id",
            foreign.run_id,
            "--output",
            str(output),
        ]
        if command.endswith("report"):
            args += ["--frozen", "not-opened", "--results", "not-opened"]
        if command in {"primary-report", "human-report"}:
            args += ["--preparation", "not-opened"]
        assert recipe.main(args) == 2
        assert not output.exists()
    for index in range(50):
        op = b.begin(
            "primary_judge", str(index), readiness(b.manifest, "primary_judge")
        )
        b.complete(op, "4" * 64)
    op = b.begin("variance", other.digest, readiness(b.manifest, "variance"))
    variance = pack.capture(
        d, other, "variance", lambda: scripted_target(b, "variance")
    )
    variance_hash = fingerprint(variance.model_dump(mode="json"))
    b.complete(op, variance_hash)
    assert pack.verify_capture(d, other, variance, variance_hash) == "variance"
    with pytest.raises(live.LiveControlError):
        live.prepare_diagnostics(
            a,
            d,
            other,
            variance,
            variance_hash,
            "foreign.sqlite",
            a.root / "rejected-diagnostics",
            store,
        )
    with pytest.raises(live.LiveControlError):
        live.diagnostic_report(a, d, other, variance, variance_hash, [])


@pytest.mark.parametrize(
    "score, error, stopped", [(0.6, None, False), (0.7, "malformed_judgment", True)]
)
def test_semantic_quality_fail_is_measurement_off_anchor_is_error(
    tmp_path, score, error, stopped
):
    a, d, c, source, preparation, store, request, loader, frozen = one_request(tmp_path)
    result = live.judge_study(
        a,
        readiness(a.manifest, "primary_judge"),
        d,
        c,
        preparation,
        request.request_id,
        loader,
        store,
        lambda: "offline-placeholder",
        httpx.MockTransport(lambda _: judge_response(score)),
        frozen_bundle=frozen,
    )
    assert result.attempts[0].error == error
    assert a.inspect()["stopped"] is stopped
    assert live.verify_admitted_judgment(a, result) is (error is None)
    if error:
        assert result.attempts[0].score is None
        partial = analyze(
            d,
            c,
            source,
            document_hash=loader(None)[2],
            preparation=preparation,
            results=[result],
            source_loader=loader,
        )
        row = next(row for row in partial.rows if row.case_id == request.source.case_id)
        assert row.combined == Verdict.ERROR.value
    else:
        assert result.attempts[0].verdict is Verdict.FAIL
        # A valid retained sidecar must also agree with the admission end digest.
        from datetime import timedelta

        from harness.study.journal import _publish

        replacement = result.model_copy(
            update={"finished_at": result.finished_at + timedelta(microseconds=1)}
        )
        staged = a.root / "replacement.json"
        _publish(staged, replacement.model_dump(mode="json"))
        staged.replace(next(a.root.glob("judgment-*.json")))
        with pytest.raises(live.LiveControlError, match="judgment_completion_differs"):
            live.verify_admitted_judgment(a, replacement)
    assert len(source.cases) == 50


def test_failed_judgment_save_has_exact_save_only_copy_no_second_call(
    tmp_path, monkeypatch
):
    from harness.core.prospective import ProspectiveJudgmentResult
    from harness.study.journal import _read

    a, d, c, _, preparation, store, request, loader, frozen = one_request(tmp_path)
    calls = []
    original = store.save_result

    def fail_save(*args, **kwargs):
        raise OSError("SYNTHETIC output failure")

    monkeypatch.setattr(store, "save_result", fail_save)
    with pytest.raises(OSError):
        live.judge_study(
            a,
            readiness(a.manifest, "primary_judge"),
            d,
            c,
            preparation,
            request.request_id,
            loader,
            store,
            lambda: "offline-placeholder",
            httpx.MockTransport(lambda r: calls.append(r) or judge_response()),
            frozen_bundle=frozen,
        )
    artifact = next(a.root.glob("judgment-*.json"))
    restored = live.decode(ProspectiveJudgmentResult, _read(artifact))
    assert live.verify_admitted_judgment(a, restored, allow_incomplete=True) is False
    with pytest.raises(live.LiveControlError, match="judgment_incomplete_save_only"):
        live.verify_admitted_judgment(a, restored)
    monkeypatch.setattr(store, "save_result", original)
    saved = store.save_result(restored, destination=a.root / "save-only-result")
    assert ProspectiveStore.load_result(saved) == restored
    # Publishing the exact result for recovery never creates an admission end.
    assert live.verify_admitted_judgment(a, restored, allow_incomplete=True) is False
    with pytest.raises(live.LiveControlError, match="judgment_incomplete_save_only"):
        live.verify_admitted_judgment(a, restored)
    assert len(calls) == 1 and a.inspect()["stopped"] is True


def test_replay_range_ties_use_decimal_anchors_and_frozen_case_order():
    from types import SimpleNamespace as N

    source = N(
        run_id="synthetic",
        cases=[
            N(case_id=name, attempts=[N(index=i) for i in range(3)])
            for name in ("B", "A", "C")
        ],
    )
    scores = {"B": [0.8, 1.0, 0.8], "A": [0.6, 0.8, 0.6], "C": [0.3, 0.6, 0.3]}
    judged = [
        N(
            input=N(source=N(run_id=source.run_id, case_id=name, attempt_index=i)),
            attempts=[N(score=N(value=value))],
        )
        for name, values in scores.items()
        for i, value in enumerate(values)
    ]
    assert live.replay_selection(source, judged) == (("C", 0), ("B", 0))


@pytest.mark.parametrize("valid_runtime", [True, False])
def test_worker_protocol_checks_runtime_before_secret_and_closes(
    tmp_path, recipe, monkeypatch, valid_runtime
):
    import io
    from types import SimpleNamespace as N

    app = tmp_path / "application"
    (app / ".venv/bin").mkdir(parents=True)
    (app / ".venv/bin/python").write_text("SYNTHETIC interpreter, never executed")
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    events = []
    a = N(
        root=root,
        manifest=N(
            mode="live", source=N(application_root=str(app), application_lock="a" * 64)
        ),
        stop=lambda *args: events.append("stopped"),
    )
    monkeypatch.setattr(
        live, "verify_source", lambda _: events.append("source-checked")
    )
    process = N(
        stdin=io.StringIO(), stdout=io.StringIO(), returncode=None, poll=lambda: None
    )

    def wait(timeout):
        process.returncode = 0
        return 0

    process.wait = wait

    def popen(command, **kwargs):
        assert not any(k.startswith(("OPENAI_", "SALESAGENT_")) for k in kwargs["env"])
        assert "SYNTHETIC-secret" not in str(command) + str(kwargs["env"])
        return process

    monkeypatch.setattr(recipe.subprocess, "Popen", popen)
    replies = iter(
        [
            {
                "runtime": "verified" if valid_runtime else "unverified",
                "python": "3.13.99",
                "application_lock": "a" * 64,
            },
            {"port": 8765},
        ]
    )
    monkeypatch.setattr(recipe.Worker, "_receive", lambda self, timeout: next(replies))

    def secret():
        assert events == ["source-checked"]
        events.append("secret-supplied")
        return "SYNTHETIC-secret"

    worker = recipe.Worker(a, "1" * 64, ["SYNTHETIC shopper"], secret)
    if valid_runtime:
        worker.start()
        assert worker.base_url == "http://127.0.0.1:8765"
        assert events == ["source-checked", "secret-supplied"]
        worker.close()
    else:
        with pytest.raises(live.LiveControlError):
            worker.start()
        assert "secret-supplied" not in events
    assert process.stdin.closed and process.stdout.closed
