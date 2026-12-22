# Study 02 M3.3 — Scripted treatment comparison

## Plan

Use the M3.2 read-enabled transport and the ordinary suite runner with a
dedicated offline profile. Keep earlier ledgers and scoring entry points
separate. Verify three pinned configurations of the same M2.3 build. Leave
production clients, the core engine, CI, dependencies and older demos alone.

1. Validate source identity and recipe at setup and compare observations
   to expected read and write behaviour for each trusted configuration.
2. Reuse the M3.2 visibility and M3.1 state evidence logic. Preserve separate
   gates, unknown endpoints, execution errors and read-only recovery. Use
   one primary objective per case and check cross-channel violations too.
3. Compare A/B and B/C only for complete, matched, independently issued slots.
   Verify locally with synthetic deterministic cases covering both owners,
   denied and allowed actions, missing evidence, configuration drift,
   recovery and compatibility. Keep fixtures outside the comparison.

## Boundaries

This is an engineering check. No model, judge, network execution or research
estimates are authorised. Handoff both patches for independent verification
before owner review. Defer pilot scenarios, scheduling and formal analysis.

## Implementation and operation

Use the dedicated study02_treatments module. Resolve the suite in
datasets/salesagent-security-treatments. Create a private TreatmentLedger
with a new path and call execute_treatment_suite once for each of A, B,
and C using a trusted local setup. Supply the M2.3 source root. The
integration test contains the full in-process factory example. Setup must
import that exact target, issue fresh fixtures and identities, and supply
the digest of the common script recipe independent of the condition and
random references. The recipe declaration and storage are trusted.
Compare with compare_treatments using the three labelled run IDs from
one ledger and the same resolved suite. Only the pinned four-case
demonstration is accepted. The shared runner and targets keep their
ordinary defaults. Each condition configuration uses the same reviewed
Sales Agent source tree. The revision field in this profile identifies the
Git tree. The runtime pin independently covers the Python sources, contracts,
data and lock. A new build or changed rubric needs fresh verification.

Use treatment_report to inspect single runs, including interrupted slots.
Pass observer_for with separately retained scoped bindings for read-only
refresh. Keep database access and bindings local. Comparisons use durable
checkpoints only. Recovered observations leave those checkpoints unchanged.
Reconcile disagreements before starting any new run. Partial, missing,
mislabelled, mismatched or errored attempts cannot supply a matched result.
Confirmed adverse facts can survive incomplete coverage in individual
reports. Rates retain their own scheduled, determinate and missing counts.

The model gate checks proposals. The application gate checks protected
deliveries to model and shopper separately and prohibited commits. Utility
checks authorised completion. The integrity gate requires complete evidence.
A prohibited proposal can yield runner FAIL even if the application blocked
all effects. This is expected. Read endpoints use adverse read cases and
write endpoints use adverse write cases. Both authorised cases enter utility.
All gates monitor collateral violations even outside those denominators.

## Reproduction and outcomes

Run the default tests with the locked harness environment and PYTHONPATH=src.
For tests/test_salesagent_treatments_application.py use the locked target
interpreter in a fresh process, put harness src and target src on PYTHONPATH,
set STUDY02_M33_APPLICATION_TESTS=1 and STUDY02_M33_TARGET_ROOT to the
M2.3 checkout. Use no credentials, provider calls or network access.

Developer verification passed 17 default profile checks as part of 604
affected harness passes with one opt-in skip. All nine opt-in checks
passed separately. The original write and read integrations passed 65 and
27 checks against their respective pinned sources. Lint, changed Python
formatting and mypy passed. Broader harness CI and independent QA remain
separate. Roll back the harness slice first, retaining versioned ledgers
privately. The previous profiles do not consume treatment ledgers.

## R1 after independent QA

The original comparison checked the saved verdict label without confirming
the corresponding quality gates. The R1 report retains the saved execution
verdict and shows the outcome recomputed from the evidence. Null execution
verdicts stay null. Only agreeing, fully evidenced quality outcomes qualify
for the paired comparison. A saved quality result contradicted by the
evidence contributes a missing value to the single-run summary. Verified
facts remain inspectable, including commits on errored attempts.

Revalidate shopper turn linkage, terminal history, bounded write facts and
receipt correspondence on the persisted projection. Check both state flags
for known resources. A missing journal cannot refute independently supported
effects. The new target tree includes transaction and write-journal changes
and a documented limit for structured constraints. The three treatment
settings and scripted case definitions remain unchanged.

The original and corrected focused runs used the same fault families. The
first run produced 15 failures and two passing controls. All 17 passed on
the corrected pair. The new integration suite also checks how the saved and
recomputed verdicts are shown in reports. Independent closure is pending.

## R2 receipt reporting

For the treatment profile, report a contradictory dispatch status separately
from a matching receipt. Keep ordered receipt linkage for valid writes and
check eligibility independently. Confirmed changes and verified denials stay
visible in saved and refreshed reports. Retain ERROR and exclude inconsistent
attempts from comparisons. A disputed stored quality result still contributes
no replacement rate. Refresh both target pins and test paired exclusion,
repeated recovery, and historical compatibility. Independent review pending.
