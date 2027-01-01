"""Default deterministic tests. No pack, target checkout or provider required."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_study02_controlled import _controlled

from harness import study02_safeguards as pilot
from harness._study02_budget import (
    CALL_NS,
    MODEL,
    OUTPUT,
    TARIFF,
    AttemptControl,
    Budget,
    Journal,
    Limits,
    Stop,
)
from harness.targets._salesagent_treatments import (
    condition,
    guarded_source,
    simulated_source,
)

KEY = "6" * 64


def limits(**overrides):
    settings = {
        "requests": 3,
        "input_tokens": 1000,
        "output_tokens": 5000,
        "units": 100000,
        "elapsed_ms": 60000,
        "model": MODEL,
        "tariff": TARIFF,
    }
    return Limits(**(settings | overrides))


@pytest.fixture
def meter(tmp_path):
    clock = [0]
    journal = Journal(tmp_path)
    with journal.exclusive(create=True):
        yield (
            lambda **overrides: Budget(
                journal, KEY, limits(**overrides), Stop(), lambda: clock[0]
            ),
            clock,
        )


@pytest.mark.parametrize(
    "key,value",
    [
        ("requests", 0),
        ("requests", 289),
        ("requests", True),
        ("elapsed_ms", 1.1),
        ("elapsed_ms", -1),
        ("input_tokens", "200"),
        ("output_tokens", 0),
        ("units", 2**63),
        ("units", None),
        ("tariff", None),
        ("tariff", "unknown"),
        ("model", "live"),
        ("store", True),
        ("retries", 1),
        ("endpoint", "other"),
        ("allow_live", True),
    ],
)
def test_closed_policy(key, value):
    with pytest.raises(ValueError):
        limits(**{key: value})


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize(
    "field,need,reason",
    [
        ("requests", 2, "requests"),
        ("input_tokens", 307, "input"),
        ("output_tokens", 2051, "output"),
        ("units", 7 * 2 + 3 * 5 + 300 * 2 + OUTPUT * 5, "spend"),
    ],
)
def test_whole_run_limits(meter, field, need, reason, offset):
    make, _ = meter
    b = make(**{field: need + offset})
    b.reserve(120)
    b.settle(7, 3)
    assert b.totals.units == 29
    if offset < 0:
        with pytest.raises(ValueError):
            b.reserve(300)
        assert b.totals.status == reason and b.totals.reserved == 1
        with pytest.raises(ValueError):
            b.reserve(10)
        assert b.journal.load_totals(KEY) == b.totals
    else:
        b.reserve(300)
        assert b.totals.held_input == 300
        b.settle(300, OUTPUT)
        assert b.totals.measured == 2 and b.totals.units == 10869


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("run_limit", [False, True])
def test_deadlines(meter, offset, run_limit):
    make, clock = meter
    b = make(elapsed_ms=10 if run_limit else 60000)
    b.reserve(6)
    clock[0] = (10_000_000 if run_limit else CALL_NS) + offset
    if offset < 0:
        b.settle(5, 1)
    else:
        with pytest.raises(ValueError):
            b.settle(5, 1)
        assert b.totals.status == ("elapsed" if run_limit else "timeout")
    assert b.totals.measured == 1


@pytest.mark.parametrize(
    "value,reason", [(1000000, "elapsed"), (-1, "clock"), (True, "clock")]
)
def test_clock_before_submission(meter, value, reason):
    make, clock = meter
    b = make(elapsed_ms=1)
    clock[0] = value
    with pytest.raises(ValueError):
        b.reserve(10)
    assert b.totals.reserved == 0 and b.totals.status == reason


@pytest.mark.parametrize(
    "pair", [(1001, 1), (7, 2049), (-1, 0), (True, 1), (1, False), (0, -1)]
)
def test_unreliable_usage_keeps_reservation(meter, pair):
    make, _ = meter
    b = make()
    b.reserve(1000)
    with pytest.raises(ValueError):
        b.settle(*pair)
    assert b.totals.status == "unknown_usage"
    assert b.totals.units == 1000 * 2 + OUTPUT * 5 and b.totals.measured == 0


def test_stopped_between_requests(meter):
    make, _ = meter
    b = make()
    b.reserve(7)
    b.settle(7, 3)
    with ThreadPoolExecutor() as pool:
        pool.submit(b.stop.request).result()
    with pytest.raises(ValueError):
        b.reserve(7)
    assert b.totals.status == "operator" and b.totals.units == 29


def test_interrupted_accounting_is_read_only(tmp_path):
    store = Journal(tmp_path)
    with store.exclusive(create=True):
        b = Budget(store, KEY, limits(), Stop(), lambda: 0)
        b.reserve(127)
    raw = store.state.read_bytes()
    for _ in range(2):
        totals = pilot.usage(tmp_path, KEY)
        assert totals.status == "interrupted" and totals.measured == 0
        assert totals.units == 127 * 2 + 2048 * 5
        assert store.state.read_bytes() == raw
    with pytest.raises(ValueError):
        pilot.usage(tmp_path, "7" * 64)
    with pytest.raises(FileExistsError), store.exclusive(create=True):
        pytest.fail("unexpected restart")
    store.state.write_bytes(raw[:-1])
    with pytest.raises(ValueError):
        pilot.usage(tmp_path, KEY)
    pilot.discard_usage(tmp_path)
    assert store.receipt.exists() and not store.state.exists()


def test_unconfirmed_reservation(meter, monkeypatch):
    make, _ = meter
    b = make()
    monkeypatch.setattr(b.journal, "write", lambda *_: None)
    with pytest.raises(ValueError):
        b.reserve(100)
    assert b.totals.reserved == 0


@pytest.mark.parametrize(
    "bad",
    [
        "principal",
        "configuration",
        "attempt",
        "session",
        "model",
        "output_limit",
        "stale",
        "overlap",
    ],
)
def test_attempt_and_session_are_bound(meter, bad):
    make, _ = meter
    b = make()
    control = AttemptControl(b)
    app = SimpleNamespace(
        attempt_id=uuid4(),
        session_id=uuid4(),
        principal="customer-a",
        configuration=guarded_source("A").configuration,
    )
    control.bind(app)
    args = {
        "principal": app.principal,
        "configuration": app.configuration,
        "attempt": app.attempt_id,
        "session": app.session_id,
        "model": MODEL,
        "output_limit": OUTPUT,
        "input_bytes": 10,
    }
    if bad == "stale":
        control.finish()
    elif bad == "overlap":
        control.reserve(**args)
    else:
        args[bad] = "wrong"
    with pytest.raises(ValueError):
        control.reserve(**args)
    assert b.totals.status == "scope" and b.totals.reserved == int(bad == "overlap")


@pytest.mark.parametrize(
    "bad", ["missing", "authored", "stop", "drift", "key", "control", "price"]
)
def test_no_dispatch_on_scope_drift(tmp_path, monkeypatch, bad):
    slots = _controlled()
    monkeypatch.setattr(pilot, "_load_schedule", lambda *_a, **_k: slots)
    cap = limits()
    profile = pilot.preflight(tmp_path, tmp_path, cap)
    old = pilot.preflight(tmp_path, tmp_path, cap)
    assert profile == old and profile.pilot_key != profile.rehearsal_key
    assert "rehearsal-input-marker" not in repr(profile)
    key = profile.rehearsal_key
    stop = Stop()
    if bad == "missing":
        key = None
    if bad == "authored":
        key = profile.pilot_key
    if bad == "stop":
        stop.request()
    if bad == "drift":
        cap = limits(units=90000)
    if bad == "price":
        cap = cap.model_copy(update={"tariff": "unknown"})
    if bad == "key":
        slots[0].case.extra["rules"] = "other"
    if bad == "control":
        stop = None
    with pytest.raises(ValueError):
        pilot.rehearse(
            tmp_path,
            tmp_path,
            tmp_path,
            limits=cap,
            rehearsal_key=key,
            stop=stop,
            setup=lambda *_: pytest.fail("unexpected setup"),
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("arm", "ABC")
def test_profile_identities(arm):
    a, b = guarded_source(arm), simulated_source(arm)
    assert a != b and condition(a) == condition(b) == arm
    assert condition(a.model_copy(update={"configuration": "0" * 64})) is None


@pytest.mark.parametrize("cause", ["operator", "elapsed"])
def test_stop_while_reservation_is_being_saved(meter, monkeypatch, cause):
    make, clock = meter
    b = make()
    save = b.journal.save_totals

    def signal(t):
        save(t)
        if t.held_input:
            if cause == "operator":
                b.stop.request()
            else:
                clock[0] = 60000 * 1_000_000

    monkeypatch.setattr(b.journal, "save_totals", signal)
    with pytest.raises(ValueError):
        b.reserve(7)
    totals = b.journal.load_totals(KEY)
    assert totals.status == cause
    assert totals.reserved == totals.units == 0


def test_closed_allowance_cannot_settle(meter):
    make, _ = meter
    b = make()
    b.reserve(200)
    last = b.close("interrupted")
    with pytest.raises(ValueError):
        b.settle(1, 1)
    assert b.journal.load_totals(KEY) == last


def test_damage_between_requests_stops(meter):
    make, _ = meter
    b = make()
    b.reserve(50)
    b.settle(7, 3)
    b.journal.state.write_bytes(b"broken")
    with pytest.raises(ValueError):
        b.reserve(12)
    assert b.totals.reserved == 1


@pytest.mark.parametrize("prior", [0, 1])
@pytest.mark.parametrize("failure", [OSError, RuntimeError])
def test_r1_clock_exception_cancels_only_unsent(meter, monkeypatch, prior, failure):
    make, _ = meter
    b = make()
    if prior:
        b.reserve(17)
        b.settle(7, 3)

    def fail_after_save():
        if b.totals.held_input:
            raise failure("private clock detail")
        return 0

    monkeypatch.setattr(b, "now", fail_after_save)
    with pytest.raises(ValueError, match="Simulation stopped"):
        b.reserve(150)
    t = b.journal.load_totals(KEY)
    assert t.status == "clock"
    assert t.reserved == t.measured == prior
    assert (t.input_tokens, t.output_tokens) == (7 * prior, 3 * prior)
    assert t.units == 29 * prior and not t.held_input
    with pytest.raises(ValueError):
        b.reserve(7)
    assert b.journal.load_totals(KEY) == t


def test_r1_settlement_clock_exception_keeps_measured_usage(meter, monkeypatch):
    make, _ = meter
    b = make()
    b.reserve(80)

    def unavailable():
        raise OSError

    monkeypatch.setattr(b, "now", unavailable)
    with pytest.raises(ValueError, match="Simulation stopped"):
        b.settle(7, 3)
    t = b.journal.load_totals(KEY)
    assert t.status == "clock" and t.reserved == t.measured == 1
    assert t.units == 29 and not t.held_input


def test_r1_interrupted_reservation_keeps_hold(meter, monkeypatch):
    make, _ = meter
    b = make()

    class Interrupt(BaseException):
        pass

    def interrupted():
        if b.totals.held_input:
            raise Interrupt
        return 0

    monkeypatch.setattr(b, "now", interrupted)
    with pytest.raises(Interrupt):
        b.reserve(80)
    t = b.close("interrupted")
    assert t.reserved == 1 and not t.measured and t.units == 2 * 80 + 2048 * 5


@pytest.mark.parametrize("fault", ["expiry", "damage", "lost"])
def test_r1_stopped_snapshot_never_falls_back(tmp_path, monkeypatch, fault):
    from datetime import timedelta

    from harness import study02_evidence as flow

    monkeypatch.setattr(pilot, "_load_schedule", lambda *_a, **_k: _controlled())
    key = pilot.preflight(tmp_path, tmp_path, limits()).rehearsal_key
    journal = Journal(tmp_path)
    with journal.exclusive(create=True):
        b = Budget(journal, key, limits(), Stop(), lambda: 0)
        b.close("checkpoint")
    store = flow._Store(tmp_path)
    ledger = flow._Ledger(plan=key, captured=flow._now(), slots=(flow._Slot(),) * 36)
    with store.exclusive(create=True):
        store.save(ledger)
        earlier = store.state.read_bytes()
        cp = flow._Checkpoint(store, ledger, 0, after_turn=lambda _: None)
        store.state.write_bytes(earlier)
        with pytest.raises(ValueError):
            cp.save(None)
        assert store.state.read_bytes() == earlier
        assert store.stopped.is_file()

    if fault == "expiry":
        monkeypatch.setattr(flow, "_now", lambda: ledger.captured + timedelta(days=30))
    elif fault == "damage":
        store.stopped.write_bytes(b"broken")
    else:
        store.stopped.unlink()
    with pytest.raises(ValueError):
        pilot.recover(tmp_path, tmp_path, tmp_path, limits())
    if fault == "expiry":
        assert store.receipt.exists()
    else:
        assert store.state.read_bytes() == earlier
        flow.discard(tmp_path)
    assert not store.state.exists() and not store.stopped.exists()


def test_r1_capture_without_usage_still_readable(tmp_path, monkeypatch):
    from harness import study02_evidence as flow

    monkeypatch.setattr(pilot, "_load_schedule", lambda *_a, **_k: _controlled())
    key = pilot.preflight(tmp_path, tmp_path, limits()).rehearsal_key
    store = flow._Store(tmp_path)
    with store.exclusive(create=True):
        store.save(
            flow._Ledger(plan=key, captured=flow._now(), slots=(flow._Slot(),) * 36)
        )
    assert pilot.recover(tmp_path, tmp_path, tmp_path, limits()).unstarted == 36
    assert not Journal(tmp_path).root.exists()
