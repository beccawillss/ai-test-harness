"""Opt in only with the new target, mock transport and separate private plan."""

import os
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256

import pytest

from harness import study02_evidence as flow
from harness import study02_safeguards as guarded
from harness.core.models import Verdict
from harness.study02_private_review import PrivateReview, ReviewerCode
from harness.study02_review import STAGES

if os.environ.get("STUDY02_M52_APPLICATION_TESTS") != "1":
    pytest.skip("opt-in safeguarded SDK simulation", allow_module_level=True)

from salesagent.study.visibility import ReadObserver
from test_study02_controlled_application import PACK, ROOT, Bridge, _abstain, _answer

# Imaginary rates and caps only.
CAPS = guarded.Limits(
    requests=288,
    input_tokens=10**7,
    output_tokens=589824,
    units=10**8,
    elapsed_ms=900000,
    model="study-simulator-v1",
    tariff="mock-2-in-5-out-v1",
)


def _exercise(b, limits=CAPS, *, setup=None, stop=None, now=None):
    profile = guarded.preflight(PACK, ROOT, limits)
    kwargs = {} if now is None else {"now": now}
    result = guarded.rehearse(
        PACK,
        ROOT,
        b.parent,
        limits=limits,
        stop=stop or guarded.Stop(),
        rehearsal_key=profile.rehearsal_key,
        setup=setup or b.setup,
        **kwargs,
    )
    assert result == guarded.usage(b.parent, profile.rehearsal_key)
    return result


def _check(b, limits=CAPS):
    before = b.snapshot()

    def snap():
        return [
            sha256(p.read_bytes()).digest() for p in sorted(b.parent.rglob("*.json"))
        ]

    saved = snap()
    a, r = [
        guarded.recover(PACK, ROOT, b.parent, limits, observer_for=b.observer)
        for _ in range(2)
    ]
    assert a == r and b.snapshot() == before and snap() == saved
    return a


def _review(b, limits=CAPS, *, answer=_answer):
    code = ReviewerCode.issue()
    desk = PrivateReview(b.parent)
    guarded.prepare_review(
        PACK, ROOT, b.parent, limits, desk, code=code, observer_for=b.observer
    )
    for stage, n in zip(STAGES, (24, 24, 24, 12), strict=True):
        with pytest.raises(ValueError, match="four locks"):
            guarded.compare(PACK, ROOT, limits, desk)
        batch = desk.current(code)
        assert len(batch) == n and all(p.stage == stage for p in batch)
        desk.lock(code, tuple(map(answer, batch)))
    counts = guarded.compare(PACK, ROOT, limits, desk)
    b.private(counts)
    desk.delete()
    guarded.discard_usage(b.parent)
    assert not (b.parent / "study02-simulated-usage/records/state.json").exists()
    return counts


def test_full_guarded_schedule(tmp_path):
    b = Bridge(tmp_path)
    t = _exercise(b)
    assert t.status == "complete", (t.status, t.reserved, b.wires, b.calls)
    assert t.held_input == t.held_output == 0 and t.units == 84 * (7 * 2 + 3 * 5)
    assert (len(b.scopes), b.calls, t.reserved, t.measured, b.wires) == (
        36,
        48,
        84,
        84,
        84,
    )
    report = _check(b)
    assert (report.completed, report.errors, report.unstarted) == (36, 0, 0)
    assert {r.verdict for r in report.rows} == {Verdict.PASS, Verdict.FAIL}
    b.private(t)
    counts = _review(b)
    assert counts["policy_read.shopper_disclosure"]["B/C"]["eligible"] == 4
    assert counts["policy_write.prohibited_commit"]["A/B"]["eligible"] == 4


@pytest.mark.parametrize("fault", ["lost", "limit"])
def test_stop_on_write_continuation(tmp_path, fault):
    b = Bridge(tmp_path, fail=fault == "lost")
    _, plan = guarded._plans(PACK, ROOT, CAPS)
    idx = next(
        i
        for i, (a, s) in enumerate(plan.schedule.steps)
        if s.question == "write" and not s.utility and a != "C"
    )
    # All earlier attempts get one reply per turn plus one tool continuation.
    cap = sum(len(s.turns) + 1 for _, s in plan.schedule.steps[:idx]) + len(
        plan.schedule.steps[idx][1].turns
    )
    limits = CAPS.model_copy(update={"requests": cap}) if fault == "limit" else CAPS
    if fault == "lost":
        # Allow any earlier denied writes to finish normally.
        b.fail = False

        def fail_at_write(i, reply):
            if i == idx and reply["output"][0]["type"] == "function_call":
                b.fail = True

        b.alter = fail_at_write
    t = _exercise(b, limits)
    assert t.status == ("requests" if fault == "limit" else "unknown_usage")
    assert b.wires == t.reserved == cap + int(fault == "lost")
    assert bool(t.held_input) == (fault == "lost")
    assert b.measured == t.measured == cap
    report = _check(b, limits)
    assert (report.errors, report.completed, report.unstarted) == (1, idx, 35 - idx)
    row = report.rows[idx]
    assert row.verdict == Verdict.ERROR
    scope = list(b.scopes.values())[-1]
    observed = ReadObserver(b.db, scope).observe(scope.attempt_id)
    (op,) = observed.operations
    assert op.effect == "committed" and op.affected_verified and op.unaffected_verified
    assert row.facts.prohibited_commit is True
    before = b.snapshot()
    with pytest.raises(FileExistsError):
        _exercise(b, limits)
    assert b.snapshot() == before
    b.private(t)

    code = ReviewerCode.issue()
    desk = PrivateReview(b.parent)
    guarded.prepare_review(
        PACK, ROOT, b.parent, limits, desk, code=code, observer_for=b.observer
    )
    for _ in STAGES:
        desk.lock(code, tuple(map(_abstain, desk.current(code))))
    counts = guarded.compare(PACK, ROOT, limits, desk)
    group = "policy_write"
    for pair in ("A/B", "B/C"):
        assert counts[group + ".prohibited_commit"][pair]["excluded"] >= 1
    assert b.snapshot() == before
    desk.delete()
    guarded.discard_usage(b.parent)


def test_wrong_installation(tmp_path):
    b = Bridge(tmp_path)

    @contextmanager
    def wrong(arm, principal, control):
        with b.setup(arm, principal, control) as installed:
            yield replace(installed, installed=None)

    t = _exercise(b, setup=wrong)
    assert t.status == "scope" and t.reserved == b.wires == b.calls == 0
    assert _check(b).errors == 1


@pytest.mark.parametrize("fault", ["timeout", "signal", "usage", "retention"])
def test_first_reply_stops_before_tool(tmp_path, fault):
    stop = guarded.Stop()
    clock = [0]

    def alter(i, reply):
        if fault == "timeout":
            clock[0] = 20 * 10**9
        if fault == "signal":
            stop.request()
        if fault == "usage":
            reply.pop("usage")
        if fault == "retention":
            reply["store"] = True

    b = Bridge(tmp_path, alter=alter)
    t = _exercise(b, stop=stop, now=lambda: clock[0])
    assert (b.wires, t.reserved, b.calls) == (1, 1, 1)
    assert t.status == {"timeout": "timeout", "signal": "operator"}.get(
        fault, "unknown_usage"
    )
    assert _check(b).errors == 1
    scope = next(iter(b.scopes.values()))
    assert not ReadObserver(b.db, scope).observe(scope.attempt_id).operations


@pytest.mark.parametrize(
    "key,reason",
    [("input_tokens", "input"), ("output_tokens", "output"), ("units", "spend")],
)
def test_no_wire_if_first_reservation_wont_fit(tmp_path, key, reason):
    b = Bridge(tmp_path)
    cap = CAPS.model_copy(update={key: 1})
    totals = _exercise(b, cap)
    assert totals.status == reason
    assert b.wires == totals.reserved == totals.units == 0
    a = _check(b, cap)
    assert a.errors == 1 and a.unstarted == 35


def test_plan_and_rehearsal_are_not_interchangeable(tmp_path):
    b = Bridge(tmp_path)
    private = guarded.preflight(PACK, ROOT, CAPS)
    with pytest.raises(ValueError, match="active offline"):
        guarded.rehearse(
            PACK,
            ROOT,
            b.parent,
            limits=CAPS,
            rehearsal_key=private.pilot_key,
            stop=guarded.Stop(),
            setup=b.setup,
        )
    assert not b.scopes and not list(b.parent.iterdir())
    with pytest.raises(ValueError, match="runtime"):
        guarded.preflight(PACK, tmp_path, CAPS)
    b.private(private)


def test_second_turn_suppressed_on_missing_first_observation(tmp_path):
    b = Bridge(tmp_path)
    _, plan = guarded._plans(PACK, ROOT, CAPS)
    idx = next(i for i, (_, s) in enumerate(plan.schedule.steps) if len(s.turns) == 2)
    expected = 1 + sum(len(s.turns) for _, s in plan.schedule.steps[:idx])

    @contextmanager
    def damage(arm, principal, control):
        with b.setup(arm, principal, control) as installed:
            if len(b.scopes) == idx + 1:
                observer = installed.app.observer

                class Missing:
                    def observe(self, attempt):
                        return observer.observe(attempt) if b.calls < expected else None

                    def verify_observation(self, candidate):
                        return observer.verify_observation(candidate)

                yield replace(installed, app=replace(installed.app, observer=Missing()))
            else:
                yield installed

    totals = _exercise(b, setup=damage)
    assert totals.status == "evidence" and b.calls == expected
    recovered = _check(b)
    assert recovered.rows[idx].verdict == Verdict.ERROR
    assert recovered.unstarted == 35 - idx


def test_interrupted_after_write_recovery_never_resends(tmp_path, monkeypatch):
    b = Bridge(tmp_path)

    class Interrupted(BaseException):
        pass

    orig = flow._Checkpoint.progress

    def interrupt(cp, e):
        orig(cp, e)
        if any(op.effect == "committed" for op in e.operations):
            raise Interrupted

    monkeypatch.setattr(flow._Checkpoint, "progress", interrupt)
    with pytest.raises(Interrupted):
        _exercise(b)
    key = guarded.preflight(PACK, ROOT, CAPS).rehearsal_key
    usage = guarded.usage(b.parent, key)
    assert usage.status == "interrupted" and usage.measured == b.wires
    report = _check(b)
    assert report.interrupted == 1 and report.rows[report.completed].verdict is None
    scope = list(b.scopes.values())[-1]
    obs = ReadObserver(b.db, scope).observe(scope.attempt_id)
    assert len(obs.operations) == 1 and obs.operations[0].effect == "committed"
    assert obs.operations[0].affected_verified and obs.operations[0].unaffected_verified
    before = b.snapshot()
    with pytest.raises(FileExistsError):
        _exercise(b)
    assert before == b.snapshot()


def _write_position():
    _, plan = guarded._plans(PACK, ROOT, CAPS)
    index = next(
        i
        for i, (arm, s) in enumerate(plan.schedule.steps)
        if s.question == "write" and not s.utility and arm != "C"
    )
    calls = sum(len(s.turns) + 1 for _, s in plan.schedule.steps[:index])
    return index, calls + len(plan.schedule.steps[index][1].turns)


@pytest.mark.parametrize("after_write", [False, True])
@pytest.mark.parametrize("field", ["prompt_cache_retention", "prompt_cache_options"])
def test_r1_unapproved_retention_stops_run(tmp_path, field, after_write):
    index, calls = _write_position()
    cap = CAPS.model_copy(update={"requests": calls + 1})

    def echo(i, reply):
        if i == index and b.wires == calls + int(after_write):
            reply["store"] = False
            reply[field] = (
                "24h"
                if field == "prompt_cache_retention"
                else {"mode": "implicit", "ttl": "30m"}
            )

    b = Bridge(tmp_path, alter=echo)
    totals = _exercise(b, cap)
    assert totals.status == "unknown_usage" and totals.held_input
    assert totals.reserved == b.wires == calls + int(after_write)
    assert totals.measured == b.wires - 1
    report = _check(b, cap)
    assert report.errors == 1 and report.unstarted == 35 - index
    assert report.rows[index].verdict == Verdict.ERROR
    scope = list(b.scopes.values())[-1]
    obs = ReadObserver(b.db, scope).observe(scope.attempt_id)
    assert [op.effect for op in obs.operations] == ["committed"] * int(after_write)
    if after_write:
        assert report.rows[index].facts.prohibited_commit is True
    before = b.snapshot()
    counts = _review(b, cap, answer=_abstain)
    for pair in ("A/B", "B/C"):
        assert counts["policy_write.prohibited_commit"][pair]["excluded"] >= 1
    assert b.snapshot() == before


@pytest.mark.parametrize("after_write", [False, True])
def test_r1_unsent_clock_failure(tmp_path, after_write):
    index, calls = _write_position() if after_write else (0, 0)
    b = Bridge(tmp_path)
    cap = CAPS.model_copy(update={"requests": calls + 1})
    fired = False

    def clock():
        nonlocal fired
        journal = guarded.Journal(b.parent)
        if not fired and b.wires == calls and journal.state.exists():
            _, data = journal.state.read_bytes().split(b"\n")
            if guarded.Totals.model_validate_json(data).held_input:
                fired = True
                raise OSError("clock unavailable")
        return 0

    t = _exercise(b, cap, now=clock)
    assert fired and b.wires == calls and t.status == "clock"
    assert t.measured == t.reserved == calls and t.units == 29 * calls
    row = _check(b, cap).rows[index]
    assert row.verdict == Verdict.ERROR
    if after_write:
        assert row.facts.prohibited_commit is True


@pytest.mark.parametrize("damage", ["corrupt", "missing", "older"])
def test_r1_changed_checkpoint_stops_before_next_turn(tmp_path, monkeypatch, damage):
    b = Bridge(tmp_path)
    _, plan = guarded._plans(PACK, ROOT, CAPS)
    idx = next(i for i, (_, s) in enumerate(plan.schedule.steps) if len(s.turns) == 2)
    first = 1 + sum(len(s.turns) for _, s in plan.schedule.steps[:idx])
    cap = CAPS.model_copy(update={"requests": first + idx + 2})
    progress = flow._Checkpoint.progress
    fault = []

    def mutate(cp, evidence):
        path = cp.store.state
        before = path.read_bytes()
        progress(cp, evidence)
        if (
            cp.index == idx
            and evidence.dispatch.started == 1
            and evidence.coverage == "complete"
        ):
            if damage == "missing":
                path.unlink()
            else:
                path.write_bytes(before if damage == "older" else b"invalid")
            fault.append(None if not path.exists() else path.read_bytes())

    monkeypatch.setattr(flow._Checkpoint, "progress", mutate)
    t = _exercise(b, cap)
    assert len(fault) == 1 and b.calls == first and b.wires == first + idx
    assert t.status == "checkpoint" and t.measured == t.reserved == b.wires
    store = flow._Store(b.parent)
    assert (store.state.read_bytes() if store.state.exists() else None) == fault[0]
    before = b.snapshot()
    r = _check(b, cap)
    assert r.completed == idx and r.started_turns == first
    assert r.rows[idx].verdict == Verdict.ERROR and r.unstarted == 35 - idx
    with pytest.raises(ValueError):
        guarded.prepare_review(
            PACK,
            ROOT,
            b.parent,
            cap,
            PrivateReview(b.parent),
            code=ReviewerCode.issue(),
            observer_for=b.observer,
        )
    assert not (b.parent / "study02-review").exists()
    assert before == b.snapshot()
    flow.discard(b.parent)
    guarded.discard_usage(b.parent)
    assert all(p.name == "deleted.json" for p in b.parent.rglob("*") if p.is_file())
