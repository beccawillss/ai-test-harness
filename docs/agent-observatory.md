# Agent Observatory

Create a local, offline snapshot of an agent workflow with the Harness locked
environment from the [development setup](../README.md#development). From the
checkout root, run:

```sh
PYTHONPATH=src .venv/bin/python -m harness.observatory \
  --manifest reports/agent-observatory/manifest.json \
  --output reports/agent-observatory/index.html
```

Open the HTML file directly in a browser. The report needs no server or JavaScript.
The left navigation links to the overview, runs, findings and evidence quality.
On narrow screens the rail keeps its icons and accessible link names. The report
uses the system appearance and locally installed fonts with system fallbacks.
It makes no network requests. No font installation is required.

Select a bar to reach its numbered run, or open a finding and follow an event
link to the corresponding run. After closing the run, Tab to **Return to** and the finding
ID. A shared run has a link for each finding. Browser Back can restore the
scroll position while leaving focus on an off-screen run.

## Reading the dashboard

Each bar shows command entries for one run. The solid section counts entries
with at least one reference, and hatching marks entries without one. The total
percentage pools entries across runs with supplied counts. A command with
multiple references contributes once. This measures the availability of
pointers. Whether anyone checked the evidence remains unverified.

A missing command list shows **Unknown** and contributes no counts. An empty
list contributes zero commands and counts as a reporting run. With no commands
in the denominator the report omits the percentage. Narrow layouts and longer
histories use horizontal bars. The numbers and links remain available in text.

Gate recommendations and closure reports are agent assertions. Task completion
is separate. The headline uses the latest dated PR-readiness start, comparing
instants across time zones. An unclear verdict at that instant yields Unknown.
Simultaneous records must agree to establish a decision. IDs order the timeline
only. Bare GO, NO-GO and CONDITIONAL GO and supported legacy statements for the
mapped gate are recognised. Review other wording as unresolved.

Each finding uses the latest dated run start among its open, correction and
closure reports. Reports at that instant must agree. An undated report could
be newer, so it must agree too. A disagreement or the absence of any dated
report gives **Unknown**. A later dated report can supersede an earlier tie
or reopen a finding. Carried-forward entries appear only in the history.
Only findings whose current state is **Reported closed** count toward the total.

## Prepare the private manifest

Use manifest schema version `1`. Keep real manifests and reports in the ignored
`reports/` directory or another private durable location. Keep original records
in place. The manifest explicitly assigns the workflow. `source_root` may be an
absolute path or a directory relative to the manifest. The importer accepts
root-relative `.json` record paths with no symlink components. Pin each input
using SHA-256 from its approved source bytes. The manifest and each input have a
512 KiB limit, and each manifest lists at most 100 records.

```json
{
  "schema_version": 1,
  "workflow_id": "example-workflow",
  "workflow_name": "Example layout review",
  "source_root": "./inputs",
  "records": [
    {
      "path": "agent-run.json",
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
      "label": "Initial layout review",
      "role": "reviewer",
      "stage": "qa",
      "task_status": "completed",
      "gate": "pr_readiness"
    }
  ]
}
```

The hash above is a placeholder. Find the full mapping fields in
[the Observatory models](../src/harness/observatory/models.py). Use short,
privacy-reviewed labels, finding summaries and scope notes. `source_entry` in a
finding or reported check is the one-based index in the source `findings` or
`commands` list. The `clock_to_evidence_assembly` flag records a reviewed mapping
of the source timing basis. Explicit report references are matched to declared
report names without opening the referenced files. Use `links` for reviewed
reconstructions and supply their basis. Missing targets appear as unresolved.
Within each run, count an exact repeat of the same relationship kind, basis
and resolved run once. For missing targets use the original ID or report
pointer when identifying exact repeats. Distinct missing targets count
separately even though the report hides their values.

### Owner checklist before import

Pins establish which bytes were read. The owner reviews the meaning of the mappings.

- Verify the resolved source root, intended workflow and approved record pins.
- Check the subject, direction, target and basis of each relationship against
  the relevant records, including reconstructed links.
- Match each reported closure to supporting evidence in the cited entry.
  Check that carried-forward findings have an earlier closure and do not
  count them as fresh verification.
- Confirm the command positions and counts, keeping passes and expected
  failures separate.
- Review all displayed text for privacy, including workflow and run labels,
  finding IDs and summaries, check labels and notes.

The HTML projects reviewed labels, typed fields, counts and opaque evidence
IDs. The imported record claims remain agent-reported. The source record ID,
source hash, raw narrative, command text and evidence paths stay out of the HTML.
Reference coverage counts command entries with one or more pointers. The
workflow timeline retains the scope of each decision and the finding history
retains the source of each status claim.

Repeat imports of the same manifest and pinned inputs produce identical HTML.
Validation errors identify the manifest field or input number. Failed imports
preserve an existing report at the output path.
