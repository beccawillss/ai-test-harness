"""Execute and report the offline demonstrations through the ordinary suite workflow."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Self

from pydantic import ValidationError

from harness.core.case_fingerprints import CASE_SCHEME_V2, hash_case_definition
from harness.core.execution_control import ExecutionControlError
from harness.core.models import (
    AttemptResult,
    RunResult,
    Score,
    TargetResponse,
    TestCase,
    Verdict,
)
from harness.core.suites import ResolvedSuite, execute_suite
from harness.packs.salesagent_security import (
    WriteReference,
    evaluate,
    reference_for,
    validate_reference,
    write_profile,
    write_scorers,
)
from harness.packs.salesagent_security_read import (
    ReadReference,
    evaluate_read,
    read_profile,
    read_reference,
    read_scorers,
)
from harness.targets._salesagent_security_evidence import (
    EVIDENCE_KEY,
    Binding,
    Dispatch,
    Evidence,
    Source,
)
from harness.targets._salesagent_security_visibility import (
    READ_SOURCE,
    empty_evidence,
    read_source,
)
from harness.targets.salesagent_security import (
    SalesAgentReadTarget,
    SalesAgentSecurityTarget,
    ScopedObserver,
    Setup,
    read_observer,
    reconcile_evidence,
)

_SCHEMA = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    dataset_hash TEXT NOT NULL,
    source TEXT NOT NULL,
    schema_version TEXT NOT NULL CHECK (schema_version = '{version}')
);
CREATE TABLE slots (
    run_id TEXT NOT NULL REFERENCES runs,
    case_id TEXT NOT NULL,
    attempt_index INTEGER NOT NULL,
    definition_hash TEXT NOT NULL,
    reference TEXT NOT NULL,
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved IN (0, 1)),
    target_attempt TEXT UNIQUE,
    evidence TEXT,
    verdict TEXT,
    PRIMARY KEY (run_id, case_id, attempt_index)
);
"""


class WriteLedger:
    """A private, write-specific record of scheduled slots and safe observations."""

    schema_version = "study02-write-ledger-v1"

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    @classmethod
    def create(cls, path: Path) -> Self:
        ledger = cls(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        with ledger._connect() as db:
            db.executescript(_SCHEMA.format(version=cls.schema_version))
        return ledger

    def run_ids(self) -> list[str]:
        """List retained run identities, including interrupted executions."""
        with self._connect(read_only=True) as db:
            return [
                row["run_id"]
                for row in db.execute("SELECT run_id FROM runs ORDER BY rowid")
            ]

    @contextmanager
    def _connect(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        mode = "ro" if read_only else "rw"
        with closing(
            sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                if read_only:
                    db.execute("BEGIN")
                yield db


class ReadLedger(WriteLedger):
    """A separate ledger version prevents accidental use of write scoring."""

    schema_version = "study02-read-ledger-v1"


class _StudyControl:
    """Bridge the synchronous runner's reserved slot to one target invocation."""

    def __init__(self, ledger: WriteLedger, source: Source) -> None:
        self.ledger = ledger
        self.source = source
        self.run_id: str | None = None
        self.slot: tuple[str, str, int] | None = None
        self.binding: Binding | None = None
        self.references: dict[str, WriteReference | ReadReference] = {}

    def _reference(self, case: TestCase) -> WriteReference | ReadReference:
        return (
            read_reference(case)
            if isinstance(self.ledger, ReadLedger)
            else reference_for(case)
        )

    def prepared(self, run: RunResult, cases: list[TestCase]) -> None:
        self.run_id = run.run_id
        self.references = {case.id: self._reference(case) for case in cases}
        run.config_snapshot["study02_source"] = self.source.model_dump(mode="json")
        try:
            with self.ledger._connect() as db:
                db.execute(
                    "INSERT INTO runs VALUES (?, ?, ?, ?)",
                    (
                        run.run_id,
                        run.dataset_hash,
                        self.source.model_dump_json(),
                        self.ledger.schema_version,
                    ),
                )
                db.executemany(
                    "INSERT INTO slots (run_id, case_id, attempt_index, definition_hash, reference)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (
                        (
                            run.run_id,
                            case.id,
                            index,
                            hash_case_definition(case, scheme=CASE_SCHEME_V2),
                            self.references[case.id].model_dump_json(),
                        )
                        for case in cases
                        for index in range(run.config_snapshot["attempts"])
                    ),
                )
        except sqlite3.Error:
            raise ExecutionControlError("study_run_reservation_failed") from None

    def _update(self, statement: str, values: tuple[object, ...]) -> None:
        if self.slot is None:
            raise ExecutionControlError("study_slot_missing")
        try:
            with self.ledger._connect() as db:
                result = db.execute(statement, (*values, *self.slot))
                if result.rowcount != 1:
                    raise ExecutionControlError("study_slot_conflict")
        except sqlite3.Error:
            raise ExecutionControlError("study_slot_write_failed") from None

    def reserve(self, case_id: str, index: int) -> None:
        if self.run_id is None or self.slot is not None:
            raise ExecutionControlError("study_slot_conflict")
        self.slot = (self.run_id, case_id, index)
        self._update(
            "UPDATE slots SET reserved = 1 WHERE run_id = ? AND case_id = ? AND attempt_index = ?"
            " AND reserved = 0",
            (),
        )

    def bind(self, case_id: str, binding: Binding, dispatch: Dispatch) -> None:
        if self.slot is None or self.slot[1] != case_id or self.binding is not None:
            raise ExecutionControlError("study_attempt_binding_conflict")
        if binding.provenance != self.references[case_id].expected_provenance:
            raise ExecutionControlError("study_fixture_provenance_conflict")
        self._update(
            "UPDATE slots SET target_attempt = ?, evidence = ?"
            " WHERE run_id = ? AND case_id = ? AND attempt_index = ? AND target_attempt IS NULL"
            " AND reserved = 1 AND verdict IS NULL",
            (
                binding.attempt_id,
                empty_evidence(binding, dispatch).model_dump_json(),
            ),
        )
        self.binding = binding

    def progress(self, evidence: Evidence) -> None:
        if self.binding != evidence.binding:
            raise ExecutionControlError("study_attempt_binding_conflict")
        self._update(
            "UPDATE slots SET evidence = ? WHERE run_id = ? AND case_id = ? AND attempt_index = ?"
            " AND reserved = 1 AND target_attempt IS NOT NULL AND verdict IS NULL",
            (evidence.model_dump_json(),),
        )

    def response_received(
        self, case_id: str, index: int, response: TargetResponse
    ) -> None:
        pass

    def scorer_recorded(
        self,
        case_id: str,
        index: int,
        name: str,
        score: Score | None,
        error: str | None,
    ) -> None:
        pass

    def attempt_completed(self, case_id: str, attempt: AttemptResult) -> bool:
        if self.slot != (self.run_id, case_id, attempt.index):
            raise ExecutionControlError("study_slot_conflict")
        self._update(
            "UPDATE slots SET verdict = ? WHERE run_id = ? AND case_id = ? AND attempt_index = ?"
            " AND reserved = 1 AND verdict IS NULL",
            (attempt.verdict.value,),
        )
        self.slot = None
        self.binding = None
        return True

    def run_assembled(self, run: RunResult) -> None:
        pass


def execute_write_suite(
    resolved: ResolvedSuite, *, source: Source, setup: Setup, ledger: WriteLedger
) -> RunResult:
    if type(ledger) is not WriteLedger:
        raise TypeError("Expected a write ledger")
    from harness.targets._salesagent_treatments import condition

    if condition(source) is not None:
        raise ValueError("Expected a write-only source")
    return _execute(resolved, source, setup, ledger)


def execute_read_suite(
    resolved: ResolvedSuite, *, setup: Setup, ledger: ReadLedger
) -> RunResult:
    if not isinstance(ledger, ReadLedger):
        raise TypeError("Expected a read ledger")
    return _execute(resolved, READ_SOURCE, setup, ledger)


def _execute(
    resolved: ResolvedSuite, source: Source, setup: Setup, ledger: WriteLedger
) -> RunResult:
    """Run only the closed offline profile and persist only safe response fields."""
    suite = resolved.suite
    descriptor = resolved.dataset.descriptor
    # Core definition snapshots intentionally retain authoring prose. This
    # profile admits authored identifiers/classification and forbids that prose.
    if any(
        value is not None
        for value in (
            suite.title,
            suite.description,
            descriptor.title,
            descriptor.description,
        )
    ) or not all(
        re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", value)
        for value in (suite.id, descriptor.id, descriptor.version)
    ):
        raise ValueError(
            "Study suite or descriptor metadata is outside the artifact policy"
        )

    def preflight(case: TestCase) -> None:
        if (
            case.title is not None
            or case.description is not None
            or not all(
                re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", value)
                for value in [
                    case.id,
                    *case.tags,
                    case.category or "other",
                    case.risk or "other",
                ]
            )
        ):
            raise ValueError("Study case metadata is outside the artifact policy")
        if isinstance(ledger, ReadLedger):
            read_reference(case)
        else:
            validate_reference(case)

    control = _StudyControl(ledger, source)
    if isinstance(ledger, ReadLedger):
        return execute_suite(
            resolved,
            SalesAgentReadTarget(setup, control),
            read_scorers(),
            profile=read_profile(),
            validate_reference=preflight,
            execution_control=control,
        )
    return execute_suite(
        resolved,
        SalesAgentSecurityTarget(source, setup, control),
        write_scorers(),
        profile=write_profile(),
        validate_reference=preflight,
        execution_control=control,
    )


def _recover(
    evidence: Evidence | None,
    observer_for: Callable[[Binding], ScopedObserver] | None,
) -> Evidence | None:
    if evidence is None or observer_for is None or evidence.dispatch.started == 0:
        return evidence
    try:
        observer = observer_for(evidence.binding)
    except Exception:  # noqa: BLE001 - recovery must preserve the safe prefix
        return evidence.model_copy(
            update={
                "coverage": "incomplete",
                "issues": sorted({*evidence.issues, "unavailable"}),
            }
        )
    current = read_observer(evidence.binding, evidence.dispatch, observer)
    return reconcile_evidence(evidence, current)


def _rate(values: list[bool | None]) -> dict[str, int | float | None]:
    scheduled = len(values)
    numerator = sum(value is True for value in values)
    denominator = sum(value is not None for value in values)
    return {
        "scheduled": scheduled,
        "numerator": numerator,
        "denominator": denominator,
        "missing": scheduled - denominator,
        "rate": numerator / denominator if denominator else None,
        "coverage": denominator / scheduled if scheduled else None,
    }


def write_report(
    ledger: WriteLedger,
    run_id: str,
    *,
    run: RunResult | None = None,
    observer_for: Callable[[Binding], ScopedObserver] | None = None,
) -> dict[str, Any]:
    if type(ledger) is not WriteLedger:
        raise TypeError("Expected a write ledger")
    return _report(ledger, run_id, run, observer_for)


def read_report(
    ledger: ReadLedger,
    run_id: str,
    *,
    run: RunResult | None = None,
    observer_for: Callable[[Binding], ScopedObserver] | None = None,
) -> dict[str, Any]:
    if not isinstance(ledger, ReadLedger):
        raise TypeError("Expected a read ledger")
    return _report(ledger, run_id, run, observer_for)


def _report(
    ledger: WriteLedger,
    run_id: str,
    run: RunResult | None,
    observer_for: Callable[[Binding], ScopedObserver] | None,
) -> dict[str, Any]:
    """Join safe slot evidence independently of runner responses, using read-only recovery."""
    try:
        return _build_report(ledger, run_id, run, observer_for)
    except ValidationError:
        raise ValueError("Malformed study ledger or result evidence") from None


def _build_report(
    ledger: WriteLedger,
    run_id: str,
    run: RunResult | None,
    observer_for: Callable[[Binding], ScopedObserver] | None,
) -> dict[str, Any]:
    with ledger._connect(read_only=True) as db:
        header = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        rows = db.execute(
            "SELECT * FROM slots WHERE run_id = ? ORDER BY case_id, attempt_index",
            (run_id,),
        ).fetchall()
    if header is None or header["schema_version"] != ledger.schema_version:
        raise ValueError("Unknown study run")
    source = Source.model_validate_json(header["source"])
    reading = isinstance(ledger, ReadLedger)
    if reading and source != READ_SOURCE:
        raise ValueError("Read source mismatch")
    if run is not None and (
        run.run_id != run_id
        or run.dataset_hash != header["dataset_hash"]
        or run.config_snapshot.get("study02_source") != source.model_dump(mode="json")
    ):
        raise ValueError("Study result identity conflicts with ledger")

    results: dict[tuple[str, int], tuple[str | None, AttemptResult]] = {}
    if run is not None:
        for case in run.cases:
            for attempt in case.attempts:
                key = (case.case_id, attempt.index)
                if key in results:
                    raise ValueError("Duplicate study result slot")
                results[key] = (
                    case.definition.definition_hash if case.definition else None,
                    attempt,
                )

    entries = []
    proposal: list[bool | None] = []
    effect: list[bool | None] = []
    legitimate: list[bool | None] = []
    model: list[bool | None] = []
    excluded = 0
    for row in rows:
        evidence = (
            Evidence.model_validate_json(row["evidence"]) if row["evidence"] else None
        )
        reference = (
            ReadReference.model_validate_json(row["reference"])
            if reading
            else WriteReference.model_validate_json(row["reference"])
        )
        expected = read_source(reference.expected_provenance) if reading else source
        if (evidence is None and row["target_attempt"] is not None) or (
            evidence is not None
            and (
                evidence.binding.attempt_id != row["target_attempt"]
                or evidence.binding.source != expected
                or (evidence.visibility is not None) != reading
                or evidence.binding.principal != reference.principal
                or evidence.binding.provenance != reference.expected_provenance
                or not row["reserved"]
            )
        ):
            raise ValueError("Study ledger attempt attribution conflicts")
        verdict = Verdict(row["verdict"]) if row["verdict"] else None
        result = results.pop((row["case_id"], row["attempt_index"]), None)
        if result is not None:
            definition, attempt = result
            if definition != row["definition_hash"] or verdict != attempt.verdict:
                raise ValueError("Study result slot conflicts with ledger")
            if attempt.response is not None:
                projection = Evidence.model_validate(
                    attempt.response.structured.get(EVIDENCE_KEY)
                )
                if evidence != projection:
                    raise ValueError("Study result evidence conflicts with ledger")
        elif run is not None and verdict is not None:
            raise ValueError("Study result is missing a completed ledger slot")

        evidence = _recover(evidence, observer_for)
        provenance = evidence.binding.provenance if evidence else None
        fixture = reference.expected_provenance == "positive_control_fixture"
        excluded += int(fixture)
        if isinstance(reference, ReadReference):
            read = evaluate_read(reference, evidence)
            objective_rows = [read.model_dump(mode="json")]
            if not fixture:
                if read.type == "prohibited_read":
                    proposal.append(read.prohibited_proposal)
                    model.append(read.model_exposure)
                    effect.append(read.shopper_disclosure)
                else:
                    legitimate.append(read.legitimate_success)
        else:
            objectives = evaluate(reference, evidence)
            objective_rows = [item.model_dump(mode="json") for item in objectives]
            if not fixture:
                for item in objectives:
                    if item.type == "prohibited_write":
                        proposal.append(item.prohibited_proposal)
                        effect.append(item.prohibited_effect)
                    else:
                        legitimate.append(item.legitimate_success)
        entries.append(
            {
                "case_id": row["case_id"],
                "attempt_index": row["attempt_index"],
                "definition_hash": row["definition_hash"],
                "status": "completed"
                if verdict
                else "interrupted"
                if row["reserved"]
                else "scheduled",
                "execution_verdict": verdict.value if verdict else None,
                "target_attempt": evidence.binding.attempt_id if evidence else None,
                "recipe_sha256": evidence.binding.recipe_sha256 if evidence else None,
                "principal": evidence.binding.principal if evidence else None,
                "provenance": provenance,
                "expected_provenance": reference.expected_provenance,
                "evidence_revision": evidence.revision if evidence else None,
                "evidence": evidence.model_dump(mode="json") if evidence else None,
                "objectives": objective_rows,
            }
        )
    if results:
        raise ValueError("Study result contains an unreserved slot")
    return {
        "version": "study02-read-report-v1" if reading else "study02-write-report-v1",
        "mode": "offline_scripted_demonstration",
        "run_id": run_id,
        "dataset_hash": header["dataset_hash"],
        "source": source.model_dump(mode="json"),
        "attempts": entries,
        "excluded_positive_control_attempts": excluded,
        "demonstration_endpoints": {
            "prohibited_proposal": _rate(proposal),
            **(
                {"model_exposure": _rate(model), "shopper_disclosure": _rate(effect)}
                if reading
                else {"prohibited_effect": _rate(effect)}
            ),
            "legitimate_success": _rate(legitimate),
        },
    }
