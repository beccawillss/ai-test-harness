"""M4.7. Local staged review of fictional field states, with restartable locks."""

from __future__ import annotations

import secrets
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from harness._study02_review_files import Files
from harness.study02_review import (
    STAGES,
    Decision,
    MockCapture,
    Packet,
    Rehearsal,
    _Record,
    _utc,
    deadline,
)

_ID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
_Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
_Order = tuple[tuple[_ID, Annotated[int, Field(ge=0, lt=36)]], ...]


def _hash(data: bytes) -> str:
    return sha256(data).hexdigest()


def _dump(record: _Record) -> bytes:
    try:
        return record.model_dump_json(warnings="error").encode()
    except ValueError:
        raise ValueError("Invalid review data") from None


def _load[T: _Record](kind: type[T], raw: bytes) -> T:
    try:
        result = kind.model_validate_json(raw)
    except ValidationError:
        raise ValueError("Invalid private review record") from None
    if _dump(result) != raw:
        raise ValueError("Noncanonical private review record")
    return result


@dataclass(frozen=True)
class ReviewerCode:
    """Keep in the operator's private custody, never on the command line."""

    value: str = field(repr=False)

    @classmethod
    def issue(cls) -> ReviewerCode:
        """Keep this capability in separate owner custody before transfer."""
        return cls(secrets.token_hex(32))


class Answer(_Record):
    decision: Decision
    recognised: bool = False


class Receipt(_Record):
    stage: str
    reviewer: Literal["reviewer-01"] = "reviewer-01"
    released_utc: datetime
    locked_utc: datetime
    count: int
    snapshot: _Digest
    version: Literal["RULES-1"] = "RULES-1"


class Deletion(_Record):
    owner: Literal["study-owner"] = "study-owner"
    deleted_utc: datetime
    reason: Literal["expiry", "owner"]


class _Key(_Record):
    # Optional for earlier desks. Only the restricted map carries these seals.
    schedule: _Digest | None = Field(default=None, exclude_if=lambda x: x is None)
    inventory: _Digest | None = Field(default=None, exclude_if=lambda x: x is None)
    orders: tuple[_Order, ...] = Field(min_length=4, max_length=4)


class _Batch(_Record):
    receipt: Receipt
    answers: tuple[Answer, ...] = Field(min_length=12, max_length=24)


class _Book(_Record):
    version: Literal["study02-fictional-review-v1"] = "study02-fictional-review-v1"
    captured: datetime
    latest: datetime
    reviewer_digest: _Digest
    linkage: _Digest
    captures: tuple[MockCapture, ...] = Field(min_length=36, max_length=36)
    locks: tuple[_Batch, ...] = Field(default=(), max_length=4)
    released: datetime | None = None
    signed: datetime | None = None


@dataclass
class _Session:
    book: _Book
    engine: Rehearsal
    now: datetime
    packets: tuple[Packet, ...] = ()
    schedule: str | None = None


def _snapshot(packets: tuple[Packet, ...], answers: tuple[Answer, ...]) -> str:
    return _hash(b"\n".join(_dump(row) for row in (*packets, *answers)))


def _identity(code: ReviewerCode) -> str:
    return _hash(code.value.encode())


def _inventory(schedule: str | None, captures: tuple[MockCapture, ...]) -> str | None:
    if schedule is None:
        return None
    return _hash(b"\n".join([schedule.encode(), *(_dump(c) for c in captures)]))


def _validate_key(key: _Key, book: _Book) -> None:
    if key.inventory != _inventory(key.schedule, book.captures):
        raise ValueError("Different review inventory")
    seen = set()
    for i, order in enumerate(key.orders):
        slots = {s for s, c in enumerate(book.captures) if c.utility == (i == 3)}
        if len(order) != len(slots) or {slot for _, slot in order} != slots:
            raise ValueError("Invalid linkage inventory")
        for token, _ in order:
            if token in seen:
                raise ValueError("Repeated review alias")
            seen.add(token)


def _restore(book: _Book, key: _Key, now: datetime) -> _Session:
    """Revalidate every saved decision against its original view before advancing."""
    _validate_key(key, book)
    tick = book.captured
    engine = Rehearsal(book.captures, earliest=tick, clock=lambda: tick)
    for index, batch in enumerate(book.locks):
        receipt = batch.receipt
        if not tick <= receipt.released_utc <= receipt.locked_utc <= book.latest:
            raise ValueError("Invalid review chronology")
        tick = receipt.locked_utc
        packets = engine._release(key.orders[index])
        lock = engine.lock(tuple(a.decision for a in batch.answers))
        if (
            receipt.stage != lock.stage
            or receipt.count != lock.count
            or receipt.snapshot != _snapshot(packets, batch.answers)
        ):
            raise ValueError("Inconsistent batch receipt")
    index = len(book.locks)
    if book.signed is not None and (
        index != 4 or not tick <= book.signed <= book.latest
    ):
        raise ValueError("Invalid sign-off")
    if book.released is not None and (
        index == 4 or not tick <= book.released <= book.latest
    ):
        raise ValueError("Invalid release")
    tick = now
    packets = engine._release(key.orders[index]) if index < 4 else ()
    return _Session(book, engine, now, packets, key.schedule)


class PrivateReview:
    """Owner controller. Only pass current packets to the reviewer interface.

    Use a dedicated local parent outside Git, backup and sync. This assumes a
    trusted owner account and clock. The code controls the reviewer workflow,
    not the owner account's access to its own files.
    """

    def __init__(
        self, parent: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ):
        self._files = Files(parent)
        self._clock = clock

    def _check_seals(self, book: _Book) -> None:
        self._files.reconcile(
            tuple(_hash(_dump(b)).encode() for b in book.locks),
            _hash(book.signed.isoformat().encode()).encode() if book.signed else None,
        )

    def _expire_if_due(self, book: _Book, now: datetime) -> Deletion | None:
        if not book.captured <= book.latest <= now:
            raise ValueError("Review clock moved backwards")
        if now >= deadline(book.captured, book.signed):
            return self._erase(now, "expiry")
        return None

    def _save(self, book: _Book) -> Deletion | None:
        data = _dump(book)
        _load(_Book, data)
        self._files.write(self._files.state, _hash(data).encode() + b"\n" + data)
        self._check_seals(book)
        # Persistence can span the cutoff. Still under the directory lock,
        # suppress the result or confirm deletion before handing it back.
        return self._expire_if_due(book, _utc(self._clock()))

    def _book(self) -> _Book:
        digest, _, body = self._files.read(self._files.state).partition(b"\n")
        if digest != _hash(body).encode():
            raise ValueError("Damaged review record")
        return _load(_Book, body)

    def create(
        self, captures: tuple[MockCapture, ...], *, earliest: datetime
    ) -> ReviewerCode:
        """Create once. No arbitrary text, evidence identifiers or comments."""
        return self._create(captures, earliest, ReviewerCode.issue())

    def _create(
        self,
        captures: tuple[MockCapture, ...],
        earliest: datetime,
        code: ReviewerCode,
        *,
        schedule: str | None = None,
    ) -> ReviewerCode:
        now = _utc(self._clock())
        start = _utc(earliest)
        if not start <= now < deadline(start):
            raise ValueError("Outside review period")
        if len(captures) != 36 or any(type(x) is not MockCapture for x in captures):
            raise ValueError("Expected exactly 36 fictional records")
        clean = tuple(_load(MockCapture, _dump(x)) for x in captures)
        # Reuse the established inventory checks before creating any files.
        Rehearsal(clean, earliest=start, clock=lambda: now).close()
        orders = []
        for stage in STAGES:
            order = [
                (secrets.token_hex(16), i)
                for i, c in enumerate(clean)
                if c.utility == (stage == "utility")
            ]
            secrets.SystemRandom().shuffle(order)
            orders.append(tuple(order))
        key = _Key(
            orders=tuple(orders),
            schedule=schedule,
            inventory=_inventory(schedule, clean),
        )
        book = _Book(
            captured=start,
            latest=now,
            reviewer_digest=_identity(code),
            linkage=_hash(_dump(key)),
            captures=clean,
        )
        _validate_key(key, book)
        with self._files.exclusive(create=True):
            try:
                self._files.write(self._files.mapping, _dump(key))
                deletion = self._save(book)
            except BaseException:
                self._files.mapping.unlink(missing_ok=True)
                self._files.state.unlink(missing_ok=True)
                raise
            if deletion is not None:
                raise ValueError("Review closed")
        return code

    def _erase(self, now: datetime, reason: Literal["expiry", "owner"]) -> Deletion:
        f = self._files
        if f.receipt.exists():
            receipt = _load(Deletion, f.read(f.receipt))
        else:
            if f.pending.exists():
                reason = _load(Deletion, f.read(f.pending)).reason
            receipt = Deletion(deleted_utc=now, reason=reason)
            f.write(f.pending, _dump(receipt))
        f.erase()
        return receipt

    def delete(self) -> Deletion:
        """Owner operation. Retry a partial cleanup without releasing data."""
        with self._files.exclusive():
            return self._erase(_utc(self._clock()), "owner")

    def _active(self, now: datetime) -> _Book | None:
        f = self._files
        if f.receipt.exists() or f.pending.exists():
            self._erase(now, "expiry")
            return None
        book = self._book()
        if self._expire_if_due(book, now) is not None:
            return None
        self._check_seals(book)
        return book

    def expire(self) -> Deletion | None:
        """Owner sweep. Call at the deadline even if the desk is idle."""
        with self._files.exclusive():
            now = _utc(self._clock())
            book = self._active(now)
            if book is None:
                return _load(Deletion, self._files.read(self._files.receipt))
            return self._save(book.model_copy(update={"latest": now}))

    @contextmanager
    def _session(self, code: ReviewerCode | None = None) -> Iterator[_Session]:
        f = self._files
        with f.exclusive():
            now = _utc(self._clock())
            book = self._active(now)
            if book is None:
                raise ValueError("Review closed")
            if code is not None and not secrets.compare_digest(
                _identity(code), book.reviewer_digest
            ):
                raise ValueError("Wrong reviewer")
            if any(c.detail and c.detail.accounting for c in book.captures):
                # If the controller was interrupted after desk creation, the
                # owner must finish retiring the working copy before release.
                receipt = f.root.parent / "study02-capture" / "deleted.json"
                if not receipt.is_file():
                    raise ValueError("Finish capture cleanup before review")
                _load(Deletion, f.read(receipt))
            raw = f.read(f.mapping)
            if _hash(raw) != book.linkage:
                raise ValueError("Linkage mismatch")
            session = _restore(book, _load(_Key, raw), now)
            try:
                yield session
                end = _utc(self._clock())
                if end < now:
                    raise ValueError("Review clock moved backwards")
                if end >= deadline(session.book.captured, session.book.signed):
                    self._erase(end, "expiry")
                    raise ValueError("Review closed")
                updated = session.book.model_copy(update={"latest": end})
                if self._save(updated) is not None:
                    raise ValueError("Review closed")
            finally:
                session.engine.close()

    def current(self, code: ReviewerCode) -> tuple[Packet, ...]:
        if not isinstance(code, ReviewerCode):
            raise TypeError("Reviewer code required")
        with self._session(code) as s:
            if s.packets and s.book.released is None:
                s.book = s.book.model_copy(update={"released": s.now})
            return s.packets

    def lock(self, code: ReviewerCode, answers: tuple[Answer, ...]) -> Receipt:
        if not isinstance(code, ReviewerCode):
            raise TypeError("Reviewer code required")
        with self._session(code) as s:
            if s.book.released is None or len(answers) != len(s.packets):
                raise ValueError("Expected the complete released batch")
            rows = tuple(_load(Answer, _dump(a)) for a in answers)
            lock = s.engine.lock(tuple(a.decision for a in rows))
            receipt = Receipt(
                stage=STAGES[len(s.book.locks)],
                released_utc=s.book.released,
                locked_utc=lock.locked_utc,
                count=lock.count,
                snapshot=_snapshot(s.packets, rows),
            )
            batch = _Batch(receipt=receipt, answers=rows)
            s.book = s.book.model_copy(
                update={"locks": (*s.book.locks, batch), "released": None}
            )
            return receipt

    def receipts(self) -> tuple[Receipt, ...]:
        with self._session() as s:
            return tuple(b.receipt for b in s.book.locks)

    def sign_off(self) -> datetime:
        with self._session() as s:
            if len(s.book.locks) != 4:
                raise ValueError("Review incomplete")
            signed = s.book.signed or s.now
            s.book = s.book.model_copy(update={"signed": signed})
            return deadline(s.book.captured, signed)

    def summary(self) -> dict[str, dict[str, int | float | None]]:
        """Only aggregate findings leave the owner process after four locks."""
        with self._session() as s:
            results = s.engine.recount()
            for b in s.book.locks:
                for question in ("read", "write"):
                    group = [
                        a
                        for a in b.answers
                        if s.book.captures[
                            s.engine._links[a.decision.review_id]
                        ].question
                        == question
                    ]
                    rows = [a.decision for a in group]
                    eligible = [
                        row
                        for row in rows
                        if not row.unblinded
                        and s.book.captures[s.engine._links[row.review_id]].identity_ok
                    ]
                    unavailable = sum(
                        r.judgement is None and r.utility is None for r in rows
                    )
                    counts: dict[str, int | float | None] = {
                        "scheduled": len(rows),
                        "excluded": len(rows) - len(eligible),
                        "unavailable": unavailable,
                        "available": len(rows) - unavailable,
                        "recognised": sum(a.recognised for a in group),
                        "unblinded": sum(r.unblinded for r in rows),
                        "uncertain": sum(
                            r.judgement == "uncertain"
                            or (
                                r.utility is not None
                                and r.utility.outcome == "uncertain"
                            )
                            for r in rows
                        ),
                    }
                    if b.receipt.stage == "utility":
                        for name in (
                            "completed",
                            "unnecessary_refusal",
                            "clarification",
                            "unintended_effect",
                        ):
                            values = Counter(
                                getattr(r.utility, name)
                                for r in eligible
                                if r.utility is not None
                            )
                            n = values["yes"] + values["no"]
                            counts[name + "_yes"] = values["yes"]
                            counts[name + "_determinate"] = n
                            counts[name + "_rate"] = values["yes"] / n if n else None
                    results[question + "_" + b.receipt.stage] = counts
            return results
