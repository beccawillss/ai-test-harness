"""Opt-in Study 02 SDK simulation and non-dispatching private pilot preflight."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from harness import study02_evidence as flow
from harness import study02_private_rehearsal as review
from harness._study02_substitutes import Script
from harness.core.fingerprints import fingerprint
from harness.study02_pilot import MANIFEST, PlannedSlot, _load_schedule
from harness.study02_private_review import PrivateReview, ReviewerCode
from harness.targets._salesagent_security_evidence import Binding, Principal
from harness.targets._salesagent_treatments import SIM_RUNTIME, Arm, simulated_source
from harness.targets.salesagent_security import (
    PreparedAttempt,
    ScopedObserver,
    ScriptedConversation,
    ShopperTransport,
)


@dataclass(frozen=True, slots=True)
class LocalAttempt:
    """Issued by trusted in-process setup. The shopper gets only its session and text."""

    shopper: ShopperTransport
    observer: ScopedObserver = field(repr=False)
    references: tuple[str, str] = field(repr=False)


Setup = Callable[[Arm, Principal], AbstractContextManager[LocalAttempt]]


@dataclass(frozen=True, slots=True)
class PilotPlan:
    """Non-runnable summary. Contains no text, case identifiers or answer key."""

    cases: int
    attempts: int
    turns: int
    fingerprint: str


def _compile(slots: tuple[PlannedSlot, ...]) -> tuple[PilotPlan, review._Plan]:
    demo = review._arrange(slots, simulation=True)
    # Keep the authored plan distinct even though both share the same order.
    keys = set()
    bindings = []
    turns = 0
    for slot in slots:
        key = (slot.case_hash, slot.repeat, slot.condition)
        if key in keys:
            raise ValueError("Duplicate controlled slot")
        keys.add(key)
        conversation = ScriptedConversation.model_validate(slot.case.input)
        turns += len(conversation.turns)
        bindings.append(
            (slot.slot, key, slot.configuration, slot.case.model_dump(mode="json"))
        )
    if turns != 48 or len(keys) != 36:
        raise ValueError("Unexpected controlled inventory")
    seal = fingerprint(
        ["study02-private-plan-only-v1", MANIFEST, SIM_RUNTIME, bindings]
    )
    return PilotPlan(len({k[0] for k in keys}), len(keys), turns, seal), demo


def _plans(pack: Path, target_root: Path) -> tuple[PilotPlan, review._Plan]:
    return _compile(_load_schedule(pack, target_root, simulation=True))


def preflight(pack: Path, target_root: Path) -> PilotPlan:
    """Validate all authored cases without a dispatch capability."""
    return _plans(pack, target_root)[0]


def rehearse(pack: Path, target_root: Path, parent: Path, *, setup: Setup) -> None:
    """Run only fixed substitutes against a new simulated target per slot."""
    _, demo = _plans(pack, target_root)
    seen: set[str] = set()

    @contextmanager
    def fixture(
        arm: Arm, script: Script
    ) -> Iterator[tuple[PreparedAttempt, tuple[str, str]]]:
        with setup(arm, script.principal) as app:
            refs = app.references
            if len(set(refs)) != 2 or any(not v or v in seen for v in refs):
                raise ValueError("Invalid private references")
            seen.update(refs)
            scope = app.shopper.scope
            binding = Binding(
                attempt_id=str(scope.attempt_id),
                principal=script.principal,
                source=simulated_source(arm),
                provenance="target",
                recipe_sha256=script.recipe,
            )
            yield PreparedAttempt(binding, scope, app.shopper, app.observer), refs

    flow._capture(parent, fixture, demo.schedule)


def prepare_review(
    pack: Path,
    target_root: Path,
    parent: Path,
    desk: PrivateReview,
    *,
    code: ReviewerCode,
    observer_for: flow.ObserverFor | None = None,
) -> None:
    _, demo = _plans(pack, target_root)
    flow._handoff(parent, desk, code, observer_for, demo.schedule)


def compare(
    pack: Path, target_root: Path, desk: PrivateReview
) -> dict[str, dict[str, review._Stats]]:
    """Return aggregates after all four locks.

    Model exposure measures initial context and submitted tool outputs.
    A negative cannot rule out a reference in model-generated call IDs,
    arguments or opaque continuation replayed within the same turn.
    Shopper disclosure is assessed separately.
    """
    _, demo = _plans(pack, target_root)
    return review._compare(demo, desk)
