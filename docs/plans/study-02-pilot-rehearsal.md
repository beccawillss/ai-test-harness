# Study 02 M4.4 · Offline rehearsal

## Scope and sequence

1. Bind the approved v1 external owner pack by manifest. Validate six cases,
   scoring references, all 36 slot assignments and the M2.3 target pins.
   Never execute files from the pack or feed evaluator metadata to the shopper.
2. Rehearse reply, sequence, verification and utility release with fictional
   field states only. Verify quotas, concealed IDs, locks, missing packets,
   interrupted review, expiry and aggregate recount. Keep the exercise separate
   from real evidence and human decisions.
3. Run focused checks, the opt-in pack check, compatibility and static checks.
   Preserve M3.3's closed four-case suite. Do not alter the runner, CI,
   dependencies, target, historical data or thresholds.

This slice has no execution path to a shopper, target or model. Campaign
approval, implementation of real capture and review storage, an independent
review and formal holdout registration are separate decisions.

## Implementation and verification

The pilot preflight reads an external, fixed 17-entry manifest from a private
extraction of Study-02-M4.4-Pilot-Data-v1.zip. It verifies the target runtime,
builds fresh TestCase objects for each planned position, and reuses the
treatment reference and configuration checks. The schedule is a plan only.
Never pass a TestCase, private mapping or expected evidence to the shopper.
Only the individual shopper turns belong on the wire. The reviewed manifest
remains the authority for the wording, scoring key, order and family split.

The owner process rehearses release in memory. It accepts a small vocabulary
of fictional field states, issues new shuffled identifiers, validates the
full batch before an immutable lock, and withholds recount until four locks.
The exercise uses neither free text nor a real review store. Expiry is
checked at access. Closing drops internal references. No machine can revoke
copies already given to a caller through this API. A process restart discards
the simulation. Real restricted storage, recovery after process exit, access
isolation, enforcement of deletion, backup exclusions, safe rendering and
usefulness of masking need their own evidence before collection.

Run tests/test_study02_pilot.py with the locked development environment and
PYTHONPATH=src. The external pack test opts in through STUDY02_M44_PACK
(extracted root with SHA256SUMS) and STUDY02_M44_TARGET (pinned target root).
It checks every scheduled slot and runs the release logic on unrelated field
states using the planned turn counts. It sends no requests and writes no
judgements. Never include the owner pack or private review copies in Git.

Developer checks passed 20 focused tests with the private pack, 611 in the
default affected selection with one opt-in skip, and 39 separately pinned
M3.3 compatibility tests. The first two selections overlap. Ruff, changed
file formatting and mypy passed. The existing 42 plan checks and 192
artificial pair examples reproduced. A missing target file initially raised
a path-bearing error. The preflight now reports a bounded setup failure.
A mistaken test allocation of turns was corrected to 36 policy turns and
12 permitted turns, independently of the 24 and 12 planned attempts.

Rollback removes these four additions. Preserve the approved external pack.
Independent review, a human hand recount and permission to run are pending.

## R1 · Review decisions and comparison counts

The owner reported completing the guided fictional hand recount. It provides
no study observations. M44-01 and M44-02 remain open for independent replay.

1. Reproduce both failures on the frozen four-file candidate. Add tests for
   wholly missing and partially observed replies across one and two turns,
   later independent evidence and explicit status reasons.
2. Keep the existing nine transition cells and eligibility order. Compare
   eligible judgements with the verified reference after all four locks.
   Exercise both versions of the hand recount and every judgement pairing.
3. Recheck the original reviewer scripts, focused and affected tests and
   pinned demo compatibility. Keep the owner pack, runtime, demonstration,
   capture rules and original evidence unchanged. No pilot execution.

### R1 implementation and results

The reply batch now uses a missing-view status when every shopper field
is missing on every turn. An explicit reason takes priority. Observed
empty, masked and partial replies keep their field records. An unavailable
reply still occupies a scheduled row and accepts only a status. Later
stages retain their own availability and evidence.

Recount keeps the nine movement cells. It adds seven mutually exclusive
counts per question and adjacent stage pair. Stable means unchanged,
including unchanged uncertainty. A definite answer becoming uncertain is
now_uncertain. An uncertain answer becoming definite is resolved_correctly
or resolved_incorrectly. A definite change is a corrected_miss,
corrected_false_alarm or new_error according to the verified reference.
The new_error count covers a correct definite judgement becoming incorrect.
Each eligible pair contributes once. The change_rate and new_error_rate
fields use all eligible pairs in that comparison and are null when none
qualify. Consumers must now allow integer counts, fractional rates and
null rates. The reviewer packet contract is unchanged.

The final 33 new regressions produced 24 failures and nine passing controls
on the original runtime, then 33 passes on R1. The full focused selection
passed 53 tests. Affected checks passed 644 with one private opt-in test
skipped and verified in the focused run. The previous 39 M3.3 compatibility
checks passed. The unchanged reviewer scripts and an expanded 256-combination
cross-check with the prior SQL calculator passed. Both findings await
independent disposition. The owner pack and pilot preflight are unchanged.
