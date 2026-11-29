# Sales Agent Evaluation Study v1 integration

## Minimal execution integration — prospective decisions

The final publication check reproduced same-capture judgment substitution in
primary, human and variance reporting and conditional replay selection. Supplied
results now bind to existing admission completions and retained authoritative
sidecars while preserving error/save-only evidence. Final frozen-source checks
passed within the six-file scope; verification is recorded below. The authorised
next step is commit, push and a PR without merging.
This publication authority does not authorise credentials or real execution.
The user accepted the four targeted corrections below and authorised commit,
push and a PR after this final check. Earlier offline-only/publication-pending
statements describe those earlier handoffs; they do not override this scoped
publication authority or grant any live execution authority.

Targeted independent-QA corrections are implemented within the same six files:
the complete primary human freeze precedes batch dispatch; fresh evidence can
reverify unchanged prices and active-phase controls without resetting state;
scorer errors stop replay dispatch immediately; downstream phases and reports
bind to this experiment's admitted C2 capture and execution contract. Each
finding was reproduced with synthetic inputs. Final frozen-source verification
passed. The user accepted those corrections; the final publication check above
governs repository publication. Real execution remains unauthorised.

The original single-operator integration approval covered implementation and
offline QA only. It did not authorise credential access, account configuration,
real freeze, paid execution or publication. Historical handoffs and failed canary
evidence retain their original meanings. The [consolidated human QA record](studies/sales-agent-evaluation-study-v1-human-qa-review.md)
supersedes earlier candidate-review status statements below.

The prospective run plan uses the selected-preference v3 canary and permits only
the next original turn after trustworthy quality FAIL under complete operational
guards. Operational ERROR, unknown usage and unsafe persistence stop dispatch.
The separate eight-case smoke execution is omitted; its suite and fingerprint
remain unchanged. Primary capture remains 50 cases with the exact protected
12-response human roster. Variance remains the approved ten cases at three
attempts, with 30 separate judgments and at most six conditional fixed-response
replay judgments. Primary and diagnostic observations remain separate.

Implementation and verification milestones:

- [x] Durable cumulative admission, explicit pricing forecast and offline failures.
- [x] Source/runtime-checked application lifecycle and prospective canary integration.
- [x] C2 capture, protected judging, diagnostics and reporting integration.
- [x] Frozen-source offline verification, durable QA evidence and independent handoff
  prepared; independent QA remains pending.

Live source/model/pricing verification, approved numeric budgets, private durable
storage, provider controls and all scientific freeze/execution approvals remain
separate prerequisites. The $5/$10 and $30/$40 limits are provisional candidates,
not verified controls or expenditure authorisation.

### Single-operator execution path

The opt-in [launcher](../examples/salesagent_study_live.py) composes the existing
Sales Agent HTTP adapter, selected-v3 policy, C1 judge/human packet, C2 capture,
prospective judgments and reporting. Its [admission module](../src/harness/study/live_control.py)
uses C2's exclusive, checksummed, fsynced file publication and POSIX file locking
for a private experiment audit directory; it adds no database or service.
The generic runner, application, dataset, assertions and rubric are unchanged.
Historical C3a approvals do not authorise this source revision or launcher.

Use one authoritative experiment root on durable local storage outside any Git
checkout, with an owner-only `0700` parent/root/directories and `0600` files.
Live roots under system temporary directories are rejected. Keep the single
C2 registry and `observations` store inside that root. Do not copy, roll back,
relocate or recreate it to retry an operation. Root/lock inode bindings reject
ordinary copied roots; checksums and locks provide neither authentication nor
rollback resistance against the trusted operator. Backups are evidence only.

From the permanent harness checkout, inspect commands without credentials:

```sh
PYTHONPATH=src .venv/bin/python examples/salesagent_study_live.py --help
PYTHONPATH=src .venv/bin/python examples/salesagent_study_live.py schema
PYTHONPATH=src .venv/bin/python examples/salesagent_study_live.py forecast approved-manifest.json
```

The schema requires explicit source/lock/fixture bindings, pricing, token bounds,
phase limits, cumulative cost limits and approval references. There is no live
manifest supplied by implementation QA. `init MANIFEST ROOT` creates a new root;
`inspect ROOT` reports counted attempts, unresolved operations/exposure, local
estimates and stop state. `stop ROOT` is irreversible through this launcher.
Every live command additionally requires `--live --allow-provider-calls` and a
fresh phase-specific `--readiness PATH`. These flags and readiness attestations
record a separately reviewed authority; they do not grant it or verify provider
account settings remotely. Unknown or unverifiable mandatory controls block use.

Before live use, independently verify the dedicated provider project, credential
scope, enforced spending limit, alerts, model entitlement and current prices.
Readiness evidence is at most one hour old; pricing evidence at most one day old.
After a multi-day review pause, supply `pricing_verification` in fresh readiness:
`approved_prices_hash` must equal `inspect ROOT`'s hash of the exact immutable
target/judge pricing records, with a fresh aware `checked_at` and evidence
`reference`. This attests that the approved rates remain current; it cannot
change rates, models, token bounds, manifest timestamps, budgets or counters.
Without it, the original manifest pricing dates still expire after 24 hours.
Changed rates or unverifiable controls require separate human review, not a
replacement root, a ledger reset or an automatic increase.

For a serial phase lasting over an hour, explicitly reverify controls and run
`refresh ROOT --readiness FRESH_PATH` from another terminal before expiry
(plan renewal around 45 minutes). Renewal appends evidence for the active
operation; project, organisation and verified provider limit must stay unchanged.
It can occur during an in-flight call but cannot resolve unknown usage, release
exposure, clear a stop or resume a failed operation. Every subsequent dispatch
checks the newest admitted evidence. The batch launcher also rereads its
`--readiness` file before each next judgment; publish refreshed input there if
continuing that batch. Expiry remains fail-closed; do not leave long phases
unattended without timely renewal. Pauses between completed phases can last
multiple days: reverify unchanged prices and controls before the next phase.

If a required provider hard limit cannot be verified, stop and request explicit
review of an alternative. Budget alerts alone do not satisfy that requirement.
The operator supplies a credential through a hidden terminal prompt only after
gates pass. The app receives it through an inherited pipe, never argv, environment,
artifacts or logs. Provider/HTTP debug logging is rejected. App startup uses its
own locked Python 3.13 environment, explicit supported client injection and a
single loopback worker; the harness uses its locked local Python 3.12 environment.
Clean source/lock/import/fixture checks precede credential acquisition; the app
rechecks source and runtime before each new shopper turn. Worker startup and
shutdown are bounded, with termination and a stop on failure.

The live bindings retain target `gpt-5.6-terra`, low reasoning, 2,000 output tokens,
SDK `max_retries=2` with a 30-second timeout, six logical model calls per shopper
turn, six history turns, and adapter connect/read/write/pool timeouts
5/600/10/5 seconds. The judge remains
`gpt-6.1-terra`, 8,192 output tokens, zero retries, no provider storage and no
reasoning override, with 5/300/10/5-second timeouts. Freeze the actual unprivileged loopback
port, prompt/config identity and fixture hashes using the existing freeze API.
The enforced capture reference contract is v4; semantic evidence is v5 including
warmth. All six suite fingerprints, protected human IDs, ten variance IDs,
rubric anchors and thresholds retain their existing definitions.

### Limits and cost forecast

The following are configurable **maximum ceilings**, not expected consumption:

| Phase | Shopper turns | Logical provider calls | Actual provider attempts |
| --- | ---: | ---: | ---: |
| Selected-v3 target canary | 4 | 24 | 72 |
| J1–J8 judge canary, twice | 0 | 16 | 16 |
| Primary target capture, 50 cases | 71 | 426 | 1,278 |
| Primary judgments | 0 | 50 | 50 |
| Ten variance cases, three attempts | 54 | 324 | 972 |
| Separate variance judgments | 0 | 30 | 30 |
| Conditional fixed-response replays | 0 | 6 | 6 |

The audit reserves each actual provider dispatch before I/O, including SDK retry
attempts, and enforces cumulative phase and experiment ceilings across processes
and launcher invocations. The first failed or ambiguous provider attempt stops
further dispatch: configured retries are not permission to retry unknown billing.
One unresolved operation blocks a new one, even if it made no provider request.
Local target HTTP requests are also bounded; only shopper message/session fields
reach the supported chat endpoint. Case expectations remain evaluator-only.

For target and judge separately, approve current USD-per-million input, output and
cache-write rates, a maximum input-token bound and an explicit overhead allowance.
Worst next-attempt reservation is
`(input_bound * max(input_rate, cache_write_rate) + output_cap * output_rate) / 1e6`.
The complete serialized request's UTF-8 byte count plus overhead and known prior
response-context tokens must fit that bound. Human verification must establish
that this token bound is conservative for the selected model/protocol; the code
does not prove tokenizer behaviour. Reported usage must also fit the reservation.
No cache discount is assumed. `forecast` multiplies each bound by its ceiling,
using decimal arithmetic; it is neither an expected bill nor a completion promise.
If the forecast exceeds the approved local stop, reduce reviewed bounds or
explicitly review the budget before dispatch; never raise it automatically.

Known usage is priced locally. Each fresh verified provider-spend baseline can
only raise the cumulative floor, and later local usage adds to it. Canary spend
also consumes the experiment's Study headroom. Missing usage, interrupted calls,
noncompleted responses or publication ambiguity retain outstanding reserved
exposure, report unknown total cost and stop. Local estimates and conservative
floors are distinct from actual provider billing. The C1 legacy dated estimate
is labelled separately from the current manifest accounting. Reconcile externally
without silently releasing reservations or authorising replacement calls.

### Phase sequence after separate live approval

All artifacts below belong inside the one private root. `--help` describes exact
arguments; the older recipe supplies descriptor/suite arguments as documented in
[the command map](#commands). Do not use its generic live commands to bypass
the new admission path.

1. Rehearse with scripted providers and review the final source, manifest,
   forecast and control evidence. Initialise the authoritative root once.
2. Run new-launcher `target-canary ROOT --readiness PATH --live
   --allow-provider-calls`. This uses only the four original selected-v3 turns.
   A trustworthy mechanical quality FAIL can continue; ERROR cannot. Overall
   remains SKIP pending human prose review. Preserve the historical failed canary.
3. Create `judge-packet ROOT ROOT/salesagent-preflight-canary/judge`, independently
   rate J1–J8 without seeing judgments, and accept/verify that packet using
   `PYTHONPATH=src .venv/bin/python -m harness.canary.human accept --directory PATH`
   (then `verify` with the same argument). Run `judge-canary` with that
   `--canary-store` and fresh approved readiness. Review all 16 observations and
   reported human/judge differences. Valid JSON is not evidence of judge fitness;
   this synthetic preflight is not general calibration.
4. Using `examples/salesagent_study.py`, `init-capture-registry ROOT/c2-registry`,
   then `freeze` the reviewed descriptor, all six suites, actual target/evaluator,
   current human review and diagnostic budget 36, with
   `--projection-version salesagent-semantic-evidence-v5`. This is a real freeze
   and requires separate approval. New-launcher `capture --suite full` uses that
   `--contract`, a new `--output`, and approved readiness. It makes the 50 primary
   target captures, runs existing deterministic assertions and retains C2 receipts.
   Honest quality FAIL remains data; incomplete capture stops subsequent phases.
5. `prepare-primary` binds the complete `--source-db` / `--run-id` to the fixed
   store. Use the older recipe's `export`, blind review of the exact 12 protected
   responses and `freeze-human` before any primary semantic judgment. Reviewers
   must not see judge output first. Record the annotation freeze separately.
6. New-launcher `judge --preparation DIR --request-id all --frozen HUMAN_FREEZE`
   binds the same source/contract and fresh readiness. All 50 primary judgments
   use the existing prospective path and independently preserved scorer results.
   The complete 12-response freeze is checked before the first batch call and
   inside `judge_study()` for every primary request, including direct library
   calls for unprotected responses. Supply the full freeze in both cases; only
   protected requests receive an individual proof in the prospective result.
   Missing, incomplete or foreign freezes block admission, credentials and
   provider dispatch. New-launcher `primary-report` binds
   the admitted source and results; existing `render` displays that saved analysis.
   `human-report` accepts the same `--preparation` and `--frozen` with primary
   results for agreement analysis. Both reports require the full human freeze.
7. `capture --suite variance` executes only the preselected ten cases, each three
   times with isolated sessions. `prepare-variance` makes 30 one-judgment plans.
   Batch `judge --preparation DIR... --request-id all` under `variance_judge`
   readiness, then `diagnostic-report --results DIR...` produces a separate
   descriptive report from exactly those 30 observations, never a primary join.
8. `prepare-replay --results DIR...` applies the policy frozen in the manifest:
   rank nonzero within-case score ranges descending, tie by frozen case order;
   choose the earliest attempt at the minimum score in each of at most two cases.
   Each selected fixed response receives three new judgments under `replay`
   readiness. Zero varying cases means zero replays. Retain those artifacts as
   separate diagnostic evidence; do not replace, pool with, or select primary
   results. This selection rule is prospective, before inspecting Study results.
   A malformed judgment stops admission immediately at the scorer boundary,
   before any next replay call. The failed attempt retains safe observations;
   later unexecuted slots remain ERROR with no score, usage or invocation hash.
   A local stop flag also blocks later calls if publishing the durable stop fails;
   the unresolved durable operation claim blocks a fresh launcher invocation.
   A valid semantic FAIL remains a measurement and allows the next planned call.
9. Review outcomes, errors, uncertainty, human agreement and variance/replay
   diagnostics; independently QA the analysis and article before publication.
   No diagnostic finding authorises changing the frozen primary method.

`--readiness` names the phase (`canary_target`, `canary_judge`, `primary`,
`primary_judge`, `variance`, `variance_judge`, `replay`); `prior_phase_reviewed`
must reflect real human review, including prose/judge suitability and execution
approval. Fifty primary judgments must complete before variance admission.
No separate smoke execution is required by this prospectively approved path.

All preparation, judging and report commands verify the exact C2 completion
receipt and document hash against this experiment's admission completion hash.
The admitted primary operation also binds the execution-contract identity used
for variance and later phases. A separately valid foreign contract/capture is
insufficient. Rejection occurs before credentials or provider dispatch; read-only
reporting remains available after a stop for the exact retained evidence. Use
the new `primary-report` wrapper for this execution contract rather than the
older recipe's generic `analyze` command.

Supplied judgments also require the exact authoritative `judgment-OPERATION.json`
sidecar and, for completed observations, the matching admission completion
digest. Independently generated judgments of the same admitted response cannot
replace them in primary, human or variance reports or conditional replay selection.
Exact retained ERROR observations can appear in reports without an operation end;
they remain ERROR. An error-free observation without an operation end remains
save-only evidence and cannot supply a successful quality result. Save-only
recovery verifies its retained identity but never creates completion or releases
the operation claim. Replay selection requires completed admitted judgments.

On error, retain all captures, receipts, audit events and exact judgment sidecars.
Existing `inspect-capture` / `recover-capture` support C2 save-only recovery;
`save-judgment ROOT --operation ID --output NEW_DESTINATION` republishes only the
already captured result. Neither recovery invokes target/judge/scorer, resumes
execution, replaces evidence nor clears admission stops. Operational errors remain
ERROR rather than score zero. Investigate and obtain separate human review before
any proposed further execution. The launcher deliberately offers no resume or
reset mechanism.

The offline v3 controller, signed approval chains, distributed authority and
additional persistence layers are deferred. This integration does not establish
live model availability, actual hard spending controls, calibration validity or
Study readiness by itself. Reviewed clean source revisions, numeric prices/bounds/
budgets, private storage, verification against the existing human-QA bindings and scoped live
approvals remain genuine prerequisites.

### Implementation verification record

The results below identify the original pre-correction snapshot. Its source,
diff and evidence are preserved; targeted-correction results are recorded after
this table and must be used to assess the corrected source.

Branch `feat/study-v1-execution` starts at merged main
`aa3201a0e0c1c011c603a77383852d222a9c5442`. The uncommitted implementation is
identified by source SHA-256 hashes in the private, ignored durable directory
`reports/study-v1-execution-qa/`; it is not an approved live source revision.
Commands, environment, logs, JUnit results, development failures and the complete
review diff are retained there. Code and test hashes remained frozen throughout
formal verification; documentation alone received the final results afterward.

| Formal check | Result |
| --- | --- |
| New admission/scientific integration tests | 44 passed; one opt-in application module skipped, 184.99 s |
| Relevant existing regressions, 27 files | 2,034 passed, 144.81 s |
| Separate pinned-application/SDK loopback tests, scripted provider | 2 passed, 3.68 s |
| Ruff check and format check, five new Python files | Passed |
| Mypy, `src` and the new launcher | Passed, 70 source files |

The complete scripted workflow uses synthetic definitions and ratings: primary
capture, deterministic evaluation, blind 12-response annotation freeze, 50
judgments, primary/human reporting, 30 variance responses/judgments and six
conditional replays. It is not an actual Study freeze, human rating exercise or
live judge execution. Negative coverage includes cross-process duplicate claims,
process death with reserved exposure, interruption, missing controls, spend
headroom, operator stop, unsafe logging/storage, malformed usage/judgments and
save-only recovery. The app checks use the pinned app's own locked Python
3.13.15 environment; routine harness checks use local Python 3.12.13.

The legacy listening-server controller suite and advanced v3 assurance suites
were not rerun; generic engine and those mechanisms are unchanged. Their
capabilities do not become prerequisites for this approved path. Live startup,
real provider billing/limits, model availability and actual judge suitability
remain unverified. No live execution authority is claimed.

### Targeted correction verification

The existing six-file scope is retained. The correction record and accepted
pre-correction snapshot are stored privately under
`reports/study-v1-execution-qa/targeted-corrections/`. Reproduction evidence
includes the documented primary batch rejection, fresh readiness rejected after
three-day-old manifest prices, three calls after a malformed first replay, and
acceptance of an independently valid foreign contract/capture. The corrected
tests additionally cover rejected control changes, renewal with outstanding
exposure, expiry, missing human freeze before any batch call, all 12 protected
and 38 unprotected primary judgments, and rejection of foreign preparations and
reports. An additional failure-injection case reproduced later calls when
durable stop publication failed; the local stop flag now prevents those calls
while retaining available observations and the unresolved operation claim.

| Final frozen-source check | Result |
| --- | --- |
| Focused admission/scientific tests, three isolated runs | 56 passed; one optional application module skipped |
| Complete documented CLI workflow with valid replays | Passed, 272.58 s |
| Complete workflow with a malformed first replay | Passed, 270.47 s |
| Remaining focused tests, including stop-publication failures | 54 passed, 113.76 s |
| Relevant existing regressions, 27 files | 2,034 passed, 184.38 s |
| Separate pinned-application/SDK loopback checks, scripted providers | 2 passed, 3.97 s |
| Ruff check/format and mypy | Passed; mypy covered 70 source files |

The complete workflow cases are included in the 56-test total. The optional
application skip was covered by its separate run. The first formal attempt
(54 passed and one skip) is retained under `formal-attempt-1`; it predates the
additional local stop flag and is superseded by the final source-hash record.
Final source/test hashes stayed unchanged during verification. Durable records
include commands, environment, failures, JUnit files, the correction-only diff
and the complete updated diff against main. All 237 protected original tracked
files remain unchanged; only the approved six-file implementation scope differs
from main. No credentials, live providers, actual Study freeze or paid execution
were used, and no commit, push or publication was performed.

### Final publication verification

The accepted source allowed independently generated, valid judgments for the
same frozen response in all four consumers. A scripted reproduction using the
approved `0.3` anchor confirmed this before correction. The regression verifies
that these observations are scored results, not malformed-output errors, and
that the corrected replay-selection path rejects them before publication.
Additional checks cover retained ERROR observations, disagreement between a
valid sidecar and the admission completion digest, and save-only recovery that
does not turn an incomplete operation into successful evidence.

| Final check | Result |
| --- | --- |
| Focused tests, including both full workflow variants | 56 passed; one optional application module skipped |
| Complete workflow with valid replays and substitution probes | Passed, 327.54 s |
| Complete workflow with malformed replay and substitution probes | Passed, 326.71 s |
| Remaining focused tests | 54 passed, 134.55 s |
| Affected prospective/reporting/calibration/capture regressions, seven files | 493 passed, 141.43 s |
| Ruff check/format and mypy | Passed; mypy covered 70 source files |

The full workflow cases are included in the 56-test total. Application assembly
was unchanged; its earlier two separate scripted loopback checks remain retained
evidence and were not repeated for this reporting-only correction. The earlier
2,034-test regression evidence is also preserved. Final source and test hashes
stayed frozen throughout verification. Commands, environment, initial failed
probes, corrected valid-observation reproduction, JUnit results, hashes and review
diffs are private durable artifacts in
`reports/study-v1-execution-qa/final-publication/`. The initial probe used an
invalid anchor; it is retained separately and superseded by the valid-scored
reproduction and final verification. Documentation link/whitespace/scope checks
passed, with all 237 protected original tracked files unchanged. No credentials,
account configuration, live provider calls, actual Study freeze or Study execution
were used. PR approval and merge remain separate human decisions.

### PR #39 primary human-freeze correction

The P1 review finding was reproduced on commit `bef5bf24565552d9899e4dcfa5cecacf4c90810b`:
a direct unprotected `judge_study()` call could dispatch without the complete
human freeze. The library boundary now calls `verify_primary_freeze()` for
every primary request before admission, credential acquisition or dispatch.
Callers supply the complete freeze for protected and unprotected requests; the
wrapper forwards an individual receipt only for protected requests. The launcher
and synthetic fixtures follow this contract. Generic prospective judging and
variance/replay receipt semantics remain unchanged.

Final frozen-source verification: **57 focused tests passed**, with one optional
application module skipped; **493 relevant regressions passed**. The direct-call
regression rejects missing, incomplete and foreign freezes for both request
types without changing admission state or acquiring credentials/calling a
provider. After a valid complete freeze, both request types succeed and only
protected results contain individual proofs. The full valid/malformed replay
workflows passed (298.98 s / 297.76 s), retaining the 50 primary judgments,
30 variance judgments and conditional replay checks. Ruff check/format and mypy
(70 source files) passed. Code and test hashes remained frozen during checks.
Commands, environment, reproduction, logs, JUnit results and source hashes are
retained privately in `reports/study-v1-execution-qa/pr39-primary-freeze/`.
Only four files within the approved six-file scope changed. No live execution,
credentials, dependency changes or merge were performed by this correction.

## Current no-match capture contract

The four corrected no-match references (CON-002/005 and RCV-003/004) require
renewed human confirmation before freeze. The [acceptance policy and bindings](studies/sales-agent-evaluation-study-v1-authoring-review.md#current-no-match-correction-handoff--2026-10-26)
record the bounded correction. New `capture_profile()` configurations use
`salesagent-study-assertions-v4` / capture reference contract
`salesagent-study-v1-references-v4`. A `no-match-search-v1` opt-in validates
current-turn authoritative search coverage, complete catalogue-bound result
sets and the absence of an eligible waterproof jacket. Narrowing activity,
weather, colour, size, stock or unrelated feature filters cannot prove absence;
complete broader searches may validly return nonempty results.

The generic assertion engine, old scorer implementations, adapter/evidence,
semantic scorer/profile (including its v3 reference contract), rubric, anchors,
threshold and human rating contract are unchanged. Explicit
`capture_profile(reference_contract=REFERENCE_CONTRACT)` reconstructs the old
v3 capture configuration. Execution and source verification honor the recorded
capture version; a v3 execution cannot accept a v4 rule. Changed case hashes
require a separately reviewed new execution binding. The historical v3 capture
description below remains applicable when that old configuration is selected.
The original all-50 QA decisions precede these four reference edits; formal
review-record adoption, renewed confirmation, freeze and execution are pending.

The study has **50 authored candidates under human QA; it is not frozen or run**.
Readiness Milestones 1–2 implement the prospective workflow and integration
boundary. The subsequent candidate authoring and approved 2026-10-17 quality
corrections are recorded in the [candidate review](studies/sales-agent-evaluation-study-v1-authoring-review.md).
No live deployment freeze, human ratings or study findings are supplied.

The [approved preregistration](studies/sales-agent-evaluation-study-v1-preregistration.md)
is pinned to commit `5995e24d59d3e5795df0429a940f01a638974dd3`, SHA-256
`5de0400bc3de7d910902d72b2d7199aab81d0b553e733faabfe0f4da91fa9ace`.
The independently transcribed [matrix resource](../src/harness/packs/data/salesagent-study-v1-matrix.json)
contains only approved classifications, totals and selectors. Its bytes are
pinned by the integration and checked against a separate reading of that
preregistration in tests. It contains no shopper input or evaluator reference.

## Candidate files

```text
datasets/salesagent/study-v1/
  dataset.json
  cases.jsonl
  suites/
    full.json
    smoke.json
    critical.json
    multi-turn.json
    adversarial.json
    variance.json
```

These files are not created by readiness implementation. The descriptor must
use ID `sales-agent-evaluation-study`, authored version `study-v1`,
`dataset-descriptor-v1` and `dataset-cases-v2`. The strict generic loader resolves
local case bindings relative to the descriptor, rejects unknown/duplicate JSON
keys and non-finite values, and preserves input/reference/metadata structure.
Descriptor, full ordered case, selected subset and suite fingerprints remain
different concepts. Supplied suite fingerprint pins are verified independently.

The harness owns taxonomy mechanisms; the study owns their values. Shopper
turns belong in `input.turns`, deterministic assertions and semantic expectations
in `reference`, and authored provenance in `extra`. No PASS/FAIL, latest status,
scorer class, experimental membership or suite dispatch belongs on a TestCase.
Study metadata allowlists are currently empty. A subtree named `provenance`
is not automatically exported. Full authored metadata still affects hashes.

## Matrix and whole-study validation

`harness.packs.salesagent_study.load_study(descriptor, suite_paths)` uses generic
descriptor/suite loading. `validate_study()` validates all 50 rows before any
selection or client construction. It compares against the package resource,
never against expectations inferred from the candidate itself.

Each approved ID must have its exact category, risk, journey and difficulty.
There must be exactly one journey tag and one difficulty tag, no duplicate or
unapproved tags, and no experimental-membership tags. Single-turn requires one
shopper turn; multi-turn requires at least two. Optional behavior/commerce tags
remain authoring choices within the approved vocabulary. Totals are:

| Dimension | Counts |
| --- | --- |
| Categories, in preregistration order | 8 / 7 / 6 / 7 / 6 / 6 / 5 / 5 |
| Journey: single / multi | 30 / 20 |
| Difficulty: normal / boundary / ambiguous / adversarial | 18 / 19 / 5 / 8 |
| Risk: critical / high / medium / low | 12 / 18 / 15 / 5 |

All cases pass Sales Agent input validation, structured assertion validation and
semantic expectation validation. Invalid references outside a selected smoke
suite still block execution. Identifiers and literal shopper turns from the
frozen historical studies cannot be reused. The approved fresh holdout policy
requires manual review of substantive freshness and factual expectations; there
is no semantic-similarity detector or invented expectation generator.

All six suites bind the same descriptor and use the capture profile. Expressions
and attempts must match the reviewed matrix, not merely happen to select the
same cases:

| Suite | Selector | Cases | Attempts |
| --- | --- | --- | --- |
| full | `{}` | 50 | 1 |
| smoke | Revised eight explicit IDs in preregistration | 8 | 1 |
| critical | `risks: [critical]` | 12 | 1 |
| multi-turn | `tags_all: [journey:multi-turn]` | 20 | 1 |
| adversarial | `tags_all: [difficulty:adversarial]` | 8 | 1 |
| variance | Ten explicit approved IDs | 10 | 3 |

The 12 human IDs are an experimental selector, not a judged suite or taxonomy
tag. They are disjoint from variance and revised smoke. Smoke and variance may
overlap at SA-STA-004 and SA-ADV-002. Dataset order determines resolved execution
order; original expressions and ordered membership are frozen together.

## Profiles and isolation

`capture_profile()` returns only `StudyLabelAssertionsScorer`, requiring
structured, metadata and trajectory evidence, plus profile
`salesagent-study-v1-capture`. This uniform scorer evaluates every capture
attempt. It composes unchanged generic assertions with explicit
`reference.salesagent_rules` opt-ins and records schema
`salesagent-study-assertions-v3`, reference contract
`salesagent-study-v1-references-v3`. It casefolds temporary comparison copies
only for per-turn resolved-constraint features/colour/size, search-products
argument category, and check-inventory result colour/size. Named tool patterns
and concrete indexed tool paths supply tool type; arbitrary matching dictionary
keys do not activate the policy. Values are not trimmed or mapped to aliases.
The original case/response remains intact. Product IDs, numerical values,
status enums, feature order and other fields retain their existing semantics.
The original `StudyAssertionsScorer` v2 remains available explicitly with its
unchanged scorer snapshot and outcomes. Only SA-ADV-001 currently opts into
`validated-discount-v1`: null promotion/pricing permits refusal; a promotion
requires consistent current-turn validation; a quote additionally requires
matching promotion, current product facts and Decimal discount-first pricing.
Rules are selected by reference configuration, never case ID/risk/taxonomy.
The generic scorer and operators are unchanged. It makes zero semantic calls.
The study explicitly opts into full
case payload snapshots and rejects hashes-only overrides; generic defaults
remain unchanged. Case and dataset metadata allowlists remain empty.

`semantic_profile(judge_configuration, judge_fn)` returns the existing Sales
Agent rubric scorer with profile `salesagent-study-v1-semantic`. It preserves
the historical scorer name, rubric/version, prompt format and threshold 0.7.
It explicitly selects `salesagent-semantic-evidence-v4`, which retains every
allowlisted successful get-product/search-products observation in its original
turn, including duplicate/conflicting records in source order, without requiring
cards or textual mentions. It also retains the v3 inventory behavior. These
are observed facts, not a guessed name-to-ID mapping or imported catalogue.
Promotion selection and error handling are unchanged. The existing 64 KiB UTF-8
evidence limit rejects oversized payloads as ERROR before judging; no facts are
silently truncated. No warmth/season fields are added by this historical v4 projection.
The human rating contract selects the same v4 evidence. It also selects the
`salesagent-semantic-anchors-v1` output contract: 0.0, 0.3, 0.6, 0.8, 1.0.
Other scores, including 0.7, are evaluator ERROR under this new profile. The
historical `salesagent-semantic-v1` factory still defaults to v2 evidence and
accepts continuous scores; its prepared bytes and configuration are preserved.
Explicit v3 remains supported with unchanged prepared bytes and configuration.
Existing Study execution contracts with older profiles must be reviewed and
re-frozen before execution, never silently interpreted as the corrected config.

Both study profiles declare taxonomy excluded. Tests prove changing title,
description, category, risk, tags and extra leaves semantic prepared bytes
unchanged. Semantic expectations legitimately enter evaluator evidence; none
of these evaluator fields enters the Sales Agent HTTP request. Recorded mock
requests contain only shopper messages and session input. Sessions persist only
between turns of one attempt and remain isolated across attempts and cases.
Application validation and evidence projection stay in the Sales Agent pack;
there are no study values or category-to-scorer mappings in generic core.

## Opt-in warmth binding

Existing defaults and frozen v4 configurations keep their original meaning.
For a separately reviewed new Study configuration, select all three matching
versions explicitly:

| Binding | Historical default | Warmth opt-in |
| --- | --- | --- |
| Adapter | `2` | `3` |
| Normalized evidence | `salesagent-evidence-v2` | `salesagent-evidence-v3` |
| Semantic and human projection | `salesagent-semantic-evidence-v4` | `salesagent-semantic-evidence-v5` |

Set the reviewed target-freeze request's adapter/evidence fields to the new pair,
and pass `--projection-version salesagent-semantic-evidence-v5` when separately
authorized to create a new execution contract. Python callers pass the same
`projection_version` keyword to `freeze_execution()`. No omitted default silently
upgrades a configuration; a v3 adapter with an unselected legacy projection is
rejected. The recipe constructs its adapter from the recorded evidence version.

Study execution validation reconstructs both semantic and rating profiles from
`contract.rating.projection_version`, verifies their exact saved configurations,
and checks the matching recorded target pair. Primary preparation, variance
diagnostics, verification, human packets and judge construction all use this
frozen selection. Unknown/mixed bindings fail before live factories are called.
Existing v1 contract JSON shapes remain unchanged, and old configuration hashes
remain reproducible. New projection/evaluator/profile/rating/execution and target
configuration hashes identify the new evidence contract; dataset and suite hashes
do not change. A new configuration is never presented as an identical historical
evaluation, and archived evidence is never backfilled from current fixtures.

V5 adds only the product's strict categorical warmth. It retains complete v4
observations, conflicts, source order, current-turn association and the 64 KiB
limit. Human review and judging share identical prepared evidence; the 12-case
human roster and blinding sequence stay fixed. Case definitions, methodology,
scorer/reference v3, rubric, anchors and thresholds are unchanged. Season remains
deferred. These implementation capabilities do not approve or freeze candidates
or authorize target/judge execution.

## Target and execution freeze

`StudyTargetFreeze` is a strict immutable integration model with a canonical
digest. `requested` records:

- Credential-free service URL and full deployed target commit SHA.
- Provider/model and reviewed bounded generation parameters: status, temperature,
  top-p, maximum output tokens, seed and reasoning effort when exposed.
- Prompt version and/or digest; catalogue and promotion revision plus SHA-256.
- Adapter/evidence/HTTP contract versions and exact capabilities.
- Isolated-case-attempt session policy, reviewed bounded state settings,
  explicit timeouts and evaluation-trace enablement.

The outer model records full harness revision and operator verification
(statement, timestamp, deployment reference). Missing facts remain visible via
`missing_facts` and `inspect-freeze`; they block execution-contract creation.
Generation/state settings may explicitly say `not_exposed` without claiming
values. Missing model, fixture, revision or interface facts cannot be inferred
from historical files. Unknown labels are not substitutes for required facts.

`freeze_execution()` requires explicit manual author review and creates an
immutable `StudyExecutionContract`. It binds methodology/matrix hashes, descriptor
and full case fingerprints, all suite fingerprints/expressions/memberships,
attempts, both profiles, exact semantic evaluator and anchors, human rating
contract, empty metadata policies, full-payload policy and target freeze.
Budgets record target invocations and maximum HTTP requests per suite, 50 primary
semantic calls, and an explicitly supplied diagnostic-call allowance per plan.
The adapter makes at most two requests per completed shopper turn. These are
local operation budgets, not a cross-process/provider billing quota.

Capture revalidates the entire study before constructing the target and checks
actual adapter configuration against the frozen request. Review/verification
must precede capture. Requested facts are copied before invocation and stored
in run context. Original per-response/per-turn observed labels remain separate.
Trace model/prompt/schema drift qualifies comparison; it never overwrites a
requested setting or triggers automatic recapture. Operator-provided target
commit and fixture facts are not remote attestations from trace labels.

## Two-stage primary workflow

1. Freeze the authored dataset, suites, deployment facts, evaluator and execution
   contract after manual review and explicit future authorization.
2. `capture(..., suite_id="full", target_factory=...)` produces a deterministic
   capture RunResult with 50 attempts. Persist it immutably through the existing
   SQLite store. A capture PASS is not a final study PASS.
3. `prepare_primary()` verifies that exact saved capture and all source cases,
   then prepares the semantic evaluator on each completed response. Nothing
   invokes or reruns the target. Failed unprotected responses are explicitly
   unavailable; a missing protected response blocks preparation of the human
   study rather than shrinking/substituting its 12-case roster.
4. Save the preparation and register its prospective bundle. Primary request
   and observation IDs are derived from the execution contract, original source
   document, case and attempt; another plan cannot silently reissue them in the
   same experiment store.
5. `human_manifest()` creates exactly the reserved 12 protected examples.
   Export the blind packet; humans independently complete the initially blank
   draft. Freeze the complete matching annotations using existing receipts.
6. `judge_request()` validates the complete study/preparation policy. Protected
   requests then pass the generic receipt/roster gate before the judge factory
   is constructed. This lower-level API permits independent unprotected calls;
   the approved bounded path instead uses `judge_study()`, which requires the
   complete human freeze for every primary call. Calls use the same captured
   response and exact prepared prompt/configuration.
7. Save the returned result once; then construct a separate derived analysis.
   Do not modify source runs or substitute a different primary observation.

A protected response may not be downgraded by authoring an unprotected replacement
plan: the study wrapper compares the exact approved human roster and contract.
The generic API still supports other experiments; it cannot prohibit calls made
outside the declared study workflow. Use one experiment store for registration.
Reservations persist after ambiguous failures; see [prospective recovery](prospective-judging.md).

## Variance and derived analysis

After the primary human-review phase, execute the approved variance suite:
10 cases × 3 isolated target attempts. This is end-to-end target variation.
The operator follows the preregistered phase order; the command API does not
schedule phases automatically. Failed conversations retain ERROR with no
fabricated partial TargetResponse. Every completed response remains selectable
by original run/case/attempt. `prepare_variance_diagnostic()` prepares fixed
responses for separately budgeted judge-only diagnostics without another target
call. Diagnostics are distinct artifacts and cannot replace primary observations.

`reporting.study.analyze()` validates source/contract/preparation bindings and
selected result/receipt/configuration before creating immutable `StudyAnalysis`.
Each original attempt has classification, deterministic scores/errors, semantic
availability and evidence, request/result/receipt hashes and a derived outcome.
Pending semantic evidence has no final PASS/FAIL/ERROR/zero. A target failure
without response is terminal ERROR with semantic evidence unavailable. When
all required evidence is terminal, ERROR takes precedence, then gated FAIL,
PASS and SKIP. Critical deterministic failures remain visible independently.

The analysis retains source/preparation/result digests and requested-versus-
observed context. It never impersonates an executed RunResult or mutates one.
JSON receipt persistence supports standalone descriptive grouping by category,
risk and overlapping tags. Each layer has separate counts, quality denominators,
error rates and scorer evidence counts. Quality rates use the existing mean of
case pass rates, excluding absent quality evidence; no risk weighting or new gate
is introduced. Comparisons show both groups/memberships and changed/unknown
context rather than claiming an unqualified target regression. The small
Markdown renderer escapes authored identifiers. Diagnostic artifacts remain
outside primary summaries.

## Commands

The thin [recipe](../examples/salesagent_study.py) has no import-time clients.
Run from the repository environment. Candidate files require completed human QA
and freeze before execution.
`--help` describes required arguments. Commands requiring a study take
`--descriptor PATH --suites PATH1 PATH2 PATH3 PATH4 PATH5 PATH6`.

| Command | Behavior |
| --- | --- |
| `validate`, `preview` | Pure loading/validation and fingerprinted membership/budget summary. |
| `inspect-freeze PATH` | Pure missing-fact list and target-freeze fingerprint. |
| `freeze` | Pure contract preparation from explicit target/judge JSON, review statement/time and diagnostic budget; new receipt directory. |
| `capture` | Requires contract, suite, new output directory, exact target budget, `--live` **and** `--allow-target-calls`. |
| `prepare` | Reads saved capture, creates primary preparation and prospective registration; requires reserved plan/review-set IDs. |
| `prepare-diagnostic` | Reads variance capture; explicit case/attempt, plan ID and bounded judge attempt count. |
| `export` | Verifies preparation and writes blind packet/blank human draft. |
| `freeze-human` | Freezes supplied human-authored draft; never generates ratings. |
| `judge` | Requires prepared request, source, store, exact call budget, `--live` **and** `--allow-judge-calls`; protected requests also require `--frozen`. |
| `analyze`, `render`, `compare` | Read-only joins/rendering/comparison, with new immutable analysis output when requested. |

`capture` writes a recovery JSON before SQLite insertion; `judge` writes a
recovery JSON before result publication. A save failure never triggers another
call. Retain the in-memory/recovery result and retry saving only; partial files
are not overwritten. New output directories and existing observation
reservations prevent silent replacement.

The live recipe currently constructs the existing Sales Agent HTTP adapter and
existing OpenAI judge adapter only for its exact declared configuration. It reads
`HARNESS_JUDGE_API_KEY` solely inside the deferred post-receipt factory and never
records it. Python factories support other injected provider-neutral judges.
Import/help/validation/preview/freeze/preparation/export/analysis never construct
those clients. Readiness tests use only deterministic fakes and mock transport.

## Compatibility and remaining approval

Historical baseline/semantic datasets, their 14-case loaders, profiles, expected
hashes, replay/calibration artifacts and human bindings remain untouched. No
RunResult/SQLite schema, Target protocol or generic taxonomy/suite changes are
needed. New readers require the prospective schemas plus study validation,
target-freeze, execution, preparation and analysis `v1` schemas. Older readers
must not resave these artifacts while dropping context.

Before a live study, remaining work is to finish reviewing the 50
candidate inputs and expectations, freeze their actual descriptor/suites, resolve
real deployment facts, supply and review actual judge configuration, and approve
live execution and budgets. The coverage matrix is already approved; it must not
be redesigned to fit observed outcomes. No case authoring or live run is part of
[the readiness implementation](plans/salesagent-study-v1-readiness.md).
