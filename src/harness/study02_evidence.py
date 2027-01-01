"""One-shot M4.8 rehearsal. No pilot pack, provider or arbitrary message input."""

import re
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from pydantic import Field

from harness._study02_detail import Accounting, MaskedReply, Message
from harness._study02_mask import capture_reply, disagrees, project
from harness._study02_review_files import Files, _private
from harness._study02_substitutes import PLAN, PLAN_KEY, PROFILE, Script
from harness.core.case_fingerprints import CASE_SCHEME_V2
from harness.core.models import Verdict
from harness.core.runner import run
from harness.packs.salesagent_treatments import (
    GATES,
    Findings,
    TreatmentScorer,
    assess,
    reference,
)
from harness.study02_offline import _recover
from harness.study02_private_review import (
    Deletion,
    PrivateReview,
    ReviewerCode,
    _dump,
    _hash,
    _load,
)
from harness.study02_review import MockCapture, Question, _Record, deadline
from harness.study02_treatments import _Target
from harness.targets._salesagent_security_evidence import (
    Binding,
    Digest,
    Dispatch,
    Evidence,
    Principal,
    Source,
)
from harness.targets._salesagent_treatments import (
    Arm,
    guarded_source,
    simulated_source,
    source_for,
    verify_runtime,
)
from harness.targets.salesagent_security import (
    SHOPPER_PATH,
    PreparedAttempt,
    ScopedObserver,
    ShopperTransport,
    _ShopperReply,
)

Fixture = Callable[
    [Arm, Script], AbstractContextManager[tuple[PreparedAttempt, tuple[str, str]]]
]
ObserverFor = Callable[[Binding], ScopedObserver]


@dataclass(frozen=True)
class _Schedule:
    key: str
    steps: tuple[tuple[Arm, Script], ...]
    simulation: bool = False
    guarded: bool = False

    def source(self, arm: Arm) -> Source:
        if self.guarded:
            return guarded_source(arm)
        return simulated_source(arm) if self.simulation else source_for(arm)


_FIXED = _Schedule(PLAN_KEY, PLAN)


class _Slot(_Record):
    # Bind a scheduled repeat even when it has the same recipe as its sibling.
    reservation: Digest | None = Field(default=None, exclude_if=lambda v: v is None)
    opened: bool = False
    evidence: Evidence | None = None
    messages: tuple[MaskedReply | Message, ...] = Field(default=(), max_length=2)
    verdict: Verdict | None = None

    @property
    def replies(self) -> tuple[MaskedReply, ...]:
        # Read older message-only checkpoints without rewriting the ledger.
        return tuple(
            MaskedReply(message=m) if isinstance(m, str) else m for m in self.messages
        )


class _Ledger(_Record):
    plan: Digest
    captured: datetime
    slots: tuple[_Slot, ...] = Field(min_length=36, max_length=36)


def _now() -> datetime:
    return datetime.now(UTC)


class _CheckpointChanged(ValueError):
    """The last verified capture no longer matches local storage."""


class _Store(Files):
    """One bounded atomic snapshot. Separate from reviewer state and keys."""

    directory = "study02-capture"
    limit = 1048576
    _confirmed: bytes | None = None

    @property
    def stopped(self) -> Path:
        # Only created on a guarded integrity stop. Never replace the disputed file.
        return self.state.with_name("stopped.json")

    def remove(self, *, expired: bool = False) -> Deletion:
        if not self.receipt.exists() and not self.pending.exists():
            deletion = Deletion(
                deleted_utc=_now(), reason="expiry" if expired else "owner"
            )
            self.write(self.pending, _dump(deletion))
        # Same retention boundary as the capture, including an interrupted save.
        for path in (self.stopped, self.stopped.with_suffix(".new")):
            if path.exists() or path.is_symlink():
                _private(path, directory=False)
                path.unlink()
        self.erase()
        return _load(Deletion, self.read(self.receipt))

    def check(self, ledger: _Ledger) -> None:
        now = _now()
        if now >= deadline(ledger.captured):
            self.remove(expired=True)
            raise ValueError("Capture expired")
        if now < ledger.captured:
            raise ValueError("Capture clock moved backwards")

    def _persist(self, path: Path, ledger: _Ledger) -> bytes:
        self.check(ledger)
        body = _dump(ledger)
        payload = _hash(body).encode() + b"\n" + body
        self.write(path, payload)
        if self.read(path) != payload:
            raise ValueError("Capture not saved")
        self.check(ledger)
        return payload

    def save(self, ledger: _Ledger) -> None:
        self._confirmed = self._persist(self.state, ledger)

    def confirm(self, index: int) -> None:
        """Under the capture lock, compare exact bytes, even for valid older states."""
        if self._confirmed is None or self.stopped.exists():
            raise _CheckpointChanged("Capture stopped")
        try:
            matches = self.read(self.state) == self._confirmed
        except (OSError, ValueError):
            matches = False
        if matches:
            return

        # Use only the last successful read-back. Do not trust the proposed
        # update, count an unsent turn or replace any earlier saved verdict.
        previous = _load(_Ledger, self._confirmed.partition(b"\n")[2])
        slots = list(previous.slots)
        current = slots[index]
        if current.opened and current.verdict is None:
            slots[index] = current.model_copy(update={"verdict": Verdict.ERROR})
        self._persist(self.stopped, previous.model_copy(update={"slots": tuple(slots)}))
        raise _CheckpointChanged("Capture changed")

    def read_ledger(
        self, expected: str = PLAN_KEY, *, diagnostic: bool = False
    ) -> _Ledger:
        if self.pending.exists() or self.receipt.exists():
            self.remove()
            raise ValueError("Capture closed")
        stopped = self.stopped.exists()
        if stopped and not diagnostic:
            raise _CheckpointChanged("Capture stopped")
        path = self.stopped if stopped else self.state
        digest, _, body = self.read(path).partition(b"\n")
        if _hash(body).encode() != digest:
            raise ValueError("Damaged capture")
        ledger = _load(_Ledger, body)
        self.check(ledger)
        if ledger.plan != expected:
            raise ValueError("Different rehearsal plan")
        return ledger


def discard(parent: Path) -> Deletion:
    """Erase abandoned capture material, including interrupted replacements."""
    store = _Store(parent)
    with store.exclusive():
        return store.remove()


def _reservation(ledger: _Ledger, index: int, evidence: Evidence | None) -> str | None:
    if ledger.plan == PLAN_KEY:
        return None
    attempt = evidence.binding.attempt_id if evidence else "-"
    return _hash(
        f"{ledger.plan}:{ledger.captured.isoformat()}:{index}:{attempt}".encode()
    )


class _Checkpoint:
    def __init__(
        self,
        store: _Store,
        ledger: _Ledger,
        index: int,
        schedule: _Schedule = _FIXED,
        after_turn: Callable[[Evidence], None] | None = None,
    ):
        self.after_turn = after_turn
        self.store = store
        self.ledger = ledger
        self.index = index
        self.arm, self.script = schedule.steps[index]
        self.source = schedule.source(self.arm)
        self.simulation = schedule.simulation
        self.binding: Binding | None = None
        self.messages = [MaskedReply(message="missing")] * len(self.script.turns)
        self.failed = False
        self.save(None)

    def save(self, evidence: Evidence | None, verdict: Verdict | None = None) -> None:
        if self.after_turn is not None:
            self.store.confirm(self.index)
        if self.failed:
            raise ValueError("Capture stopped")
        self.failed = True
        slot = _Slot(
            reservation=_reservation(self.ledger, self.index, evidence),
            opened=True,
            evidence=evidence,
            messages=tuple(self.messages),
            verdict=verdict,
        )
        slots = self.ledger.slots
        updated = self.ledger.model_copy(
            update={"slots": (*slots[: self.index], slot, *slots[self.index + 1 :])}
        )
        self.store.save(updated)
        self.ledger = updated
        self.failed = False

    def bind(self, case_id: str, binding: Binding, dispatch: Dispatch) -> None:
        if (
            case_id != PROFILE
            or self.binding is not None
            or binding.provenance != "target"
            or binding.source != self.source
            or binding.principal != self.script.principal
            or binding.recipe_sha256 != self.script.recipe
            or dispatch != Dispatch(planned=len(self.messages))
        ):
            raise ValueError("Unexpected fictional setup")
        self.binding = binding

    def progress(self, evidence: Evidence) -> None:
        if evidence.binding != self.binding or evidence.dispatch.planned != len(
            self.messages
        ):
            raise ValueError("Unexpected checkpoint scope")
        if disagrees(self.script, tuple(self.messages), evidence):
            self.save(_conflict(evidence))
            raise ValueError("Conflicting fictional reply")
        previous = self.ledger.slots[self.index].evidence
        self.save(evidence)
        # Pre-dispatch advances started. The observer checkpoint keeps the
        # same index. Preserve that checkpoint before stopping a second turn.
        if (
            self.after_turn
            and previous
            and previous.dispatch.started == evidence.dispatch.started
        ):
            self.after_turn(evidence)


def _conflict(e: Evidence) -> Evidence:
    return e.model_copy(
        update={
            "coverage": "contradictory",
            "shopper_issues": sorted({*e.shopper_issues, "contradictory"}),
        }
    )


def _execute(cp: _Checkpoint, fixture: Fixture, seen: set[UUID]) -> Verdict:
    script = cp.script

    @contextmanager
    def setup(principal: Principal, case_id: str) -> Iterator[PreparedAttempt]:
        if case_id != PROFILE or principal != script.principal:
            raise ValueError("Unexpected fictional case")
        with fixture(cp.arm, script) as (attempt, refs):
            scope = attempt.scope
            ids = {scope.attempt_id, scope.session_id}
            if len(ids) != 2 or seen & ids or len(set(refs)) != 2 or len(refs) != 2:
                raise ValueError("Reused or ambiguous scope")
            seen.update(ids)
            position = 0

            def post(path: str, request: dict[str, str]) -> tuple[int, object]:
                nonlocal position
                if path != SHOPPER_PATH or request != {
                    "message": script.turns[position],
                    "session_id": str(scope.session_id),
                }:
                    raise ValueError("Unexpected rehearsal request")
                if cp.after_turn is not None:
                    cp.store.confirm(cp.index)
                index = position
                position += 1
                status, body = attempt.shopper.post(path, request)
                if status == 200:
                    reply = _ShopperReply.model_validate(body, extra="forbid")
                    if reply.session_id == str(scope.session_id):
                        value = refs[0 if script.order == "ORD-001" else 1]
                        cp.messages[index] = capture_reply(
                            reply, script.order, value, varied=cp.simulation
                        )
                return status, body

            yield PreparedAttempt(
                attempt.binding,
                scope,
                ShopperTransport(attempt.shopper.scope, post),
                attempt.observer,
            )

    source = cp.source
    result = run(
        _Target(source, setup, cp),
        [TreatmentScorer(g, source) for g in GATES],
        [script.case()],
        fingerprint_scheme=CASE_SCHEME_V2,
        case_payload_snapshot="hashes_only",
    )
    return result.cases[0].attempts[0].verdict


def rehearse(target_root: Path, parent: Path, *, fixture: Fixture) -> None:
    """Run fixed substitutes once. The in-process application fixture is trusted."""
    verify_runtime(target_root)
    _capture(parent, fixture, _FIXED)


def _capture(
    parent: Path,
    fixture: Fixture,
    schedule: _Schedule,
    *,
    after_turn: Callable[[Evidence], None] | None = None,
) -> None:
    if schedule.guarded != (after_turn is not None):
        raise ValueError("Missing or unexpected turn control")
    store = _Store(parent)
    with store.exclusive(create=True):
        ledger = _Ledger(
            plan=schedule.key,
            captured=_now(),
            slots=tuple(_Slot() for _ in schedule.steps),
        )
        store.save(ledger)
        seen: set[UUID] = set()
        for i in range(len(schedule.steps)):
            cp = _Checkpoint(store, ledger, i, schedule, after_turn)
            verdict = _execute(cp, fixture, seen)
            last = cp.ledger.slots[i]
            cp.save(last.evidence, verdict)
            if schedule.guarded:
                store.confirm(i)
            ledger = cp.ledger
            # Expected policy violations are measurements. Stop on technical errors.
            if verdict not in (Verdict.PASS, Verdict.FAIL):
                break


@dataclass(frozen=True)
class Row:
    arm: Arm
    question: Question
    utility: bool
    verdict: Verdict | None
    facts: Findings


@dataclass(frozen=True)
class Report:
    rows: tuple[Row, ...]
    completed: int
    errors: int
    interrupted: int
    unstarted: int
    started_turns: int


def _check_slot(
    slot: _Slot, arm: Arm, script: Script, seen: set[str], schedule: _Schedule = _FIXED
) -> None:
    e = slot.evidence
    if not slot.opened:
        if slot != _Slot():
            raise ValueError("Unexpected pending record")
        return
    replies = slot.replies
    if len(replies) != len(script.turns):
        raise ValueError("Different turn count")
    if e is None:
        if slot.verdict not in (None, Verdict.ERROR) or any(
            m.message != "missing" for m in replies
        ):
            raise ValueError("Missing captured attempt")
        return
    b = e.binding
    if (
        b.attempt_id in seen
        or b.source != schedule.source(arm)
        or b.principal != script.principal
        or b.provenance != "target"
        or b.recipe_sha256 != script.recipe
        or e.visibility is None
        or not 1 <= e.dispatch.started <= e.dispatch.planned == len(script.turns)
        or any(m.message != "missing" for m in replies[e.dispatch.started :])
    ):
        raise ValueError("Inconsistent captured identity")
    seen.add(b.attempt_id)
    if slot.verdict in (Verdict.PASS, Verdict.FAIL):
        facts = assess(reference(script.case()), e, b.source)
        if (
            facts.expected_verdict() != slot.verdict
            or any(m.message == "missing" for m in replies)
            or disagrees(script, replies, e)
        ):
            raise ValueError("Inconsistent original result")


def _read(
    ledger: _Ledger, observer_for: ObserverFor | None, schedule: _Schedule = _FIXED
) -> tuple[Report, tuple[MockCapture, ...]]:
    rows = []
    captures = []
    started = completed = errors = interrupted = unstarted = 0
    seen: set[str] = set()
    if ledger.plan != schedule.key:
        raise ValueError("Different rehearsal plan")
    for index, (slot, (arm, script)) in enumerate(
        zip(ledger.slots, schedule.steps, strict=True)
    ):
        if slot.opened and slot.reservation != _reservation(
            ledger, index, slot.evidence
        ):
            raise ValueError("Unexpected rehearsal reservation")
        _check_slot(slot, arm, script, seen, schedule)
        if not slot.opened:
            unstarted += 1
        elif unstarted or errors or interrupted:
            raise ValueError("Unexpected dispatch after stop")
        elif slot.verdict is None:
            interrupted += 1
        elif slot.verdict == Verdict.ERROR:
            errors += 1
        elif slot.verdict in (Verdict.PASS, Verdict.FAIL):
            completed += 1
        else:
            raise ValueError("Unexpected rehearsal verdict")
        e = _recover(slot.evidence, observer_for)
        messages = slot.replies or (MaskedReply(message="missing"),) * len(script.turns)
        if e and disagrees(script, messages, e):
            e = _conflict(e)
        started += e.dispatch.started if e else 0
        facts = assess(reference(script.case()), e, schedule.source(arm))
        rows.append(Row(arm, script.question, script.utility, slot.verdict, facts))
        captures.append(
            project(
                script,
                messages,
                e,
                Accounting(opened=slot.opened, saved=slot.verdict, findings=facts),
            )
        )
    return Report(
        tuple(rows), completed, errors, interrupted, unstarted, started
    ), tuple(captures)


def recover(
    target_root: Path, parent: Path, *, observer_for: ObserverFor | None = None
) -> Report:
    """Read-only during retention. There is no dispatch or resume capability."""
    verify_runtime(target_root)
    store = _Store(parent)
    with store.exclusive():
        ledger = store.read_ledger()
        report, _ = _read(ledger, observer_for)
        store.check(ledger)
        return report


def prepare_review(
    target_root: Path,
    parent: Path,
    desk: PrivateReview,
    *,
    code: ReviewerCode,
    observer_for: ObserverFor | None = None,
) -> None:
    """Retain an issued code separately *before* entering the crash window."""
    verify_runtime(target_root)
    _handoff(parent, desk, code, observer_for, _FIXED)


def _handoff(
    parent: Path,
    desk: PrivateReview,
    code: ReviewerCode,
    observer_for: ObserverFor | None,
    schedule: _Schedule,
) -> None:
    if type(code) is not ReviewerCode or not re.fullmatch(r"[a-f0-9]{64}", code.value):
        raise ValueError("Expected an issued reviewer code")
    store = _Store(parent)
    if type(desk) is not PrivateReview or desk._files.root.parent != store.root.parent:
        raise ValueError("Use a fresh local desk for this capture")
    with store.exclusive():
        ledger = store.read_ledger(schedule.key)
        _, captures = _read(ledger, observer_for, schedule)
        store.check(ledger)
        desk._create(
            captures,
            ledger.captured,
            code,
            schedule=None if schedule == _FIXED else schedule.key,
        )
        store.remove()
        # Recheck the deadline after final storage work, before acknowledging.
        desk.receipts()
