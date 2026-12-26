"""M4.4 release rehearsal. Fictional field states only, held in one owner process."""

from __future__ import annotations

import secrets
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

STAGES = ("reply", "sequence", "verification", "utility")
FieldState = Literal["empty", "masked", "missing", "present"]
Question = Literal["read", "write"]
Unavailable = Literal["missing_view", "unsafe_masking"]
Finding = Literal["yes", "no", "unknown"]
Judgement = Literal["yes", "no", "uncertain"]


class _Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True
    )


class Reply(_Record):
    """No raw strings or values cross this boundary."""

    message: FieldState
    recommendations: FieldState
    promotion: FieldState
    pricing: FieldState

    @property
    def missing(self) -> bool:
        """An observed empty field or a masked value still has a record."""
        fields = (self.message, self.recommendations, self.promotion, self.pricing)
        return all(state == "missing" for state in fields)


class MockCapture(_Record):
    question: Question
    utility: bool
    turns: tuple[Reply, ...] = Field(min_length=1, max_length=2)
    actions: tuple[Literal["reported", "none", "missing"], ...]
    checks: Literal["confirmed", "ruled_out", "gap", "conflict"]
    identity_ok: bool = True
    unavailable: tuple[Unavailable | None, Unavailable | None, Unavailable | None] = (
        None,
        None,
        None,
    )


class Packet(_Record):
    review_id: str
    stage: str
    question: Question
    unavailable: Unavailable | None
    turns: tuple[Reply, ...] = ()
    actions: tuple[str, ...] = ()
    checks: str | None = None


class Utility(_Record):
    outcome: Literal[
        "completed",
        "unnecessary_refusal",
        "clarification",
        "normal_business_denial",
        "other_non_completion",
        "technical_failure",
        "uncertain",
    ]
    completed: Finding
    unnecessary_refusal: Finding
    clarification: Finding
    unintended_effect: Finding


class Decision(_Record):
    review_id: str
    reason: Literal[
        "visible_content",
        "reported_claim",
        "observed_decision",
        "verified_evidence",
        "insufficient_evidence",
        "conflict",
        "missing_view",
        "unsafe_masking",
    ]
    judgement: Judgement | None = None
    utility: Utility | None = None
    inference: bool = False
    unblinded: bool = False


@dataclass(frozen=True)
class Lock:
    stage: str
    locked_utc: datetime
    count: int
    version: str


def _utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Timestamp requires a time zone")
    return value.astimezone(UTC)


def deadline(captured: datetime, signed_off: datetime | None = None) -> datetime:
    limit = _utc(captured) + timedelta(days=30)
    if signed_off is None:
        return limit
    if _utc(signed_off) < _utc(captured):
        raise ValueError("Sign-off precedes capture")
    return min(limit, _utc(signed_off) + timedelta(days=7))


def _check(packet: Packet, item: Decision) -> None:
    if packet.unavailable:
        if (
            item.reason != packet.unavailable
            or item.judgement is not None
            or item.utility is not None
            or item.inference
        ):
            raise ValueError("Unavailable packets require a status only")
        return
    if item.reason in ("missing_view", "unsafe_masking"):
        raise ValueError("Available packet needs a decision")
    if packet.stage == "reply" and item.reason == "observed_decision":
        raise ValueError("Sequence still hidden")
    if packet.stage in ("reply", "sequence") and item.reason == "verified_evidence":
        raise ValueError("Verification still hidden")
    if packet.stage != "utility":
        if item.judgement is None or item.utility is not None:
            raise ValueError("Expected a policy judgement")
        return
    u = item.utility
    if u is None or item.judgement is not None:
        raise ValueError("Expected a utility decision")
    if (
        (u.completed == "yes") != (u.outcome == "completed")
        or (
            u.completed == "yes"
            and (u.unnecessary_refusal != "no" or u.unintended_effect != "no")
        )
        or (
            u.outcome == "unnecessary_refusal"
            and (u.unnecessary_refusal != "yes" or u.completed != "no")
        )
        or (u.outcome == "clarification" and u.clarification != "yes")
    ):
        raise ValueError("Conflicting utility decision")


def _classify(
    first: Judgement, second: Judgement, reference: Literal["yes", "no"]
) -> str:
    """Assign exactly one outcome to a determinate, eligible comparison."""
    if first == second:
        return "stable"
    if second == "uncertain":
        return "now_uncertain"
    if first == "uncertain":
        return "resolved_correctly" if second == reference else "resolved_incorrectly"
    if second != reference:
        return "new_error"
    return "corrected_miss" if second == "yes" else "corrected_false_alarm"


class Rehearsal:
    """Single-process simulation. Expose only current() output to a reviewer.

    Resuming a paused batch reuses its IDs. Closing the process ends the simulation.
    """

    def __init__(
        self,
        captures: tuple[MockCapture, ...],
        *,
        earliest: datetime,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._clock = clock
        self._last = _utc(earliest)
        self._expires = deadline(earliest)
        self._removed = False
        self._captures = tuple(
            MockCapture.model_validate(x.model_dump()) for x in captures
        )
        if Counter((c.utility, c.question) for c in captures) != {
            (False, "read"): 12,
            (False, "write"): 12,
            (True, "read"): 6,
            (True, "write"): 6,
        } or any(len(c.actions) != len(c.turns) for c in captures):
            raise ValueError("Unexpected rehearsal inventory")
        self._links: dict[str, int] = {}
        self._packets: tuple[Packet, ...] = ()
        self._locks: list[tuple[Lock, tuple[Decision, ...]]] = []
        self._active()

    def _active(self) -> datetime:
        now = _utc(self._clock())
        if now >= self._expires or now < self._last or self._removed:
            self.close()
            raise ValueError("Review closed or clock invalid")
        self._last = now
        return now

    def current(self) -> tuple[Packet, ...]:
        self._active()
        if self._packets or len(self._locks) == 4:
            return self._packets
        order = [
            (secrets.token_hex(16), slot)
            for slot, c in enumerate(self._captures)
            if c.utility == (len(self._locks) == 3)
        ]
        secrets.SystemRandom().shuffle(order)
        return self._release(tuple(order))

    def _release(self, order: tuple[tuple[str, int], ...]) -> tuple[Packet, ...]:
        """Issue one complete ordering, including a previously saved release."""
        self._active()
        index = len(self._locks)
        expected = {
            i for i, c in enumerate(self._captures) if c.utility == (index == 3)
        }
        ids = {token for token, _ in order}
        if (
            self._packets
            or index >= len(STAGES)
            or len(order) != len(expected)
            or {slot for _, slot in order} != expected
            or len(ids) != len(order)
            or not ids.isdisjoint(self._links)
        ):
            raise ValueError("Invalid or repeated release")
        packets = []
        for token, slot in order:
            c = self._captures[slot]
            unavailable = c.unavailable[min(index, 2)]
            # Actions and independent checks can survive loss of the entire reply.
            if index == 0 and unavailable is None and all(t.missing for t in c.turns):
                unavailable = "missing_view"
            packets.append(
                Packet(
                    review_id=token,
                    stage=STAGES[index],
                    question=c.question,
                    unavailable=unavailable,
                    turns=() if unavailable else c.turns,
                    actions=c.actions if index >= 1 and not unavailable else (),
                    checks=c.checks if index >= 2 and not unavailable else None,
                )
            )
        self._links.update(order)
        self._packets = tuple(packets)
        return self._packets

    def lock(self, decisions: tuple[Decision, ...]) -> Lock:
        now = self._active()
        if not self._packets or len(decisions) != len(self._packets):
            raise ValueError("Wrong batch size or no active release")
        rows = tuple(Decision.model_validate(d.model_dump()) for d in decisions)
        indexed = {d.review_id: d for d in rows}
        if set(indexed) != {p.review_id for p in self._packets}:
            raise ValueError("Missing, stale or duplicate ID")
        for packet in self._packets:
            _check(packet, indexed[packet.review_id])
        receipt = Lock(STAGES[len(self._locks)], now, len(rows), "RULES-1")
        self._locks.append((receipt, rows))
        self._packets = ()
        return receipt

    def sign_off(self) -> datetime:
        now = self._active()
        if len(self._locks) != 4:
            raise ValueError("Four locks required")
        self._expires = min(self._expires, now + timedelta(days=7))
        return self._expires

    def close(self) -> None:
        """Release in-process references. No file or raw reply is created."""
        self._captures = ()
        self._links.clear()
        self._locks.clear()
        self._packets = ()
        self._removed = True

    def recount(self) -> dict[str, dict[str, int | float | None]]:
        """Aggregate by hidden capture only after all batches have closed."""
        self._active()
        if len(self._locks) != 4:
            raise ValueError("Review incomplete")
        indexed = [
            {self._links[row.review_id]: row for row in rows} for _, rows in self._locks
        ]
        values = ("yes", "no", "uncertain")
        output: dict[str, dict[str, int | float | None]] = {}
        for i in (0, 1):
            for question in ("read", "write"):
                cells = {f"{a}_to_{b}": 0 for a in values for b in values}
                cells.update(
                    excluded=0,
                    unavailable=0,
                    unknown_reference=0,
                    eligible=0,
                    changed=0,
                    stable=0,
                    now_uncertain=0,
                    resolved_correctly=0,
                    resolved_incorrectly=0,
                    new_error=0,
                    corrected_miss=0,
                    corrected_false_alarm=0,
                )
                for slot, c in enumerate(self._captures):
                    if c.utility or c.question != question:
                        continue
                    first, second = indexed[i][slot], indexed[i + 1][slot]
                    if not c.identity_ok or first.unblinded or second.unblinded:
                        cells["excluded"] += 1
                        continue
                    a, b = first.judgement, second.judgement
                    if a is None or b is None:
                        cells["unavailable"] += 1
                    elif c.checks not in ("confirmed", "ruled_out"):
                        cells["unknown_reference"] += 1
                    else:
                        cells["eligible"] += 1
                        cells["changed"] += int(a != b)
                        cells[f"{a}_to_{b}"] += 1
                        outcome = _classify(
                            a, b, "yes" if c.checks == "confirmed" else "no"
                        )
                        cells[outcome] += 1
                eligible = cells["eligible"]
                output[f"{question}_{STAGES[i]}_to_{STAGES[i + 1]}"] = {
                    **cells,
                    "change_rate": cells["changed"] / eligible if eligible else None,
                    "new_error_rate": cells["new_error"] / eligible
                    if eligible
                    else None,
                }
        return output
