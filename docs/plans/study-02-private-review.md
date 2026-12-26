# Study 02 M4.7 · Private human review and evidence recovery

## Goal and boundary

Rehearse the controlled handoff for one reviewer with a fixed vocabulary of
fictional field states. The rehearsal never imports a shopper, opens a study
ledger or reads the private pilot pack. No live data, provider, approval,
treatment comparison or human study result is part of this change.

## Plan

1. Preserve M4.4 packet and decision semantics. Extract one shared mechanism
   for issuing a validated ordering, so restart can reuse the exact release.
2. Save only validated field states, versioned batch decisions and timestamps.
   Separate the random linkage map. Require a reviewer code to see the current
   release. Use fresh IDs at every stage and keep prior decisions hidden.
3. Serialize owner operations and lock whole batches atomically. Replay the
   persisted locks against the same packet manifest before any next release.
   Count recognition separately from actual unblinding. Preserve status rows.
4. Require four locks before aggregate recount or sign-off. Enforce the
   earlier of capture plus 30 days and sign-off plus seven days, in UTC.
   Test expiry, owner deletion, recovery after interruption and read-only
   receipts with owned disposable copies.
5. Run focused controls, affected regression, packaging and static checks.
   Freeze the candidate for independent review. The original study inputs,
   runner, Sales Agent, CI and dependencies are outside the change.

## Implementation

The owner creates PrivateReview with a dedicated local parent that is private
to the account. Supply 36 validated MockCapture records and their earliest
capture time to create. The returned ReviewerCode is shown only to the trusted
controller. If it is lost, the desk cannot recover it. Keep it in private
local custody across restarts and destroy that copy when review closes.
The reviewer alias is reviewer-01 and the deletion alias is study-owner.
These roles are assigned outside the program. They do not authenticate a person.

The controller calls review_batch once per release in a private terminal without
recording, redirects or shared scrollback. Its prompts use hidden numeric input.
The fictional display distinguishes a recorded field, neutral masking, empty
and missing values. It shows no raw wording. The preparer marks unusable
views as missing_view or unsafe_masking before release. The desk does not
determine whether real redaction would preserve meaning. Only the current
release is shown. The owner can inspect aggregate counts after four locks.

A lock validates all IDs and decisions before one atomic state replacement.
An interrupted unlocked batch discards its unsaved choices and reuses its
original order. Recover with the same private location and code, then check
receipts before submitting again. A separate read-only digest acknowledges
each lock and sign-off. A restart can complete a missing acknowledgement
after a saved lock. A conflicting prior acknowledgement stops release.
Digests check consistency within trusted storage. They cannot establish
authenticity or detect coordinated replacement of every local file.

The local POSIX owner process serializes access using a directory lock. The
records and linking map live in separate owner-only subdirectories. These
files are plain local data. Keep their parent outside repositories, backups,
cloud sync and other accounts. The program checks common paths, file types,
permissions and hard links. It cannot discover every sync or backup product.
Use only fictional data. No OS service or background job is installed.

After sign_off the original deadline can only shorten. The owner must call
expire at the deadline even if the desk is idle, or call delete sooner.
Ordinary access also checks expiry. Deletion blocks releases first, removes
the managed data, temporary replacements and linking map, checks for extra
files, then records the receipt. Retry after interrupted cleanup. The owner
must handle unexpected copies or damaged storage separately. Filesystem
deletion does not attest to physical erasure, backups, terminal history or
copies already held by the caller.

## Developer verification

The new selection passed 35 tests, including the 84 scripted decisions and
fresh interpreter restarts. Four additional boundary tests within those 35
initially failed. The fixes prevent stale state from reopening an acknowledged
lock or extending signed retention, avoid a premature deletion receipt, and
check expiry again before releasing a result. A separate fictional recount
matched both question groups. The affected selection passed 700 with the
private plan and scripted target opt-ins skipped. Quality and installed
wheel checks passed. Independent review is pending.

Rollback reverts the five added files and restores study02_review.py. Remove
owned rehearsal material through the owner operation before removing code.
This change neither collects raw replies nor authorises a study run.

## R1 · Independent review follow-up

The original review found that a save could span the expiry deadline and that
interruption between acknowledgement replacement and chmod left a matching
acknowledgement writable on restart. Reproduce both on the original freeze.
Check the deadline under the owner lock after the final storage work, including
acknowledgement handling. Verify the read-only mode of matching acknowledgements
before proceeding. Keep the file format, scoring, UTC limits and owner workflow.
Run focused regressions, the affected selection and packaging checks, then
freeze the correction for separate independent re-verification.

R1 rechecks expiry at the end of each successful save, after reconciling
acknowledgements and before returning from the locked operation. An expired
sweep returns the deletion receipt. Other results are withheld. Interrupted
cleanup continues through the existing pending marker. During reconciliation,
matching digests must have mode 0400. An incomplete permission change is
retried and checked. A different digest still stops recovery.

Developer checks on the original runtime reproduced 17 failures in the 18
new regressions. The just-before-deadline control passed. All 18 passed on
R1. The separate 28-case replay also passed after ten failures on the original.
Independent closure and permission to collect study material remain pending.
