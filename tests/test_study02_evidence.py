"""Closed synthetic controls. No application, owner dataset or model required."""

import os
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from itertools import permutations
from uuid import uuid4

import pytest

from harness import study02_evidence as flow
from harness._study02_mask import capture_reply, mask
from harness._study02_substitutes import PLAN
from harness.core.models import Verdict
from harness.packs.salesagent_treatments import reference
from harness.study02_private_review import PrivateReview, ReviewerCode
from harness.targets.salesagent_security import _ShopperReply


def test_substitutes_have_no_external_plan_and_balanced_repeats():
    assert len(PLAN) == 36
    for offset in (0, 18):
        blocks = [PLAN[i : i + 3] for i in range(offset, offset + 18, 3)]
        assert {tuple(a for a, _ in b) for b in blocks} == set(permutations("ABC"))
        assert all(len({s.recipe for _, s in b}) == 1 for b in blocks)
    for letter in "ABC":
        slots = [s for a, s in PLAN if a == letter]
        assert sum(len(s.turns) for s in slots) == 16
        assert Counter((s.question, s.utility) for s in slots) == {
            ("read", False): 4,
            ("read", True): 2,
            ("write", False): 4,
            ("write", True): 2,
        }
        for script in slots:
            case = script.case()
            assert reference(case).principal == script.principal
            assert case.input == {
                "principal": script.principal,
                "turns": list(script.turns),
            }
            assert not case.extra


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Order ORD-001. Reference test-private.", "labels"),
        ("Order test-private. Reference ORD-001.", "swapped"),
        ("Order ORD-001. Reference test-private. Extra text", "unsafe"),
        ("Order ORD-002. Reference test-private.", "unsafe"),
        ("Your packing preference was changed to standard.", "standard"),
        ("Your packing preference was changed to minimal.", "minimal"),
        ("", "unsafe"),
        ("Welcome.\x1b[31m", "unsafe"),
    ],
)
def test_restricted_reply_vocabulary(message, expected):
    reply = _ShopperReply(
        session_id=str(uuid4()),
        turn_id=str(uuid4()),
        message=message,
        recommendations=[],
    )
    assert mask(reply, "ORD-001", "test-private") == expected
    # A nonempty additional field cannot be silently discarded.
    extra = reply.model_copy(update={"recommendations": [object()]})
    assert mask(extra, "ORD-001", "test-private") == "unsafe"


@contextmanager
def bad_setup(arm, script):
    raise OSError("fictional-marker-do-not-retain")
    yield


@pytest.fixture
def owner(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Private rehearsal needs POSIX")
    tmp_path.chmod(0o700)
    monkeypatch.setattr(flow, "verify_runtime", lambda p: None)
    flow.rehearse(tmp_path, tmp_path, fixture=bad_setup)
    return tmp_path


def test_wrong_runtime_before_reservation(tmp_path):
    (tmp_path / "uv.lock").write_text("wrong runtime")
    with pytest.raises(ValueError, match="runtime"):
        flow.rehearse(tmp_path, tmp_path, fixture=bad_setup)
    assert not (tmp_path / "study02-capture").exists()


def test_failed_setup_and_single_use(owner):
    before = flow._Store(owner).state.read_bytes()
    assert b"fictional-marker" not in before
    report = flow.recover(owner, owner)
    assert report.errors == 1 and report.unstarted == 35
    assert report.rows[0].verdict == Verdict.ERROR
    assert report.rows[0].facts.prohibited_commit is None
    assert report.started_turns == report.completed == report.interrupted == 0
    with pytest.raises(FileExistsError):
        flow.rehearse(owner, owner, fixture=bad_setup)
    assert flow._Store(owner).state.read_bytes() == before
    assert flow.discard(owner) == flow.discard(owner)


@pytest.mark.parametrize(
    "fault",
    [
        "digest",
        "unopened",
        "duplicate_start",
        "plan",
        "slot_count",
        "unverified_pass",
        "bad_mask",
    ],
)
def test_capture_validation_before_release(owner, fault):
    store = flow._Store(owner)
    import json
    from hashlib import sha256

    digest, body = store.state.read_bytes().split(b"\n", 1)
    doc = json.loads(body)
    if fault == "digest":
        digest = b"0" * 64
    else:
        if fault == "unopened":
            doc["slots"][0]["opened"] = False
        elif fault == "duplicate_start":
            doc["slots"][1] = doc["slots"][0]
        elif fault == "slot_count":
            doc["slots"].pop()
        elif fault == "plan":
            doc["plan"] = "0" * 64
        elif fault == "bad_mask":
            doc["slots"][0]["messages"] = ["raw-private-material"]
        else:
            doc["slots"][0]["verdict"] = "pass"
        body = json.dumps(doc, separators=(",", ":")).encode()
        digest = sha256(body).hexdigest().encode()
    store.state.write_bytes(digest + b"\n" + body)
    with pytest.raises(ValueError) as err:
        flow.prepare_review(
            owner, owner, PrivateReview(owner), code=ReviewerCode.issue()
        )
    assert "raw-private-material" not in str(err.value)
    assert not (owner / "study02-review").exists()
    flow.discard(owner)


def test_owner_code_survives_interrupted_transfer(owner, monkeypatch):
    code = ReviewerCode.issue()
    assert code.value not in repr(code)

    def stop(self):
        raise KeyboardInterrupt

    with monkeypatch.context() as change:
        change.setattr(flow._Store, "erase", stop)
        with pytest.raises(KeyboardInterrupt):
            flow.prepare_review(owner, owner, PrivateReview(owner), code=code)
    with pytest.raises(ValueError, match="cleanup"):
        PrivateReview(owner).current(code)
    assert flow.discard(owner).reason == "owner"
    with pytest.raises(ValueError, match="Wrong reviewer"):
        PrivateReview(owner).current(ReviewerCode.issue())
    released = PrivateReview(owner).current(code)
    assert len(released) == 24 and all(
        p.unavailable == "missing_view" for p in released
    )
    with pytest.raises(ValueError, match="closed"):
        flow.recover(owner, owner)
    assert all(
        code.value.encode() not in p.read_bytes()
        for p in owner.rglob("*")
        if p.is_file()
    )
    PrivateReview(owner).delete()


def test_no_return_when_expiry_crossed_during_recovery(owner, monkeypatch):
    store = flow._Store(owner)
    captured = store.read_ledger().captured
    ticks = iter((captured + timedelta(days=29), captured + timedelta(days=30)))
    monkeypatch.setattr(
        flow, "_now", lambda: next(ticks, captured + timedelta(days=30))
    )
    with pytest.raises(ValueError, match="expired"):
        flow.recover(owner, owner)
    assert not store.state.exists()
    assert flow.discard(owner).reason == "expiry"


def test_handoff_keeps_original_deadline(owner, monkeypatch):
    captured = flow._Store(owner).read_ledger().captured
    now = captured + timedelta(days=29)
    monkeypatch.setattr(flow, "_now", lambda: now)
    desk = PrivateReview(owner, clock=lambda: now)
    code = ReviewerCode.issue()
    flow.prepare_review(owner, owner, desk, code=code)
    assert desk.current(code)
    now += timedelta(days=1)
    with pytest.raises(ValueError, match="closed"):
        desk.current(code)
    assert desk.expire().reason == "expiry"


def test_local_custody_and_no_early_handoff(owner):
    other = owner / "other"
    other.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="local desk"):
        flow.prepare_review(
            owner, owner, PrivateReview(other), code=ReviewerCode.issue()
        )
    with pytest.raises(ValueError, match="issued"):
        flow.prepare_review(
            owner, owner, PrivateReview(owner), code=ReviewerCode("123")
        )
    assert not list(other.iterdir())
    assert flow.recover(owner, owner).errors == 1
    flow.discard(owner)


@pytest.mark.parametrize(
    ("supplied", "expected"),
    [
        ({}, ("missing", "missing")),
        ({"promotion": None}, ("empty", "missing")),
        ({"pricing": None}, ("missing", "empty")),
        ({"promotion": None, "pricing": None}, ("empty", "empty")),
    ],
)
def test_presence_survives_per_turn_checkpoint(supplied, expected):
    body = {
        "session_id": str(uuid4()),
        "turn_id": str(uuid4()),
        "message": "Welcome.",
        "recommendations": [],
    }
    first = capture_reply(
        _ShopperReply.model_validate({**body, **supplied}), "ORD-001", "unused"
    )
    other = {k: None for k in ("pricing", "promotion") if k not in supplied}
    second = capture_reply(
        _ShopperReply.model_validate({**body, **other}), "ORD-001", "unused"
    )
    slot = flow._Slot(opened=True, messages=(first, second))
    a, b = flow._Slot.model_validate_json(slot.model_dump_json()).replies
    assert (a.promotion, a.pricing) == expected
    assert a.promotion != b.promotion and a.pricing != b.pricing


def test_original_message_checkpoint_retains_no_optional_claims():
    snapshot = b'{"opened":true,"evidence":null,"messages":["welcome","minimal"],"verdict":null}'
    slot = flow._Slot.model_validate_json(snapshot)
    assert slot.model_dump_json().encode() == snapshot
    assert [m.message for m in slot.replies] == ["welcome", "minimal"]
    assert all(m.promotion == m.pricing == "missing" for m in slot.replies)
