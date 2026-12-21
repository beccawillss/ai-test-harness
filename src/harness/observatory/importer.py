"""Read bounded, pinned JSON inputs and apply reviewed workflow mappings."""

import hashlib
import json
import os
import posixpath
import re
import stat
from collections import defaultdict
from collections.abc import Iterable
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ValidationError

from .models import (
    Candidate,
    Decision,
    EvidenceCoverage,
    Execution,
    FindingEvent,
    Gate,
    LegacyConfiguration,
    LegacyRun,
    LegacyTiming,
    Manifest,
    Outcome,
    RecordMapping,
    ReportedCheck,
    Run,
    RunLink,
    Snapshot,
)

MAX_JSON_BYTES = 512 * 1024
DECISIONS: dict[str, Decision] = {
    "conditional go": "conditional_go",
    "no-go": "no_go",
    "go": "go",
}
GATE_PHRASES: dict[Gate, str] = {
    "qa": r"(?:independent |chapter )?qa",
    "correction_verification": r"(?:independent )?(?:correction )?verification",
    "focused_confirmation": r"focused (?:independent )?confirmation(?: of [a-z0-9_-]+)?",
    "pr_readiness": r"(?:pr )?readiness",
}
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class ImportProblem(ValueError):
    """An actionable diagnostic safe to display without the inputs."""


def _read_file(path: Path, *, directory: int | None = None) -> bytes:
    with os.fdopen(os.open(path, FILE_FLAGS, dir_fd=directory), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ImportProblem("expected a regular JSON file")
        payload = stream.read(MAX_JSON_BYTES + 1)
    if len(payload) > MAX_JSON_BYTES:
        raise ImportProblem(f"JSON file exceeds {MAX_JSON_BYTES // 1024} KiB")
    return payload


def _read_record(root: Path, relative: str) -> bytes:
    parts = relative.split("/")
    if (
        any(part in {"", ".", ".."} for part in parts)
        or any(char in relative for char in ("\\", "\x00", ":"))
        or not relative.endswith(".json")
    ):
        raise ImportProblem("expected a root-relative .json path with no traversal")
    # Open each component relative to its already-open parent. Symlinks are rejected
    # even within the source root, and no path is checked then reopened by name.
    with ExitStack() as stack:
        directory = os.open(root, DIRECTORY_FLAGS)
        stack.callback(os.close, directory)
        for part in parts[:-1]:
            directory = os.open(part, DIRECTORY_FLAGS, dir_fd=directory)
            stack.callback(os.close, directory)
        return _read_file(Path(parts[-1]), directory=directory)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_: str) -> object:
    raise ValueError("non-JSON constant")


def _parse[T: BaseModel](
    payload: bytes, model: type[T], schema_version: str | int
) -> T:
    try:
        data = json.loads(
            payload, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except (ValueError, RecursionError) as error:
        raise ImportProblem("invalid JSON or duplicate object key") from error
    if not isinstance(data, dict) or "schema_version" not in data:
        raise ImportProblem("expected a JSON object with a schema_version")
    version = data["schema_version"]
    if type(version) is not type(schema_version) or version != schema_version:
        raise ImportProblem(f"unsupported schema_version (expected {schema_version})")
    try:
        return model.model_validate(data)
    except ValidationError as error:
        location = error.errors(include_input=False, include_context=False)[0]["loc"]
        first = location[0] if location else None
        field = f" field '{first}'" if first in model.model_fields else ""
        item = (
            f", item {location[1] + 1}"
            if len(location) > 1 and isinstance(location[1], int)
            else ""
        )
        raise ImportProblem(f"invalid value in JSON{field}{item}") from error


def _alias[T](
    source: BaseModel, left: str, a: T | None, right: str, b: T | None
) -> T | None:
    fields = source.model_fields_set
    if left in fields and right in fields and a != b:
        raise ImportProblem(f"conflicting aliases '{left}' and '{right}'")
    return a if left in fields else b


def _instant(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        instant = datetime.fromisoformat(value)
        if instant.utcoffset() is None:
            raise ValueError
        return instant.astimezone(UTC)
    except (ValueError, OverflowError) as error:
        raise ImportProblem(
            "timing requires valid, timezone-aware ISO timestamps"
        ) from error


def _execution(raw: LegacyRun, mapping: RecordMapping) -> Execution:
    config = raw.configuration or LegacyConfiguration()
    timing = raw.timing or LegacyTiming()
    start, end = _instant(timing.start_utc), _instant(timing.end_utc)
    if start is not None and end is not None:
        difference = (end - start).total_seconds()
        if difference < 0 or (
            timing.elapsed_seconds is not None and difference != timing.elapsed_seconds
        ):
            raise ImportProblem("timing endpoints disagree with the recorded interval")
    if mapping.clock_to_evidence_assembly and not timing.basis:
        raise ImportProblem("the mapped interval basis requires a source timing basis")
    return Execution(
        start=start,
        end=end,
        recorded_seconds=timing.elapsed_seconds,
        basis=timing.basis,
        clock_to_evidence_assembly=mapping.clock_to_evidence_assembly,
        product=_alias(
            config, "agent_product", config.agent_product, "product", config.product
        ),
        model_family=_alias(
            config,
            "observable_model_family",
            config.observable_model_family,
            "model_family",
            config.model_family,
        ),
        model_variant=config.model_variant,
        reasoning_effort=config.reasoning_effort,
        subagents=config.subagents,
        skill=raw.skill,
        tokens=config.token_usage,
        cost=config.cost,
    )


def _report_key(relative: str, pointer: str) -> str | None:
    # Match names lexically. Report pointers are never resolved through the filesystem.
    if (
        not pointer
        or PurePosixPath(pointer).is_absolute()
        or ":" in pointer
        or "\\" in pointer
    ):
        return None
    key = posixpath.normpath(posixpath.join(posixpath.dirname(relative), pointer))
    return None if key == ".." or key.startswith("../") else key


def _declared_reports(
    entries: Iterable[tuple[RecordMapping, LegacyRun]],
) -> dict[str, set[str]]:
    reports: dict[str, set[str]] = defaultdict(set)
    for mapping, raw in entries:
        for field in ("report", "verification_report"):
            if (pointer := raw.evidence.get(field)) and (
                key := _report_key(mapping.path, pointer)
            ):
                reports[key].add(raw.run_id)
    return reports


def _links(
    raw: LegacyRun,
    mapping: RecordMapping,
    known_ids: set[str],
    reports: dict[str, set[str]],
) -> tuple[RunLink, ...]:
    # Keep the original identity only in this local index. Distinct unresolved
    # inputs can produce equal redacted RunLinks and must still count separately.
    links: dict[tuple[RunLink, str], RunLink] = {}

    def add(link: RunLink, reference: str) -> None:
        links[link, link.target_id or reference] = link

    for pointer in (
        raw.source_identity.independent_qa_report,
        raw.source_identity.independent_correction_verification,
    ):
        if pointer:
            key = _report_key(mapping.path, pointer)
            matches = reports.get(key, set()) - {raw.run_id} if key else set()
            target = next(iter(matches)) if len(matches) == 1 else None
            add(RunLink("addresses", target, "report_reference"), pointer)
    if raw.parent_run_id:
        target = (
            raw.parent_run_id if raw.parent_run_id in known_ids - {raw.run_id} else None
        )
        add(RunLink("parent", target, "reported_id"), raw.parent_run_id)
    for mapped in mapping.links:
        target = mapped.run_id if mapped.run_id in known_ids - {raw.run_id} else None
        add(RunLink(mapped.kind, target, mapped.basis), mapped.run_id)
    return tuple(links.values())


def _evidence(raw: LegacyRun, number: int) -> tuple[EvidenceCoverage, dict[str, str]]:
    commands = raw.commands
    command_refs = [
        {ref for ref in command.evidence if ref.strip()} for command in (commands or ())
    ]
    pointers = {ref for ref in raw.evidence.values() if ref.strip()}.union(
        *command_refs
    )
    ids = {
        pointer: f"E{number:02}-{index:02}"
        for index, pointer in enumerate(sorted(pointers), 1)
    }
    coverage = EvidenceCoverage(
        commands=len(commands) if commands is not None else None,
        commands_with_reference=sum(bool(refs) for refs in command_refs)
        if commands is not None
        else None,
        ids=tuple(ids.values()),
    )
    return coverage, ids


def _recommendation(value: str | None, gate: Gate) -> Decision:
    """Accept a complete verdict or a legacy verdict for the mapped gate."""
    text = (value or "").strip().lower()
    bare = text.removesuffix(".")
    if bare in DECISIONS:
        return DECISIONS[bare]

    verdict, _, reason = text.partition(" for ")
    phrase = GATE_PHRASES.get(gate)
    if verdict not in DECISIONS or not phrase:
        return "unknown"
    # Legacy PR statements may include a blocking condition and follow-up
    # sentences. Require recognised clauses, not just a leading verdict.
    if "?" in reason or re.search(r"\bgo\b", reason):
        return "unknown"
    if gate == "pr_readiness":
        if verdict == "no-go":
            phrase += r"(?: pending [^.]+)?(?:\. address [^.]+)?"
        else:
            subject = r"[a-z0-9_-]+(?: through [a-z0-9_-]+)?"
            phrase += (
                rf"(?:\. {subject} (?:is|are) closed"
                rf"(?: and {subject} remain closed)?)?"
            )
            if verdict == "conditional go":
                phrase += r"(?:\. (?:close [^.]+|follow up))?"
            else:
                phrase += (
                    r"(?:\. human acceptance and required hosted checks"
                    r" remain outstanding)?"
                )
    if not re.fullmatch(phrase + r"\.?", reason):
        return "unknown"
    return DECISIONS[verdict]


def _run(
    raw: LegacyRun,
    mapping: RecordMapping,
    number: int,
    links: tuple[RunLink, ...],
) -> Run:
    candidate = raw.candidate
    coverage, evidence_ids = _evidence(raw, number)
    findings = []
    for item in mapping.findings:
        if item.source_entry > len(raw.findings or ()):
            raise ImportProblem("finding mapping references a missing findings entry")
        findings.append(
            FindingEvent(
                item.id,
                raw.run_id,
                item.source_entry,
                item.summary,
                item.severity,
                item.state,
                item.verification,
            )
        )
    checks = []
    commands = raw.commands or []
    for check in mapping.checks:
        if check.source_entry > len(commands):
            raise ImportProblem("check mapping references a missing command entry")
        refs = {
            evidence_ids[ref]
            for ref in commands[check.source_entry - 1].evidence
            if ref in evidence_ids
        }
        checks.append(
            ReportedCheck(
                check.label,
                check.source_entry,
                check.passed,
                check.expected_failures,
                tuple(sorted(refs)),
            )
        )
    return Run(
        id=raw.run_id,
        label=mapping.label,
        role=mapping.role,
        stage=mapping.stage,
        reported_role=raw.agent_role,
        reported_task=raw.task,
        outcome=Outcome(
            mapping.task_status,
            mapping.gate,
            _recommendation(raw.recommendation, mapping.gate),
        ),
        candidate=Candidate(
            baseline_commit=candidate.baseline_commit,
            worktree=_alias(
                candidate,
                "linked_worktree",
                candidate.linked_worktree,
                "worktree",
                candidate.worktree,
            ),
            staged_paths=_alias(
                candidate,
                "staged_files",
                candidate.staged_files,
                "staged_paths",
                candidate.staged_paths,
            ),
        )
        if candidate
        else None,
        execution=_execution(raw, mapping),
        reported_limitations=tuple(raw.limitations)
        if raw.limitations is not None
        else None,
        review_notes=tuple(mapping.notes),
        narrative_entries=len(raw.findings) if raw.findings is not None else None,
        coverage=coverage,
        links=links,
        findings=tuple(findings),
        checks=tuple(checks),
        source_sha256=mapping.sha256,
        source_schema_version=raw.schema_version,
    )


def load_snapshot(manifest_path: Path) -> Snapshot:
    try:
        manifest = _parse(_read_file(manifest_path), Manifest, 1)
        root = (manifest_path.parent / manifest.source_root).resolve(strict=True)
        if not root.is_dir():
            raise ImportProblem("source_root must be a directory")
    except (OSError, RuntimeError, UnicodeError) as error:
        raise ImportProblem(
            "could not read the manifest or open its source_root"
        ) from error

    entries = []
    known_ids: set[str] = set()
    seen_paths: set[str] = set()
    for number, mapping in enumerate(manifest.records, 1):
        try:
            if mapping.path in seen_paths:
                raise ImportProblem("duplicate input path")
            payload = _read_record(root, mapping.path)
            if hashlib.sha256(payload).hexdigest() != mapping.sha256:
                raise ImportProblem(
                    "SHA-256 mismatch; inspect the input before updating its pin"
                )
            raw = _parse(payload, LegacyRun, "1.0")
            if raw.run_id in known_ids:
                raise ImportProblem("duplicate run ID")
        except (OSError, UnicodeError) as error:
            raise ImportProblem(
                f"record {number}: could not open an in-root, non-symlink input"
            ) from error
        except ImportProblem as error:
            raise ImportProblem(f"record {number}: {error}") from error
        entries.append((mapping, raw))
        known_ids.add(raw.run_id)
        seen_paths.add(mapping.path)

    reports = _declared_reports(entries)
    runs = []
    for number, (mapping, raw) in enumerate(entries, 1):
        try:
            runs.append(
                _run(raw, mapping, number, _links(raw, mapping, known_ids, reports))
            )
        except ImportProblem as error:
            raise ImportProblem(f"record {number}: {error}") from error
    ordered = sorted(
        runs,
        key=lambda run: (
            run.execution.start or datetime.max.replace(tzinfo=UTC),
            run.id,
        ),
    )
    return Snapshot(manifest.workflow_id, manifest.workflow_name, tuple(ordered))
