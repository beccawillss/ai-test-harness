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

## Browser regression tests

Ordinary pytest discovery starts in `tests/`. The separate
[`browser_tests/`](../browser_tests/) suite uses the optional `browser` group.
From a fresh checkout with uv, install the locked dependencies and Chromium,
then check discovery and run the focused suite.

```sh
uv sync --locked --no-install-project
UV_PROJECT_ENVIRONMENT="$PWD/.venv" uv sync --project browser_tests --locked --only-group browser --inexact
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.venv/browsers"
.venv/bin/python -m playwright install chromium
PYTHONPATH=src .venv/bin/python -m pytest --collect-only -q browser_tests
PYTHONPATH=src .venv/bin/python -m pytest -q -s browser_tests
```

The canary verifier checks every registry package in the root lock. The
browser group therefore has its own `browser_tests/uv.lock`. The second
sync installs that group into the same checkout environment. Its
`--inexact` flag preserves the ordinary locked dependencies.

Keep the export in the same shell for installation and testing. On Linux
use `install --with-deps` if system libraries are missing. Installation can
require downloads. Discovery launches the selected engine and fails if it
is unavailable. An empty selection also returns a nonzero status.

For all three engines, continue in that shell.

```sh
.venv/bin/python -m playwright install firefox webkit
(
  set -e
  for engine in chromium firefox webkit; do
    OBS_BROWSER="$engine" PYTHONPATH=src .venv/bin/python -m pytest -q -s browser_tests
  done
)
```

To qualify the assertions separately, run the explicit module in Chromium.

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q -s browser_tests/qualify.py
```

Each control checks the clean report, changes one behaviour in a disposable
HTML copy, requires a specific assertion failure and checks the original
again. The controls cover segment height, missing stripes, a false solid
segment, a duplicate run number, clipping of finding text and the chart,
focus clearance, opacity, obstruction, contrast, clipping and a wrong return
link. They also hide run labels and make a command value transparent.
A separate probe runs the CI command in disposable checkouts with nested
assertions, browser errors, chained exceptions and a path on the page. It
checks exit statuses, console output and the entire diagnostic directory.
It also checks that local capture errors preserve the primary failure.
Qualification stays outside routine discovery.

### Maintaining the browser lock

Change browser requirements in `browser_tests/pyproject.toml`. Refresh
with `uv lock --project browser_tests` (use `--upgrade-package playwright`
for a targeted Playwright refresh within the allowed range). Review that
project and its lock together, including transitive changes. Leave the root
lock, root dependencies and canary verifier unchanged. From the checkout root
run the following checks.

```sh
uv lock --check
uv lock --project browser_tests --check
uv sync --locked --no-install-project
UV_PROJECT_ENVIRONMENT="$PWD/.venv" uv sync --project browser_tests --locked --only-group browser --inexact
uv pip check
PYTHONPATH=src .venv/bin/python -m pytest -q \
  tests/test_canary_runtime_v3.py::test_dependency_check_matches_selected_harness_lock_only \
  tests/test_canary_runtime_v3.py::test_dependency_lock_installed_versions
```

Reinstall all three engines using the same browser path and updated
Playwright. Repeat discovery, the three-engine loop and Chromium
qualification above. Check the browser workflow and installed wheel for
isolation. Restore the ordinary environment with
`uv sync --locked --no-install-project` and repeat the canary checks.

### Coverage and investigation

[Observatory browser regression](../.github/workflows/observatory-browser.yml)
runs Chromium on relevant pull requests into main. Pushes to main and manual
runs cover Chromium, Firefox and Playwright WebKit. Path filters on pull
requests and pushes cover the Observatory, harness package initialization,
its Python test module, browser tests and fixtures, dependency and Python
configuration, and this browser workflow. Harness CI runs independently.

The tests import synthetic records and open the generated HTML using local
file URLs. Page scripts and networking are disabled. Playwright reads layout
and text ranges, sends native keys and samples chart pixels. The suite allows
one CSS pixel for track rounding and two one-degree samples at the donut
boundaries. On each bar it samples three central lines, leaving two pixels
at segment edges for crop rounding and antialiasing. It checks visible
numbers, counts, named links and dated run destinations together. Text
ranges must fit clipping ancestors. Scrollable lists may extend below
their scrollport until focused.

The bar check reuses a capture of each chart link. A second capture hides
only the run number and command value without changing layout. Pixels in
each non-space character range must contrast with the underlying surface
by at least 3:1 on several rows for letters and digits, or one row for
punctuation. This checks for missing paint without a fixed font baseline.
Exact text, accessible names and destinations are checked separately.

Keyboard checks sample all four sides of the rendered stroke, including
effective opacity and contrast against adjacent pixels. They require paint
at 18 of 20 positions on each edge and at least 3:1 contrast at two thirds
of the combined samples. A rail icon or neighbouring bar can occupy one
side of a stroke. On narrow light layouts, parts of the inset rail outline
touch light colours on both sides. These samples are a regression check,
not a conformance audit.

The suite checks phone, tablet and desktop layouts with light and dark
appearances. Root text at 200% exercises reflow. Actual browser zoom, native
Safari, VoiceOver and physical devices still need separate verification.

Start with the failing engine and parameter ID in the pytest log. Rerun with
`OBS_BROWSER=firefox PYTHONPATH=src .venv/bin/python -m pytest -vs browser_tests -k shared_return`
for the Firefox return journey, for example. Compare measured bounds, focus
and the failure screenshot in `reports/browser/failure-*/`. Treat raw local
pytest output as private. Use only synthetic inputs.

CI runs `PYTHONPATH=src .venv/bin/python -m browser_tests.diagnostics`
with the selected `OBS_BROWSER`. In a fresh checkout it creates
`reports/browser/ci/` and returns the pytest exit status. It records engine,
test identity, duration on successful calls, failure phase, category and
known source locations when available. Unrecognized case names or parameter
IDs have opaque identifiers. Rerun the named test locally, or the full
browser suite if only an opaque ID is available.

Only `reports/browser/ci/pytest.log` is printed by the launcher and eligible
for seven-day failure retention. The hosted run never saves diagnostic
screenshots. Exception messages, rendered content, traces and raw pytest
streams stay out of the shared log. Use a fresh checkout for each CI
reproduction. Local failure screenshots and raw pytest output can contain
private paths and must stay private.

Explicit return must restore visible focus on the expanded finding. Native
Back is recorded separately with `-s`. The corrected WebKit journey checks
visible focus after Back at 320, 368, 369 and 390 by 844 CSS pixels with
200% root text in both appearances. OBS-05 still applies. Firefox may restore
body focus and WebKit can leave the summary off-screen at 320 by 568.
Use the matching **Return to** link for deterministic navigation.
