"""Opt-in single-operator Study v1 phases; help/forecast never acquire secrets.

This launcher does not configure provider accounts or grant execution approval.
Offline scientific preparation/export/freeze/analysis remain in salesagent_study.py.
"""

from __future__ import annotations

import argparse
import getpass
import importlib
import os
import select
import socket
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx

from harness.canary.driver import CanaryDriver, _ratings, reveal_judgments
from harness.canary.human import _HumanReviewStore, export_readable_packet
from harness.canary.recording import CanaryStore
from harness.core.fingerprints import canonical_json, fingerprint
from harness.core.prospective import (
    ProspectiveJudgmentResult,
    strict_json,
)
from harness.core.prospective_io import ProspectiveStore, _load, _save
from harness.core.store import SQLiteResultStore
from harness.packs import salesagent_study as pack
from harness.study import live_control as live
from harness.study.journal import _read
from harness.targets.salesagent import SalesAgentTarget

REPOSITORY = Path(__file__).resolve().parents[1]


def read(path: Path, model: Any) -> Any:
    return live.decode(model, strict_json(path.read_bytes()))


def execution(path: Path) -> Any:
    value = pack.load_execution_contract((path / "document.json").read_bytes())
    return _load(path, type(value))


def definition() -> Any:
    root = REPOSITORY / "datasets/salesagent/study-v1"
    return pack.load_study(
        root / "dataset.json", sorted((root / "suites").glob("*.json"))
    )


class JudgeCanaryTransport(httpx.MockTransport):
    """The existing C1 judge path retains its human receipt and 16-call roster."""

    def __init__(self, control: live.ProviderControl):
        self.control = control
        self.index = 0
        super().__init__(self.handle_request)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        with self.control.call(self.index):
            self.index += 1
            return self.control.handle_request(request)

    def close(self) -> None:
        self.control.close()


class JudgeCanaryStore(_HumanReviewStore):
    """Reopen the new independent synthetic judge packet, never a target run."""

    def write(self, name: str, value: Any) -> None:
        if name.startswith(
            ("reserved-target", "chat-", "trace-", "bounded-target", "worker-")
        ):
            raise live.LiveControlError("judge_store_cannot_dispatch_target")
        CanaryStore.write(self, name, value)


def judge_canary(
    admission: live.Admission,
    ready: live.Readiness,
    store: CanaryStore,
    credential: Any,
    delegate: httpx.BaseTransport,
) -> dict[str, Any]:
    # Validate actual independent human ratings before acquiring credentials or
    # consuming the single canary-judge phase identity.
    _ratings(store)
    if (store.path / "reserved-judge-stage.json").exists():
        raise live.LiveControlError("judge_canary_already_reserved")
    live.preflight(admission, ready, "canary_judge")
    operation = admission.begin("canary_judge", "J1-J8-twice", ready)
    control = live.ProviderControl(admission, operation, delegate)
    try:
        legacy_cost = CanaryDriver(store).run_judge(
            JudgeCanaryTransport(control), api_key=credential()
        )
        ratings = _ratings(store)
        pairs = []
        for observed in reveal_judgments(store):
            human_score = ratings["ratings"][observed["example"]]["score"]
            pairs.append(
                {
                    "example": observed["example"],
                    "repetition": observed["repetition"],
                    "human_score": human_score,
                    "judge_score": observed["score"],
                    "absolute_difference": abs(human_score - observed["score"]),
                    "signed_difference": observed["score"] - human_score,
                    "verdict_agreement": (human_score >= 0.7)
                    == (observed["score"] >= 0.7),
                    "exact_anchor_agreement": human_score == observed["score"],
                }
            )
        result = {
            "current_pricing_accounting": admission.inspect(),
            "legacy_canary_estimate": legacy_cost,
            "human_agreement": pairs,
            "human_suitability_review_required": True,
            "interpretation": "Synthetic preflight only, not general judge calibration",
        }
        live.publish_artifact(admission.root, "judge-canary-result", result)
        admission.complete(operation, fingerprint(result))
        return result
    except BaseException:
        with suppress(Exception):
            admission.stop()
        raise


class Worker:
    """One pinned application process; only credentials travel over its stdin pipe.

    stdout is a bounded readiness/shutdown protocol, never provider logging.
    Source/runtime and operational gates precede credential acquisition.
    """

    def __init__(
        self,
        admission: live.Admission,
        operation: str,
        turns: list[str],
        credential: Any,
        *,
        port: int = 0,
    ):
        self.admission, self.operation = admission, operation
        self.process: subprocess.Popen[str] | None = None
        self.base_url = ""
        self.turns, self.credential = turns, credential
        self.port = port

    def start(self) -> Worker:
        manifest = self.admission.manifest
        if manifest.mode != "live":
            raise live.LiveControlError(
                "launcher_worker_live_only_use_injected_offline_worker"
            )
        live.verify_source(manifest.source)
        application = Path(manifest.source.application_root)
        python = application / ".venv/bin/python"
        if not python.is_file():
            raise live.LiveControlError("pinned_application_environment_unavailable")
        env = {
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
            "LANG": "C",
            "PYTHONPATH": os.pathsep.join(
                [str(REPOSITORY / "src"), str(application / "src")]
            ),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
        }
        # First ask the exact worker to validate its runtime; it cannot acquire a
        # credential until the parent supplies the second protocol message.
        self.process = subprocess.Popen(
            [
                str(python),
                "-B",
                str(Path(__file__).resolve()),
                "worker",
                str(self.admission.root),
                self.operation,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=env,
            cwd=REPOSITORY,
        )
        try:
            self._send({"turns": self.turns, "port": self.port})
            runtime = self._receive(15)
            if (
                set(runtime) != {"runtime", "python", "application_lock"}
                or runtime["runtime"] != "verified"
                or not isinstance(runtime["python"], str)
                or not runtime["python"].startswith("3.13.")
                or runtime["application_lock"] != manifest.source.application_lock
            ):
                raise live.LiveControlError("worker_runtime_unavailable")
            live.publish_artifact(
                self.admission.root, "runtime-" + self.operation, runtime
            )
            self._send({"credential": self.credential()})
            reply = self._receive(20)
            if (
                set(reply) != {"port"}
                or type(reply["port"]) is not int
                or not 1 <= reply["port"] <= 65535
            ):
                raise live.LiveControlError("worker_startup_failed")
            self.base_url = f"http://127.0.0.1:{reply['port']}"
            return self
        except BaseException:  # noqa: BLE001 - stop before cleaning up a partially started worker
            with suppress(Exception):
                self.admission.stop()
            self.close()
            raise live.LiveControlError("worker_startup_stopped") from None

    def _send(self, value: Any) -> None:
        assert self.process is not None and self.process.stdin is not None
        self.process.stdin.write(canonical_json(value) + "\n")
        self.process.stdin.flush()

    def _receive(self, timeout: float) -> Any:
        assert self.process is not None and self.process.stdout is not None
        if not select.select([self.process.stdout], [], [], timeout)[0]:
            raise live.LiveControlError("worker_protocol_timeout")
        line = self.process.stdout.readline(4097)
        if len(line) > 4096 or not line.endswith("\n"):
            raise live.LiveControlError("worker_protocol_invalid")
        return strict_json(line)

    def close(self) -> None:
        process, self.process = self.process, None
        if process is None:
            return
        try:
            if process.poll() is None:
                assert process.stdin is not None
                process.stdin.write('{"stop":true}\n')
                process.stdin.flush()
            process.wait(timeout=40)
            if process.returncode != 0:
                raise live.LiveControlError("worker_shutdown_failed")
        except (OSError, subprocess.TimeoutExpired, live.LiveControlError):
            with suppress(Exception):
                self.admission.stop("shutdown_error")
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            raise live.LiveControlError("worker_shutdown_stopped") from None
        finally:
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    stream.close()


class WorkerTarget(SalesAgentTarget):
    def __init__(self, worker: Worker, contract: Any):
        self.worker = worker.start()
        r = contract.target.requested
        # Study workers bind the exact prospectively frozen loopback port.
        if worker.base_url != r.base_url:
            worker.close()
            raise live.LiveControlError("worker_endpoint_differs_from_freeze")
        super().__init__(
            r.base_url,
            transport=live.ShopperControl(
                worker.admission,
                worker.operation,
                httpx.HTTPTransport(retries=0),
                r.base_url,
            ),
            target_revision=r.deployed_target_commit_sha,
            evidence_version=r.evidence_schema_version,
            **{f"{k}_timeout": v for k, v in r.timeouts.model_dump().items()},
        )

    def close(self) -> None:
        try:
            super().close()
        finally:
            self.worker.close()


def serve_application(
    admission: live.Admission,
    operation: str,
    turns: list[str],
    credential: str,
    provider_delegate: httpx.BaseTransport,
    *,
    port: int = 0,
) -> tuple[Any, Any, Any]:
    """Supported app assembly; caller owns close of returned SDK/transport/server."""
    if any(key.upper().startswith(("OPENAI_", "SALESAGENT_")) for key in os.environ):
        raise live.LiveControlError("ambient_application_configuration")
    if admission.manifest.mode == "live":
        live.verify_source(admission.manifest.source, application_runtime=True)
    elif type(provider_delegate) is not httpx.MockTransport:
        raise live.LiveControlError("offline_transport_required")
    sdk_type = importlib.import_module("openai").OpenAI
    settings_type = importlib.import_module("salesagent.config").Settings
    app_module = importlib.import_module("salesagent.main")
    if (
        Path(app_module.__file__ or "").resolve()
        != Path(admission.manifest.source.application_root) / "src/salesagent/main.py"
    ):
        raise live.LiveControlError("application_import_origin_changed")
    client_type = importlib.import_module(
        "salesagent.agent.responses_client"
    ).OpenAIResponsesClient
    control = live.ProviderControl(admission, operation, provider_delegate)
    with admission.locked() as events:
        _, ready = admission._operation(events, operation)
    sdk = sdk_type(
        api_key=credential,
        organization=ready.organization_id,
        project=ready.project_id,
        max_retries=2,
        timeout=30,
        http_client=httpx.Client(
            transport=control, trust_env=False, follow_redirects=False
        ),
    )
    try:
        delegate = client_type(
            api_key=None, timeout_seconds=30, max_retries=2, sdk_client=sdk
        )
        app = app_module.create_app(
            settings_type(
                openai_api_key=None,
                enable_eval_traces=True,
                openai_model=admission.manifest.target.model,
                openai_reasoning_effort="low",
                openai_max_output_tokens=2000,
            ),
            responses_client=live.BoundedApplicationClient(delegate, control, turns),
        )
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", port))
            listener.listen(8)
        except BaseException:
            listener.close()
            raise
        return app, sdk, listener
    except BaseException:
        sdk.close()
        raise


def worker_main(root: Path, operation: str) -> int:
    admission = live.Admission(root)
    if admission.manifest.mode != "live":
        raise live.LiveControlError("worker_live_only")
    # No env credentials are read. Only names are checked before importing the app.
    if any(key.upper().startswith(("OPENAI_", "SALESAGENT_")) for key in os.environ):
        raise live.LiveControlError("ambient_application_configuration")
    live.verify_source(admission.manifest.source, application_runtime=True)
    initial = strict_json(sys.stdin.readline(1_000_001))
    turns = initial["turns"]
    if (
        not isinstance(turns, list)
        or not turns
        or any(not isinstance(t, str) for t in turns)
    ):
        raise live.LiveControlError("worker_input_invalid")
    with admission.locked() as events:
        phase, _ = admission._operation(events, operation)
    if phase == "canary_target":
        expected = [t.message for t in live.selection_v3.TURNS]
    elif phase in {"primary", "variance"}:
        d = definition()
        resolved = next(
            s
            for s in d.suites
            if s.suite.id == ("full" if phase == "primary" else "variance")
        )
        expected = [
            text
            for case in d.dataset.cases
            if case.id in resolved.preview.case_ids
            for _ in range(resolved.suite.attempts)
            for text in case.input["turns"]
        ]
    else:
        raise live.LiveControlError("target_phase_required")
    if turns != expected:
        raise live.LiveControlError("worker_roster_changed")
    live.check_logging()
    print(
        canonical_json(
            {
                "runtime": "verified",
                "python": sys.version.split()[0],
                "application_lock": admission.manifest.source.application_lock,
            }
        ),
        flush=True,
    )
    secret_message = strict_json(sys.stdin.readline(8193))
    credential = secret_message.pop("credential")
    if not isinstance(credential, str) or not credential:
        raise live.LiveControlError("credential_not_supplied")
    app, sdk, listener = serve_application(
        admission,
        operation,
        turns,
        credential,
        httpx.HTTPTransport(retries=0),
        port=initial["port"],
    )
    credential = ""
    uvicorn = importlib.import_module("uvicorn")
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=listener.getsockname()[1],
            workers=1,
            reload=False,
            access_log=False,
            log_config=None,
            log_level="critical",
            timeout_graceful_shutdown=35,
        )
    )
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    try:
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise live.LiveControlError("worker_startup_failed")
            time.sleep(0.01)
        print(canonical_json({"port": listener.getsockname()[1]}), flush=True)
        if strict_json(sys.stdin.readline(128)) != {"stop": True}:
            admission.stop()
    finally:
        server.should_exit = True
        thread.join(timeout=35)
        sdk.close()
        listener.close()
        if thread.is_alive():
            admission.stop("shutdown_error")
            raise live.LiveControlError("worker_shutdown_failed")
    return 0


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    f = commands.add_parser("forecast")
    f.add_argument("manifest", type=Path)
    commands.add_parser("schema")
    init = commands.add_parser("init")
    init.add_argument("manifest", type=Path)
    init.add_argument("root", type=Path)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("root", type=Path)
    stop = commands.add_parser("stop")
    stop.add_argument("root", type=Path)
    refresh = commands.add_parser("refresh")
    refresh.add_argument("root", type=Path)
    refresh.add_argument("--readiness", type=Path, required=True)
    packet = commands.add_parser("judge-packet")
    packet.add_argument("root", type=Path)
    packet.add_argument("output", type=Path)
    worker = commands.add_parser("worker", help=argparse.SUPPRESS)
    worker.add_argument("root", type=Path)
    worker.add_argument("operation")
    for name in ("target-canary", "judge-canary", "capture", "judge"):
        cmd = commands.add_parser(name)
        cmd.add_argument("root", type=Path)
        cmd.add_argument("--readiness", type=Path, required=True)
        cmd.add_argument("--live", action="store_true")
        cmd.add_argument("--allow-provider-calls", action="store_true")
        if name == "judge-canary":
            cmd.add_argument("--canary-store", type=Path, required=True)
        if name in {"capture", "judge"}:
            cmd.add_argument("--contract", type=Path, required=True)
        if name == "capture":
            cmd.add_argument("--suite", choices=("full", "variance"), required=True)
            cmd.add_argument("--output", type=Path, required=True)
        if name == "judge":
            cmd.add_argument("--preparation", type=Path, nargs="+", required=True)
            cmd.add_argument("--source-db", type=Path, required=True)
            cmd.add_argument("--run-id", required=True)
            cmd.add_argument("--request-id", required=True)
            cmd.add_argument("--frozen", type=Path)
    for name in (
        "prepare-primary",
        "prepare-variance",
        "prepare-replay",
        "diagnostic-report",
        "human-report",
        "primary-report",
    ):
        cmd = commands.add_parser(name)
        cmd.add_argument("root", type=Path)
        cmd.add_argument("--contract", type=Path, required=True)
        cmd.add_argument("--source-db", type=Path, required=True)
        cmd.add_argument("--run-id", required=True)
        cmd.add_argument("--output", type=Path, required=True)
        if name in {
            "prepare-replay",
            "diagnostic-report",
            "human-report",
            "primary-report",
        }:
            cmd.add_argument("--results", type=Path, nargs="+", required=True)
        if name in {"human-report", "primary-report"}:
            cmd.add_argument("--frozen", type=Path, required=True)
        if name in {"primary-report", "human-report"}:
            cmd.add_argument("--preparation", type=Path, required=True)
    save = commands.add_parser("save-judgment")
    save.add_argument("root", type=Path)
    save.add_argument("--operation", required=True)
    save.add_argument("--output", type=Path, required=True)
    return result


def require_live(admission: live.Admission, args: argparse.Namespace) -> None:
    if (
        not args.live
        or not args.allow_provider_calls
        or admission.manifest.mode != "live"
    ):
        raise live.LiveControlError("explicit_live_authorization_required")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    previous_umask = os.umask(0o077)
    try:
        if args.command == "schema":
            print(
                canonical_json(
                    {
                        "manifest": live.ExecutionManifest.model_json_schema(),
                        "readiness": live.Readiness.model_json_schema(),
                    }
                )
            )
            return 0
        if args.command == "forecast":
            print(
                canonical_json(
                    live.forecast(read(args.manifest, live.ExecutionManifest))
                )
            )
            return 0
        if args.command == "init":
            live.Admission.initialize(
                args.root, read(args.manifest, live.ExecutionManifest)
            )
            return 0
        admission = live.Admission(args.root)
        if hasattr(args, "output") and args.command != "judge-packet":
            live.owned_output(admission, args.output)
        if args.command == "inspect":
            print(canonical_json(admission.inspect()))
            return 0
        if args.command == "stop":
            admission.stop()
            return 0
        if args.command == "refresh":
            admission.refresh(read(args.readiness, live.Readiness))
            return 0
        if args.command == "judge-packet":
            if not args.output.absolute().is_relative_to(
                admission.root / "salesagent-preflight-canary"
            ):
                raise live.LiveControlError("judge_packet_outside_experiment")
            store = CanaryStore(args.output, mode=admission.manifest.mode)
            export_readable_packet(store)
            return 0
        if args.command == "worker":
            return worker_main(args.root, args.operation)
        if args.command == "save-judgment":
            if len(args.operation) != 64 or any(
                c not in "0123456789abcdef" for c in args.operation
            ):
                raise live.LiveControlError("operation_identity_invalid")
            saved = live.decode(
                ProspectiveJudgmentResult,
                _read(admission.root / ("judgment-" + args.operation + ".json")),
            )
            live.verify_admitted_judgment(admission, saved, allow_incomplete=True)
            ProspectiveStore(admission.root / "observations").save_result(
                saved, destination=args.output
            )
            return 0
        if args.command in {
            "prepare-primary",
            "prepare-variance",
            "prepare-replay",
            "diagnostic-report",
            "human-report",
            "primary-report",
        }:
            d, c = definition(), execution(args.contract)
            live.verify_study_binding(admission, d, c)
            database = SQLiteResultStore(args.source_db, read_only=True)
            source, digest = database.load_with_fingerprint(args.run_id)
            live.verify_admitted_capture(
                admission,
                d,
                c,
                source,
                digest,
                suite="full"
                if args.command in {"prepare-primary", "primary-report", "human-report"}
                else "variance",
            )
            observations = ProspectiveStore(admission.root / "observations")
            observations.directory.mkdir(mode=0o700, exist_ok=True)
            live.verify_store(admission, observations)
            if args.command == "prepare-primary":
                from harness.core.replay import source_locator

                preparation = pack.prepare_primary(
                    d,
                    c,
                    source,
                    database_locator=source_locator(args.source_db, REPOSITORY),
                    document_hash=digest,
                    plan_id=fingerprint(
                        [admission.manifest.experiment_id, digest, "primary"]
                    ),
                    review_set_id=fingerprint(
                        [admission.manifest.experiment_id, digest, "human"]
                    ),
                )
                assert preparation.bundle is not None
                observations.save_prepared(preparation.bundle)
                _save(args.output, preparation)
                return 0
            results = [
                ProspectiveStore.load_result(path)
                for path in getattr(args, "results", [])
            ]
            for result in results:
                live.verify_admitted_judgment(admission, result)
            if args.command in {"primary-report", "human-report"}:
                preparation = _load(args.preparation, pack.StudyPreparation)
                loader = lambda _: (source, d.dataset.cases, digest)
                pack.verify_preparation(d, c, preparation, loader)
                live.verify_primary_freeze(preparation, args.frozen)
            if args.command.startswith("prepare-"):
                from harness.core.replay import source_locator

                live.prepare_diagnostics(
                    admission,
                    d,
                    c,
                    source,
                    digest,
                    source_locator(args.source_db, REPOSITORY),
                    args.output,
                    observations,
                    variance_judgments=results
                    if args.command == "prepare-replay"
                    else None,
                )
            elif args.command == "diagnostic-report":
                args.output.mkdir(mode=0o700)
                live.publish_artifact(
                    args.output,
                    "variance-report",
                    live.diagnostic_report(admission, d, c, source, digest, results),
                )
            elif args.command == "primary-report":
                from harness.reporting.study import analyze, save_analysis

                save_analysis(
                    analyze(
                        d,
                        c,
                        source,
                        document_hash=digest,
                        preparation=preparation,
                        results=results,
                        source_loader=loader,
                        frozen_bundle=args.frozen,
                    ),
                    args.output,
                )
            else:
                from harness.core.calibration import prospective_observations
                from harness.core.calibration_io import analyze_bundle, save_result

                by_id = {r.observation_id: r for r in results}
                if len(by_id) != len(results):
                    raise live.LiveControlError("duplicate_human_judge_result")
                scorer, _ = pack.semantic_profile(
                    c.evaluator.judge, projection_version=c.rating.projection_version
                )
                from harness.core.prospective import verify_prospective

                for item in results:
                    if (
                        item.input.source.run_id != source.run_id
                        or item.input.source.document_hash != digest
                        or item.input.evaluator != c.evaluator
                        or item.input.selection.role != "primary"
                    ):
                        raise live.LiveControlError("human_report_source_changed")
                    verify_prospective(
                        item.input, lambda _: (source, d.dataset.cases, digest), scorer
                    )

                def judges(example: Any) -> Any:
                    item = by_id.get(example.observation_policy.artifact_id)
                    if item is None:
                        return None
                    return prospective_observations(
                        example, item, example.prepared, frozen_bundle=args.frozen
                    )

                calibration = analyze_bundle(args.frozen, judges)
                save_result(calibration, args.output)
            return 0
        require_live(admission, args)
        ready = read(args.readiness, live.Readiness)

        memory_credential: str | None = None

        def credential() -> str:
            nonlocal memory_credential
            if memory_credential is None:
                memory_credential = getpass.getpass(
                    "Approved project credential (not stored): "
                )
            return memory_credential

        if args.command == "target-canary":
            live.preflight(admission, ready, "canary_target")
            operation = admission.begin(
                "canary_target", "selected-preferences-v3", ready
            )
            worker = Worker(
                admission,
                operation,
                [t.message for t in live.selection_v3.TURNS],
                credential,
            )
            output = admission.root / "target-canary"
            output.mkdir(mode=0o700)
            try:
                worker.start()
                canary_result = live.run_target_canary(
                    admission,
                    operation,
                    httpx.HTTPTransport(retries=0),
                    worker.base_url,
                    lambda name, value: live.publish_artifact(output, name, value),
                )
            finally:
                worker.close()
            admission.complete(operation, fingerprint(canary_result))
            return 0
        if args.command == "judge-canary":
            # Reopen only the existing C1 human-review store, without constructing
            # a new run or changing the historical failed target canary.
            store = JudgeCanaryStore(args.canary_store)
            if store.mode != "live":
                raise live.LiveControlError("live_judge_canary_store_required")
            judge_canary(
                admission, ready, store, credential, httpx.HTTPTransport(retries=0)
            )
            return 0
        d, c = definition(), execution(args.contract)
        if args.command == "capture":
            phase: live.Phase = "primary" if args.suite == "full" else "variance"
            selected = next(s for s in d.suites if s.suite.id == args.suite)
            turns = [
                text
                for case in d.dataset.cases
                if case.id in selected.preview.case_ids
                for _ in range(selected.suite.attempts)
                for text in case.input["turns"]
            ]

            def target() -> WorkerTarget:
                return WorkerTarget(
                    Worker(
                        admission,
                        live.active_operation(admission, phase),
                        turns,
                        credential,
                        port=httpx.URL(c.target.requested.base_url).port or 80,
                    ),
                    c,
                )

            captured = live.capture_study(
                admission, ready, d, c, args.suite, target, args.output
            )
            print(
                canonical_json(
                    {
                        "run_id": captured.run_id,
                        "capture_complete": "capture_completion"
                        in captured.config_snapshot,
                    }
                )
            )
            return 0 if "capture_completion" in captured.config_snapshot else 2
        source_store = SQLiteResultStore(args.source_db, read_only=True)

        def loader(provenance: Any) -> Any:
            if provenance.run_id != args.run_id:
                raise live.LiveControlError("source_run_changed")
            source, digest = source_store.load_with_fingerprint(args.run_id)
            return source, d.dataset.cases, digest

        jobs = []
        for path in args.preparation:
            preparation = _load(path, pack.StudyPreparation)
            assert preparation.bundle is not None
            pack.verify_preparation(d, c, preparation, loader)
            source, _, digest = loader(preparation.bundle.requests[0].source)
            live.verify_admitted_capture(
                admission,
                d,
                c,
                source,
                digest,
                suite="full" if preparation.mode == "primary" else "variance",
            )
            if preparation.mode == "primary":
                live.verify_primary_freeze(preparation, args.frozen)
            elif args.frozen is not None:
                raise live.LiveControlError("diagnostics_cannot_claim_primary_freeze")
            requests = (
                preparation.bundle.requests
                if args.request_id == "all"
                else [
                    next(
                        r
                        for r in preparation.bundle.requests
                        if r.request_id == args.request_id
                    )
                ]
            )
            for request in requests:
                jobs.append((preparation, request))
        for preparation, request in jobs:
            result = live.judge_study(
                admission,
                read(args.readiness, live.Readiness),
                d,
                c,
                preparation,
                request.request_id,
                loader,
                ProspectiveStore(admission.root / "observations"),
                credential,
                httpx.HTTPTransport(retries=0),
                frozen_bundle=args.frozen if request.selection.requires_human else None,
            )
            if any(attempt.error for attempt in result.attempts):
                return 2
        return 0
    except Exception:  # noqa: BLE001 - never echo provider/configuration/credential text
        print(
            "Study live command stopped; preserve evidence and inspect. No automatic retry.",
            file=sys.stderr,
        )
        return 2
    finally:
        os.umask(previous_umask)


if __name__ == "__main__":
    raise SystemExit(main())
