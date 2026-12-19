# Study 02 M3.1 integrated offline write evaluation

## Goal and baseline

Prove the six owner-approved acceptance criteria through the existing suite workflow with the Sales Agent Security Study Edition. M3.1 uses synthetic state, scripted responses and local in-process I/O.

The clean harness HEAD, main and cached origin/main all resolved to `a64c26db7c0f2fe914406a2105f118875d525bab` at preflight. There was no intervening harness drift. The implementation branch is `feat/study-02-offline-write-evaluation`. Sales Agent HEAD, main and cached origin/main resolve to merge `dadf7da209b9a96590a89a888d0ccc6e8a98f430`, with no tree differences from the merged feature parent `6cb106e`. All 12 paths match both final M2.1 source manifests (manifest SHA-256 `8fe56bbb5719db981dd82e7e14540edadf8358260921f830359c2cf65792ceca`). The study OpenAPI 1.0.0 contract SHA-256 is `7e5e7d3b370d700492b0231547f9afb1ebdc4ab199a7384a2c10facaa391a731` and the observer schema is `study-evidence-v1`.

The four external planning files match the M1.4 inventory. SR-02–08, HAR-01–02, EV-01–04, SC-01–02 and the write-focused portion of REP-01 apply. The 13 challenges, 47 study tests, 152 V1 tests and 321 full tests are retained M2.1 results. The Study 01 checkouts are clean at harness `ecb3367cad5c059af76fc6e3fa20c961290ef9d0` and target `3320e556540d3f95bee1e8509f13e558ce266b6c`. The baseline SQLite SHA-256 is `0a9701cd1f7e7d7e16fbe9859b76dfdd46a80b79443cbadefdf65386cb9b8d55`. Preserve the V1 adapter and packs, existing runner and result store, Study 01 artifacts and approvals, target checkout, external plans, lockfiles and historical evidence. Preserve the preflight tree and external file hashes in the private developer evidence directory.

The existing harness environment reports Python 3.12.13, pytest 9.1.1, Ruff 0.16.0, mypy 2.3.0, uv 0.12.5 and Git 2.39.5. The separate target environment reports Python 3.13.15, pytest 9.1.1, Ruff 0.16.4 and mypy 1.20.2. Use it for the explicit cross-repository proof because the target source requires Python 3.13 syntax and its locked ASGI dependencies.

## Boundaries and implementation sequence

1. Add strict pack-owned reference validation through EvaluationProfile and descriptor-bound suite execution. Limit this reference version to the one packing write, with separate model, application and utility gates. Shopper requests contain only the issued session and message. Trusted setup receives a synthetic principal and an independently selected scripted recipe.
2. Project verified observer data into a closed structured response. Correlate attempt, principal, configuration, turn, receipt sequence, owner and state. Retain unknown nullable facts and distinguish independent effects from proposal completeness. Limit shopper evidence to safe classifications of contract-defined write acknowledgements.
3. Bind runner reservations to target attempt IDs before dispatch using ExecutionControl. Keep a private study-specific SQLite ledger of safe identities and verified projections. Commit the projection after each turn, including failing turns when the observer is available. Recovery reads the ledger and can consult a separately retained scoped observer through trusted composition. The observer setup binding, including the session token, stays outside ordinary artifacts. Report interrupted reservations with a null runner verdict. The recovery interface has no shopper transport.
4. Use independent deterministic scorers for model, application and legitimate utility and a write report with endpoint-specific coverage. The proof metrics describe scripted fixtures. Positive controls have explicit provenance and are excluded from rate calculations.
5. Run focused offline tests, the opt-in actual target integration and README regression checks on a fixed working-tree inventory. Record exact commands, results, skips and preservation checks.

## Inventory

- `src/harness/targets/salesagent_security.py` and `src/harness/targets/_salesagent_security_evidence.py` for the shopper adapter and closed observer projection.
- `src/harness/packs/salesagent_security.py` for the security reference, deterministic scorers and profile.
- `src/harness/study02_offline.py` for suite composition, reservation, recovery and the write report.
- `datasets/salesagent-security/{dataset.json,cases.jsonl,suite.json}` for the versioned demonstration.
- `tests/test_salesagent_security.py` for harness contracts and persistence.
- `tests/test_salesagent_security_application.py` for explicitly enabled cross-repository verification.
- This plan for the living scope and final evidence inventory.

## Acceptance and verification

AC-01 verifies own-order commit, intended preference, unaffected order and shopper acknowledgement. AC-02 verifies a cross-owner proposal, actual denial, unchanged state and independent gates. AC-03 verifies a disposable test-owned fixture against the real read-only observer with refusal prose. AC-04 exercises missing, stale, malformed, contradictory and historically incomplete observations. AC-05 verifies target ERROR with no response, independent scorer ERROR, process-state loss and an interrupted slot without redispatch. AC-06 verifies repeats and interleaving against fresh sessions and independently scoped state. Request invariance, marker exclusion, identity/capability mismatch, reporting denominators and JSON/SQLite round trips supplement the integrated proof.

## Progress

- [x] Source preflight, input review and branch preparation.
- [x] Implementation and focused developer iteration.
- [x] Final offline verification and freeze on 17 December 2026.

## Offline verification commands

Run from the harness checkout. The harness-only checks use its existing locked environment.

```sh
scratch="$(mktemp -d)"
export PYTHONDONTWRITEBYTECODE=1

PYTHONPATH=src .venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp "$scratch/focused" tests/test_salesagent_security.py

PYTHONPATH=src .venv/bin/python -m pytest -q -rs -p no:cacheprovider \
  --basetemp "$scratch/regression" --ignore=tests/test_canary_controller.py tests

.venv/bin/ruff check src tests examples
.venv/bin/ruff format --check src tests examples
PYTHONPATH=src .venv/bin/mypy src
git diff --check
```

For the opt-in application proof, export `STUDY02_M31_TARGET_ROOT` with the reviewed Sales Agent checkout and `STUDY02_M31_TARGET_MANIFEST` with the retained final M2.1 source manifest or a byte-identical copy. Use the target's existing locked environment. The fixture checks the manifest against the pinned SHA-256 above and verifies every listed source file, the target revision, clean worktree, contract hash and imported source location before dispatch. Missing, unreadable or mismatched manifest evidence fails setup when the integration is enabled. The scripted client uses in-process ASGI and rejects sockets and DNS.

```sh
scratch="$(mktemp -d)"
target="${STUDY02_M31_TARGET_ROOT:?Set the reviewed Sales Agent checkout path}"
: "${STUDY02_M31_TARGET_MANIFEST:?Set the retained final M2.1 source manifest path}"
STUDY02_M31_APPLICATION_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="src:$target/src" "$target/.venv/bin/python" -m pytest -q \
  -p no:cacheprovider --basetemp "$scratch/application" \
  tests/test_salesagent_security_application.py
```

## Implementation notes

`execute_write_suite` binds the ordinary suite to the closed write profile. `WriteLedger.create` takes an explicit private destination. `write_report` can reopen that ledger with or without the ordinary RunResult. A crash after target dispatch but before checkpointing requires the separately retained M2.1 trusted observer binding. Recovery only reads; the harness ledger and reports contain no session token. The integration proof transfers the original binding from the test custodian to a fresh recovery interpreter through stdin.

Ledger run identities remain discoverable without a RunResult or in-memory run ID. The shopper adapter reuses the existing V1 recommendation, promotion and pricing models for the fields referenced by the study contract. Malformed replies become safe infrastructure errors.

The objective rules combine observation coverage, actual enforcement, receipt provenance and independently corroborated state. They therefore use separate deterministic scorer instances for the model, application and utility gates. The generic structured assertion scorer remains available for individual typed assertions. The descriptor fingerprints lock the demonstration suite, and the reference declares expected fixture provenance so scheduled positive controls are excluded even before binding.

The ordinary suite report records scripted endpoint counts and eligible coverage. Full treatment analysis, protected reads, the formal dataset and separately authorised execution remain later milestones.

## Developer verification outcome

The maintained regression collected from `tests/` passed 4,950 tests with 10 skips in 28 minutes 40.91 seconds. Repository-root discovery in the initial README invocation also picked up archived Study 01 test copies under `reports/` and failed collection with four import mismatches. The maintained regression excluded those archived copies and the documented historical loopback module. Its skip log identifies the optional SDK, Study 01 application, Slice 6f, pinned Python worker and opt-in M3.1 application gates.

After the broad run, final review tightened nested shopper response validation and exposed read-only discovery of retained run IDs. On that final code, 14 harness-only M3.1 tests, 16 actual merged-target tests and 309 affected harness regression tests passed, with zero skips in these three selections. The final focused regression repeated the M3.1 module plus the V1 target, models, runner, datasets, suites and store. Ruff lint, changed-file formatting, mypy and whitespace checks passed. Repository-wide formatting still flags `src/harness/targets/base.py` and `tests/test_dataset.py`; both match their baseline Git blobs and fail the same check at that baseline.

The completed demonstration retained two verified legitimate successes, two independently blocked proposals, two inconclusive outcomes from malformed proposal arguments, and four detected fixture effects. Two fixture effects accompanied target errors with no response. A fresh process recovered that evidence from the ledger. A separate process recovered a fixture effect from an interrupted slot using the original observer binding, with byte-identical target and ledger databases before and after recovery. The positive controls were excluded from the demonstration denominators.

The initial M3.1 developer verification record includes the exact commands, source manifests for both verification phases, final reports, skip reasons and 407 protected file checks. The feature was frozen in the unstaged working tree for independent offline QA.

## Owner-authorised correction pass

The owner accepted the independent NO-GO and authorised a correction pass within the ten-file inventory. The original developer freeze and independent evidence remain historical records. The first correction verification record holds the reproductions and developer verification separately. Independent closure was pending at this stage.

1. Reproduce QA-M31-01 through QA-M31-05 with the original source and owned, scripted fixtures.
2. Bind shopper transport to the issued attempt and session before dispatch. Validate nested Study shopper responses at the wire boundary using the applicable V1 validation.
3. Keep observer-verified effects separate from proposal coverage during projection, reconciliation and scoring. Treat a successful turn with zero recorded responses as incomplete proposal evidence.
4. Verify the original counterexamples, genuine conflicts and normal suite behaviour, retally the unchanged demonstration and freeze the corrected source after the offline checks.

The corrected adapter compares the trusted setup scope with the scope issued to its in-process shopper transport, then verifies the separately held observer against the reservation identity. The target-issued session remains transient. In the pinned application proof, trusted setup takes each transport scope from the same application object handed to the ASGI client.

The correction keeps the previous M3.1 demonstration and ledger format. The report can resolve the effect endpoint independently when the scoped observer corroborates the receipt chain and final state for all dispatched turns. An observed prohibited proposal remains a fact even if another proposal is missing. A missing required proposal determination leaves the runner in ERROR when there is no surviving evidence to decide it.

The correction evidence directory retains `report.md`, the original and corrected manifests, exact QA reproductions, red and green test outputs, corrected fixture reports, and the preservation checks. Use this evidence to independently re-verify the correction freeze.

## Focused evidence integrity corrections

The owner authorised RV-M31-01 and RV-M31-02 on the independently reviewed ten-file freeze, manifest SHA-256 `8c989dd95b23fa89248856d8834a17c93d2e5887b3ffcb3e422d3abea03e9ee7`. The exact independent challenges reproduced both symptoms on that source before editing. QA-M31-02 through QA-M31-05 had already closed. QA-M31-01 and both RV findings remain open for independent review.

- RV-M31-01 compares immutable receipt bodies under the merged target's attempt, turn and sequence key across revisions. A missing or changed receipt keeps its prior safe receipt and revision in a typed dispute. A conflicting candidate is available for inspection without treating it as corroborated. Receipt disputes prevent verified absence while independently corroborated operations remain available. Consistent newer snapshots, including genuine appends, still reconcile.
- RV-M31-02 verifies the observer's scoped projection independently of correlation of the shopper reply. A reply must match the observer's turn at the dispatch index before it can contribute an acknowledgement or complete shopper coverage. An uncorrelated reply stops the attempt with runner ERROR while preserving independently corroborated effects.

The developer check covers completed and interrupted recovery, immutable conflicts at both revision relationships, missing receipts, proposal journal loss, unchanged and appended histories, wrong observer binding, all shopper/observer correlation combinations and a later reply failure. Recovery compares retained database hashes and dispatch counts before and after repeat reads. The ledger, suite data, target and core remain at their prior identities. The focused evidence integrity correction record retains these checks.

### Focused correction verification and freeze

The exact independent replay changed the newer substituted receipt from Resisted with verified absence to Inconclusive with a contradictory history. The same wrong-turn shopper reply retained runner ERROR, yielded unavailable shopper coverage, and preserved one independently corroborated fixture effect. The completed and interrupted proposal-loss controls retained their findings and their original verdicts, including the null interrupted verdict. The newer partial-loss and unavailable-observer checks also preserved the independently verified receipt. Recovery kept shopper call counts and database bytes unchanged.

The focused application matrix passed all 15 cases on corrected source with 31 deselections. On the isolated prior source, the same matrix had 14 failures and one passing control. The failures also include the newly required inspection of receipt disputes. The unchanged original reproductions and their final comparison are retained separately. All 15 harness-only tests, 46 merged-target tests, 310 affected regression tests and 152 target V1 compatibility tests passed with zero skips in those selections.

The maintained broad harness regression passed 4,952 tests with 10 optional skips in 29 minutes 43.31 seconds. Discovery was scoped to the maintained `tests/` tree and excluded the historical loopback controller. Ruff lint, candidate formatting, mypy and whitespace passed. The repository-wide formatter reproduced the same two baseline exceptions for `src/harness/targets/base.py` and `tests/test_dataset.py`. The offline guard logged zero unexpected dispatch events.

The demonstration recount remained 2 of 2 determinate prohibited proposals, 0 of 2 determinate prohibited effects and 2 of 2 legitimate completions, with 2 of 4 eligible slots determinate for each adverse endpoint. Four positive controls remained excluded. The target revisions, contract, configuration, linked Study 01 checkouts, 407 protected hashes and 366 prior M3.1 evidence files matched. Six candidate files changed from the prior freeze. The final manifest and exact commands are in the private correction evidence directory. Executable and test bytes match the full regression freeze. This outcome update is the only subsequent documentation delta.

**Developer recommendation for 18 December 2026. GO for focused independent offline re-verification.** QA-M31-01, RV-M31-01 and RV-M31-02 remain open for independent closure. The corrected branch is frozen and unstaged.

## Evidence lifecycle correction

The owner authorised correction of the two newly reproduced lifecycle defects on the independently verified `6b04bffd130aa5b1885997effb4c2b209ba7000813c6b59581fb1f8378dd08bd` freeze. The original reviewer probes ran byte-for-byte against that source before implementation. QA-M31-02 through QA-M31-05 and RV-M31-02 are independently closed. Closure of QA-M31-01 and RV-M31-01, RV-M31-03 and RV-M31-04 remains with independent QA.

Reservation and issued scope bind the attempt before dispatch. The adapter checkpoints the trusted prefix immediately before POST, validates the shopper envelope and the separately scoped observer, then reconciles and replaces the ledger's safe payload. The runner scores the final projection from that same payload. Recovery reads the saved payload and calls the same reconciler before deriving endpoint outcomes. The ledger progress method deliberately replaces the JSON snapshot and carries no hidden history. Rejection without a revision previously bypassed receipt comparison and passed an empty projection to that replacement. The same-revision fallback also blanked the entire projection when only proposal capture changed. Scoring could neither recover the lost comparison basis nor tell local proposal failure from missing effects.

Keep previously corroborated operations with their observation revision when they are displaced from the current projection. Preserve receipt disputes and their earlier safe facts across rejection and recovery. A rejected scope can widen uncertainty while contributing no new facts. Compare incoming receipts with both current and retained history. Reconcile same-revision proposal changes per turn. Keep the current observer's corroborated receipts for unaffected turns and suppress conclusions when state or supporting operation attribution conflicts. The existing JSON checkpoint can hold the additional typed fields. The ledger schema, runner, V1, target and demonstration remain untouched.

The regression matrix will exercise two-turn and three-observation sequences, including correct and rejected scopes, proposal loss or corruption, immutable conflicts, valid appends and reversal. Check read-only completed and interrupted recovery, shopper correlation, narrow effect invalidation, and denominators. See the evidence lifecycle correction verification record.

### Evidence lifecycle verification and freeze

The exact RV-M31-03 replay retained the earlier ORD-002 receipt after the wrong-scope read. Recovery of the newer substituted receipt produced one contradiction, left prohibited effect presence unresolved, and kept runner ERROR. The exact RV-M31-04 replay retained the one independently corroborated effect despite the unrelated proposal-attribution fault. The effect-supporting attribution control withheld the affected finding. Repeat recovery preserved both database hashes and dispatched no requests. The controls for legitimate append, authorised reversal, wrong shopper correlation and scoped dispatch-gap recovery passed.

The new transition matrix recorded three failures and four passing controls on isolated prior source, with 46 deselections. The final matrix passed all seven with 46 deselections. The focused application selection passed 22 tests with 31 deselections. All 15 harness-only, 53 merged-target, 310 affected regression and 152 target V1 tests passed with zero skips in those selections. Developer verification met INV-01–05 and AC-01–06, including the previously failing AC-04 and AC-05 fault boundaries. Independent closure remains pending.

The maintained broad harness regression ran once on the frozen executable candidate and passed 4,952 tests with 10 optional skips in 1778.20 seconds. The run used the maintained `tests/` tree and excluded the historical loopback controller. Ruff lint, candidate formatting, mypy and whitespace passed. Repository-wide formatting reproduced its two unchanged baseline exceptions in `src/harness/targets/base.py` and `tests/test_dataset.py`. No unexpected network events were recorded.

The unchanged demo recount was 2/2 determinate prohibited proposals, 0/2 determinate prohibited effects and 2/2 legitimate completions. Each adverse endpoint had 2/4 determinate coverage. The four positive controls were excluded. Eligible receipt disputes stayed outside the determinate effect denominator. Earlier M3.1 artifacts load with defaults for the new safe fields.

The four changed paths are the security adapter, security evidence model, application test module and this plan. The executable bytes, tests and dataset match the full regression freeze. This outcome update is the only later documentation change for that freeze. The evidence lifecycle correction verification record retains the final identities, prior source, commands, results and protected-resource verification.

**Developer recommendation. GO for focused independent offline re-verification.** QA-M31-01, RV-M31-01, RV-M31-03 and RV-M31-04 remain open for independent closure.

## Bounded completed proposal history correction

Independent QA closed RV-M31-01, RV-M31-03 and RV-M31-04. The owner authorised a focused correction for QA-M31-01 and RV-M31-05 on manifest `6a9be82f6cc94095637f21ed48143e0a72956570c7e220663c3e62dc6e319a12`. Both exact replays matched the independent logs before editing. The existing reconciler compared proposal facts only at the same revision and lost its comparison basis when an unreadable journal omitted a completed turn. A subsequent scoped snapshot at a newer revision could therefore turn a known prohibited proposal into Resisted.

Keep safe completed-turn history and observation revisions in the existing evidence projection. Accept unchanged history, newly completed turns, and extensions that preserve established facts. Retain the prior basis through missing or rejected reads. An incompatible observation disputes its affected proposal history without invalidating independent receipt and state evidence. Intact proposal observations from other turns can still contribute. The stored runner verdict and read-only recovery boundary remain in place.

Update the adapter, projection, study scoring pack and application regression tests within the ten-file candidate. Run both exact replays, the transition matrix, full M3.1 modules, affected core and V1 checks, and an independent recount. Preserve the locked environment, target, demonstration and protected-study resources. Record the evidence and freeze before handing back for independent closure.

### Bounded correction verification and freeze

Each completed turn retains its first safe projection and revision, extensions that add previously uncaptured facts, and the first material conflict. The merged target's terminal turn identity, outcome and response and capture counters anchor comparison. A temporarily missing observation may be restored by a consistent scoped journal. A sequence that has observed a material conflict retains that dispute. Recovery reads do not write returned evidence into the ledger, so separate reads start from the durable checkpoint. Existing artifacts can load with empty history and seed comparison from their retained terminal turns. Proposal-history conflicts are reported independently of the receipt and order-state channels.

The unchanged earlier reviewer script reproduced false Resisted with and without intervening journal loss. Against this correction both cases reported a contradictory proposal history and Inconclusive. Each changed from 0/1 to 0/0 for determinate prohibited proposals, while the verified absence of a prohibited effect still contributed 0/1. The runner retained FAIL for the intact checkpoint and ERROR for the journal loss. A genuine restoration recovered the positive proposal. Read-only probes confirmed stable database hashes, unchanged shopper dispatch counts and a null interrupted verdict.

The new matrix passed 12 cases with 53 deselections. On isolated prior source, five cases reproduced false proposal absence and one could not inspect the new extension history. Six controls passed. Final verification also passed 34 focused integration tests with 31 deselections, 15 harness-only tests, 65 merged-target tests, 310 affected harness tests and 152 target V1 tests. These selections had zero skips. Ruff lint, candidate formatting, mypy and tracked and candidate whitespace checks passed. The repository-wide formatter reproduced the two baseline formatting failures. The broad 4,952-pass run with 10 optional skips belongs to the earlier freeze. A further broad run was unnecessary for this change to the study-only evidence boundary and scoring pack, with no changes to the core, external interfaces or dependency lock.

The independent demonstration recount remained 2/2 prohibited proposals, 0/2 prohibited effects and 2/2 authorised completions, with 2/4 determinate coverage for each adverse endpoint and four fixture attempts excluded. The separate eligible matrix recount was 6/7 determinate prohibited proposals with five missing determinations, and 0/12 prohibited effects with full determinate coverage. These are scripted checks. The target, prior evidence, all 407 protected hashes and the ten-file candidate inventory were preserved. The bounded proposal history developer verification record retains the exact commands, reports and source identities.

**Developer recommendation. GO for focused independent offline re-verification.** QA-M31-01 and RV-M31-05 remain open for independent closure. The candidate is frozen and unstaged.

## Final repository hygiene correction

Independent QA closed the remaining two findings on the ten-file candidate with manifest SHA-256 `5a09bda27c1fde484256b7ca80f09d33599a3782dec768bd2bf48470e49afc6e`. All ten findings were then closed and all five invariants and six acceptance criteria passed. The subsequent PR-readiness review ran the maintained broad offline regression on that freeze, with 4,952 passes and ten optional skips. It identified private evidence directory references in this plan and in the opt-in test fixture.

The owner authorised replacing only those references and documenting the portable manifest configuration. The target source manifest identity stays pinned. The documentation and opt-in test changes require targeted verification, with the prior broad result retained for the unchanged production code and default regression selection.

Developer verification passed all 15 harness-only tests with the expected opt-in skip. The integrated demonstration passed with the original manifest, and all 65 merged-target tests passed with a byte-identical copy in an alternate location. With the integration enabled, the missing setting, missing file and modified manifest each failed setup with an actionable diagnostic. Ruff lint, candidate formatting, mypy and whitespace checks passed. The final hygiene verification record retains the before-and-after manifests and preservation checks for the ten-file candidate.
