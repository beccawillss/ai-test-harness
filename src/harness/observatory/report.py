"""Render the snapshot's approved presentation fields as inert, offline HTML."""

from collections import Counter, defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

from .models import Decision, FindingEvent, FindingState, Run, Snapshot

DECISION = {
    "go": "GO",
    "no_go": "NO-GO",
    "conditional_go": "CONDITIONAL GO",
    "unknown": "Unknown",
}
GATE = {
    "qa": "Chapter QA",
    "correction_verification": "Correction verification",
    "focused_confirmation": "Focused confirmation",
    "pr_readiness": "PR readiness",
    "unknown": "Gate unknown",
}
ROLE = {
    "primary": "Primary agent",
    "reviewer": "QA reviewer role",
    "other": "Other role",
}
STAGE = {
    "implementation": "Implementation",
    "qa": "QA",
    "correction": "Correction",
    "correction_verification": "Correction verification",
    "other": "Other stage",
}
EVENT = {
    "raised": "Reported open",
    "correction_reported": "Correction reported",
    "closure_reported": "Reported closed",
    "carried_forward": "Closure carried forward",
    "unknown": "Unknown",
}
VERIFICATION = {
    "unverified": "Verification unconfirmed",
    "follow_up_reported": "Follow-up verification reported",
    "independently_verified": "Independently verified",
    "owner_confirmed": "Owner confirmed",
}
LINK = {
    "addresses": "Addresses",
    "reviews": "Reviews",
    "verifies": "Verifies",
    "parent": "Parent",
}
BASIS = {
    "report_reference": "Explicit report reference",
    "finding_id": "Reconstructed · finding ID",
    "handoff_context": "Reconstructed · handoff context",
    "reported_id": "Reported run ID",
}


def _decision(value: Decision) -> str:
    return f'<span class="decision {value}">{DECISION[value]}</span>'


def _run_rows(run: Run, anchors: dict[str, str], labels: dict[str, str]) -> str:
    start = run.execution.start
    end = run.execution.end
    start_time = (
        f'<time datetime="{start.isoformat()}">{start:%d %b %H:%M:%S} UTC</time>'
        if start
        else "Start unknown"
    )
    end_time = (
        f'<time datetime="{end.isoformat()}">{end:%d %b %H:%M:%S} UTC</time>'
        if end
        else "Unknown"
    )
    seconds = run.execution.recorded_seconds
    duration = f"{seconds:,} s" if seconds is not None else "Unknown"
    basis = (
        "First recorded clock reading through evidence assembly"
        if run.execution.clock_to_evidence_assembly
        else "Recorded interval basis unavailable in this view"
    )
    links = []
    for link in run.links:
        target = (
            f'<a href="#{anchors[link.target_id]}">{escape(labels[link.target_id])}</a>'
            if link.target_id in anchors
            else "Unresolved run reference"
        )
        links.append(
            f"<li>{LINK[link.kind]} {target}<small>{BASIS[link.basis]}</small></li>"
        )
    link_section = (
        '<h4>Run links</h4><ul class="plain">' + "".join(links) + "</ul>"
        if links
        else ""
    )

    checks = []
    for check in run.checks:
        results = []
        if check.passed is not None:
            results.append(f"{check.passed:,} passed")
        if check.expected_failures is not None:
            results.append(
                f"{check.expected_failures:,} expected "
                + ("failure" if check.expected_failures == 1 else "failures")
            )
        ids = ", ".join(check.evidence_ids)
        note = " · ".join(results + ([f"References {ids}"] if ids else []))
        checks.append(f"<li>{escape(check.label)}<small>{note}</small></li>")
    check_section = (
        '<h4>Reported checks</h4><ul class="plain">' + "".join(checks) + "</ul>"
        if checks
        else ""
    )
    notes = "".join(f"<li>{escape(note)}</li>" for note in run.review_notes)
    note_section = (
        f'<h4>Scope notes</h4><ul class="plain">{notes}</ul>' if notes else ""
    )
    refs = run.coverage.ids
    reference_section = (
        f'<details class="references"><summary>{len(refs)} opaque reference IDs</summary>'
        f"<p>{', '.join(refs)}</p></details>"
        if refs
        else ""
    )
    skill = (
        "Present. Activation unverified."
        if run.execution.skill and run.execution.skill.name
        else "Unknown"
    )
    coverage = (
        f"{run.coverage.commands_with_reference} / {run.coverage.commands}"
        if run.coverage.commands is not None
        else "Unknown"
    )
    # Keep return paths in the tab order even after the run is collapsed.
    returns = "".join(
        f'<a href="#finding-{ident}">Return to {ident}</a>'
        for ident in dict.fromkeys(escape(event.id) for event in run.findings)
    )
    return_links = f'<div class="returns">{returns}</div>' if returns else ""
    return f"""<li><details class="run">
      <summary id="{anchors[run.id]}">
        <span class="row-copy"><span class="eyebrow">{STAGE[run.stage]} · {ROLE[run.role]}</span>
          <strong>{escape(run.label)}</strong><small>{start_time}</small></span>
        <span class="row-result">{_decision(run.outcome.recommendation)}<small>{GATE[run.outcome.gate]}</small></span>
      </summary>
      <div class="detail">
        <dl>
          <div><dt>Task status</dt><dd>{run.outcome.task_status.capitalize()}</dd></div>
          <div><dt>Recorded end</dt><dd>{end_time}</dd></div>
          <div><dt>Recorded interval</dt><dd>{duration}<small>{basis}</small></dd></div>
          <div><dt>Command reference coverage</dt><dd>{coverage}</dd></div>
          <div><dt>Skill declaration</dt><dd>{skill}</dd></div>
        </dl>
        {link_section}{check_section}{note_section}{reference_section}
      </div>
    </details>{return_links}</li>"""


def _current_state(events: list[FindingEvent], runs: dict[str, Run]) -> str:
    dated: dict[datetime, set[FindingState]] = defaultdict(set)
    undated: set[FindingState] = set()
    for event in events:
        if event.state == "carried_forward":
            continue
        start = runs[event.run_id].execution.start
        if start is None:
            undated.add(event.state)
        else:
            dated[start].add(event.state)

    if not dated:
        return "unknown"
    # Any undated event could be later than the latest dated reports.
    possible = dated[max(dated)] | undated
    return next(iter(possible)) if len(possible) == 1 else "unknown"


def _finding_rows(
    events: list[FindingEvent],
    state: str,
    runs: dict[str, Run],
    anchors: dict[str, str],
) -> str:
    first = events[0]
    severity = next(
        (event.severity for event in reversed(events) if event.severity), None
    )
    history = []
    for event in events:
        run = runs[event.run_id]
        verification = (
            f"<small>{VERIFICATION[event.verification]}</small>"
            if event.state == "closure_reported"
            else ""
        )
        history.append(f"""<li>
          <span class="eyebrow">{EVENT[event.state]}</span>
          <a href="#{anchors[run.id]}">{escape(run.label)}</a>
          <p>{escape(event.summary)}</p>
          <small>{DECISION[run.outcome.recommendation]} · {GATE[run.outcome.gate]}</small>
          {verification}
        </li>""")
    return f"""<li><details class="finding">
      <summary id="finding-{escape(first.id)}" tabindex="0">
        <span class="row-copy"><span class="eyebrow">{escape(first.id)} · {(severity or "Unknown severity").capitalize()}</span>
          <strong>{escape(first.summary)}</strong></span>
        <span class="row-result state {state}">{EVENT[state]}</span>
      </summary>
      <ol class="history">{"".join(history)}</ol>
    </details></li>"""


def _readiness(snapshot: Snapshot, anchors: dict[str, str]) -> str:
    by_start: dict[datetime, list[Run]] = defaultdict(list)
    for run in snapshot.runs:
        if run.outcome.gate == "pr_readiness" and run.execution.start is not None:
            by_start[run.execution.start].append(run)
    current = by_start[max(by_start)] if by_start else []
    decisions = {run.outcome.recommendation for run in current}
    decision = next(iter(decisions)) if len(decisions) == 1 else "unknown"
    if not current:
        note = "No dated readiness recommendation is available in the imported records."
    else:
        sources = ", ".join(
            f'<a href="#{anchors[run.id]}">{escape(run.label)}</a>' for run in current
        )
        note = (
            f"Conflicting recommendations at the same time from {sources}"
            if len(decisions) > 1
            else f"Reported by {sources}"
        )
    return f"{_decision(decision)} <span>PR readiness</span><p>{note}</p>"


def render(snapshot: Snapshot) -> str:
    """Project approved labels and measurements. Source strings stay off the page."""
    runs = {run.id: run for run in snapshot.runs}
    anchors = {run_id: f"run-{index}" for index, run_id in enumerate(runs, 1)}
    labels = {run.id: run.label for run in runs.values()}
    findings: dict[str, list[FindingEvent]] = defaultdict(list)
    for run in runs.values():
        for event in run.findings:
            findings[event.id].append(event)

    links = [link for run in runs.values() for link in run.links]
    resolved = [link for link in links if link.target_id in runs]
    explicit = sum(link.basis == "report_reference" for link in resolved)
    reconstructed = sum(
        link.basis in {"finding_id", "handoff_context"} for link in resolved
    )
    parents = sum(link.kind == "parent" for link in links)
    cycles = len(
        {
            link.target_id
            for link in resolved
            if link.kind == "verifies"
            and link.target_id is not None
            and runs[link.target_id].stage == "correction"
        }
    )
    decisions = Counter(run.outcome.recommendation for run in runs.values())
    states = {ident: _current_state(events, runs) for ident, events in findings.items()}
    closed = sum(state == "closure_reported" for state in states.values())
    commands = sum(run.coverage.commands or 0 for run in runs.values())
    referenced = sum(run.coverage.commands_with_reference or 0 for run in runs.values())
    command_sources = sum(run.coverage.commands is not None for run in runs.values())
    coverage = f"{referenced:,} of {commands:,}" if command_sources else "Unknown"
    skills = sum(
        bool(run.execution.skill and run.execution.skill.name) for run in runs.values()
    )
    intervals = sum(run.execution.recorded_seconds is not None for run in runs.values())
    token_runs = sum(
        any(value is not None for value in (tokens.input, tokens.output, tokens.total))
        for run in runs.values()
        if (tokens := run.execution.tokens) is not None
    )
    known_entries = [
        run.narrative_entries
        for run in runs.values()
        if run.narrative_entries is not None
    ]
    narratives = (
        f"{sum(known_entries)} narrative entries"
        if known_entries
        else "Narrative count unknown"
    )
    readiness = _readiness(snapshot, anchors)
    breakdown = " · ".join(
        f"{decisions[decision]} {DECISION[decision]}"
        for decision in ("go", "no_go", "conditional_go", "unknown")
        if decisions[decision]
    )
    run_rows = "".join(_run_rows(run, anchors, labels) for run in runs.values())
    finding_rows = "".join(
        _finding_rows(events, states[ident], runs, anchors)
        for ident, events in findings.items()
    )
    finding_body = (
        f'<ul class="rows">{finding_rows}</ul>'
        if finding_rows
        else "<p>No mapped named findings.</p>"
    )
    css = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
  <title>Agent Observatory · {escape(snapshot.workflow_name)}</title>
  <style>{css}</style>
</head>
<body>
  <a class="skip" href="#main">Skip to report</a>
  <header class="masthead"><div class="shell">
    <span class="brand">Agent Observatory</span><span class="local">Local snapshot</span>
  </div></header>
  <main class="shell" id="main">
    <section class="hero" aria-labelledby="workflow">
      <div>
        <p class="eyebrow">Workflow</p>
        <h1 id="workflow">{escape(snapshot.workflow_name)}</h1>
        <p>Run history, QA findings and the evidence available for this workflow.</p>
      </div>
      <div class="readiness">
        <p class="eyebrow">Latest reported decision</p>
        <div class="result">{readiness}</div>
        <small>Owner acceptance, hosted CI and merge status are unverified in this snapshot.</small>
      </div>
    </section>
    <dl class="metrics" aria-label="Counts derived from the imported records and mappings">
      <div><dt>Recorded runs</dt><dd>{len(runs)}</dd><small>One workflow assigned by manifest</small></div>
      <div><dt>Named findings</dt><dd>{len(findings)}</dd><small>{closed} reported closed</small></div>
      <div><dt>Correction cycles</dt><dd>{cycles}</dd><small>Corrections with linked follow-up</small></div>
      <div><dt>Command reference coverage</dt><dd>{coverage}</dd><small>From {command_sources} of {len(runs)} runs</small></div>
    </dl>
    <div class="columns">
      <section class="panel" aria-labelledby="timeline">
        <div class="panel-head"><h2 id="timeline">Run timeline</h2><p>{breakdown} across their reported gates.</p></div>
        <ol class="rows">{run_rows}</ol>
      </section>
      <section class="panel" aria-labelledby="findings">
        <div class="panel-head"><h2 id="findings">Finding history</h2><p>Open a finding to trace its reported status through the runs.</p></div>
        {finding_body}
      </section>
    </div>
    <section class="panel evidence-panel" aria-labelledby="evidence">
      <div class="panel-head"><h2 id="evidence">Evidence quality</h2><p>Counts come from the imported records and reviewed mappings. The check outcomes and finding events are agent-reported.</p></div>
      <dl>
        <div><dt>Run links</dt><dd>{explicit} explicit report references · {reconstructed} reconstructed · {len(links) - len(resolved)} unresolved</dd>
          <small>{parents} reported parent IDs</small></div>
        <div><dt>Finding entries</dt><dd>{narratives} · {len(findings)} named findings</dd></div>
        <div><dt>Recorded timing</dt><dd>{intervals} of {len(runs)} runs have an interval</dd><small>Full runtime and active work time are unknown.</small></div>
        <div><dt>Skill declarations</dt><dd>{skills} of {len(runs)} runs</dd><small>Activation, reviewer independence and boundary enforcement are unverified.</small></div>
        <div><dt>Evidence inspection</dt><dd>Unverified</dd><small>References are pointers copied from the source records.</small></div>
        <div><dt>Execution measurement</dt><dd>{sum(run.execution.model_variant is not None for run in runs.values())} exact model variants · {token_runs} runs with tokens · {sum(run.execution.cost is not None for run in runs.values())} with cost</dd><small>Missing values are unknown.</small></div>
      </dl>
    </section>
    <footer>Agent Observatory · Snapshot schema {snapshot.schema_version}</footer>
  </main>
</body>
</html>
"""
