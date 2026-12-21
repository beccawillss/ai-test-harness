import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from harness.observatory.__main__ import main
from harness.observatory.importer import MAX_JSON_BYTES, ImportProblem, load_snapshot
from harness.observatory.report import render

PRIVATE = "PRIVATE-fixture-credentials-and-prompt"


class LocalInputs:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.source = directory / "inputs"
        self.source.mkdir()
        self.manifest = directory / "manifest.json"
        self.output = directory / "snapshot.html"
        self.records: list[dict[str, Any]] = []

    def record(self, relative: str, raw: dict[str, Any], **mapping: Any) -> None:
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"schema_version": "1.0", **raw}).encode()
        path.write_bytes(payload)
        self.records.append(
            {
                "path": relative,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "label": "Synthetic run",
                **mapping,
            }
        )

    def write_manifest(self, **overrides: Any) -> None:
        self.manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "source_root": "inputs",
                    "workflow_id": "sample",
                    "workflow_name": "Synthetic workflow",
                    "records": self.records,
                    **overrides,
                }
            )
        )

    def generate(self) -> int:
        return main(["--manifest", str(self.manifest), "--output", str(self.output)])


@pytest.fixture
def local(tmp_path: Path) -> LocalInputs:
    return LocalInputs(tmp_path)


def finding(
    state: str,
    *,
    summary: str = "Text wraps inside a term",
    verification: str = "unverified",
) -> dict[str, Any]:
    return {
        "id": "LAYOUT-02",
        "severity": "low",
        "state": state,
        "source_entry": 1,
        "summary": summary,
        "verification": verification,
    }


def test_run_history_and_offline_safe_rendering(local: LocalInputs) -> None:
    private_pointer = f"../../{PRIVATE}/review.md"
    local.record(
        "review/run.json",
        {
            "run_id": "review-1",
            "task": PRIVATE,
            "agent_role": PRIVATE,
            "recommendation": f"NO-GO for PR readiness pending {PRIVATE} correction",
            "timing": {
                "start_utc": "2025-01-01T10:10:00Z",
                "end_utc": "2025-01-01T10:10:09Z",
                "elapsed_seconds": 9,
                "basis": f"First recorded clock reading {PRIVATE}",
            },
            "findings": [f"LAYOUT-02 {PRIVATE}", "Narrative observation"],
            "limitations": [PRIVATE],
            "evidence": {"verification_report": "review.md"},
            "commands": [
                {"command": PRIVATE, "outcome": PRIVATE, "evidence": [private_pointer]},
                {"command": PRIVATE, "outcome": PRIVATE},
            ],
            "unapproved": {"prompt": PRIVATE},
            "candidate": {"linked_worktree": "/private/example", "staged_files": 0},
            "configuration": {
                "agent_product": "Tool",
                "observable_model_family": "Family",
                "token_usage": None,
            },
            "skill": {
                "name": "layout-check",
                "activation": PRIVATE,
                "activation_event_telemetry": None,
            },
        },
        label="First review",
        role="reviewer",
        stage="qa",
        gate="pr_readiness",
        task_status="completed",
        clock_to_evidence_assembly=True,
        findings=[finding("raised", summary="Review <code> & sizing")],
        checks=[
            {"source_entry": 1, "label": "Negative control", "expected_failures": 1}
        ],
    )
    local.record(
        "fix/run.json",
        {
            "run_id": "fix-1",
            "recommendation": "GO for verification",
            "timing": {"start_utc": "2025-01-01T10:20:00Z"},
            "findings": [PRIVATE],
            "source_identity": {"independent_qa_report": "../review/review.md"},
            "candidate": {"worktree": "/private/example", "staged_paths": 2},
            "configuration": {"product": "Tool", "model_family": "Family"},
        },
        label="Layout correction",
        role="primary",
        stage="correction",
        gate="correction_verification",
        findings=[finding("correction_reported")],
    )
    local.record(
        "followup.json",
        {
            "run_id": "followup-1",
            "recommendation": "GO for PR readiness",
            "timing": {"start_utc": "2025-01-01T10:40:00Z"},
            "findings": ["Reported closure", "Preservation check"],
        },
        label="Follow-up review",
        role="reviewer",
        stage="correction_verification",
        gate="pr_readiness",
        findings=[
            finding("closure_reported", verification="follow_up_reported"),
            {**finding("carried_forward"), "source_entry": 2},
        ],
        links=[{"kind": "verifies", "run_id": "fix-1", "basis": "finding_id"}],
    )
    local.records.reverse()
    local.write_manifest(
        workflow_id="another-workflow", workflow_name="Offline layout QA"
    )

    snapshot = load_snapshot(local.manifest)
    assert snapshot.workflow_id == "another-workflow"
    assert snapshot.workflow_assignment == "manifest"
    assert [run.id for run in snapshot.runs] == ["review-1", "fix-1", "followup-1"]
    qa, fix, verify = snapshot.runs
    assert qa.outcome.task_status == "completed"
    assert qa.outcome.recommendation == "no_go"
    assert qa.execution.recorded_seconds == 9
    assert qa.candidate and qa.candidate.staged_paths == 0
    assert fix.candidate and fix.candidate.worktree == qa.candidate.worktree
    assert qa.execution.product == fix.execution.product == "Tool"
    assert qa.execution.model_family == fix.execution.model_family == "Family"
    assert qa.execution.tokens is None
    assert verify.coverage.commands is None
    assert verify.execution.cost is None
    assert fix.links[0].target_id == qa.id
    assert fix.links[0].basis == "report_reference"
    assert verify.links[0].basis == "finding_id"
    assert verify.findings[0].provenance == "agent_reported"

    assert local.generate() == 0
    html = local.output.read_text()
    assert html == render(snapshot)
    assert local.generate() == 0
    assert local.output.read_text() == html
    assert "Offline layout QA" in html
    assert "<dd>3</dd>" in html
    assert "<dt>Named findings</dt><dd>1</dd>" in html
    assert "<dt>Correction cycles</dt><dd>1</dd>" in html
    assert "<dd>1 of 2</dd>" in html
    assert "1 explicit report references · 1 reconstructed · 0 unresolved" in html
    assert "Closure carried forward" in html
    assert "Follow-up verification reported" in html
    assert "1 expected failure" in html
    assert "Review &lt;code&gt; &amp; sizing" in html
    assert "<script" not in html
    assert PRIVATE not in html
    assert "/private/example" not in html
    assert "review.md" not in html


def test_unknown_measurements_and_unresolved_links(local: LocalInputs) -> None:
    local.record(
        "one.json",
        {
            "run_id": "only-run",
            "parent_run_id": "missing-parent",
            "source_identity": {
                "independent_qa_report": f"https://example.com/{PRIVATE}"
            },
        },
        links=[
            {"kind": "reviews", "run_id": "missing-peer", "basis": "handoff_context"}
        ],
    )
    local.write_manifest(workflow_id="single-run")
    snapshot = load_snapshot(local.manifest)
    assert snapshot.runs[0].execution.recorded_seconds is None
    assert snapshot.runs[0].outcome.recommendation == "unknown"
    assert [link.target_id for link in snapshot.runs[0].links] == [None, None, None]
    html = render(snapshot)
    assert "3 unresolved" in html
    assert "1 reported parent IDs" in html
    assert "Command reference coverage</dt><dd>Unknown</dd>" in html
    assert "<dt>Named findings</dt><dd>0</dd>" in html
    assert PRIVATE not in html and "example.com" not in html


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema_version": "9.0"}, "unsupported schema_version"),
        (
            {"configuration": {"agent_product": "A", "product": "B"}},
            "conflicting aliases",
        ),
        (
            {"configuration": {"observable_model_family": "A", "model_family": "B"}},
            "conflicting aliases",
        ),
        (
            {"candidate": {"worktree": "A", "linked_worktree": "B"}},
            "conflicting aliases",
        ),
        (
            {"candidate": {"staged_files": None, "staged_paths": 0}},
            "conflicting aliases",
        ),
        ({"configuration": PRIVATE}, "invalid value in JSON field 'configuration'"),
        ({"timing": {"start_utc": "2025-01-01"}}, "timezone-aware"),
        (
            {
                "timing": {
                    "start_utc": "2025-01-01T00:00:00Z",
                    "end_utc": "2025-01-01T00:00:01Z",
                    "elapsed_seconds": 2,
                }
            },
            "endpoints disagree",
        ),
    ],
)
def test_invalid_record_is_actionable_and_keeps_good_output(
    local: LocalInputs,
    capsys: pytest.CaptureFixture[str],
    change: dict[str, Any],
    message: str,
) -> None:
    local.record("run.json", {"run_id": "first", **change})
    local.write_manifest()
    local.output.write_text("previous good report")
    assert local.generate() == 1
    error = capsys.readouterr().err
    assert "record 1:" in error and message in error
    assert PRIVATE not in error
    assert local.output.read_text() == "previous good report"


def test_hash_checked_before_parsing_and_duplicate_keys_rejected(
    local: LocalInputs,
) -> None:
    local.record("run.json", {"run_id": "first"})
    raw = b'{"run_id": "two", "run_id": "three", "schema_version": "1.0"}'
    (local.source / "run.json").write_bytes(raw)
    local.write_manifest()
    with pytest.raises(ImportProblem, match="SHA-256 mismatch"):
        load_snapshot(local.manifest)
    local.records[0]["sha256"] = hashlib.sha256(raw).hexdigest()
    local.write_manifest()
    with pytest.raises(ImportProblem, match="duplicate object key"):
        load_snapshot(local.manifest)


def test_duplicate_run_and_missing_finding_entry(local: LocalInputs) -> None:
    local.record("a.json", {"run_id": "same"}, findings=[finding("raised")])
    local.record("b.json", {"run_id": "same"})
    local.write_manifest()
    with pytest.raises(ImportProblem, match="record 2: duplicate run ID"):
        load_snapshot(local.manifest)
    local.records.pop()
    local.write_manifest()
    with pytest.raises(
        ImportProblem, match="record 1: finding mapping references a missing"
    ):
        load_snapshot(local.manifest)


@pytest.mark.parametrize(
    "relative", ["../outside.json", "/outside.json", "link/run.json", "link.json"]
)
def test_traversal_and_symlink_escapes(local: LocalInputs, relative: str) -> None:
    local.record("run.json", {"run_id": "known"})
    payload = (local.source / "run.json").read_bytes()
    (local.directory / "outside.json").write_bytes(payload)
    (local.directory / "run.json").write_bytes(payload)
    (local.source / "link").symlink_to(local.directory, target_is_directory=True)
    (local.source / "link.json").symlink_to(local.directory / "outside.json")
    local.records[0]["path"] = relative
    local.write_manifest()
    with pytest.raises(ImportProblem, match="record 1:"):
        load_snapshot(local.manifest)


def test_limits_and_private_manifest_diagnostics(
    local: LocalInputs, capsys: pytest.CaptureFixture[str]
) -> None:
    local.record("run.json", {"run_id": "known"})
    (local.source / "run.json").write_bytes(b" " * (MAX_JSON_BYTES + 1))
    local.write_manifest()
    with pytest.raises(ImportProblem, match="JSON file exceeds"):
        load_snapshot(local.manifest)
    local.write_manifest(**{PRIVATE: PRIVATE})
    assert local.generate() == 1
    error = capsys.readouterr().err
    assert "invalid value in JSON" in error
    assert PRIVATE not in error
    assert not local.output.exists()


def dated_run(
    local: LocalInputs,
    run_id: str,
    recommendation: str | None,
    start: str,
    gate: str = "pr_readiness",
) -> None:
    local.record(
        f"{run_id}.json",
        {
            "run_id": run_id,
            "timing": {"start_utc": start},
            "recommendation": recommendation,
        },
        gate=gate,
        task_status="completed",
    )


def headline(html: str) -> str:
    return html.split('class="result">')[1].split("</div>")[0]


@pytest.mark.parametrize(
    "wording",
    [
        "GO/NO-GO pending",
        "GO? Awaiting review",
        "GO-LIVE DECISION DEFERRED",
        "GO for PR readiness pending review",
        "GO for PR readiness. NO-GO on review.",
        "GO for PR readiness. Awaiting review.",
        "GO for PR readiness. Not approved.",
        "GO for PR readiness. Not closed.",
        "GO for independent QA",
        "NO-GO?",
        "CONDITIONAL GO or NO-GO",
        "Pending",
        "",
        "   ",
        None,
    ],
)
def test_newer_unresolved_readiness(local: LocalInputs, wording: str | None) -> None:
    dated_run(local, "earlier", "GO", "2025-01-01T00:00:00Z")
    dated_run(local, "latest", wording, "2025-01-01T01:00:00Z")
    local.write_manifest()
    snapshot = load_snapshot(local.manifest)
    html = render(snapshot)
    row = html.split('id="run-2"')[1].split("</summary>")[0]
    assert snapshot.runs[1].outcome.task_status == "completed"
    assert ">Unknown</span>" in row and "PR readiness" in row
    assert ">Unknown</span>" in headline(html)
    assert "#run-1" not in headline(html)


@pytest.mark.parametrize(
    ("wording", "gate", "decision"),
    [
        (" go ", "qa", "GO"),
        ("GO.", "pr_readiness", "GO"),
        ("GO for verification", "correction_verification", "GO"),
        ("GO for independent QA", "qa", "GO"),
        ("GO for independent correction verification", "correction_verification", "GO"),
        (
            "GO for focused independent confirmation of ITEM-12",
            "focused_confirmation",
            "GO",
        ),
        ("NO-GO for PR readiness pending correction", "pr_readiness", "NO-GO"),
        ("GO for PR readiness. Review is closed.", "pr_readiness", "GO"),
        (
            "CONDITIONAL GO for PR readiness. Follow up.",
            "pr_readiness",
            "CONDITIONAL GO",
        ),
        ("conditional go", "pr_readiness", "CONDITIONAL GO"),
        (
            (
                "GO for PR readiness. ITEM-3 is closed and ITEM-1 through ITEM-2 remain closed. "
                "Human acceptance and required hosted checks remain outstanding."
            ),
            "pr_readiness",
            "GO",
        ),
        (
            (
                "CONDITIONAL GO for PR readiness. ITEM-1 through ITEM-2 are closed. "
                "Close ITEM-3 before confirming readiness."
            ),
            "pr_readiness",
            "CONDITIONAL GO",
        ),
    ],
)
def test_recognised_decisions(
    local: LocalInputs, wording: str, gate: str, decision: str
) -> None:
    dated_run(local, "one", wording, "2025-01-01T00:00:00Z", gate)
    local.write_manifest()
    snapshot = load_snapshot(local.manifest)
    html = render(snapshot)
    assert snapshot.runs[0].outcome.gate == gate
    assert f">{decision}</span>" in html.split('id="run-1"')[1].split("</summary>")[0]
    assert f">{decision if gate == 'pr_readiness' else 'Unknown'}</span>" in headline(
        html
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("first", "second"), [("x", "y"), ("y", "x")])
@pytest.mark.parametrize(
    ("other", "expected"), [("NO-GO", "Unknown"), ("Pending", "Unknown"), ("GO", "GO")]
)
def test_simultaneous_readiness(
    local: LocalInputs,
    reverse: bool,
    first: str,
    second: str,
    other: str,
    expected: str,
) -> None:
    dated_run(local, "old", "NO-GO", "2025-01-01T00:00:00Z")
    dated_run(local, first, "GO", "2025-01-01T01:00:00Z")
    dated_run(local, second, other, "2025-01-01T03:00:00+02:00")
    if reverse:
        local.records.reverse()
    local.write_manifest()
    snapshot = load_snapshot(local.manifest)
    assert [r.id for r in snapshot.runs] == ["old", "x", "y"]
    result = headline(render(snapshot))
    assert f">{expected}</span>" in result
    assert "#run-1" not in result
    assert ("#run-2" in result) == ("#run-3" in result)
    if expected == "Unknown":
        assert "conflict" in result.lower()


def test_later_other_gate_does_not_override_readiness(local: LocalInputs) -> None:
    dated_run(local, "pr", "NO-GO", "2025-01-01T03:00:00+02:00")
    dated_run(local, "qa", "GO", "2025-01-01T02:00:00Z", "qa")
    local.write_manifest()
    result = headline(render(load_snapshot(local.manifest)))
    assert ">NO-GO</span>" in result and "#run-1" in result


@pytest.mark.parametrize(
    ("explicit", "duplicate", "expected"),
    [(False, False, 2), (True, False, 3), (False, True, 1), (True, True, 2)],
)
def test_missing_target_identity_and_privacy(
    local: LocalInputs,
    capsys: pytest.CaptureFixture[str],
    explicit: bool,
    duplicate: bool,
    expected: int,
) -> None:
    a = f"{PRIVATE}-a"
    b = a if duplicate else f"{PRIVATE}-b"
    raw: dict[str, Any] = {"run_id": "review"}
    links = []
    if explicit:
        raw["source_identity"] = {
            "independent_qa_report": a,
            "independent_correction_verification": b,
        }
        raw["parent_run_id"] = f"{PRIVATE}-parent"
    else:
        links = [
            {"kind": "reviews", "basis": "finding_id", "run_id": target}
            for target in (a, b)
        ]
    local.record("review.json", raw, links=links)
    local.write_manifest()
    assert local.generate() == 0
    output = capsys.readouterr()
    html = local.output.read_text()
    run = load_snapshot(local.manifest).runs[0]
    assert PRIVATE not in html + output.out + output.err + repr(run.links)
    assert html.count("Unresolved run reference") == expected
    assert f"· {expected} unresolved" in html
    assert [link.target_id for link in run.links] == [None] * expected


START = "2025-01-01T00:00:00Z"
LATER = "2025-01-01T01:00:00Z"


def finding_run(
    local: LocalInputs,
    run_id: str,
    start: str | None,
    state: str,
    *,
    other: str | None = None,
) -> None:
    events = [finding(state)]
    if other:
        events.append({**finding(other), "id": "OTHER", "source_entry": 2})
    local.record(
        f"record-{len(local.records)}.json",
        {
            "run_id": run_id,
            "timing": {"start_utc": start},
            "findings": [event["state"] for event in events],
        },
        findings=events,
    )


def finding_result(html: str, ident: str = "LAYOUT-02") -> tuple[str, int]:
    summary = html.split(f'id="finding-{ident}"')[1].split("</summary>")[0]
    badge = summary.split('class="row-result state ')[1].split(">")[1].split("<")[0]
    count = html.split(" reported closed</small>")[0].rsplit("<small>", 1)[1]
    return badge, int(count)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("opened", "closed"), [("a", "b"), ("b", "a")])
@pytest.mark.parametrize("start", [START, "2024-12-31T19:00:00-05:00"])
def test_finding_tied_conflict(
    local: LocalInputs, reverse: bool, opened: str, closed: str, start: str
) -> None:
    finding_run(local, opened, START, "raised")
    finding_run(local, closed, start, "closure_reported")
    if reverse:
        local.records.reverse()
    local.write_manifest()
    snapshot = load_snapshot(local.manifest)
    assert [run.id for run in snapshot.runs] == ["a", "b"]
    html = render(snapshot)
    history = html.split('id="finding-LAYOUT-02"')[1].split("</details>")[0]
    assert "Reported open" in history and "Reported closed" in history
    assert 'href="#run-1"' in history and 'href="#run-2"' in history
    assert html.count('href="#finding-LAYOUT-02"') == 2
    assert finding_result(html) == ("Unknown", 0)


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([(START, "raised"), (None, "closure_reported")], ("Unknown", 0)),
        ([(START, "closure_reported"), (None, "raised")], ("Unknown", 0)),
        ([(None, "raised"), (None, "closure_reported")], ("Unknown", 0)),
        ([(None, "closure_reported")], ("Unknown", 0)),
        ([(START, "carried_forward")], ("Unknown", 0)),
        ([(START, "raised"), (LATER, "carried_forward")], ("Reported open", 0)),
        (
            [(START, "closure_reported"), (None, "carried_forward")],
            ("Reported closed", 1),
        ),
        (
            [(START, "closure_reported"), (None, "closure_reported")],
            ("Reported closed", 1),
        ),
        (
            [(START, "closure_reported"), (START, "closure_reported")],
            ("Reported closed", 1),
        ),
        ([(LATER, "raised"), (START, "closure_reported")], ("Reported open", 0)),
        ([(LATER, "closure_reported"), (START, "raised")], ("Reported closed", 1)),
        (
            [
                (START, "raised"),
                (START, "closure_reported"),
                (LATER, "correction_reported"),
            ],
            ("Correction reported", 0),
        ),
    ],
)
def test_finding_chronology(
    local: LocalInputs, events: list[tuple[str | None, str]], expected: tuple[str, int]
) -> None:
    for index, (start, state) in enumerate(events):
        finding_run(local, f"run-{index}", start, state)
    local.write_manifest()
    assert finding_result(render(load_snapshot(local.manifest))) == expected


def test_finding_states_are_independent(local: LocalInputs) -> None:
    finding_run(local, "a", START, "raised", other="closure_reported")
    finding_run(local, "b", START, "closure_reported", other="carried_forward")
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    assert finding_result(html) == ("Unknown", 1)
    assert finding_result(html, "OTHER") == ("Reported closed", 1)
    assert "Closure carried forward" in html


def test_static_returns_for_shared_run(local: LocalInputs) -> None:
    local.record(
        "shared.json",
        {"run_id": "shared", "findings": ["one", "two", "three"]},
        findings=[
            finding("raised"),
            {**finding("raised"), "id": "OTHER.1", "source_entry": 2},
            {**finding("correction_reported"), "source_entry": 3},
        ],
    )
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    after_run = html.split('<details class="run">')[1].split("</details>")[1]
    for ident in ("LAYOUT-02", "OTHER.1"):
        assert html.count(f'<summary id="finding-{ident}"') == 1
        assert after_run.count(f'href="#finding-{ident}">Return to {ident}</a>') == 1


def test_resolved_report_aliases_still_count_once(local: LocalInputs) -> None:
    local.record("a.json", {"run_id": "source", "evidence": {"report": "a.md"}})
    local.record(
        "b.json",
        {
            "run_id": "followup",
            "source_identity": {
                "independent_qa_report": "a.md",
                "independent_correction_verification": "./a.md",
            },
        },
    )
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    assert "1 explicit report references · 0 reconstructed · 0 unresolved" in html
    assert html.count("Addresses <a ") == 1
    assert "a.md" not in html


def test_command_chart_uses_pooled_counts_and_timeline_order(
    local: LocalInputs,
) -> None:
    # Averages of per-run percentages would incorrectly give 50%.
    local.record("b.json", {"run_id": "b", "commands": [{}, {}, {}]}, label="Second")
    local.record(
        "a.json",
        {"run_id": "a", "commands": [{"evidence": [PRIVATE, "more", PRIVATE]}]},
        label='One "check" <only>',
    )
    local.record("c.json", {"run_id": "c"}, label="Missing")
    local.record("d.json", {"run_id": "d", "commands": []}, label="Empty")
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    assert PRIVATE not in html
    assert (
        'href="#run-1" aria-label="Run 01, commands with a reference, 1 of 1. One &quot;check&quot; &lt;only&gt;"'
        in html
    )
    assert (
        'href="#run-2" aria-label="Run 02, commands with a reference, 0 of 3. Second"'
        in html
    )
    assert "Run 03, Command count unknown. Missing" in html
    assert "Run 04, No commands. Empty" in html
    assert "<span>25.0%</span>" in html and "<dd>1 of 4</dd>" in html
    assert "Counts from 3 of 4 runs" in html
    assert "<dt>Without</dt><dd>3</dd>" in html
    assert "Evidence inspection is unverified." in html
    assert "--portion:90.000000deg" in html
    assert "--filled:25.00000%;--missing:0.00000%" in html
    assert "--filled:0.00000%;--missing:75.00000%" in html


@pytest.mark.parametrize(
    ("fields", "expected", "sources"),
    [({}, "Unknown", 0), ({"commands": []}, "0 of 0", 1)],
)
def test_no_percentage_without_denominator(
    local: LocalInputs, fields: dict[str, Any], expected: str, sources: int
) -> None:
    local.record("sample.json", {"run_id": "sample", **fields})
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    summary = html.split('id="coverage"')[1].split("</section>")[0]
    assert f"<dd>{expected}</dd>" in summary
    assert f"Counts from {sources} of 1 run" in summary
    assert "%" not in summary and "--portion" not in summary


def test_dashboard_navigation_and_large_workflow(local: LocalInputs) -> None:
    for index in range(100):
        local.record(
            f"{index}.json",
            {"run_id": f"record-{index:02}", "commands": [{"evidence": [PRIVATE]}]},
            label="Long " * 36,
        )
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    assert PRIVATE not in html
    nav = html.split("<nav ")[1].split("</nav>")[0]
    for target in ("main", "timeline", "findings", "evidence"):
        assert f'href="#{target}"' in nav
        assert html.count(f'id="{target}"') == 1
    for index in range(1, 101):
        assert f'href="#run-{index}" aria-label="Run {index:02},' in html
        assert html.count(f'id="run-{index}"') == 1
    assert "<dd>100 of 100</dd>" in html and "<span>100.0%</span>" in html
    assert "default-src 'none'" in html
    assert "url(" not in html and "<script" not in html and "src=" not in html


def test_finding_wrap_preserves_escaped_text(local: LocalInputs) -> None:
    local.record(
        "a.json",
        {"run_id": "example", "findings": [PRIVATE]},
        findings=[finding("raised", summary="Keep <unknown_code> & punctuation")],
    )
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    assert html.count("Keep &lt;unknown_<wbr>code&gt; &amp; punctuation") == 2
    assert PRIVATE not in html


def test_six_run_reference_coverage(local: LocalInputs) -> None:
    counts = [(10, 16), (15, 15), (11, 15), (13, 13), (9, 11), (7, 7)]
    for i, (linked, total) in enumerate(counts):
        commands = [{"evidence": [PRIVATE]}] * linked + [{}] * (total - linked)
        local.record(f"{i}.json", {"run_id": f"run-{i}", "commands": commands})
    local.write_manifest()
    html = render(load_snapshot(local.manifest))
    assert PRIVATE not in html
    assert "<dd>65 of 77</dd>" in html and "<span>84.4%</span>" in html
    assert "<dt>Without</dt><dd>12</dd>" in html
    assert "Counts from 6 of 6 runs" in html
    for refs, count in counts:
        assert f"<span>{refs}/{count}</span>" in html
