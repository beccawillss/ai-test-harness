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


# Fixed paths only. Every navigation link has a text label independent of its icon.
ICONS = {
    "main": "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    "timeline": "M2 12h4l3-7 5 14 3-7h5",
    "findings": "M5 21V3h8l1 2h6v9h-6l-1-2H5",
    "evidence": "M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h3",
    "cycles": "M3 12V9l3-4h14l-3-3m3 3-3 3 M21 12v3l-3 4H4l3 3m-3-3 3-3",
}


def _icon(name: str) -> str:
    return (
        '<svg aria-hidden="true" class="icon" viewBox="0 0 24 24">'
        f'<path d="{ICONS[name]}"/></svg>'
    )


def _navigation() -> str:
    sections = (
        ("main", "Overview"),
        ("timeline", "Runs"),
        ("findings", "Findings"),
        ("evidence", "Evidence"),
    )
    links = "".join(
        f'<a href="#{target}" title="{title}">{_icon(target)}<span>{title}</span></a>'
        for target, title in sections
    )
    return (
        '<nav aria-label="Report sections">'
        '<span aria-hidden="true" class="orbit"></span>'
        f'{links}<svg class="stars" aria-hidden="true" viewBox="0 0 60 160">'
        '<path d="M30 150 53 117 21 85 42 61 50 28"/>'
        '<path d="M21 78l1 6 5 1-5 1-1 6-1-6-5-1 5-1Z"/>'
        '<circle cx="30" cy="150" r="1.6"/><circle cx="53" cy="117" r="1.6"/>'
        '<circle cx="42" cy="61" r="1.5"/><circle cx="50" cy="28" r="2"/>'
        "</svg></nav>"
    )


def _coverage_chart(runs: tuple[Run, ...]) -> str:
    # The importer provides both counts together. A missing list has no denominator.
    known = [run.coverage for run in runs if run.coverage.commands is not None]
    total = sum(item.commands or 0 for item in known)
    linked = sum(item.commands_with_reference or 0 for item in known)
    coverage = f"{linked:,} of {total:,}" if known else "Unknown"
    largest = max((item.commands or 0 for item in known), default=0)
    step = max(1, (largest + 3) // 4)
    axis = "".join(f"<span>{tick * step:,}</span>" for tick in range(4, -1, -1))
    bars = []
    for index, run in enumerate(runs, 1):
        count = run.coverage.commands
        refs = run.coverage.commands_with_reference
        if count is None or refs is None:
            value, label = "Unknown", "Command count unknown"
            filled = missing = 0.0
        else:
            value = f"{refs:,}/{count:,}" if count else "0"
            label = (
                f"commands with a reference, {refs:,} of {count:,}"
                if count
                else "No commands"
            )
            filled = 100 * refs / (4 * step)
            missing = 100 * (count - refs) / (4 * step)
        bars.append(f"""<li>
          <a href="#run-{index}" aria-label="Run {index:02}, {label}. {escape(run.label)}">
            <span class="bar" style="--filled:{filled:.5f}%;--missing:{missing:.5f}%">
              <span>{value}</span></span>
            <span>Run {index:02}</span>
          </a>
        </li>""")
    if total:
        ratio = linked / total
        # Move long counts below the ring instead of overlapping its inner edge.
        ring = "ring" if total < 1000 else "ring large"
        graphic = f"""<div class="{ring}" style="--portion:{360 * ratio:.6f}deg">
          <span>{ratio:.1%}</span></div>"""
        legend = f"""<dl class="split">
          <div><dt>With a reference</dt><dd>{linked:,}</dd></div>
          <div><dt>Without</dt><dd>{total - linked:,}</dd></div></dl>"""
    else:
        graphic = ""
        legend = (
            "<p>No commands recorded.</p>" if known else "<p>Counts unavailable.</p>"
        )
    layout = "list" if len(runs) > 8 or largest > 999 or not total else "plot"
    unit = "run" if len(runs) == 1 else "runs"
    return f"""<div class="charts">
      <section class="panel" aria-labelledby="by-run">
        <div class="panel-head"><h2 id="by-run">Command references by run</h2>
          <p class="legend"><span>With a reference</span><span>Without</span></p></div>
        <div class="series {layout}">
          <div class="axis" aria-hidden="true">{axis}</div>
          <ol>{"".join(bars)}</ol>
        </div>
      </section>
      <section class="panel coverage" aria-labelledby="coverage">
        <h2 id="coverage">Reference coverage</h2>
        <div class="distribution">
          <div>{graphic}<dl><dt>Command reference coverage</dt><dd>{coverage}</dd></dl></div>
          {legend}
        </div>
        <p>Counts from {len(known)} of {len(runs)} {unit}. Evidence inspection is unverified.</p>
      </section>
    </div>"""


def _decision(value: Decision) -> str:
    return f'<span class="decision {value}">{DECISION[value]}</span>'


def _run_rows(
    number: int, run: Run, anchors: dict[str, str], labels: dict[str, str]
) -> str:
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
        '<h3>Run links</h3><ul class="plain">' + "".join(links) + "</ul>"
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
        '<h3>Reported checks</h3><ul class="plain">' + "".join(checks) + "</ul>"
        if checks
        else ""
    )
    notes = "".join(f"<li>{escape(note)}</li>" for note in run.review_notes)
    note_section = (
        f'<h3>Scope notes</h3><ul class="plain">{notes}</ul>' if notes else ""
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
        <span class="number">{number:02}</span>
        <strong>{escape(run.label)}</strong><small>{start_time}</small>
        <span class="gate">{GATE[run.outcome.gate]}</span>
        {_decision(run.outcome.recommendation)}
      </summary>
      <div class="detail">
        <p class="eyebrow">{STAGE[run.stage]} · {ROLE[run.role]}</p>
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


def _summary(text: str) -> str:
    """Allow narrow screens to break underscored terms without changing copied text."""
    return escape(text).replace("_", "_<wbr>")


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
          <p>{_summary(event.summary)}</p>
          <small>{DECISION[run.outcome.recommendation]} · {GATE[run.outcome.gate]}</small>
          {verification}
        </li>""")
    return f"""<li><details class="finding">
      <summary id="finding-{escape(first.id)}" tabindex="0">
        <span class="row-copy"><span class="eyebrow">{escape(first.id)} · {(severity or "Unknown severity").capitalize()}</span>
          <strong>{_summary(first.summary)}</strong></span>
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
    roles: Counter[str] = Counter(run.role for run in runs.values())
    role_summary = " · ".join(
        f"{roles[key]} {label}"
        for key, label in (
            ("primary", "primary"),
            ("reviewer", "QA"),
            ("other", "other"),
        )
        if roles[key]
    )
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
    run_rows = "".join(
        _run_rows(i, run, anchors, labels) for i, run in enumerate(runs.values(), 1)
    )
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
  <div class="shell">
  {_navigation()}
  <main id="main" tabindex="-1">
    <header>
      <div><h1>Agent <em>Observatory</em></h1><p id="workflow">{escape(snapshot.workflow_name)}</p></div>
      <span class="local">{_icon("evidence")}Local snapshot</span>
    </header>
    <div class="overview">
      <dl class="metrics" aria-label="Counts derived from the imported records and mappings">
        <div><dt aria-hidden="true">{_icon("timeline")}</dt><dt>Recorded runs</dt><dd>{len(runs)}</dd><dd><small>{role_summary}</small></dd></div>
        <div><dt aria-hidden="true">{_icon("findings")}</dt><dt>Named findings</dt><dd>{len(findings)}</dd><dd><small>{closed} reported closed</small></dd></div>
        <div><dt aria-hidden="true">{_icon("cycles")}</dt><dt>Correction cycles</dt><dd>{cycles}</dd><dd><small>Corrections with linked follow-up</small></dd></div>
      </dl>
      <section class="readiness" aria-labelledby="latest">
        <span class="orbit" aria-hidden="true"></span>
        <h2 class="eyebrow" id="latest">Latest reported decision</h2>
        <div class="result">{readiness}</div>
        <small>Owner acceptance, hosted CI and merge status are unverified in this snapshot.</small>
      </section>
    </div>
    {_coverage_chart(snapshot.runs)}
    <div class="columns">
      <section class="panel" aria-labelledby="timeline">
        <div class="panel-head"><h2 id="timeline" tabindex="-1">Run history</h2><p>{breakdown} across their reported gates.</p></div>
        <ol class="rows">{run_rows}</ol>
      </section>
      <section class="panel" aria-labelledby="findings">
        <div class="panel-head"><h2 id="findings" tabindex="-1">Finding history</h2><p>{closed} reported closed</p></div>
        {finding_body}
      </section>
    </div>
    <section class="panel evidence-panel" aria-labelledby="evidence">
      <div class="panel-head"><h2 id="evidence" tabindex="-1">Evidence quality</h2><p>One workflow assigned by manifest. Counts come from the imported records and reviewed mappings. The check outcomes and finding events are agent-reported.</p></div>
      <dl>
        <div><dt>Run links</dt><dd>{explicit} explicit report references · {reconstructed} reconstructed · {len(links) - len(resolved)} unresolved
          <small>{parents} reported parent IDs</small></dd></div>
        <div><dt>Finding entries</dt><dd>{narratives} · {len(findings)} named findings</dd></div>
        <div><dt>Recorded timing</dt><dd>{intervals} of {len(runs)} runs have an interval<small>Full runtime and active work time are unknown.</small></dd></div>
        <div><dt>Skill declarations</dt><dd>{skills} of {len(runs)} runs<small>Activation, reviewer independence and boundary enforcement are unverified.</small></dd></div>
        <div><dt>Evidence inspection</dt><dd>Unverified<small>References are pointers copied from the source records.</small></dd></div>
        <div><dt>Execution measurement</dt><dd>{sum(run.execution.model_variant is not None for run in runs.values())} exact model variants · {token_runs} runs with tokens · {sum(run.execution.cost is not None for run in runs.values())} with cost<small>Missing values are unknown.</small></dd></div>
      </dl>
    </section>
    <footer>Agent Observatory · Snapshot schema {snapshot.schema_version}</footer>
  </main>
  </div>
</body>
</html>
"""
