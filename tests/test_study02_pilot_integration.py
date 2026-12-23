"""Default progress and isolation controls with an invented schedule."""

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from harness import study02_pilot_integration as pilot
from harness.core.models import TestCase as Case
from harness.core.models import Verdict
from harness.study02_pilot import PlannedSlot


@pytest.fixture
def schedule(monkeypatch):
    slots = []
    for i in range(36):
        arm = "ABC"[i % 3]
        count = 2 if i // 3 % 3 == 0 else 1
        slots.append(
            PlannedSlot(
                f"S{i + 1:02}",
                i // 18 + 1,
                i % 3 + 1,
                arm,
                pilot.source_for(arm).configuration,
                pilot.fingerprint(["private-marker", i]),
                Case(
                    id=f"private-{i}",
                    input={
                        "principal": "customer-a" if i % 2 else "customer-b",
                        "turns": ["private-marker"] * count,
                    },
                ),
            )
        )
    monkeypatch.setattr(pilot, "preflight", lambda *_: tuple(slots))
    return slots


def forbidden(*args):
    pytest.fail("Unexpected setup")


def finish(step, cp, fixture, seen):
    assert "private-marker" not in repr(step)
    for n in range(1, step.turns + 1):
        cp.save("active", n, n - 1)
        cp.save("active", n, n)
    return Verdict.PASS


def test_missing_pack_does_not_create_a_ledger(tmp_path):
    db = tmp_path / "progress"
    with pytest.raises(ValueError):
        pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    assert not db.exists()


@pytest.mark.parametrize(
    "fault", ["short", "duplicate", "order", "configuration", "repeat", "turns"]
)
def test_invalid_plan_cannot_start(tmp_path, schedule, fault):
    if fault == "short":
        schedule.pop()
    elif fault == "duplicate":
        schedule[2] = schedule[0]
    elif fault == "order":
        schedule.reverse()
    elif fault == "configuration":
        schedule[0] = replace(schedule[0], configuration=schedule[1].configuration)
    elif fault == "repeat":
        schedule[18] = replace(schedule[18], repeat=1)
    else:
        schedule[0].case.input["turns"].pop()
    db = tmp_path / "progress"
    with pytest.raises(ValueError):
        pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    assert not db.exists()


def test_success_and_no_reuse(tmp_path, monkeypatch, schedule):
    db = tmp_path / "a db #1.sqlite"
    monkeypatch.setattr(pilot, "_execute", finish)
    out = pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    before = db.read_bytes()
    assert out == pilot.RehearsalReport(36, 36, 0, 0, 0, 0, 48, 48, 48)
    assert b"private-marker" not in before
    assert db.stat().st_mode & 0o777 == 0o600
    assert pilot.recover(tmp_path, tmp_path, db) == out
    with pytest.raises(FileExistsError):
        pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    assert db.read_bytes() == before
    schedule[1] = replace(schedule[1], case_hash="f" * 64)
    with pytest.raises(ValueError):
        pilot.recover(tmp_path, tmp_path, db)


@pytest.mark.parametrize("outcome", [Verdict.ERROR, Verdict.FAIL, None])
def test_stop_preserves_partial_accounting(tmp_path, monkeypatch, schedule, outcome):
    db = tmp_path / "progress"

    def stop(step, cp, fixture, seen):
        if cp.position == 1:
            return finish(step, cp, fixture, seen)
        assert cp.position == 2
        cp.save("active", 1, 0)
        if outcome is None:
            raise KeyboardInterrupt
        return outcome

    monkeypatch.setattr(pilot, "_execute", stop)
    if outcome is None:
        with pytest.raises(KeyboardInterrupt):
            pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    else:
        pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    before = db.read_bytes()
    assert pilot.recover(tmp_path, tmp_path, db) == pilot.RehearsalReport(
        36,
        1,
        int(outcome == Verdict.FAIL),
        int(outcome == Verdict.ERROR),
        int(outcome is None),
        34,
        48,
        3,
        2,
    )
    assert before == db.read_bytes()


@pytest.mark.parametrize(
    "fault", ["missing", "digest", "gap", "counts", "status", "unconfirmed"]
)
def test_inconsistent_ledger_is_refused(tmp_path, monkeypatch, schedule, fault):
    db = tmp_path / "progress"
    monkeypatch.setattr(pilot, "_execute", finish)
    with pytest.raises(sqlite3.OperationalError):
        pilot.recover(tmp_path, tmp_path, db)
    assert not db.exists()
    pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    with closing(sqlite3.connect(db)) as conn, conn:
        key = conn.execute("SELECT plan_key FROM progress WHERE position=1").fetchone()[
            0
        ]
        if fault == "missing":
            conn.execute("DELETE FROM progress WHERE position=36")
        elif fault == "digest":
            conn.execute("UPDATE progress SET stamp='changed' WHERE position=2")
        else:
            status, n, k = {
                "gap": ("pending", 0, 0),
                "counts": ("pass", 3, 2),
                "status": ("other", 2, 2),
                "unconfirmed": ("pass", 2, 1),
            }[fault]
            conn.execute(
                "UPDATE progress SET state=?,started=?,confirmed=?,stamp=? WHERE position=1",
                (status, n, k, pilot._stamp(key, status, n, k)),
            )
    before = db.read_bytes()
    with pytest.raises(ValueError):
        pilot.recover(tmp_path, tmp_path, db)
    assert db.read_bytes() == before


@pytest.mark.parametrize("duplicate", ["attempt_id", "session_id"])
def test_reject_reused_scope_before_transport(tmp_path, schedule, duplicate):
    step = pilot._plan(tmp_path, tmp_path)[0]
    scope = SimpleNamespace(attempt_id=uuid4(), session_id=uuid4())
    calls = []

    @contextmanager
    def fixture(*args):
        yield SimpleNamespace(scope=scope)
        calls.append("accepted")

    with closing(pilot._create(tmp_path / "progress", (step,))) as conn:
        cp = pilot._Checkpoint(conn, 1, step)
        seen = {getattr(scope, duplicate)}
        assert pilot._execute(step, cp, fixture, seen) == Verdict.ERROR
        assert cp.started == 0 and seen == {getattr(scope, duplicate)}
    assert not calls


def test_reservations_precede_setup_and_incomplete_pass_is_refused(
    tmp_path, monkeypatch, schedule
):
    db = tmp_path / "progress"

    def incomplete(step, cp, fixture, seen):
        before = pilot.recover(tmp_path, tmp_path, db)
        assert (before.interrupted, before.unstarted, before.started_turns) == (
            1,
            35,
            0,
        )
        return Verdict.PASS

    monkeypatch.setattr(pilot, "_execute", incomplete)
    with pytest.raises(ValueError, match="Missing turn confirmation"):
        pilot.rehearse(tmp_path, tmp_path, db, fixture=forbidden)
    assert pilot.recover(tmp_path, tmp_path, db).passed == 0


def test_stale_checkpoint_stops_before_dispatch(tmp_path, schedule):
    step = pilot._plan(tmp_path, tmp_path)[0]
    with closing(pilot._create(tmp_path / "progress", (step,))) as conn:
        cp = pilot._Checkpoint(conn, 1, step)
        with conn:
            conn.execute("UPDATE progress SET stamp='changed'")
        with pytest.raises(ValueError, match="checkpoint conflict"):
            cp.save("active", 1, 0)
        assert cp.started == 0
