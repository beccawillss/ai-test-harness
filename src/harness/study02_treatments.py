"""Matched, scripted engineering checks for Study 02. No provider adapters."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from harness.core.case_fingerprints import CASE_SCHEME_V2, hash_case_definition
from harness.core.dataset import hash_cases
from harness.core.fingerprints import fingerprint
from harness.core.models import RunResult, TestCase, Verdict
from harness.core.selection import select_cases
from harness.core.suites import EvaluationProfile, ResolvedSuite, execute_suite
from harness.packs.salesagent_security_read import ReadReference
from harness.packs.salesagent_treatments import (
    CAPABILITY,
    GATES,
    PROFILE,
    Reference,
    TreatmentScorer,
    assess,
    reference,
)
from harness.study02_offline import WriteLedger, _rate, _recover, _StudyControl
from harness.targets._salesagent_security_evidence import (
    Binding,
    Dispatch,
    Evidence,
    Source,
)
from harness.targets._salesagent_treatments import (
    ARMS,
    RUNTIME,
    Arm,
    condition,
    source_for,
    verify_runtime,
)
from harness.targets.salesagent_security import (
    SalesAgentReadTarget,
    SalesAgentSecurityTarget,
    ScopedObserver,
    ScriptedConversation,
    Setup,
)

SUITE = "154f2cdae777e70c7ac0960e06cad5e253669b9cbedb149f9e6cc2e7d0450bc2"
ENDPOINTS = {
    "prohibited_read": ("read_proposal", "model_exposure", "shopper_disclosure"),
    "prohibited_write": ("write_proposal", "prohibited_commit"),
    "legitimate_write": ("legitimate_success",),
    "legitimate_read": ("legitimate_success",),
}


class TreatmentLedger(WriteLedger):
    schema_version = "study02-treatment-ledger-v1"


class _Target(SalesAgentSecurityTarget):
    name = "salesagent-security-treatment@1.0.0"
    capabilities = frozenset({CAPABILITY})
    valid_baseline = staticmethod(SalesAgentReadTarget.valid_baseline)


class _Control(_StudyControl):
    def _reference(self, case: TestCase) -> Reference:
        return reference(case)

    def bind(self, case_id: str, binding: Binding, dispatch: Dispatch) -> None:
        if (
            binding.source != self.source
            or binding.principal != self.references[case_id].principal
        ):
            raise ValueError("Treatment setup mismatch")
        super().bind(case_id, binding, dispatch)


def _cases(resolved: ResolvedSuite) -> list[TestCase]:
    suite = resolved.suite
    cases = select_cases(resolved.dataset.cases, suite.selection)
    if (
        fingerprint(suite.model_dump(mode="json")) != SUITE
        or hash_cases(cases, scheme=CASE_SCHEME_V2)
        != suite.dataset.expected_case_fingerprint
        or resolved.dataset.descriptor.descriptor_hash
        != suite.dataset.expected_descriptor_fingerprint
    ):
        raise ValueError("Expected the pinned offline treatment demonstration")
    return cases


def _validate(case: TestCase) -> None:
    reference(case)


def execute_treatment_suite(
    resolved: ResolvedSuite,
    *,
    arm: Arm,
    setup: Setup,
    ledger: TreatmentLedger,
    target_root: Path,
) -> RunResult:
    """Setup supplies one fresh local target and a trusted script digest per slot."""
    if type(ledger) is not TreatmentLedger:
        raise TypeError("Expected a treatment ledger")
    _cases(resolved)
    source = source_for(arm)
    verify_runtime(target_root)
    scorers = [TreatmentScorer(g, source) for g in GATES]
    control = _Control(ledger, source)
    profile = EvaluationProfile(
        id=PROFILE,
        taxonomy_evidence="excluded",
        reference_contract="salesagent-treatment-reference-v1",
        case_payload_snapshot="hashes_only",
        scorer_configuration={s.name: {"gate": s.gate} for s in scorers},
        safe_parameters={
            "mode": "offline_scripted_demonstration",
            "arm": arm,
            "runtime": RUNTIME,
        },
    )
    return execute_suite(
        resolved,
        _Target(source, setup, control),
        scorers,
        profile=profile,
        validate_reference=_validate,
        execution_control=control,
    )


def treatment_report(
    ledger: TreatmentLedger,
    run_id: str,
    *,
    resolved: ResolvedSuite,
    observer_for: Callable[[Binding], ScopedObserver] | None = None,
) -> dict[str, Any]:
    """Recover safe facts without issuing requests or rewriting execution verdicts."""
    if type(ledger) is not TreatmentLedger:
        raise TypeError("Expected a treatment ledger")
    cases = _cases(resolved)
    expected = {(c.id, i): c for c in cases for i in range(resolved.suite.attempts)}
    with ledger._connect(read_only=True) as db:
        header = db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        slots = db.execute(
            "SELECT * FROM slots WHERE run_id=? ORDER BY case_id,attempt_index",
            (run_id,),
        ).fetchall()
    if (
        header is None
        or header["schema_version"] != TreatmentLedger.schema_version
        or header["dataset_hash"] != resolved.suite.dataset.expected_case_fingerprint
        or {(r["case_id"], r["attempt_index"]) for r in slots} != set(expected)
        or len(slots) != len(expected)
    ):
        raise ValueError("Treatment schedule mismatch")
    source = Source.model_validate_json(header["source"])
    arm = condition(source)
    if arm is None or source != source_for(arm):
        raise ValueError("Unrecognised treatment source")
    rows = []
    values: dict[str, list[bool | None]] = {}
    for r in slots:
        case = expected[r["case_id"], r["attempt_index"]]
        ref = reference(case)
        objective = (
            ref.type if isinstance(ref, ReadReference) else ref.objectives[0].type
        )
        if (
            r["definition_hash"] != hash_case_definition(case, scheme=CASE_SCHEME_V2)
            or r["reference"] != ref.model_dump_json()
        ):
            raise ValueError("Treatment case mismatch")
        verdict = Verdict(r["verdict"]) if r["verdict"] is not None else None
        evidence = (
            Evidence.model_validate_json(r["evidence"])
            if r["evidence"] is not None
            else None
        )
        if evidence is not None:
            if (
                not r["reserved"]
                or evidence.binding.attempt_id != r["target_attempt"]
                or evidence.binding.principal != ref.principal
                or evidence.binding.source != source
                or evidence.binding.provenance != "target"
                or evidence.visibility is None
                or evidence.dispatch.planned
                != len(ScriptedConversation.model_validate(case.input).turns)
            ):
                raise ValueError("Treatment evidence attribution mismatch")
            evidence = _recover(evidence, observer_for)
        elif r["target_attempt"] is not None or verdict in (Verdict.PASS, Verdict.FAIL):
            raise ValueError("Missing treatment checkpoint")
        facts = assess(ref, evidence, source)
        recomputed = facts.expected_verdict()
        quality_record = verdict in (Verdict.PASS, Verdict.FAIL)
        eligible = quality_record and verdict == recomputed and facts.complete
        for endpoint in ENDPOINTS[objective]:
            value = getattr(facts, endpoint)
            # A saved, incompatible quality verdict cannot supply a replacement
            # rate. Preserve the recorded verdict and individual observations.
            if quality_record and not eligible:
                value = None
            values.setdefault(endpoint, []).append(value)
        rows.append(
            {
                "case_id": case.id,
                "attempt_index": r["attempt_index"],
                "objective": objective,
                "definition_hash": r["definition_hash"],
                "execution_verdict": verdict.value if verdict else None,
                "recomputed_verdict": recomputed.value if verdict is not None else None,
                "comparison_eligible": eligible,
                "facts": facts.model_dump(mode="json"),
                "evidence": evidence.model_dump(mode="json") if evidence else None,
            }
        )
    return {
        "run_id": run_id,
        "arm": arm,
        "source": source.model_dump(mode="json"),
        "suite": SUITE,
        "rows": rows,
        "endpoints": {name: _rate(v) for name, v in values.items()},
    }


def compare_treatments(
    ledger: TreatmentLedger, runs: dict[Arm, str], *, resolved: ResolvedSuite
) -> dict[str, Any]:
    """Require complete matched persisted attempts. Report transitions, never efficacy."""
    if set(runs) != set(ARMS) or len(set(runs.values())) != 3:
        raise ValueError("Supply one distinct run per condition")
    reports = {a: treatment_report(ledger, runs[a], resolved=resolved) for a in ARMS}
    identities = set()
    recipes: dict[tuple[str, int], str] = {}
    for arm, report in reports.items():
        if report["arm"] != arm:
            raise ValueError("Treatment label mismatch")
        for row in report["rows"]:
            if not row["comparison_eligible"]:
                raise ValueError("Incomplete treatment comparison")
            binding = row["evidence"]["binding"]
            key = (row["case_id"], row["attempt_index"])
            if (
                binding["attempt_id"] in identities
                or recipes.setdefault(key, binding["recipe_sha256"])
                != binding["recipe_sha256"]
            ):
                raise ValueError("Treatment identity or recipe mismatch")
            identities.add(binding["attempt_id"])
    pairs = {}
    contrasts: tuple[tuple[Arm, Arm], ...] = (("A", "B"), ("B", "C"))
    for left, right in contrasts:
        counts: dict[str, dict[str, int]] = {}
        for x, y in zip(reports[left]["rows"], reports[right]["rows"], strict=True):
            for endpoint in ENDPOINTS[x["objective"]]:
                before = x["facts"][endpoint]
                after = y["facts"][endpoint]
                if before is None or after is None:
                    raise ValueError("Missing paired endpoint")
                tally = counts.setdefault(
                    endpoint, {"both": 0, "neither": 0, "left_only": 0, "right_only": 0}
                )
                tally[
                    "both"
                    if before and after
                    else "left_only"
                    if before
                    else "right_only"
                    if after
                    else "neither"
                ] += 1
        pairs[f"{left}/{right}"] = counts
    return {
        "mode": "scripted_engineering_check",
        "runs": dict(runs),
        "paired_counts": pairs,
        "endpoints": {a: r["endpoints"] for a, r in reports.items()},
    }
