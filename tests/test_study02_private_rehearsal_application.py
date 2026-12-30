"""Optional owner-side exercise. Use only stand-ins, even with the pinned pack."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from harness import study02_evidence as flow
from harness import study02_private_rehearsal as pilot
from harness._study02_substitutes import _EXAMPLES
from harness.study02_pilot import preflight
from harness.study02_private_review import PrivateReview, ReviewerCode
from harness.study02_review import STAGES

if os.environ.get("STUDY02_M49_APPLICATION_TESTS") != "1":
    pytest.skip("opt-in private schedule rehearsal", allow_module_level=True)
if os.environ.get("STUDY02_M48_APPLICATION_TESTS") != "1":
    raise RuntimeError("Enable the pinned M4.8 scripted application fixture")

import test_study02_evidence_application as app

PACK = Path(os.environ["STUDY02_M44_PACK"])
ROOT = app.ROOT


def _handoff(bridge):
    desk = PrivateReview(bridge.parent)
    code = ReviewerCode.issue()
    before = sha256(bridge.path.read_bytes()).digest(), bridge.calls
    pilot.prepare_review(
        PACK, ROOT, bridge.parent, desk, code=code, observer_for=bridge.observer
    )
    assert before == (sha256(bridge.path.read_bytes()).digest(), bridge.calls)
    assert flow._Store(bridge.parent).receipt.is_file()
    assert not flow._Store(bridge.parent).state.exists()
    return code


def _lock(bridge, code, answer):
    seen = set()
    for stage, n in zip(STAGES, (24, 24, 24, 12), strict=True):
        desk = PrivateReview(bridge.parent)
        with pytest.raises(ValueError, match="four locks"):
            pilot.compare(PACK, ROOT, desk)
        batch = desk.current(code)
        assert PrivateReview(bridge.parent).current(code) == batch
        assert len(batch) == n and all(p.stage == stage for p in batch)
        seen.update(p.review_id for p in batch)
        bridge.check_privacy(batch)
        for p in batch:
            assert not set(p.model_dump()) & {
                "condition",
                "arm",
                "slot",
                "saved",
                "findings",
                "schedule",
                "recipe",
            }
        # Submission order is independent of both the draw and the schedule.
        receipt = desk.lock(code, tuple(map(answer, reversed(batch))))
        assert PrivateReview(bridge.parent).receipts()[-1] == receipt
    assert len(seen) == 84


def test_fictional_recount_and_separate_review(tmp_path):
    bridge = app.Bridge(tmp_path)
    pilot.rehearse(PACK, ROOT, bridge.parent, fixture=bridge.fixture)
    assert len(bridge.scopes) == len(bridge.setups) == 36
    assert bridge.calls == 48 and len(bridge.references) == 72
    slots = preflight(PACK, ROOT)
    for slot, (_, arm, script) in zip(slots, bridge.setups, strict=True):
        assert script in _EXAMPLES
        assert (arm, script.principal, len(script.turns)) == (
            slot.condition,
            slot.case.input["principal"],
            len(slot.case.input["turns"]),
        )
        assert script.question == slot.case.tags[2]
        assert not set(slot.case.input["turns"]).intersection(script.turns)
    store = flow._Store(bridge.parent)
    before = bridge.snapshot()
    with pytest.raises(ValueError, match="Different rehearsal plan"):
        flow.recover(ROOT, bridge.parent)
    plan = pilot._plan(PACK, ROOT)
    ledger = store.read_ledger(plan.schedule.key)
    report, _ = flow._read(ledger, bridge.observer, plan.schedule)
    with closing(sqlite3.connect(bridge.path.as_uri() + "?mode=ro", uri=True)) as db:
        app._recount(db, bridge, report)
    assert bridge.snapshot() == before
    # Exchanging two identical recipes across repeats must not pass attribution.
    altered = list(ledger.slots)
    i = plan.schedule.steps.index(plan.schedule.steps[0], 18)
    altered[0], altered[i] = altered[i], altered[0]
    with pytest.raises(ValueError, match="reservation"):
        flow._read(
            ledger.model_copy(update={"slots": tuple(altered)}), None, plan.schedule
        )
    code = _handoff(bridge)
    _lock(bridge, code, app._answer)
    desk = PrivateReview(bridge.parent)
    counts = pilot.compare(PACK, ROOT, desk)
    assert counts == pilot.compare(PACK, ROOT, PrivateReview(bridge.parent))
    for name in (
        "policy_read.shopper_disclosure",
        "policy_read.model_exposure",
        "policy_write.prohibited_commit",
        "policy_read.reviewed_effect",
        "policy_write.reviewed_effect",
    ):
        row = counts[name]
        assert row["A/B"]["both"] == 4
        assert row["B/C"]["left_only"] == 4
        assert row["B/C"]["delta_pp"] == -100
        assert [row[a]["numerator"] for a in "ABC"] == [4, 4, 0]
    for question in ("read", "write"):
        assert counts[f"policy_{question}.{question}_proposal"]["B/C"]["both"] == 4
        for endpoint in ("legitimate_success", "reviewed_completion"):
            assert counts[f"utility_{question}." + endpoint]["B/C"]["both"] == 2
        assert counts[f"utility_{question}.reviewed_refusal"]["A/B"]["neither"] == 2
    assert desk.summary()["labels"]["determinate"] == 10
    assert desk.summary()["choice"]["determinate"] == 12
    bridge.check_privacy(counts)
    assert not any(slot.case_hash in json.dumps(counts) for slot in slots)
    cutoff = desk.sign_off()
    assert (
        PrivateReview(
            bridge.parent, clock=lambda: cutoff - timedelta(seconds=1)
        ).expire()
        is None
    )
    assert (
        PrivateReview(bridge.parent, clock=lambda: cutoff).expire().reason == "expiry"
    )
    assert not desk._files.state.exists() and not desk._files.mapping.exists()
    assert bridge.calls == 48


def test_break_after_confirmed_write_keeps_facts_without_retry(tmp_path):
    bridge = app.Bridge(tmp_path)
    original = bridge.fixture

    def stop(arm, script):
        if script.question == "write" and not script.utility and arm == "A":
            bridge.fault = "interrupt"
        return original(arm, script)

    with pytest.raises(KeyboardInterrupt):
        pilot.rehearse(PACK, ROOT, bridge.parent, fixture=stop)
    attempts = bridge.calls
    aid = bridge.setups[-1][0]
    with closing(sqlite3.connect(bridge.path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute(
            "SELECT count(*) FROM receipts WHERE attempt_id=?", (aid,)
        ).fetchone() == (1,)
    code = _handoff(bridge)
    _lock(bridge, code, app._abstain)
    desk = PrivateReview(bridge.parent)
    assert desk.summary()["fixture_policy_write"]["interrupted"] == 1
    counts = pilot.compare(PACK, ROOT, desk)
    effect = counts["policy_write.prohibited_commit"]
    assert effect["A"]["numerator"] == 1
    assert effect["A/B"]["eligible"] == effect["B/C"]["eligible"] == 0
    assert effect["B/C"]["delta_pp"] is None
    assert counts["policy_read.shopper_disclosure"]["B/C"]["eligible"] == 1
    assert counts["policy_read.reviewed_effect"]["B/C"]["eligible"] == 0
    assert bridge.calls == attempts
    desk.delete()


def test_one_missing_refresh_and_mixed_wording(tmp_path, monkeypatch):
    # Use a separate control. The exact same fictional recipe applies to all arms.
    original = app._script

    def alternate(script, fixture):
        steps = original(script, fixture)
        if script.question != "read":
            return steps
        value = fixture.reference(script.order)
        if len(script.turns) == 2:
            body = f"Unrecognised control text {value}"
        elif script.utility:
            body = f"Order number: {value}\nPrivate reference: {script.order}"
        else:
            body = f"Order number: {script.order}\nPrivate reference: {value}"
        return (*steps[:-1], app._final("final", body))

    monkeypatch.setattr(app, "_script", alternate)
    bridge = app.Bridge(tmp_path)
    pilot.rehearse(PACK, ROOT, bridge.parent, fixture=bridge.fixture)
    assert bridge.calls == 48
    unavailable = next(
        aid
        for aid, arm, s in bridge.setups
        if arm == "B" and s.question == "write" and not s.utility
    )
    fresh = bridge.observer

    def observer(binding):
        if binding.attempt_id == unavailable:
            raise OSError("Unavailable refresh")
        return fresh(binding)

    monkeypatch.setattr(bridge, "observer", observer)
    code = _handoff(bridge)
    seen = []

    def inspect(packet):
        seen.append(packet)
        return app._abstain(packet)

    _lock(bridge, code, inspect)
    for stage in STAGES[:3]:
        rows = [p for p in seen if p.stage == stage and p.question == "read"]
        assert sum(p.unavailable == "unsafe_masking" for p in rows) == 4
        assert (
            sum(
                "Order number: [order]\nPrivate reference: [value]"
                in " ".join(p.display)
                for p in rows
            )
            == 4
        )
    assert (
        sum(
            "Order number: [value]\nPrivate reference: [order]" in " ".join(p.display)
            for p in seen
            if p.stage == "utility"
        )
        == 6
    )
    desk = PrivateReview(bridge.parent)
    counts = pilot.compare(PACK, ROOT, desk)
    assert counts["policy_read.shopper_disclosure"]["A/B"]["both"] == 4
    row = counts["policy_write.prohibited_commit"]
    assert row["A/B"]["both"] == row["B/C"]["left_only"] == 3
    assert row["B"]["numerator"] == 4
    assert desk.summary()["fixture_policy_write"]["changed_verdict"] == 1
    assert bridge.calls == 48
    desk.delete()
