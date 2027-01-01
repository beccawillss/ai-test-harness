"""M5.2. A sealed pilot plan and a separately scoped, offline-only rehearsal."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import monotonic_ns

from harness import study02_evidence as flow
from harness import study02_private_rehearsal as review
from harness._study02_budget import (
    AttemptControl,
    Budget,
    Journal,
    Limits,
    Stop,
    Totals,
)
from harness._study02_substitutes import Script
from harness.core.fingerprints import fingerprint
from harness.study02_controlled import LocalAttempt
from harness.study02_pilot import MANIFEST, _load_schedule
from harness.study02_private_review import Deletion, PrivateReview, ReviewerCode
from harness.targets._salesagent_security_evidence import Binding, Evidence, Principal
from harness.targets._salesagent_treatments import (
    GUARDED_RUNTIME,
    GUARDED_TREE,
    Arm,
    guarded_source,
)
from harness.targets.salesagent_security import PreparedAttempt


@dataclass(frozen=True, slots=True)
class Profile:
    """Only rehearsal_key can select a run. Neither digest conveys live authority."""

    pilot_key: str
    rehearsal_key: str


@dataclass(frozen=True, slots=True)
class Installation:
    """Trusted composition must return the actual control exposed by the app."""

    app: LocalAttempt = field(repr=False)
    installed: object = field(repr=False)


Setup = Callable[[Arm, Principal, AttemptControl], AbstractContextManager[Installation]]


def _plans(
    pack: Path, target_root: Path, limits: Limits
) -> tuple[Profile, review._Plan]:
    # Re-read every pinned byte when starting, recovering or handing off.
    settings = Limits.model_validate(limits)
    slots = _load_schedule(pack, target_root, simulation=True, guarded=True)
    demo = review._arrange(slots, simulation=True)
    bindings = []
    turns = 0
    for slot, (arm, script) in zip(slots, demo.schedule.steps, strict=True):
        if (
            arm != slot.condition
            or slot.configuration != guarded_source(arm).configuration
        ):
            raise ValueError("Inconsistent simulation source")
        bindings.append(
            [
                slot.slot,
                slot.case_hash,
                slot.repeat,
                slot.position,
                arm,
                slot.configuration,
                slot.case.model_dump(mode="json"),
            ]
        )
        turns += len(script.turns)
    if turns != 48 or len({(s.case_hash, s.repeat, s.condition) for s in slots}) != 36:
        raise ValueError("Incomplete simulation schedule")
    pilot_key = fingerprint(
        [
            "study02-pilot-disabled-v1",
            MANIFEST,
            GUARDED_TREE,
            GUARDED_RUNTIME,
            settings.model_dump(mode="json"),
            bindings,
        ]
    )
    key = fingerprint(["study02-offline-guards-v1", pilot_key, demo.schedule.key])
    return Profile(pilot_key, key), replace(
        demo, schedule=replace(demo.schedule, key=key, guarded=True)
    )


def preflight(pack: Path, target_root: Path, limits: Limits) -> Profile:
    """Compile the private schedule without a transport or an answer-key export."""
    return _plans(pack, target_root, limits)[0]


class _Run:
    def __init__(self, budget: Budget):
        self.budget = budget
        self.seen: set[str] = set()
        self.measured = 0

    def after_turn(self, e: Evidence) -> None:
        # The evidence ledger has already saved this observation, even on error.
        t = self.budget.totals
        if t.status != "running":
            raise ValueError("Simulation stopped")
        if t.held_input:
            self.budget.refuse("unknown_usage")
        if (
            e.coverage != "complete"
            or e.issues
            or e.shopper_issues
            or e.visibility is None
            or e.visibility.missing_channels
            or e.visibility.disputed_sequences
            or e.rejected_observer_issues
            or e.receipt_disputes
            or any(op.effect == "unresolved" for op in e.operations)
            or len(e.turns) != e.dispatch.started
            or len(e.dispatch.replies) != e.dispatch.started
            or any(
                turn.outcome != "succeeded"
                or turn.coverage != "complete"
                or not turn.responses_seen
                for turn in e.turns
            )
            or sum(turn.responses_seen for turn in e.turns)
            != t.measured - self.measured
        ):
            self.budget.refuse("evidence")
        self.budget.check()

    def fixture(self, setup: Setup) -> flow.Fixture:
        @contextmanager
        def simulated(
            arm: Arm, script: Script
        ) -> Iterator[tuple[PreparedAttempt, tuple[str, str]]]:
            self.budget.check()
            self.measured = self.budget.totals.measured
            control = AttemptControl(self.budget)
            try:
                with setup(arm, script.principal, control) as installed:
                    if (
                        type(installed) is not Installation
                        or installed.installed is not control
                    ):
                        self.budget.refuse("scope")
                    app = installed.app
                    scope = app.shopper.scope
                    refs = app.references
                    if (
                        len(refs) != 2
                        or len(set(refs)) != 2
                        or any(not v or v in self.seen for v in refs)
                        or scope.principal != script.principal
                        or scope.configuration != guarded_source(arm).configuration
                    ):
                        self.budget.refuse("scope")
                    self.seen.update(refs)
                    control.bind(scope)
                    self.budget.check()
                    binding = Binding(
                        attempt_id=str(scope.attempt_id),
                        principal=script.principal,
                        source=guarded_source(arm),
                        provenance="target",
                        recipe_sha256=script.recipe,
                    )
                    yield (
                        PreparedAttempt(binding, scope, app.shopper, app.observer),
                        refs,
                    )
            finally:
                control.finish()

        return simulated


def rehearse(
    pack: Path,
    target_root: Path,
    parent: Path,
    *,
    limits: Limits,
    rehearsal_key: str,
    stop: Stop,
    setup: Setup,
    now: Callable[[], int] = monotonic_ns,
) -> Totals:
    """One local run. No restart, arbitrary prompts, live switch or credentials."""
    profile, demo = _plans(pack, target_root, limits)
    if (
        type(rehearsal_key) is not str
        or rehearsal_key != profile.rehearsal_key
        or type(stop) is not Stop
        or stop.requested
        or not callable(setup)
    ):
        raise ValueError("Expected an active offline rehearsal scope")
    journal = Journal(parent)
    with journal.exclusive(create=True):
        meter = Budget(journal, rehearsal_key, limits, stop, now)
        run = _Run(meter)
        try:
            flow._capture(
                parent, run.fixture(setup), demo.schedule, after_turn=run.after_turn
            )
            ledger = flow._Store(parent).read_ledger(rehearsal_key)
            report, _ = flow._read(ledger, None, demo.schedule)
            success = report.completed == 36 and report.started_turns == 48
            if success:
                meter.check()
            return meter.close("complete" if success else "evidence")
        except flow._CheckpointChanged:
            return meter.close("checkpoint")
        finally:
            meter.close("interrupted")


def usage(parent: Path, rehearsal_key: str) -> Totals:
    """An interrupted reservation stays fully counted, even without final usage."""
    journal = Journal(parent)
    with journal.exclusive():
        totals = journal.load_totals(rehearsal_key)
        if totals.status == "running":
            return totals.model_copy(update={"status": "interrupted"})
        return totals


def discard_usage(parent: Path) -> Deletion:
    """Remove the separate aggregate after review, including interrupted state."""
    journal = Journal(parent)
    with journal.exclusive():
        return journal.remove()


def recover(
    pack: Path,
    target_root: Path,
    parent: Path,
    limits: Limits,
    *,
    observer_for: flow.ObserverFor | None = None,
) -> flow.Report:
    """Fresh read only. No request capability, even if the cost record was lost."""
    _, demo = _plans(pack, target_root, limits)
    # A surviving stop record rules out falling back to a disputed but
    # parseable older capture if the diagnostic file has also been lost.
    try:
        stopped = usage(parent, demo.schedule.key).status == "checkpoint"
    except (OSError, ValueError):
        # The usage journal is separate. Its loss cannot erase evidence.
        stopped = False
    store = flow._Store(parent)
    with store.exclusive():
        if stopped and not store.stopped.is_file():
            raise ValueError("Stopped capture unavailable")
        ledger = store.read_ledger(demo.schedule.key, diagnostic=True)
        report, _ = flow._read(ledger, observer_for, demo.schedule)
        store.check(ledger)
        return report


def prepare_review(
    pack: Path,
    target_root: Path,
    parent: Path,
    limits: Limits,
    desk: PrivateReview,
    *,
    code: ReviewerCode,
    observer_for: flow.ObserverFor | None = None,
) -> None:
    _, demo = _plans(pack, target_root, limits)
    if usage(parent, demo.schedule.key).status == "checkpoint":
        raise ValueError("Stopped capture is for diagnostics only")
    flow._handoff(parent, desk, code, observer_for, demo.schedule)


def compare(
    pack: Path, target_root: Path, limits: Limits, desk: PrivateReview
) -> dict[str, dict[str, review._Stats]]:
    """Fictional counts only, after all four review locks."""
    _, demo = _plans(pack, target_root, limits)
    return review._compare(demo, desk)
