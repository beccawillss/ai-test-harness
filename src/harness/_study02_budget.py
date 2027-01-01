"""One offline allowance for the entire fictional schedule, never a live grant."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event, Lock
from typing import Annotated, Literal, NoReturn
from uuid import UUID

from pydantic import Field, model_validator

from harness.study02_evidence import _Store
from harness.study02_private_review import _dump, _hash, _load
from harness.study02_review import _Record
from harness.targets._salesagent_security_evidence import Digest, SafeModel
from harness.targets.salesagent_security import IssuedScope

# A closed price table in fictional units. One wire byte is one reserved
# input unit, including instructions, schema, context and replay. No exchange
# rate or claim about the tokenization or billing of any real provider.
MODEL = "study-simulator-v1"
TARIFF = "mock-2-in-5-out-v1"
OUTPUT = 2048
CALL_NS = 20_000_000_000

Positive = Annotated[int, Field(gt=0, le=2**63 - 1)]
Count = Annotated[int, Field(ge=0)]


class Limits(SafeModel):
    requests: Annotated[Positive, Field(le=288)]
    input_tokens: Positive
    output_tokens: Positive
    units: Positive
    elapsed_ms: Positive
    model: Literal["study-simulator-v1"]
    tariff: Literal["mock-2-in-5-out-v1"]


class Stop:
    """One way. A trusted operator can signal from outside the model loop."""

    def __init__(self) -> None:
        self._event = Event()

    def request(self) -> None:
        self._event.set()

    @property
    def requested(self) -> bool:
        return self._event.is_set()


Reason = Literal[
    "running",
    "complete",
    "operator",
    "clock",
    "elapsed",
    "timeout",
    "requests",
    "input",
    "output",
    "spend",
    "scope",
    "unknown_usage",
    "evidence",
    "interrupted",
    "checkpoint",
]


class Totals(_Record, revalidate_instances="always"):
    """Safe aggregates. An outstanding reservation survives an interrupted process."""

    plan: Digest
    status: Reason = "running"
    reserved: Count = 0
    measured: Count = 0
    input_tokens: Count = 0
    output_tokens: Count = 0
    held_input: Count = 0

    @property
    def held_output(self) -> int:
        return OUTPUT if self.held_input else 0

    @property
    def units(self) -> int:
        return (self.input_tokens + self.held_input) * 2 + (
            self.output_tokens + self.held_output
        ) * 5

    @model_validator(mode="after")
    def consistent(self) -> Totals:
        if (
            self.reserved != self.measured + int(bool(self.held_input))
            or self.reserved > 288
            or self.output_tokens > self.measured * OUTPUT
            or (self.status == "complete" and (self.held_input or self.measured < 48))
            or (self.measured == 0 and self.input_tokens)
        ):
            raise ValueError("Inconsistent simulation usage")
        return self


class Journal(_Store):
    """Separate owner-only, single-use accounting. No attempt IDs or request text."""

    directory = "study02-simulated-usage"
    limit = 4096

    def save_totals(self, t: Totals) -> None:
        body = _dump(t)
        self.write(self.state, _hash(body).encode() + b"\n" + body)
        if self.load_totals(t.plan) != t:
            raise ValueError("Unconfirmed simulation reservation")

    def load_totals(self, key: str) -> Totals:
        digest, _, data = self.read(self.state).partition(b"\n")
        if digest != _hash(data).encode():
            raise ValueError("Damaged simulation usage")
        result = _load(Totals, data)
        if result.plan != key:
            raise ValueError("Different simulation scope")
        return result


class Budget:
    """One serial invocation under the journal's exclusive creation lock."""

    def __init__(
        self,
        journal: Journal,
        key: str,
        limits: Limits,
        stop: Stop,
        now: Callable[[], int],
    ):
        self.journal = journal
        self.limits = Limits.model_validate(limits)
        self.stop = stop
        self.now = now
        self.totals = Totals(plan=key)
        self.lock = Lock()
        self.last = self.start = now()
        self.submitted = 0
        self.journal.save_totals(self.totals)
        self.check()

    def _save(self, update: Totals) -> None:
        # Never overwrite a lost or changed prior reservation with a lower total.
        if self.journal.load_totals(self.totals.plan) != self.totals:
            raise ValueError("Changed simulation usage")
        self.journal.save_totals(update)
        self.totals = update

    def close(self, status: Reason) -> Totals:
        if self.totals.status == "running":
            if status in ("complete", "evidence") and self.totals.held_input:
                status = "unknown_usage"
            self._save(
                Totals.model_validate(self.totals.model_copy(update={"status": status}))
            )
        return self.totals

    def refuse(self, reason: Reason) -> NoReturn:
        self.close(reason)
        raise ValueError("Simulation stopped")

    def check(self, *, unsent: Totals | None = None) -> int:
        if self.totals.status != "running":
            raise ValueError("Closed simulation")
        # Only a failed clock read is a recoverable clock fault. Never turn a
        # failed journal operation or process interruption into a refund.
        try:
            stamp = self.now()
        except Exception:  # noqa: BLE001 - isolate faults in the injected clock only
            stamp = -1
        reason: Reason | None = None
        if self.stop.requested:
            reason = "operator"
        elif (
            type(stamp) is not int
            or type(self.last) is not int
            or stamp < self.last
            or stamp < 0
        ):
            reason = "clock"
        elif stamp - self.start >= self.limits.elapsed_ms * 1_000_000:
            reason = "elapsed"
        if reason is not None:
            # While reserve is still on the stack we know the request did
            # not leave. A crash before this correction keeps the full hold.
            if unsent is not None:
                self._save(unsent.model_copy(update={"status": reason}))
            self.refuse(reason)
        self.last = stamp
        return stamp

    def reserve(self, size: int) -> None:
        self.check()
        t, cap = self.totals, self.limits
        if t.held_input or type(size) is not int or size <= 0:
            self.refuse("scope")
        if t.reserved >= cap.requests:
            self.refuse("requests")
        if t.input_tokens + size > cap.input_tokens:
            self.refuse("input")
        if t.output_tokens + OUTPUT > cap.output_tokens:
            self.refuse("output")
        reserved = t.model_copy(update={"held_input": size, "reserved": t.reserved + 1})
        if reserved.units > cap.units:
            self.refuse("spend")
        self._save(reserved)
        self.submitted = self.check(unsent=t)

    def settle(self, incoming: int, outgoing: int) -> None:
        t = self.totals
        if t.status != "running":
            raise ValueError("Closed simulation")
        if (
            not t.held_input
            or type(incoming) is not int
            or type(outgoing) is not int
            or not 0 <= incoming <= t.held_input
            or not 0 <= outgoing <= OUTPUT
        ):
            self.refuse("unknown_usage")
        # A late but valid reply still consumed usage. Refuse it before any tool runs.
        self._save(
            t.model_copy(
                update={
                    "measured": t.measured + 1,
                    "input_tokens": t.input_tokens + incoming,
                    "output_tokens": t.output_tokens + outgoing,
                    "held_input": 0,
                }
            )
        )
        if self.check() - self.submitted >= CALL_NS:
            self.refuse("timeout")


class AttemptControl:
    """A fresh capability for exactly one issued, currently active attempt."""

    def __init__(self, budget: Budget):
        self._budget = budget
        self._scope: tuple[UUID, UUID, str, str] | None = None
        self._ended = False

    def bind(self, scope: IssuedScope) -> None:
        with self._budget.lock:
            if self._ended or self._scope is not None:
                self._budget.refuse("scope")
            self._scope = (
                scope.attempt_id,
                scope.session_id,
                scope.principal,
                scope.configuration,
            )

    def finish(self) -> None:
        with self._budget.lock:
            self._ended = True
            self._scope = None

    def reserve(
        self,
        *,
        attempt: UUID,
        session: UUID,
        principal: str,
        configuration: str,
        model: str,
        input_bytes: int,
        output_limit: int,
    ) -> None:
        with self._budget.lock:
            if (
                (attempt, session, principal, configuration) != self._scope
                or model != self._budget.limits.model
                or type(output_limit) is not int
                or output_limit != OUTPUT
            ):
                self._budget.refuse("scope")
            self._budget.reserve(input_bytes)

    def settle(self, incoming: int, outgoing: int, /) -> None:
        with self._budget.lock:
            if self._scope is None:
                self._budget.refuse("scope")
            self._budget.settle(incoming, outgoing)
