"""Build pinned synthetic inputs in pytest-owned directories."""

import hashlib
import json
from pathlib import Path

from harness.observatory.importer import load_snapshot
from harness.observatory.report import render

PRIVATE = "SYNTHETIC-PRIVATE"
SIX = [(10, 16), (15, 15), (11, 15), (13, 13), (9, 11), (7, 7)]
LONG_NAME = (
    "Offline inventory reconciliation across seasonal storefronts and warehouse regions"
)
SUMMARIES = [
    "Missing item description",
    "Unclear delivery estimate",
    "Check the item reference",
    "Stock level unavailable",
    "Shipping status unknown_code requires review",
]
# The first four findings share a correction. The fifth has its second
# event on run five, after a separate review.
EVENTS = {
    1: ("raised", range(1, 5)),
    3: ("correction_reported", range(1, 5)),
    4: ("raised", [5]),
    5: ("closure_reported", [5, 1, 2, 3, 4]),
    6: ("carried_forward", [5]),
}


def run_label(n):
    return {4: "Shipping quote validation review", 5: "Shipping confirmation"}.get(
        n, f"Review {n}"
    )


def report(
    directory: Path, counts: list[tuple[int, int] | None], *, long=False
) -> Path:
    # Wrapped labels on both events exercise the WebKit Back regression.
    records = []
    for n, count in enumerate(counts, 1):
        state, ids = EVENTS.get(n, ("", []))
        findings = []
        for entry, number in enumerate(ids, 1):
            summary = SUMMARIES[number - 1]
            if long:
                summary += " when processing unknown_code in a multi-region shipping quote with several available carriers."
            findings.append(
                {
                    "id": f"CASE-0{number}",
                    "source_entry": entry,
                    "summary": summary,
                    "severity": "medium",
                    "state": state,
                }
            )
        raw: dict[str, object] = {
            "schema_version": "1.0",
            "run_id": f"{PRIVATE}-{n}",
            "timing": {"start_utc": f"2026-01-{n:02}T12:00:00Z"},
            "task": PRIVATE,
            "findings": [PRIVATE] * len(findings),
            "recommendation": "GO",
        }
        if count is not None:
            linked, total = count
            raw["commands"] = [
                {
                    "command": PRIVATE,
                    "evidence": [PRIVATE, PRIVATE + ".log"] if i < linked else [],
                }
                for i in range(total)
            ]
        source = directory / f"record-{n}.json"
        data = json.dumps(raw).encode()
        source.write_bytes(data)
        records.append(
            {
                "path": source.name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "label": run_label(n),
                "gate": "pr_readiness",
                "findings": findings,
            }
        )
    manifest = directory / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "workflow_id": "warehouse",
                "workflow_name": LONG_NAME if long else "Inventory review",
                "source_root": ".",
                "records": records,
            }
        )
    )
    html = render(load_snapshot(manifest))
    assert PRIVATE not in html
    output = directory / "report.html"
    output.write_text(html, encoding="utf-8")
    return output
