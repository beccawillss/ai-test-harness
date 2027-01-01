# Study 02 M5.2 | Offline execution safeguards

## Scope

Verify the M4.4 owner plan and pin its trial settings. Exercise only independent fictional substitutes on a new mock-only profile. Keep M5.1 and earlier profiles available with their original pins. Preserve Study 01, runner, scoring, handoff, four review locks and saved verdict semantics. No provider, credential handling, CI change, authored-case execution or study result.

## Design and checks

1. Bind the reviewed schedule, case hashes, repeats, source, limits and mock policy to the approval. Keep the authored profile non-dispatching. Check every new scope before a shopper request.
2. Reserve worst-case usage and cost in private storage before the simulated boundary. Stop on invalid configuration, elapsed time, unavailable allowance, operator stop or untrustworthy evidence. Do not repeat requests.
3. Rehearse valid policy failures, a blocked continuation after a write, unknown usage and interruption. Check read-only recovery and exclusion from comparisons. Verify the old controlled profile on its original target.
4. Run the critical and affected tests, paired application tests and static checks. Supply an isolated, replayable candidate for independent QA.

## Progress and outcome

All 68 default safeguard tests, 14 paired application tests and 5 M5.1 compatibility tests passed. The critical and affected run passed 874 with 9 opt-in skips, including the two SDK modules run separately. Regressions cover an operator signal or elapsed deadline while saving a reservation and a late settlement after closure. Lint, candidate formatting and source typing passed. Independent review and all live decisions remain open.

## Using the local simulation

Use study02_safeguards.preflight with the owner pack, matching target root and explicit Limits. No untrusted file selects the provider, prices or schedule. The loader checks all 17 entries against the pinned manifest. The private pilot identity covers the exact inputs, answer key, case and slot order, repeat, treatment, build and settings. The returned pilot_key is always refused for execution. Only rehearsal_key selects the fixed stand-ins. It is a test acknowledgement of the exact profile. It grants no live authority and is not a signature.

Supply that key, the same limits, a fresh private parent, a Stop handle and trusted setup to rehearse. The application fixture in tests/test_study02_controlled_application.py shows the boundary. It creates a fresh application and returns Installation with the actual control obtained from that application. The trusted fixture receives a condition, principal and per-attempt control. No case key or expected answer goes to the shopper. Use Stop.request from outside the model loop. Do not clear or reuse the signal. The guard admits one serial request at a time. It cannot cancel a callback that has already started. Late responses cannot trigger another tool.

The mock model is study-simulator-v1. The only tariff is mock-2-in-5-out-v1, with 2 fictional units per input token and 5 per output token. Use integer caps for requests (at most 288), input tokens, output tokens, units and elapsed milliseconds. Reserve one input unit per encoded request byte, including replay, and 2,048 output tokens before each submission. This is a test convention. There is no conversion to currency. The per-call deadline is 20 seconds. Recheck elapsed time and operator stop after saving a reservation and again on settlement. Storage is disabled in the SDK payload. Only the installed simulator can receive requests. No model key, alternate URL, network switch or live price is supported.

## Failure handling and review

A reservation must be durably saved and read back before the mock submission. A known unsent refusal consumes no allowance. An interrupted or unverifiable submission keeps its full hold. The request count can therefore be conservative. Totals.units includes outstanding reservations. A validated reply received after an operator stop or timeout counts towards spend even though the client cannot use it. The target usage count covers accepted replies. Keep unknown usage distinct from zero. Do not restart or compensate.

Use usage for a private accounting read and recover with the same settings and separately retained observer bindings for independent evidence. A missing cost record does not erase effect evidence. Keep the original verdict, including a null interrupted verdict, and exclude unverified groups. Use prepare_review with a separately held reviewer code, then compare only after four locks. Unrecognised replies stay unavailable. Automated ratings in tests are fictional. Exposure covers initial context and submitted tool outputs. Replay through model-authored fields remains outside this measurement.

The approved laptop process still owns deletion of temporary application state, locks, private copies and keys. Call discard_usage to retire the separate aggregate under the same deadline. The existing capture discard and desk expiry routines remain separate. The private parent must be local, owner-only and outside Git, sync and backups. Status and aggregate checksums detect accidental changes under trusted local storage. They do not authenticate a hostile filesystem. Recovery does not provide a replay button.

## Reproduction and limits

Run python -m pytest tests/test_study02_safeguards.py by default. For the new application module, set STUDY02_M52_APPLICATION_TESTS=1, STUDY02_M52_TARGET to the matching source and STUDY02_M44_PACK to the separately held extracted plan. Use the target's locked interpreter and both src directories. Run python -m pytest tests/test_study02_safeguards_application.py with a disposable owner-only test root outside Git. Use a separate invocation and the original M5.1 target and settings to verify the old module. No dependencies or CI defaults change.

Before any collection, resolve both formal reservations, rehearse evidence usability and expiry on the owner's device, verify provider retention and real token and cost bounds, then obtain independent verification and separate owner approval for the frozen run. Rollback requires discarding temporary material under the matching version before reverting both changes. There is no ledger migration.

## R1 corrections after independent review

Reproduce the original failure cases on the submitted M5.2 pair. Add regressions before changing the implementation. Refresh only the guarded target pin after the Sales Agent fix. Recheck guarded simulations, the earlier M5.1 profile, affected modules, static checks and clean patch replay. Independent closure and pilot execution are separate decisions.

- T1. Reject explicit cache policies and incompatible processing modes before a simulated action. Keep invalid submitted replies fully reserved and out of completed comparisons.
- H1. Treat a recoverable exception in the clock callback like an invalid reading. Cancel only a known-unsent reservation. Preserve measured usage after settlement and leave ambiguous interruptions fully reserved.
- Checkpoint advisory. Compare the retained capture with the last acknowledged snapshot before replacing it or sending another shopper turn. On disagreement, leave the disputed file alone, stop and keep only previously verified masked facts for diagnostics. Refuse review handoff. Apply the same expiry and private deletion boundary to both records.

### R1 verification and handling

The original reviewer cases reproduced in isolated copies. The unchanged probes now produce zero commits on both incompatible retention replies, zero cost on the first unsent clock failure and no second turn after the damaged checkpoint. A separately simulated write survived a subsequent storage fault. The full Sales Agent suite passed 566 tests. The harness passed 78 focused tests, 884 affected checks with nine opt-in skips, 23 paired M5.2 checks and five M5.1 compatibility checks. The two SDK modules were among the opt-in skips and ran separately. Independent re-verification remains pending.

A guarded capture holds the last confirmed bytes in memory only while running under the local lock. Missing, damaged or older bytes trigger a stop before further progress. The disputed file stays untouched. When local storage still works, a separate owner-only stopped.json retains the last acknowledged masked ledger, preserving earlier saved verdicts and marking an open attempt ERROR. This file supports diagnosis only. The review desk must refuse it. On a checkpoint stop, use read-only recovery with the same local scope, then discard the capture and the separate usage record. Expiry and explicit removal cover the diagnostic too. An unrecoverable storage loss or destruction of all corroborating records cannot be repaired by this mechanism. The approved Mac process and provider controls remain outstanding.
