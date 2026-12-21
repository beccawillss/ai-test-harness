"""Legacy inputs, reviewed import mappings, and the versioned snapshot model."""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

Identifier = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,159}$")
]
Label = Annotated[
    str, StringConstraints(min_length=1, max_length=180, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Count = Annotated[int, Field(ge=0)]
Role = Literal["primary", "reviewer", "other"]
Stage = Literal[
    "implementation", "qa", "correction", "correction_verification", "other"
]
Gate = Literal[
    "qa", "correction_verification", "focused_confirmation", "pr_readiness", "unknown"
]
Decision = Literal["go", "no_go", "conditional_go", "unknown"]
TaskStatus = Literal["completed", "incomplete", "unknown"]
LinkKind = Literal["reviews", "addresses", "verifies", "parent"]
ReconstructedBasis = Literal["finding_id", "handoff_context"]
LinkBasis = Literal["finding_id", "handoff_context", "report_reference", "reported_id"]
Severity = Literal["medium", "low", "high", "critical"]
FindingState = Literal[
    "raised", "correction_reported", "closure_reported", "carried_forward"
]
Verification = Literal[
    "unverified", "follow_up_reported", "independently_verified", "owner_confirmed"
]
Provenance = Literal[
    "agent_reported",
    "record_derived",
    "machine_observed",
    "independently_verified",
    "owner_confirmed",
]


class ReviewedMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class LinkMapping(ReviewedMapping):
    kind: Literal["reviews", "addresses", "verifies"]
    run_id: Identifier
    basis: ReconstructedBasis


class FindingMapping(ReviewedMapping):
    id: Identifier
    source_entry: Annotated[int, Field(ge=1)]
    summary: Label
    severity: Severity | None = None
    state: FindingState
    verification: Literal["unverified", "follow_up_reported"] = "unverified"


class CheckMapping(ReviewedMapping):
    source_entry: Annotated[int, Field(ge=1)]
    label: Label
    passed: Count | None = None
    expected_failures: Count | None = None


class RecordMapping(ReviewedMapping):
    path: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    sha256: Sha256
    label: Label
    role: Role = "other"
    stage: Stage = "other"
    task_status: TaskStatus = "unknown"
    gate: Gate = "unknown"
    clock_to_evidence_assembly: bool = False
    notes: list[Label] = Field(default_factory=list, max_length=10)
    links: list[LinkMapping] = Field(default_factory=list, max_length=100)
    findings: list[FindingMapping] = Field(default_factory=list, max_length=100)
    checks: list[CheckMapping] = Field(default_factory=list, max_length=100)


class Manifest(ReviewedMapping):
    schema_version: Literal[1]
    workflow_id: Identifier
    workflow_name: Label
    source_root: Annotated[
        str,
        StringConstraints(
            min_length=1, max_length=4096, pattern=r"^[^\x00-\x1f\x7f]+$"
        ),
    ]
    records: list[RecordMapping] = Field(min_length=1, max_length=100)


class LegacyInput(BaseModel):
    # Keep the field allowlist explicit. Unrecognised data never enters the snapshot.
    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


class LegacyCandidate(LegacyInput):
    baseline_commit: str | None = None
    linked_worktree: str | None = None
    worktree: str | None = None
    staged_files: Count | None = None
    staged_paths: Count | None = None


class TokenUsage(LegacyInput):
    input: Count | None = None
    output: Count | None = None
    total: Count | None = None


class Cost(LegacyInput):
    amount: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class LegacyConfiguration(LegacyInput):
    agent_product: str | None = None
    product: str | None = None
    observable_model_family: str | None = None
    model_family: str | None = None
    model_variant: str | None = None
    reasoning_effort: str | None = None
    subagents: Count | None = None
    token_usage: TokenUsage | None = None
    cost: Cost | None = None


class LegacyTiming(LegacyInput):
    start_utc: str | None = None
    end_utc: str | None = None
    elapsed_seconds: Count | None = None
    basis: str | None = None


class LegacySkill(LegacyInput):
    name: str | None = None
    activation: str | None = None
    activation_event_telemetry: JsonValue | None = None


class LegacySources(LegacyInput):
    independent_qa_report: str | None = None
    independent_correction_verification: str | None = None


class LegacyCommand(LegacyInput):
    evidence: list[str] = Field(default_factory=list)


class LegacyRun(LegacyInput):
    schema_version: Literal["1.0"]
    run_id: Identifier
    parent_run_id: Identifier | None = None
    agent_role: str | None = None
    task: str | None = None
    recommendation: str | None = None
    candidate: LegacyCandidate | None = None
    configuration: LegacyConfiguration | None = None
    skill: LegacySkill | None = None
    timing: LegacyTiming | None = None
    source_identity: LegacySources = Field(default_factory=LegacySources)
    commands: list[LegacyCommand] | None = None
    findings: list[str] | None = None
    limitations: list[str] | None = None
    evidence: dict[str, str] = Field(default_factory=dict)


@dataclass(frozen=True)
class Outcome:
    task_status: TaskStatus
    gate: Gate
    recommendation: Decision


@dataclass(frozen=True)
class Candidate:
    baseline_commit: str | None
    worktree: str | None
    staged_paths: int | None


@dataclass(frozen=True)
class Execution:
    start: datetime | None
    end: datetime | None
    recorded_seconds: int | None
    basis: str | None
    clock_to_evidence_assembly: bool
    product: str | None
    model_family: str | None
    model_variant: str | None
    reasoning_effort: str | None
    subagents: int | None
    skill: LegacySkill | None
    tokens: TokenUsage | None
    cost: Cost | None


@dataclass(frozen=True)
class RunLink:
    kind: LinkKind
    target_id: str | None
    basis: LinkBasis


@dataclass(frozen=True)
class FindingEvent:
    id: str
    run_id: str
    source_entry: int
    summary: str
    severity: Severity | None
    state: FindingState
    verification: Verification
    provenance: Provenance = "agent_reported"


@dataclass(frozen=True)
class ReportedCheck:
    label: str
    source_entry: int
    passed: int | None
    expected_failures: int | None
    evidence_ids: tuple[str, ...]
    provenance: Provenance = "agent_reported"


@dataclass(frozen=True)
class EvidenceCoverage:
    commands: int | None
    commands_with_reference: int | None
    ids: tuple[str, ...]


@dataclass(frozen=True)
class Run:
    id: str
    label: str
    role: Role
    stage: Stage
    reported_role: str | None
    reported_task: str | None
    outcome: Outcome
    candidate: Candidate | None
    execution: Execution
    reported_limitations: tuple[str, ...] | None
    review_notes: tuple[str, ...]
    narrative_entries: int | None
    coverage: EvidenceCoverage
    links: tuple[RunLink, ...]
    findings: tuple[FindingEvent, ...]
    checks: tuple[ReportedCheck, ...]
    source_sha256: str
    source_schema_version: str
    claim_source: Provenance = "agent_reported"


@dataclass(frozen=True)
class Snapshot:
    workflow_id: str
    workflow_name: str
    runs: tuple[Run, ...]
    schema_version: int = 1
    workflow_assignment: Literal["manifest"] = "manifest"
