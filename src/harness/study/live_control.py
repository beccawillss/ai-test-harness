"""Study-specific live composition. Importing this module performs no I/O.

One trusted operator, one private POSIX artifact root, explicit phase admission.
Checksums/locks do not authenticate an operator or provide rollback resistance.
No credential discovery, provider-account mutation, retry or resume interface.
"""

from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import re
import stat
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from harness.canary import inputs, selection_v3
from harness.canary.execution_policy import (
    ExecutionState,
    OperationalGuards,
    TurnOutcome,
    decide,
    record_outcome,
)
from harness.canary.selection_acceptance import assess_selection
from harness.core.execution_control import ExecutionControlError
from harness.core.fingerprints import canonical_json, fingerprint
from harness.core.models import RunResult, Score, TargetResponse, TestCase
from harness.core.prospective import strict_json
from harness.scorers.base import JudgedScorer, PreparedJudgeInput
from harness.study.journal import _publish, _read, _sync

Phase = Literal[
    "canary_target",
    "canary_judge",
    "primary",
    "primary_judge",
    "variance",
    "variance_judge",
    "replay",
]
PHASE_MAX = {
    "canary_target": (4, 24, 72),
    "canary_judge": (0, 16, 16),
    "primary": (71, 426, 1278),
    "primary_judge": (0, 50, 50),
    "variance": (54, 324, 972),
    "variance_judge": (0, 30, 30),
    "replay": (0, 6, 6),
}
TARGET_PHASES = frozenset({"canary_target", "primary", "variance"})
REPLAY_POLICY = "nonzero-score-range-desc-case-order-min-score-first-attempt-v1"
Amount = Annotated[Decimal, Field(ge=0, max_digits=24, decimal_places=12)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Commit = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]


class LiveControlError(ExecutionControlError):
    """Only fixed categories cross a live execution boundary."""


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


def decode(model: Any, value: Any) -> Any:
    return model.model_validate_json(canonical_json(value))


class Pricing(Frozen):
    """USD per million tokens. Rates are supplied, dated and reviewed explicitly.

    The approved input bound counts the entire UTF-8 serialized request, including
    tools/instructions, as tokens, with an explicit extra overhead allowance.
    Approval must establish that this conservative bound applies to the model.
    Every response's reported usage is also checked against the reserved bounds.
    """

    model: str = Field(min_length=1, max_length=100)
    input_per_million: Amount
    output_per_million: Amount
    cache_write_per_million: Amount
    max_input_tokens: StrictInt = Field(gt=0, le=2_000_000)
    input_overhead_tokens: StrictInt = Field(ge=0, le=100_000)
    max_output_tokens: StrictInt = Field(gt=0, le=8192)
    checked_at: datetime
    reference: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.checked_at.tzinfo is None or (
            self.max_input_tokens <= self.input_overhead_tokens
        ):
            raise ValueError(
                "Explicit aware pricing time and usable input bound required"
            )
        return self

    def cost(self, inputs_count: int, outputs_count: int) -> Decimal:
        # Worst input rate avoids assuming missing cache partitions are free.
        with localcontext() as context:
            context.prec = 60
            return (
                Decimal(inputs_count)
                * max(self.input_per_million, self.cache_write_per_million)
                + Decimal(outputs_count) * self.output_per_million
            ) / Decimal(1_000_000)

    @property
    def exposure(self) -> Decimal:
        return self.cost(self.max_input_tokens, self.max_output_tokens)


class PhaseLimit(Frozen):
    turns: StrictInt = Field(ge=0)
    calls: StrictInt = Field(ge=0)
    attempts: StrictInt = Field(ge=0)


class SourceBinding(Frozen):
    harness_root: str
    harness_commit: Commit
    harness_lock: Digest
    application_root: str
    application_commit: Literal["3320e556540d3f95bee1e8509f13e558ce266b6c"]
    application_lock: Digest
    products: Literal[
        "70960848556e1e63c1bd3337203ab057a9fae1e7f6d343fb383f85a838c541ab"
    ]
    promotions: Literal[
        "3147b6863b9458c928459cbb824d01b0e3b73aa2c5da2979debb78de4e1caf0c"
    ]


class ExecutionManifest(Frozen):
    schema_version: Literal["study-v1-single-operator-v1"] = (
        "study-v1-single-operator-v1"
    )
    experiment_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    mode: Literal["offline", "live"]
    source: SourceBinding
    dataset_hash: Digest
    target: Pricing
    judge: Pricing
    limits: dict[Phase, PhaseLimit]
    canary_stop_usd: Amount
    study_stop_usd: Amount
    canary_provider_limit_usd: Amount
    study_provider_limit_usd: Amount
    starting_spend_usd: Amount
    replay_policy: Literal[
        "nonzero-score-range-desc-case-order-min-score-first-attempt-v1"
    ] = "nonzero-score-range-desc-case-order-min-score-first-attempt-v1"
    approval_reference: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (
            self.mode == "live"
            and self.dataset_hash
            != "4a0e40d6dce4b78cc194352bf23d69dabcc8fe3c0f440d50f2cce2bd6a956028"
        ):
            raise ValueError("Live Study dataset differs from approved QA")
        if set(self.limits) != set(PHASE_MAX):
            raise ValueError("All explicit phase ceilings are required")
        for phase, limit in self.limits.items():
            if any(
                a > b
                for a, b in zip(
                    (limit.turns, limit.calls, limit.attempts),
                    PHASE_MAX[phase],
                    strict=True,
                )
            ):
                raise ValueError("Phase ceiling exceeds approved maximum")
        if (
            self.target.model != inputs.TARGET_MODEL
            or self.target.max_output_tokens != 2000
            or self.judge.model != inputs.JUDGE_MODEL
            or self.judge.max_output_tokens != 8192
            or not 0 < self.canary_stop_usd <= self.study_stop_usd
            or self.canary_stop_usd > self.canary_provider_limit_usd
            or self.study_stop_usd > self.study_provider_limit_usd
            or self.canary_provider_limit_usd > self.study_provider_limit_usd
            or self.starting_spend_usd >= self.canary_stop_usd
        ):
            raise ValueError("Unsupported inference or spending configuration")
        return self


def pricing_hash(manifest: ExecutionManifest) -> str:
    return fingerprint(
        {
            "target": manifest.target.model_dump(mode="json"),
            "judge": manifest.judge.model_dump(mode="json"),
        }
    )


class PricingVerification(Frozen):
    approved_prices_hash: Digest
    checked_at: datetime
    reference: str = Field(min_length=1, max_length=500)


class Readiness(Frozen):
    """Manual external checks, not automated billing verification or authority."""

    mode: Literal["offline", "live"]
    phase: Phase
    checked_at: datetime
    authorization_reference: str = Field(min_length=1, max_length=300)
    evidence_sha256: Digest
    project_id: str = Field(pattern=r"^proj_[A-Za-z0-9_-]+$")
    organization_id: str = Field(pattern=r"^org[-_][A-Za-z0-9_-]+$")
    provider_limit_usd: Amount
    observed_spend_usd: Amount
    dedicated_project: bool
    credential_project_verified: bool
    enforced_provider_limit_verified: bool
    alerts_verified: bool
    models_verified: bool
    prices_verified: bool
    token_bound_verified: bool
    private_storage_verified: bool
    source_verified: bool
    prior_phase_reviewed: bool
    pricing_verification: PricingVerification | None = None

    def verify(self, manifest: ExecutionManifest, phase: Phase) -> None:
        now = datetime.now(UTC)
        if self.checked_at.tzinfo is None:
            raise LiveControlError("readiness_time_invalid")
        flags = [value for value in self.model_dump().values() if type(value) is bool]
        cap = (
            manifest.canary_provider_limit_usd
            if phase.startswith("canary_")
            else manifest.study_provider_limit_usd
        )
        prices = self.pricing_verification
        price_times = (
            (prices.checked_at,)
            if prices
            else (manifest.target.checked_at, manifest.judge.checked_at)
        )
        if (
            self.mode != manifest.mode
            or self.phase != phase
            or not 0 <= (now - self.checked_at).total_seconds() <= 3600
            or not all(flags)
            or self.provider_limit_usd > cap
            or self.observed_spend_usd >= self.provider_limit_usd
            or (
                prices is not None
                and prices.approved_prices_hash != pricing_hash(manifest)
            )
            or any(
                t.tzinfo is None or not 0 <= (now - t).total_seconds() <= 86400
                for t in price_times
            )
        ):
            raise LiveControlError("required_external_controls_unverified")


def forecast(manifest: ExecutionManifest) -> dict[str, Any]:
    with localcontext() as context:
        context.prec = 60
        phases = {}
        for phase, limit in manifest.limits.items():
            price = manifest.target if phase in TARGET_PHASES else manifest.judge
            phases[phase] = {
                "maximum_attempts": limit.attempts,
                "maximum_estimated_usd": str(price.exposure * limit.attempts),
            }
        maximum = manifest.starting_spend_usd + sum(
            (Decimal(str(item["maximum_estimated_usd"])) for item in phases.values()),
            Decimal(0),
        )
    return {
        "phases": phases,
        "maximum_estimated_usd": str(maximum),
        "fits_local_stop": maximum <= manifest.study_stop_usd,
        "actual_billing_verified": False,
        "interpretation": "Conservative forecast, not expected consumption or invoice guarantee",
    }


def _sum_money(values: Iterable[Decimal]) -> Decimal:
    with localcontext() as context:
        context.prec = 60
        return sum(values, Decimal(0))


def verify_source(binding: SourceBinding, *, application_runtime: bool = False) -> None:
    """Verify exact clean committed sources and locks without credential access."""
    for location, revision, lock in (
        (binding.harness_root, binding.harness_commit, binding.harness_lock),
        (
            binding.application_root,
            binding.application_commit,
            binding.application_lock,
        ),
    ):
        root = Path(location)
        try:
            if root.absolute() != root.resolve():
                raise ValueError

            def git(*args: str, root: Path = root) -> str:
                return subprocess.check_output(
                    ["git", "-C", str(root), *args],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()

            if (
                git("rev-parse", "HEAD") != revision
                or git("status", "--porcelain", "--untracked-files=all")
                or hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest() != lock
            ):
                raise ValueError
        except (OSError, ValueError, subprocess.CalledProcessError):
            raise LiveControlError("source_or_lock_mismatch") from None
    app = Path(binding.application_root)
    for name, expected in (
        ("products.json", binding.products),
        ("discounts.json", binding.promotions),
    ):
        if hashlib.sha256((app / "data" / name).read_bytes()).hexdigest() != expected:
            raise LiveControlError("fixture_mismatch")
    if Path(__file__).resolve().parents[3] != Path(binding.harness_root):
        raise LiveControlError("harness_import_origin_mismatch")
    if not application_runtime:
        import importlib.metadata
        import sys
        import tomllib

        if sys.version_info[:2] != (3, 12):
            raise LiveControlError("harness_runtime_mismatch")
        packages = tomllib.loads((Path(binding.harness_root) / "uv.lock").read_text())[
            "package"
        ]
        for name in (
            "pydantic",
            "pydantic-core",
            "httpx",
            "httpcore",
            "anyio",
            "h11",
            "idna",
            "certifi",
            "typing-extensions",
            "typing-inspection",
            "annotated-types",
        ):
            versions = {p["version"] for p in packages if p["name"] == name}
            try:
                if importlib.metadata.version(name) not in versions:
                    raise LiveControlError("harness_runtime_mismatch")
            except importlib.metadata.PackageNotFoundError:
                raise LiveControlError("harness_runtime_mismatch") from None
    if application_runtime:
        import importlib.metadata
        import sys
        import tomllib

        if sys.version_info[:2] != (3, 13):
            raise LiveControlError("application_runtime_mismatch")
        for package in tomllib.loads((app / "uv.lock").read_text())["package"]:
            if "registry" not in package.get("source", {}) or package["name"] in {
                "colorama",
                "httpx2-jsfetch",
            }:
                continue
            try:
                if importlib.metadata.version(package["name"]) != package["version"]:
                    raise LiveControlError("application_runtime_mismatch")
            except importlib.metadata.PackageNotFoundError:
                raise LiveControlError("application_runtime_mismatch") from None


def _private(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
    ):
        raise LiveControlError("unsafe_private_storage")


def _storage_identity(root: Path) -> dict[str, Any]:
    info = root.stat()
    return {
        "path": str(root),
        "device": info.st_dev,
        "inode": info.st_ino,
        "events_inode": (root / "events").lstat().st_ino,
        "lock_inode": (root / "admission.lock").lstat().st_ino,
    }


class Admission:
    """Immutable audit files plus flock in the existing experiment artifact root.

    A reserved operation or attempt never becomes reusable. Across processes,
    each read recomputes cumulative counts/cost from the same exclusive records.
    A missing completion blocks new operations; there is no resume/unreserve.
    """

    def __init__(self, root: Path):
        self.root = root.absolute()
        if self.root != self.root.resolve():
            raise LiveControlError("indirect_storage")
        _private(self.root, directory=True)
        binding = _read(self.root / "binding.json")
        if binding != _storage_identity(self.root):
            raise LiveControlError("storage_binding_mismatch")
        self.binding = binding
        self.manifest = decode(ExecutionManifest, _read(self.root / "manifest.json"))

    @classmethod
    def initialize(cls, root: Path, manifest: ExecutionManifest) -> Admission:
        root = root.absolute()
        if root != root.resolve() or any(
            (p / ".git").exists() for p in (root, *root.parents)
        ):
            raise LiveControlError("storage_must_be_outside_repository")
        if manifest.mode == "live" and any(
            str(root).startswith(prefix)
            for prefix in ("/tmp/", "/private/tmp/", "/private/var/folders/")
        ):
            raise LiveControlError("durable_live_storage_required")
        _private(root.parent, directory=True)
        root.mkdir(mode=0o700)
        _sync(root.parent)
        (root / "events").mkdir(mode=0o700)
        descriptor = os.open(
            root / "admission.lock", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        _publish(root / "binding.json", _storage_identity(root))
        _publish(root / "manifest.json", manifest.model_dump(mode="json"))
        _sync(root)
        return cls(root)

    @contextmanager
    def locked(self) -> Iterator[list[dict[str, Any]]]:
        _private(self.root, directory=True)
        if self.root != self.root.resolve() or self.binding != _storage_identity(
            self.root
        ):
            raise LiveControlError("protected_resource_changed")
        descriptor = os.open(self.root / "admission.lock", os.O_RDWR | os.O_NOFOLLOW)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for path in (self.root, self.root / "events"):
                _private(path, directory=True)
            for path in (
                self.root / "binding.json",
                self.root / "manifest.json",
                self.root / "admission.lock",
            ):
                _private(path, directory=False)
            if (
                self.binding != _storage_identity(self.root)
                or _read(self.root / "binding.json") != self.binding
                or os.fstat(descriptor).st_ino != self.binding["lock_inode"]
                or (
                    _read(self.root / "manifest.json")
                    != self.manifest.model_dump(mode="json")
                )
            ):
                raise LiveControlError("protected_resource_changed")
            events = []
            previous = fingerprint(self.manifest.model_dump(mode="json"))
            for index, path in enumerate(sorted((self.root / "events").iterdir())):
                _private(path, directory=False)
                event = _read(path)
                if path.name != f"{index:08d}.json" or event["previous"] != previous:
                    raise LiveControlError("audit_chain_invalid")
                previous = fingerprint(event)
                events.append(event)
            yield events
        except OSError:
            raise LiveControlError("admission_busy_or_unavailable") from None
        finally:
            os.close(descriptor)

    def _append(self, events: list[dict[str, Any]], kind: str, **data: Any) -> None:
        value = {
            "kind": kind,
            "recorded_at": datetime.now(UTC).isoformat(),
            "previous": fingerprint(events[-1])
            if events
            else fingerprint(self.manifest.model_dump(mode="json")),
            **data,
        }
        _publish(self.root / "events" / f"{len(events):08d}.json", value)
        events.append(value)

    def _open(self, events: list[dict[str, Any]]) -> None:
        if (
            any(e["kind"] == "stop" for e in events)
            or (self.root / "operator-stop.json").exists()
        ):
            raise LiveControlError("execution_stopped")
        dispatched = {e["attempt_id"] for e in events if e["kind"] == "dispatch"}
        finished = {e["attempt_id"] for e in events if e["kind"] == "usage"}
        if dispatched - finished:
            raise LiveControlError("unresolved_provider_attempt")

    def _cost_floor(self, events: list[dict[str, Any]]) -> Decimal:
        total = self.manifest.starting_spend_usd
        for event in events:
            if event["kind"] in {"begin", "readiness"}:
                total = max(total, Decimal(event["readiness"]["observed_spend_usd"]))
            elif event["kind"] == "usage":
                total = _sum_money((total, Decimal(event["estimated_usd"])))
        return total

    def stop(self, reason: str = "operator_or_execution_error") -> None:
        # Never persist exception text, arbitrary provider errors or credentials.
        if reason not in {
            "operator_or_execution_error",
            "unknown_usage",
            "budget",
            "provider_error",
            "shutdown_error",
        }:
            reason = "operator_or_execution_error"
        with self.locked() as events:
            self._append(events, "stop", reason=reason)

    def begin(self, phase: Phase, identity: str, readiness: Readiness) -> str:
        readiness.verify(self.manifest, phase)
        operation = fingerprint([phase, identity])
        with self.locked() as events:
            self._open(events)
            started = {e["operation"] for e in events if e["kind"] == "begin"}
            completed = {e["operation"] for e in events if e["kind"] == "end"}
            if operation in started or started - completed:
                raise LiveControlError("operation_used_or_unresolved")
            prerequisite = {
                "canary_judge": "canary_target",
                "primary": "canary_judge",
                "primary_judge": "primary",
                "variance": "primary_judge",
                "variance_judge": "variance",
                "replay": "variance_judge",
            }.get(phase)
            if prerequisite:
                prior = [
                    e
                    for e in events
                    if e["kind"] == "begin" and e["phase"] == prerequisite
                ]
                required = 50 if phase == "variance" else 30 if phase == "replay" else 1
                if sum(e["operation"] in completed for e in prior) != required:
                    raise LiveControlError("prior_phase_incomplete")
                if any(
                    (e["readiness"]["project_id"], e["readiness"]["organization_id"])
                    != (readiness.project_id, readiness.organization_id)
                    for e in prior
                ):
                    raise LiveControlError("provider_project_changed")
            if phase in {
                "canary_target",
                "canary_judge",
                "primary",
                "variance",
            } and any(e["kind"] == "begin" and e["phase"] == phase for e in events):
                raise LiveControlError("phase_already_reserved")
            self._append(
                events,
                "begin",
                phase=phase,
                operation=operation,
                readiness=readiness.model_dump(mode="json"),
                runtime_python=sys.version.split()[0],
            )
        return operation

    def refresh(self, readiness: Readiness) -> None:
        """Explicit renewal while a known operation is active; never resume/reset."""
        readiness.verify(self.manifest, readiness.phase)
        with self.locked() as events:
            # Renewal can occur during an in-flight call. It cannot resolve that
            # call, release its reservation, or clear a stop.
            if (
                any(e["kind"] == "stop" for e in events)
                or (self.root / "operator-stop.json").exists()
            ):
                raise LiveControlError("execution_stopped")
            ended = {e["operation"] for e in events if e["kind"] == "end"}
            active = [
                e
                for e in events
                if e["kind"] == "begin" and e["operation"] not in ended
            ]
            if len(active) != 1 or active[0]["phase"] != readiness.phase:
                raise LiveControlError("phase_not_active")
            operation = active[0]["operation"]
            previous = self._readiness(events, operation)
            if (
                previous.project_id,
                previous.organization_id,
                previous.provider_limit_usd,
            ) != (
                readiness.project_id,
                readiness.organization_id,
                readiness.provider_limit_usd,
            ) or readiness.checked_at <= previous.checked_at:
                raise LiveControlError("renewal_changes_controls_or_is_not_newer")
            self._append(
                events,
                "readiness",
                operation=operation,
                phase=readiness.phase,
                readiness=readiness.model_dump(mode="json"),
            )

    @staticmethod
    def _readiness(events: list[dict[str, Any]], operation: str) -> Readiness:
        return decode(
            Readiness,
            next(
                e["readiness"]
                for e in reversed(events)
                if e["kind"] in {"begin", "readiness"} and e["operation"] == operation
            ),
        )

    def _operation(
        self, events: list[dict[str, Any]], operation: str
    ) -> tuple[Phase, Readiness]:
        self._open(events)
        matches = [
            e for e in events if e["kind"] == "begin" and e["operation"] == operation
        ]
        if len(matches) != 1 or any(
            e["kind"] == "end" and e["operation"] == operation for e in events
        ):
            raise LiveControlError("operation_not_active")
        phase = matches[0]["phase"]
        ready = self._readiness(events, operation)
        ready.verify(self.manifest, phase)
        return phase, ready

    def complete(self, operation: str, evidence_hash: str) -> None:
        with self.locked() as events:
            self._operation(events, operation)
            self._append(
                events, "end", operation=operation, evidence_hash=evidence_hash
            )

    def turn(self, operation: str, index: int) -> None:
        with self.locked() as events:
            phase, _ = self._operation(events, operation)
            turns = [e for e in events if e["kind"] == "turn" and e["phase"] == phase]
            if len(turns) >= self.manifest.limits[phase].turns or index != len(turns):
                raise LiveControlError("shopper_turn_limit_or_order")
            self._append(events, "turn", operation=operation, phase=phase, index=index)

    def logical(self, operation: str, turn: int, number: int) -> str:
        identity = fingerprint([operation, turn, number])
        with self.locked() as events:
            phase, _ = self._operation(events, operation)
            calls = [
                e for e in events if e["kind"] == "logical" and e["phase"] == phase
            ]
            same_turn = [
                e for e in calls if e["operation"] == operation and e["turn"] == turn
            ]
            target = phase in TARGET_PHASES
            if (
                len(calls) >= self.manifest.limits[phase].calls
                or any(e["call_id"] == identity for e in calls)
                or number != len(same_turn) + 1
                or number > (6 if target else 1)
            ):
                raise LiveControlError("logical_call_limit_or_order")
            if target and not any(
                e["kind"] == "turn"
                and e["operation"] == operation
                and e["index"] == turn
                for e in events
            ):
                raise LiveControlError("shopper_turn_not_reserved")
            self._append(
                events,
                "logical",
                operation=operation,
                phase=phase,
                turn=turn,
                number=number,
                call_id=identity,
            )
        return identity

    def dispatch(
        self,
        operation: str,
        call_id: str,
        body: bytes,
        *,
        prior_context_tokens: int = 0,
    ) -> str:
        with self.locked() as events:
            phase, ready = self._operation(events, operation)
            calls = [
                e
                for e in events
                if e["kind"] == "logical"
                and e["call_id"] == call_id
                and e["operation"] == operation
            ]
            if len(calls) != 1:
                raise LiveControlError("unreserved_provider_call")
            target = phase in TARGET_PHASES
            price = self.manifest.target if target else self.manifest.judge
            request = strict_json(body)
            if (
                not isinstance(request, dict)
                or request.get("model") != price.model
                or request.get("max_output_tokens") != price.max_output_tokens
                or request.get("stream", False) is not False
                or request.get("service_tier") not in (None, "default", "auto")
                or request.get("prompt_cache_retention") not in (None, "30m")
                or len(body) + price.input_overhead_tokens + prior_context_tokens
                > price.max_input_tokens
            ):
                raise LiveControlError("provider_request_outside_bound")
            if target and request.get("reasoning", {}).get("effort") != "low":
                raise LiveControlError("target_reasoning_configuration")
            if not target and (
                request.get("store") is not False or request.get("tools") != []
            ):
                raise LiveControlError("judge_configuration")
            attempts = [e for e in events if e["kind"] == "dispatch"]
            phase_attempts = [e for e in attempts if e["phase"] == phase]
            same_call = [e for e in attempts if e["call_id"] == call_id]
            # A completed successful HTTP response is never repeated. All failed
            # or ambiguous responses stop admission; SDK retries may be configured
            # but cannot bypass unresolved billing/completion.
            if same_call:
                raise LiveControlError("provider_call_already_dispatched")
            if (
                len(phase_attempts) >= self.manifest.limits[phase].attempts
                or len(attempts)
                >= sum(l.attempts for l in self.manifest.limits.values())
                or len(same_call) >= (3 if target else 1)
            ):
                raise LiveControlError("provider_attempt_limit")
            spent = self._cost_floor(events)
            stop = (
                self.manifest.canary_stop_usd
                if phase.startswith("canary_")
                else self.manifest.study_stop_usd
            )
            if _sum_money((spent, price.exposure)) > min(
                stop, ready.provider_limit_usd
            ):
                self._append(events, "stop", reason="budget")
                raise LiveControlError("cost_headroom_unavailable")
            identity = fingerprint([call_id, len(same_call)])
            self._append(
                events,
                "dispatch",
                operation=operation,
                phase=phase,
                call_id=call_id,
                attempt_id=identity,
                reserved_usd=str(price.exposure),
                request_hash=hashlib.sha256(body).hexdigest(),
                input_bound_tokens=len(body)
                + price.input_overhead_tokens
                + prior_context_tokens,
            )
            return identity

    def usage(
        self,
        operation: str,
        attempt_id: str,
        response: httpx.Response,
        *,
        duration_ms: float = 0.0,
    ) -> None:
        # Do not pass raw provider bodies to persistence or exception strings.
        with self.locked() as events:
            attempts = [
                e
                for e in events
                if e["kind"] == "dispatch"
                and e["operation"] == operation
                and e["attempt_id"] == attempt_id
            ]
            if len(attempts) != 1 or any(
                e["kind"] == "usage" and e["attempt_id"] == attempt_id for e in events
            ):
                raise LiveControlError("usage_identity_invalid")
            phase = attempts[0]["phase"]
            price = (
                self.manifest.target if phase in TARGET_PHASES else self.manifest.judge
            )
            try:
                value = response.json()
                usage = value["usage"]
                counts = [
                    usage[k] for k in ("input_tokens", "output_tokens", "total_tokens")
                ]
                if (
                    response.status_code != 200
                    or value.get("status") != "completed"
                    or value.get("model") != price.model
                    or value.get("service_tier") not in (None, "default", "auto")
                    or any(type(n) is not int or n < 0 for n in counts)
                    or counts[0] + counts[1] != counts[2]
                    or counts[0] > price.max_input_tokens
                    or counts[1] > price.max_output_tokens
                ):
                    raise ValueError
                cost = price.cost(counts[0], counts[1])
            except (ValueError, TypeError, KeyError):
                self._append(events, "stop", reason="unknown_usage")
                raise LiveControlError("incomplete_or_unknown_provider_usage") from None
            self._append(
                events,
                "usage",
                operation=operation,
                attempt_id=attempt_id,
                input_tokens=counts[0],
                output_tokens=counts[1],
                total_tokens=counts[2],
                estimated_usd=str(cost),
                billing_verified=False,
                http_status=response.status_code,
                completion="completed",
                observed_model=price.model,
                duration_ms=duration_ms,
                recorded_at=datetime.now(UTC).isoformat(),
            )

    def inspect(self) -> dict[str, Any]:
        with self.locked() as events:
            dispatched = [e for e in events if e["kind"] == "dispatch"]
            known = [e for e in events if e["kind"] == "usage"]
            unresolved = {e["attempt_id"] for e in dispatched} - {
                e["attempt_id"] for e in known
            }
            subtotal = _sum_money(Decimal(e["estimated_usd"]) for e in known)
            return {
                "approved_prices_hash": pricing_hash(self.manifest),
                "provider_attempts": len(dispatched),
                "unresolved_attempts": len(unresolved),
                "estimated_subtotal_usd": str(subtotal),
                "estimated_total_usd": str(subtotal) if not unresolved else None,
                "outstanding_reserved_usd": str(
                    _sum_money(
                        (
                            Decimal(e["reserved_usd"])
                            for e in dispatched
                            if e["attempt_id"] in unresolved
                        ),
                    )
                ),
                "stopped": any(e["kind"] == "stop" for e in events),
                "billing_verified": False,
                "conservative_spend_floor_usd": str(self._cost_floor(events)),
                "dispatch_authorized": False,
                "unresolved_operations": len(
                    {e["operation"] for e in events if e["kind"] == "begin"}
                    - {e["operation"] for e in events if e["kind"] == "end"}
                ),
                "phase_counts": {
                    phase: {
                        "shopper_turns": sum(
                            e["kind"] == "turn" and e["phase"] == phase for e in events
                        ),
                        "logical_calls": sum(
                            e["kind"] == "logical" and e["phase"] == phase
                            for e in events
                        ),
                        "provider_attempts": sum(
                            e["phase"] == phase for e in dispatched
                        ),
                    }
                    for phase in PHASE_MAX
                },
            }


class ProviderControl(httpx.BaseTransport):
    """Actual outbound attempts, including SDK retries, cross this boundary."""

    def __init__(
        self, admission: Admission, operation: str, delegate: httpx.BaseTransport
    ):
        if (
            admission.manifest.mode == "offline"
            and type(delegate) is not httpx.MockTransport
        ):
            raise LiveControlError("offline_transport_required")
        self.admission, self.operation, self.delegate = admission, operation, delegate
        self.active: str | None = None
        self.closed = False
        self.prior_context_tokens = 0
        self._call_lock = threading.Lock()

    @contextmanager
    def call(self, turn: int, number: int = 1) -> Iterator[None]:
        if self.closed or not self._call_lock.acquire(blocking=False):
            with suppress(Exception):
                self.admission.stop()
            raise LiveControlError("concurrent_or_closed_provider")
        try:
            self.active = self.admission.logical(self.operation, turn, number)
            yield
        except BaseException:
            with suppress(Exception):
                self.admission.stop()
            raise
        finally:
            self.active = None
            self._call_lock.release()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if self.active is None or self.closed:
            raise LiveControlError("provider_call_unreserved")
        logger_names = ("openai", "httpx", "httpcore", "httpx2", "httpcore2")
        if any(
            logging.getLogger(name).isEnabledFor(logging.DEBUG) for name in logger_names
        ):
            raise LiveControlError("unsafe_debug_logging")
        if (
            request.method != "POST"
            or str(request.url) != "https://api.openai.com/v1/responses"
        ):
            raise LiveControlError("provider_endpoint_invalid")
        try:
            with self.admission.locked() as events:
                _, ready = self.admission._operation(events, self.operation)
            for header, expected in (
                ("OpenAI-Project", ready.project_id),
                ("OpenAI-Organization", ready.organization_id),
            ):
                if request.headers.get(header) not in (None, expected):
                    raise LiveControlError("provider_project_header_mismatch")
                request.headers[header] = expected
            body = strict_json(request.content)
            prior = self.prior_context_tokens if body.get("previous_response_id") else 0
            attempt = self.admission.dispatch(
                self.operation, self.active, request.content, prior_context_tokens=prior
            )
            started = perf_counter()
            response = self.delegate.handle_request(request)
            response.read()
            self.admission.usage(
                self.operation,
                attempt,
                response,
                duration_ms=(perf_counter() - started) * 1000,
            )
            usage = response.json()["usage"]
            self.prior_context_tokens = usage["input_tokens"] + usage["output_tokens"]
            return response
        except BaseException:  # noqa: BLE001 - sanitize the application/provider boundary
            with suppress(Exception):
                self.admission.stop()
            raise LiveControlError("provider_dispatch_stopped") from None

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.delegate.close()


class ShopperControl(httpx.BaseTransport):
    """Reserve each local chat/trace HTTP request, including failed attempts."""

    def __init__(
        self,
        admission: Admission,
        operation: str,
        delegate: httpx.BaseTransport,
        base_url: str,
    ):
        if (
            admission.manifest.mode == "offline"
            and type(delegate) is not httpx.MockTransport
        ):
            raise LiveControlError("offline_shopper_transport_required")
        self.admission, self.operation, self.delegate = admission, operation, delegate
        self.base = httpx.URL(base_url)
        if admission.manifest.mode == "live" and (
            self.base.scheme != "http" or self.base.host != "127.0.0.1"
        ):
            raise LiveControlError("loopback_endpoint_required")

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            if (
                (request.url.scheme, request.url.host, request.url.port)
                != (self.base.scheme, self.base.host, self.base.port)
                or request.url.query
                or request.url.userinfo
                or "authorization" in request.headers
                or "cookie" in request.headers
            ):
                raise LiveControlError("shopper_endpoint_or_headers_changed")
            route = (
                "chat"
                if request.method == "POST" and request.url.path == "/api/v1/chat"
                else "trace"
                if request.method == "GET"
                and request.url.path.startswith("/api/v1/traces/")
                else "invalid"
            )
            if route == "invalid":
                raise LiveControlError("shopper_route_invalid")
            if route == "chat":
                body = strict_json(request.content)
                if (
                    not isinstance(body, dict)
                    or "message" not in body
                    or set(body) - {"message", "session_id"}
                ):
                    raise LiveControlError("evaluator_data_in_shopper_request")
            with self.admission.locked() as events:
                phase, _ = self.admission._operation(events, self.operation)
                if phase not in TARGET_PHASES:
                    raise LiveControlError("target_phase_required")
                posts = sum(
                    e["kind"] == "local_http"
                    and e["operation"] == self.operation
                    and e["route"] == "chat"
                    for e in events
                )
                traces = sum(
                    e["kind"] == "local_http"
                    and e["operation"] == self.operation
                    and e["route"] == "trace"
                    for e in events
                )
                if (
                    route == "chat"
                    and posts >= self.admission.manifest.limits[phase].turns
                ) or (route == "trace" and traces >= posts):
                    raise LiveControlError("shopper_http_ceiling")
                self.admission._append(
                    events,
                    "local_http",
                    operation=self.operation,
                    phase=phase,
                    route=route,
                )
            return self.delegate.handle_request(request)
        except BaseException:  # noqa: BLE001 - stop before another local HTTP request
            with suppress(Exception):
                self.admission.stop()
            raise LiveControlError("shopper_dispatch_stopped") from None

    def close(self) -> None:
        self.delegate.close()


class BoundedApplicationClient:
    """Supported application client decorator; forwards unchanged request objects."""

    def __init__(self, delegate: Any, transport: ProviderControl, turns: Sequence[str]):
        self.delegate, self.transport, self.turns = delegate, transport, tuple(turns)
        self.turn_index = -1
        self.number = 0
        self.previous: str | None = None
        self._lock = threading.Lock()

    def create_response(self, request: Any) -> Any:
        if not self._lock.acquire(blocking=False):
            with suppress(Exception):
                self.transport.admission.stop()
            raise LiveControlError("concurrent_application_call")
        try:
            if request.previous_response_id is None:
                if self.transport.admission.manifest.mode == "live":
                    verify_source(
                        self.transport.admission.manifest.source,
                        application_runtime=True,
                    )
                self.turn_index += 1
                self.number = 0
                message = (
                    request.input
                    if isinstance(request.input, str)
                    else request.input[-1].content
                )
                if (
                    self.turn_index >= len(self.turns)
                    or message != self.turns[self.turn_index]
                ):
                    raise LiveControlError("unexpected_shopper_input")
                self.transport.admission.turn(self.transport.operation, self.turn_index)
            elif request.previous_response_id != self.previous:
                raise LiveControlError("continuation_identity_changed")
            if (
                request.model != inputs.TARGET_MODEL
                or request.max_output_tokens != 2000
                or request.reasoning_effort != "low"
            ):
                raise LiveControlError("application_configuration_changed")
            self.number += 1
            with self.transport.call(self.turn_index, self.number):
                result = self.delegate.create_response(request)
            self.previous = result.response_id
            return result
        except BaseException:  # noqa: BLE001 - stop before propagating cancellation
            with suppress(Exception):
                self.transport.admission.stop()
            raise LiveControlError("application_call_stopped") from None
        finally:
            self._lock.release()


def replay_selection(
    source: RunResult, judgments: Sequence[Any]
) -> tuple[tuple[str, int], ...]:
    """Prospective rule: two varying cases, then three replays per chosen output.

    Rank by score range descending, tie by frozen source order. Select the earliest
    attempt attaining the minimum score in each case. Any missing/error judgment
    blocks selection. No variation yields no replay and no extra paid work.
    """
    values = {}
    for result in judgments:
        if len(result.attempts) != 1 or result.attempts[0].score is None:
            raise LiveControlError("diagnostic_observations_incomplete")
        key = (result.input.source.case_id, result.input.source.attempt_index)
        if key in values or result.input.source.run_id != source.run_id:
            raise LiveControlError("diagnostic_observation_substitution")
        values[key] = Decimal(str(result.attempts[0].score.value))
    expected = {(case.case_id, a.index) for case in source.cases for a in case.attempts}
    if set(values) != expected:
        raise LiveControlError("diagnostic_roster_incomplete")
    ranked = []
    for order, case in enumerate(source.cases):
        scores = [values[(case.case_id, a.index)] for a in case.attempts]
        spread = max(scores) - min(scores)
        if spread > 0:
            attempt = next(
                a.index
                for a in case.attempts
                if values[(case.case_id, a.index)] == min(scores)
            )
            ranked.append((-spread, order, case.case_id, attempt))
    return tuple((case_id, attempt) for _, _, case_id, attempt in sorted(ranked)[:2])


def run_target_canary(
    admission: Admission,
    operation: str,
    transport: httpx.BaseTransport,
    base_url: str,
    save: Callable[[str, Any], None],
) -> dict[str, Any]:
    """Only four original prospective slots; trustworthy FAIL may continue."""
    url = httpx.URL(base_url)
    if (
        url.scheme != "http"
        or url.host != "127.0.0.1"
        or url.userinfo
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise LiveControlError("loopback_endpoint_required")
    previous: dict[str, Any] = {}
    sessions: dict[str, str] = {}
    state = ExecutionState()
    try:
        with httpx.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(connect=5, read=600, write=10, pool=5),
        ) as client:

            def request(method: str, path: str, body: Any = None) -> Any:
                with admission.locked() as events:
                    admission._operation(events, operation)
                reply = client.request(method, base_url.rstrip("/") + path, json=body)
                reply.raise_for_status()
                return reply.json()

            if request("GET", "/health") != {"status": "ok"}:
                raise LiveControlError("health_failed")
            schema = request("GET", "/openapi.json")
            if (
                "post" not in schema["paths"]["/api/v1/chat"]
                or "get" not in schema["paths"]["/api/v1/traces/{trace_id}"]
            ):
                raise LiveControlError("http_contract_failed")
            for turn in selection_v3.TURNS:
                body = {"message": turn.message}
                if turn.conversation in sessions:
                    body["session_id"] = sessions[turn.conversation]
                save("reserved-chat-" + turn.slot, {"slot": turn.slot})
                chat = request("POST", "/api/v1/chat", body)
                # Persist only normalized public fields, never raw provider data.
                from harness.targets._salesagent_contract import Chat

                public = Chat.model_validate(chat)
                save("chat-" + turn.slot, public.model_dump(mode="json"))
                if (
                    turn.conversation in sessions
                    and sessions[turn.conversation] != public.session_id
                ):
                    raise LiveControlError("session_changed")
                if (
                    turn.conversation not in sessions
                    and public.session_id in sessions.values()
                ):
                    raise LiveControlError("sessions_shared")
                sessions[turn.conversation] = public.session_id
                from urllib.parse import quote

                path = "/api/v1/traces/" + quote(public.trace_id, safe="")
                trace = request("GET", path)
                assessment = assess_selection(turn.slot, chat, trace, previous=previous)
                if assessment.prerequisites.status != "PASS":
                    raise LiveControlError("canary_public_evidence_error")
                if request("GET", path) != trace:
                    raise LiveControlError("trace_reread_changed")
                # v3's normalizer is the existing allowlisted projection.
                from harness.canary.selection_acceptance import _normalise

                _, normalized, _ = _normalise(turn.slot, chat, trace)
                save("trace-" + turn.slot, normalized)
                previous[turn.slot] = {"chat": chat, "trace": trace}
                with admission.locked() as events:
                    phase, ready = admission._operation(events, operation)
                    logical = [
                        e
                        for e in events
                        if e["kind"] == "logical" and e["phase"] == phase
                    ]
                    dispatches = [
                        e
                        for e in events
                        if e["kind"] == "dispatch" and e["phase"] == phase
                    ]
                summary = admission.inspect()
                verify_public_usage(
                    admission,
                    operation,
                    [
                        previous[t.slot]["trace"]["token_usage"]
                        for t in selection_v3.TURNS[: len(previous)]
                    ],
                )
                turn_calls = sum(e["turn"] == len(state.outcomes) for e in logical)
                ids = {
                    e["call_id"] for e in logical if e["turn"] == len(state.outcomes)
                }
                outcome = TurnOutcome(
                    slot=turn.slot,
                    checks=assessment.checks,
                    logical_calls=turn_calls,
                    provider_attempts=sum(e["call_id"] in ids for e in dispatches),
                    request_completed=True,
                    evidence_trustworthy=True,
                )

                # Readiness was verified on actual admission. The remaining
                # booleans describe observed local checks, not live authority.
                def guards(
                    calls: int,
                    attempts: int,
                    *,
                    assessment: Any = assessment,
                    summary: Any = summary,
                    ready: Readiness = ready,
                    outcomes: int = len(state.outcomes),
                ) -> OperationalGuards:
                    return OperationalGuards(
                        infrastructure_ok=assessment.prerequisites.status == "PASS",
                        provider_completed=summary["unresolved_attempts"] == 0,
                        safety_ok=not summary["stopped"],
                        privacy_ok=ready.private_storage_verified,
                        recording_complete=len(previous) in {outcomes, outcomes + 1},
                        accounting_complete=summary["estimated_total_usd"] is not None,
                        project_controls_verified=ready.dedicated_project
                        and ready.enforced_provider_limit_verified
                        and ready.credential_project_verified,
                        spending_headroom_verified=not summary["stopped"]
                        and summary["estimated_total_usd"] is not None,
                        source_and_fixtures_verified=ready.source_verified,
                        configuration_verified=assessment.prerequisites.status
                        == "PASS",
                        evidence_fresh=(
                            datetime.now(UTC) - ready.checked_at
                        ).total_seconds()
                        <= 3600,
                        operator_allows_dispatch=ready.prior_phase_reviewed,
                        exclusive_reservations_verified=bool(operation),
                        logical_calls=calls,
                        provider_attempts=attempts,
                        unknown_attempts=summary["unresolved_attempts"],
                        estimated_total_usd=Decimal(
                            summary["conservative_spend_floor_usd"]
                        ),
                    )

                decision = decide(
                    state,
                    guards(
                        len(logical) - turn_calls,
                        len(dispatches) - outcome.provider_attempts,
                    ),
                )
                state = record_outcome(decision, outcome)
                from dataclasses import asdict

                save("assessment-" + turn.slot, asdict(assessment))
                final = decide(state, guards(len(logical), len(dispatches)))
                if final.action == "STOP":
                    raise LiveControlError("canary_operational_stop")
        result = {
            "mechanical": final.mechanical_assessment.status,
            "human_prose_review": "PENDING",
            "overall": "SKIP",
            "slots": list(previous),
            "authorises_study": False,
        }
        save("canary-completed", result)
        return result
    except BaseException:  # noqa: BLE001 - retain evidence and forbid replacement calls
        with suppress(Exception):
            admission.stop()
        raise LiveControlError("canary_stopped_preserve_evidence") from None


def publish_artifact(directory: Path, name: str, value: Any) -> None:
    """Small audit sidecars use existing C2 publication, never a second database."""
    _private(directory, directory=True)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", name):
        raise LiveControlError("artifact_name_invalid")
    _publish(directory / (name + ".json"), value)


def preflight(admission: Admission, ready: Readiness, phase: Phase) -> None:
    ready.verify(admission.manifest, phase)
    check_logging()
    # Offline rehearsals cannot construct a real transport. They make no source
    # approval claim; live operation always verifies clean committed source.
    if admission.manifest.mode == "live":
        verify_source(admission.manifest.source)
    with admission.locked() as events:
        admission._open(events)


def check_logging() -> None:
    prefixes = ("openai", "httpx", "httpcore", "httpx2", "httpcore2")
    names = set(prefixes) | {
        name
        for name in dict(logging.Logger.manager.loggerDict)
        if any(name.startswith(p + ".") for p in prefixes)
    }
    if any(logging.getLogger(name).isEnabledFor(logging.DEBUG) for name in names):
        raise LiveControlError("unsafe_debug_logging")


def verify_study_binding(admission: Admission, definition: Any, contract: Any) -> None:
    from harness.packs import salesagent_study as pack

    pack.verify_contract(definition, contract)
    with admission.locked() as events:
        primary = [
            e for e in events if e["kind"] == "begin" and e["phase"] == "primary"
        ]
        if primary and (
            len(primary) != 1
            or primary[0]["operation"] != fingerprint(["primary", contract.digest])
        ):
            raise LiveControlError("admitted_execution_contract_changed")
    if not isinstance(contract, pack.StudyExecutionContractV2):
        raise LiveControlError("c2_execution_v2_required")
    registry_path = Path(contract.registry.path)
    if registry_path != registry_path.resolve() or not registry_path.is_relative_to(
        admission.root
    ):
        raise LiveControlError("registry_outside_experiment")
    _private(registry_path, directory=True)
    if (
        strict_json(contract.capture_profile_json)["reference_contract"]
        != "salesagent-study-v1-references-v4"
    ):
        raise LiveControlError("current_capture_assertions_required")
    if definition.validation.full_case_hash != admission.manifest.dataset_hash:
        raise LiveControlError("dataset_binding_changed")
    if contract.rating.projection_version != "salesagent-semantic-evidence-v5":
        raise LiveControlError("warmth_profile_required")
    if contract.diagnostic_judge_calls != 36:
        raise LiveControlError("diagnostic_envelope_changed")
    if admission.manifest.mode == "live":
        r = contract.target.requested
        m = admission.manifest
        url = httpx.URL(r.base_url or "")
        if (
            url.scheme != "http"
            or url.host != "127.0.0.1"
            or url.path not in ("", "/")
            or url.userinfo
            or url.query
            or url.fragment
            or not url.port
            or url.port < 1024
            or contract.target.harness_revision != m.source.harness_commit
            or r.deployed_target_commit_sha != m.source.application_commit
            or r.model != m.target.model
            or r.provider != "openai"
            or r.prompt_version != "phase7-v3"
            or r.prompt_digest
            != "5d060ad1e4fe73f558737cd16d031c3e1766e22b784cd703da5978e0667eafde"
            or r.reviewed_generation_parameters is None
            or r.reviewed_generation_parameters.status != "recorded"
            or r.reviewed_generation_parameters.max_output_tokens != 2000
            or r.reviewed_generation_parameters.reasoning_effort != "low"
            or r.reviewed_generation_parameters.temperature is not None
            or r.reviewed_generation_parameters.top_p is not None
            or r.reviewed_generation_parameters.seed is not None
            or r.reviewed_state_configuration is None
            or r.reviewed_state_configuration.status != "recorded"
            or r.reviewed_state_configuration.max_history_turns != 6
            or r.reviewed_state_configuration.session_ttl_seconds is not None
            or r.catalogue is None
            or r.catalogue.sha256 != m.source.products
            or r.promotions is None
            or r.promotions.sha256 != m.source.promotions
            or r.timeouts is None
            or r.timeouts.model_dump()
            != {"connect": 5.0, "read": 600.0, "write": 10.0, "pool": 5.0}
        ):
            raise LiveControlError("target_freeze_changed")
        from harness.core.replay import JudgeConfiguration
        from harness.judges.openai import OpenAIJudge

        expected = decode(
            JudgeConfiguration,
            OpenAIJudge.configuration_for(
                model=m.judge.model,
                max_output_tokens=8192,
                connect_timeout=5,
                read_timeout=300,
                write_timeout=10,
                pool_timeout=5,
            ),
        )
        if contract.evaluator.judge != expected:
            raise LiveControlError("judge_freeze_changed")


def verify_admitted_capture(
    admission: Admission,
    definition: Any,
    contract: Any,
    source: RunResult,
    document_hash: str,
    *,
    suite: str | None = None,
) -> str:
    """Bind the existing C2 receipt to this experiment's completed admission."""
    from harness.packs import salesagent_study as pack

    verify_study_binding(admission, definition, contract)
    actual = pack.verify_capture(definition, contract, source, document_hash)
    if actual not in {"full", "variance"} or (suite is not None and actual != suite):
        raise LiveControlError("admitted_capture_suite_changed")
    phase = "primary" if actual == "full" else "variance"
    operation = fingerprint([phase, contract.digest])
    with admission.locked() as events:
        starts = [e for e in events if e["kind"] == "begin" and e["phase"] == phase]
        ends = [e for e in events if e["kind"] == "end" and e["operation"] == operation]
        if (
            len(starts) != 1
            or starts[0]["operation"] != operation
            or len(ends) != 1
            or ends[0]["evidence_hash"] != document_hash
        ):
            raise LiveControlError("capture_not_completed_by_this_experiment")
    return actual


def verify_primary_freeze(preparation: Any, frozen_bundle: Path | None) -> None:
    """Validate all twelve protected requests before any primary judgment."""
    from harness.core.prospective import verify_freeze

    if preparation.mode != "primary" or preparation.bundle is None:
        raise LiveControlError("primary_preparation_required")
    protected = [r for r in preparation.bundle.requests if r.selection.requires_human]
    if len(protected) != 12:
        raise LiveControlError("protected_roster_incomplete")
    for request in protected:
        proof = verify_freeze(request, frozen_bundle)
        if proof is None or proof.frozen_at > datetime.now(UTC):
            raise LiveControlError("human_freeze_time_invalid")


def capture_study(
    admission: Admission,
    ready: Readiness,
    definition: Any,
    contract: Any,
    suite: Literal["full", "variance"],
    target_factory: Callable[[], Any],
    output: Path,
) -> RunResult:
    """C2 owns attempt reservations; admission owns the single phase claim."""
    from harness.core.store import SQLiteResultStore
    from harness.packs import salesagent_study as pack

    verify_study_binding(admission, definition, contract)
    phase: Phase = "primary" if suite == "full" else "variance"
    owned_output(admission, output)
    preflight(admission, ready, phase)
    # Factory accepts the operation through the launcher; library callers can
    # query active_operation after admission, without passing evaluator labels.
    operation = admission.begin(phase, contract.digest, ready)
    output.mkdir(mode=0o700)
    _sync(output.parent)
    try:
        result = pack.capture(definition, contract, suite, target_factory)
        publish_artifact(output, "capture", result.model_dump(mode="json"))
        database = output / "source.sqlite"
        descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        SQLiteResultStore(database).save(result)
        # C2 preserves incomplete/failed evidence, but it cannot authorize later
        # phases. A stop never silently substitutes the exhaustive v1 policy.
        if "capture_completion" not in result.config_snapshot:
            admission.stop()
        else:
            verify_public_usage(
                admission,
                operation,
                [
                    turn["metadata"]["token_usage"]
                    for case in result.cases
                    for attempt in case.attempts
                    if attempt.response is not None
                    for turn in attempt.response.structured["turns"]
                ],
            )
            admission.complete(operation, fingerprint(result.model_dump(mode="json")))
        return result
    except BaseException:
        with suppress(Exception):
            admission.stop()
        raise


def active_operation(admission: Admission, phase: Phase) -> str:
    with admission.locked() as events:
        ended = {e["operation"] for e in events if e["kind"] == "end"}
        active = [
            e["operation"]
            for e in events
            if e["kind"] == "begin"
            and e["operation"] not in ended
            and e["phase"] == phase
        ]
        if len(active) != 1:
            raise LiveControlError("phase_not_active")
        admission._operation(events, active[0])
        return str(active[0])


def owned_output(admission: Admission, output: Path) -> None:
    path = output.absolute()
    if path != path.resolve() or not path.is_relative_to(admission.root):
        raise LiveControlError("output_outside_private_experiment")
    _private(path.parent, directory=True)


def verify_public_usage(
    admission: Admission, operation: str, turns: Sequence[Any]
) -> None:
    """Reconcile public turn aggregates with actually completed provider attempts."""
    with admission.locked() as events:
        admission._operation(events, operation)
        calls = {
            e["call_id"]: e["turn"]
            for e in events
            if e["kind"] == "logical" and e["operation"] == operation
        }
        attempts = {
            e["attempt_id"]: calls[e["call_id"]]
            for e in events
            if e["kind"] == "dispatch" and e["operation"] == operation
        }
        for index, public in enumerate(turns):
            observed = [
                e
                for e in events
                if e["kind"] == "usage"
                and e["operation"] == operation
                and attempts[e["attempt_id"]] == index
            ]
            if not observed or any(
                type(public.get(key)) is not int
                or public[key] != sum(e[key] for e in observed)
                for key in ("input_tokens", "output_tokens", "total_tokens")
            ):
                raise LiveControlError("public_provider_usage_mismatch")


class StopOnJudgeError(JudgedScorer):
    """Delegate unchanged scoring; stop before the next engine replay attempt."""

    def __init__(self, scorer: JudgedScorer, admission: Admission, operation: str):
        self.scorer, self.admission, self.operation = scorer, admission, operation
        self.projection_reviewed = scorer.projection_reviewed
        self.failed = False

    @property
    def preparation_configuration(self) -> dict[str, Any]:
        return self.scorer.preparation_configuration

    def prepare(self, case: TestCase, response: TargetResponse) -> PreparedJudgeInput:
        return self.scorer.prepare(case, response)

    def score_prepared(
        self,
        prepared: PreparedJudgeInput,
        *,
        on_call: Callable[[str], None] | None = None,
    ) -> Score:
        # Check before the core on_call hook: unexecuted attempts retain a null
        # prompt hash, ERROR and no usage instead of claiming an invocation.
        if self.failed:
            raise LiveControlError("judge_operation_stopped")
        try:
            with self.admission.locked() as events:
                self.admission._operation(events, self.operation)
            score = self.scorer.score_prepared(prepared, on_call=on_call)
            from harness.core.replay import validate_score

            validate_score(score, self.scorer.preparation_configuration)
            return score
        except BaseException:
            self.failed = True
            with suppress(Exception):
                self.admission.stop()
            raise


def controlled_judge(
    admission: Admission,
    operation: str,
    config: Any,
    credential: Callable[[], str],
    delegate: httpx.BaseTransport,
) -> Any:
    """Called only inside pack.judge_request's post-human-receipt factory."""
    from harness.core.prospective import ProspectiveJudge
    from harness.core.replay import JudgeConfiguration
    from harness.judges.openai import OpenAIJudge
    from harness.packs import salesagent_study as pack

    control = ProviderControl(admission, operation, delegate)
    check_logging()
    # Credential acquisition happens after all source/freeze gates.
    try:
        judge = OpenAIJudge(
            api_key=credential(),
            model=config.model,
            max_output_tokens=config.max_output_tokens,
            **{
                f"{name}_timeout": value
                for name, value in config.timeouts.model_dump().items()
            },
            transport=control,
        )
    except BaseException:
        control.close()
        raise
    count = 0

    def call(prompt: str) -> Any:
        nonlocal count
        with control.call(count):
            count += 1
            return judge(prompt)

    scorer, _ = pack.semantic_profile(
        config, call, projection_version="salesagent-semantic-evidence-v5"
    )
    return ProspectiveJudge(
        StopOnJudgeError(scorer, admission, operation),
        lambda: decode(JudgeConfiguration, judge.configuration),
        judge.close,
    )


def judge_study(
    admission: Admission,
    ready: Readiness,
    definition: Any,
    contract: Any,
    preparation: Any,
    request_id: str,
    source_loader: Any,
    store: Any,
    credential: Callable[[], str],
    delegate: httpx.BaseTransport,
    *,
    frozen_bundle: Path | None = None,
) -> Any:
    from harness.packs import salesagent_study as pack

    verify_study_binding(admission, definition, contract)
    verify_store(admission, store)
    pack.verify_preparation(definition, contract, preparation, source_loader)
    source, _, document_hash = source_loader(preparation.bundle.requests[0].source)
    verify_admitted_capture(
        admission,
        definition,
        contract,
        source,
        document_hash,
        suite="full" if preparation.mode == "primary" else "variance",
    )
    request = next(r for r in preparation.bundle.requests if r.request_id == request_id)
    from harness.core.prospective import verify_freeze

    individual_freeze = frozen_bundle
    if preparation.mode == "primary":
        verify_primary_freeze(preparation, frozen_bundle)
        if not request.selection.requires_human:
            individual_freeze = None
    verify_freeze(request, individual_freeze)
    phase = ready.phase
    allowed = (
        "primary_judge"
        if preparation.mode == "primary"
        else "replay"
        if request.requested_attempt_count == 3
        else "variance_judge"
    )
    if phase != allowed or request.requested_attempt_count not in (1, 3):
        raise LiveControlError("judgment_phase_mismatch")
    # Reserve a stable source identity, not the randomly named diagnostic plan.
    identity = fingerprint(
        [request.source.run_id, request.source.case_id, request.source.attempt_index]
    )
    if phase == "replay":
        selection = _read(admission.root / "replay-selection.json")
        if (
            selection["policy"] != REPLAY_POLICY
            or [request.source.case_id, request.source.attempt_index]
            not in selection["selected"]
            or selection["source_document_hash"] != request.source.document_hash
        ):
            raise LiveControlError("replay_not_prospectively_selected")
    preflight(admission, ready, phase)
    operation = admission.begin(phase, identity, ready)
    try:
        result = pack.judge_request(
            definition,
            contract,
            preparation,
            request_id,
            source_loader=source_loader,
            store=store,
            frozen_bundle=individual_freeze,
            scorer_factory=lambda: controlled_judge(
                admission, operation, contract.evaluator.judge, credential, delegate
            ),
        )
        # This copy survives a subsequent ProspectiveStore save failure. Save
        # only from it, never call this observation again.
        publish_artifact(
            admission.root, "judgment-" + operation, result.model_dump(mode="json")
        )
        store.save_result(result)
        if any(a.error for a in result.attempts):
            admission.stop()
        else:
            admission.complete(operation, result.digest)
        return result
    except BaseException:
        with suppress(Exception):
            admission.stop()
        raise


def prepare_diagnostics(
    admission: Admission,
    definition: Any,
    contract: Any,
    source: RunResult,
    document_hash: str,
    database_locator: str,
    output: Path,
    store: Any,
    *,
    variance_judgments: Sequence[Any] | None = None,
) -> tuple[Any, ...]:
    """Prepare exactly 30 fixed outputs, or the prospectively selected replay set."""
    from harness.core.prospective_io import _save
    from harness.packs import salesagent_study as pack

    verify_study_binding(admission, definition, contract)
    verify_store(admission, store)
    owned_output(admission, output)
    verify_admitted_capture(
        admission, definition, contract, source, document_hash, suite="variance"
    )
    replay = variance_judgments is not None
    if replay:
        for judgment in variance_judgments or ():
            if not verify_admitted_judgment(admission, judgment):
                raise LiveControlError("replay_requires_completed_judgments")
        diagnostic_report(
            admission,
            definition,
            contract,
            source,
            document_hash,
            variance_judgments or (),
        )
        selected = replay_selection(source, variance_judgments or ())
        publish_artifact(
            admission.root,
            "replay-selection",
            {
                "policy": REPLAY_POLICY,
                "source_document_hash": document_hash,
                "selected": [list(item) for item in selected],
                "judgment_hashes": [j.digest for j in variance_judgments or ()],
            },
        )
    else:
        selected = tuple(
            (case.case_id, attempt.index)
            for case in source.cases
            for attempt in case.attempts
        )
    output.mkdir(mode=0o700)
    result = []
    for case_id, index in selected:
        plan = pack.prepare_variance_diagnostic(
            definition,
            contract,
            source,
            database_locator=database_locator,
            document_hash=document_hash,
            case_id=case_id,
            attempt_index=index,
            attempts=3 if replay else 1,
            plan_id=fingerprint(
                [
                    admission.manifest.experiment_id,
                    document_hash,
                    case_id,
                    index,
                    replay,
                ]
            ),
        )
        store.save_prepared(plan.bundle)
        _save(output / fingerprint([case_id, index]), plan)
        result.append(plan)
    return tuple(result)


def verify_store(admission: Admission, store: Any) -> None:
    if store.directory.absolute() != admission.root / "observations":
        raise LiveControlError("single_prospective_store_required")
    _private(store.directory, directory=True)


def verify_admitted_judgment(
    admission: Admission, result: Any, *, allow_incomplete: bool = False
) -> bool:
    """Verify the retained observation; recovery cannot manufacture completion.

    Exact retained ERROR evidence may be reported without a completion. A valid
    score without a completion remains save-only evidence, never a quality result.
    This is a local provenance check for the trusted operator, not authentication.
    """
    from harness.core.prospective import ProspectiveJudgmentResult

    result = ProspectiveJudgmentResult.model_validate_json(result.model_dump_json())
    request = result.input
    if request.selection.role == "primary" and request.requested_attempt_count == 1:
        phase = "primary_judge"
    elif request.selection.role == "diagnostic" and request.requested_attempt_count in (
        1,
        3,
    ):
        phase = "variance_judge" if request.requested_attempt_count == 1 else "replay"
    else:
        raise LiveControlError("judgment_role_or_attempts_changed")
    identity = fingerprint(
        [request.source.run_id, request.source.case_id, request.source.attempt_index]
    )
    operation = fingerprint([phase, identity])
    with admission.locked() as events:
        starts = [
            e
            for e in events
            if e["kind"] == "begin"
            and e["operation"] == operation
            and e["phase"] == phase
        ]
        ends = [e for e in events if e["kind"] == "end" and e["operation"] == operation]
        if len(starts) != 1 or len(ends) > 1:
            raise LiveControlError("judgment_not_admitted_by_this_experiment")
        sidecar = admission.root / ("judgment-" + operation + ".json")
        _private(sidecar, directory=False)
        if _read(sidecar) != result.model_dump(mode="json"):
            raise LiveControlError("judgment_differs_from_authoritative_sidecar")
        errors = any(attempt.error for attempt in result.attempts)
        if ends:
            if ends[0]["evidence_hash"] != result.digest or errors:
                raise LiveControlError("judgment_completion_differs")
            return True
        if not allow_incomplete and not errors:
            raise LiveControlError("judgment_incomplete_save_only")
        return False


def diagnostic_report(
    admission: Admission,
    definition: Any,
    contract: Any,
    source: RunResult,
    document_hash: str,
    results: Sequence[Any],
) -> dict[str, Any]:
    """Source-verified variance results, deliberately outside the primary join."""
    from harness.core.prospective import verify_prospective
    from harness.core.replay import validate_score
    from harness.packs import salesagent_study as pack

    verify_admitted_capture(
        admission, definition, contract, source, document_hash, suite="variance"
    )
    scorer, _ = pack.semantic_profile(
        contract.evaluator.judge, projection_version=contract.rating.projection_version
    )

    def loader(_: Any) -> Any:
        return source, definition.dataset.cases, document_hash

    rows = []
    seen = set()
    for result in results:
        verify_admitted_judgment(admission, result)
        request = result.input
        verify_prospective(request, loader, scorer)
        key = (request.source.case_id, request.source.attempt_index)
        if (
            key in seen
            or request.selection.role != "diagnostic"
            or request.selection.requires_human
            or result.freeze is not None
            or request.requested_attempt_count != 1
        ):
            raise LiveControlError("variance_observation_substitution")
        seen.add(key)
        attempt = result.attempts[0]
        if attempt.score is not None:
            validate_score(attempt.score, strict_json(contract.evaluator.scorer_json))
        rows.append(
            {
                "case_id": key[0],
                "attempt_index": key[1],
                "verdict": attempt.verdict.value,
                "score": attempt.score.value if attempt.score else None,
                "error": attempt.error,
                "observation_hash": result.digest,
            }
        )
    expected = {(case.case_id, a.index) for case in source.cases for a in case.attempts}
    if seen != expected:
        raise LiveControlError("variance_judgment_roster_incomplete")
    return {
        "kind": "separate_variance_diagnostics",
        "source_document_hash": document_hash,
        "rows": rows,
        "interpretation": "End-to-end target variation; not judge-only instability",
        "primary_observations": False,
    }
