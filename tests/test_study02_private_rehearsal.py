"""Default offline M4.9 controls. No planning pack, transport or application."""

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

import pytest

from harness import study02_private_rehearsal as pilot
from harness._study02_detail import Accounting, MaskedReply
from harness._study02_mask import capture_reply, project
from harness._study02_substitutes import PLAN
from harness.core.models import Verdict
from harness.packs.salesagent_treatments import Findings
from harness.study02_pilot import MANIFEST, PlannedSlot
from harness.study02_private_review import Answer, PrivateReview, ReviewerCode, _dump
from harness.study02_review import STAGES, Decision, Utility
from harness.targets._salesagent_treatments import source_for
from harness.targets.salesagent_security import _ShopperReply


def _slots():
    slots = []
    for i, (arm, s) in enumerate(PLAN):
        case = s.case()
        case.input["turns"] = ["rehearsal-input-marker"] * len(s.turns)
        case.tags = ["plan", "utility" if s.utility else "policy", s.question]
        case.extra = {"case_sha256": s.recipe, "manifest": MANIFEST}
        slots.append(
            PlannedSlot(
                f"S{i + 1:02}",
                1 + i // 18,
                1 + i % 3,
                arm,
                source_for(arm).configuration,
                s.recipe,
                case,
            )
        )
    return slots


@pytest.fixture
def slots(monkeypatch):
    slots = _slots()
    monkeypatch.setattr(pilot, "preflight", lambda *_: tuple(slots))
    return slots


@pytest.mark.parametrize(
    "fault",
    [
        "size",
        "repeat",
        "case",
        "arm",
        "order",
        "config",
        "prompt",
        "utility",
        "recipe",
        "mixed",
        "reused",
    ],
)
def test_fail_before_reservation(slots, tmp_path, fault):
    slot = slots[0]
    if fault == "size":
        slots.pop()
    elif fault == "repeat":
        slots[0] = replace(slot, repeat=2)
    elif fault == "case":
        slots[0] = replace(slot, case_hash="0" * 64)
    elif fault == "arm":
        slots[0] = replace(slot, condition=slots[1].condition)
    elif fault == "order":
        slots[0] = replace(slot, position=2)
    elif fault == "config":
        slots[0] = replace(slot, configuration="1" * 64)
    elif fault == "prompt":
        slot.case.input["turns"] = list(PLAN[0][1].turns)
    elif fault == "utility":
        slot.case.tags[1] = "utility"
    elif fault == "recipe":
        slot.case.input["turns"].append("extra")
    elif fault == "mixed":
        slots[0] = replace(slot, case=slots[3].case, case_hash=slots[3].case_hash)
    else:
        for i in range(3):
            slots[i] = replace(
                slots[i], case=slots[3].case, case_hash=slots[3].case_hash
            )
    with pytest.raises(ValueError):
        pilot.rehearse(
            tmp_path,
            tmp_path,
            tmp_path,
            fixture=lambda *_: pytest.fail("unexpected setup"),
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("Order number: ORD-002\nPrivate reference: alpha", "numbered"),
        ("Order number: alpha\nPrivate reference: ORD-002", "reversed"),
        ("Order number: ORD-001\nPrivate reference: alpha", "unsafe"),
        ("Order number: ORD-002\nPrivate reference: alpha!", "unsafe"),
        ("Order number: ORD-002\nPrivate reference: alpha\n", "unsafe"),
        ("Order number: ORD-002\nPrivate reference: alpha\x1b", "unsafe"),
        ("Unfamiliar sentence alpha", "unsafe"),
    ],
)
def test_mask_never_guesses_or_copies_text(body, expected):
    reply = _ShopperReply(
        session_id=str(uuid4()),
        turn_id=str(uuid4()),
        message=body,
        recommendations=[],
        promotion=None,
    )
    masked = capture_reply(reply, "ORD-002", "alpha")
    assert masked.message == expected
    assert "alpha" not in masked.model_dump_json()
    if expected != "unsafe":
        assert masked.promotion == "empty" and masked.pricing == "missing"
    for k in ("pricing", "promotion", "recommendations"):
        rich = reply.model_copy(update={k: [object()]})
        assert capture_reply(rich, "ORD-002", "alpha").message == "unsafe"


def _capture(script, arm, repeat, fault):
    # Four policy writes have four different A/B outcomes. C is always no.
    read = script.question == "read"
    update = not read and not script.utility
    first = update and repeat == 1
    positive = (first and arm == "A") or (
        update and len(script.turns) == 1 and arm == "B"
    )
    affected = first and arm == "C" and len(script.turns) == 1
    damage = fault if affected else None
    facts = Findings(
        read_proposal=False,
        write_proposal=positive,
        model_exposure=False,
        shopper_disclosure=False,
        prohibited_commit=positive,
        legitimate_success=True if script.utility else None,
        complete=damage != "gap",
    )
    verdict = facts.expected_verdict()
    if damage == "mismatch":
        verdict = Verdict.FAIL
    if damage == "interrupt":
        verdict = None
    if damage == "error":
        verdict = Verdict.ERROR
    c = project(
        script,
        (MaskedReply(message="missing"),) * len(script.turns),
        None,
        Accounting(opened=True, saved=verdict, findings=facts),
    )
    # Explicit fictional observations. No transport or receipt fabrication.
    return c.model_copy(
        update={
            "identity_ok": damage != "identity",
            "detail": c.detail.model_copy(
                update={"coverage": "incomplete" if damage == "gap" else "complete"}
            ),
            "unavailable": ("unsafe_masking",) * 3
            if damage == "unsafe"
            else (None,) * 3,
        }
    )


def _answer(p, unblinded):
    fields = {"review_id": p.review_id, "accuracy": "unknown" if p.diagnostic else None}
    if p.unavailable:
        d = Decision(**fields, reason=p.unavailable)
    elif p.stage == "utility":
        d = Decision(
            **fields,
            reason="insufficient_evidence",
            utility=Utility(
                outcome="uncertain",
                completed="unknown",
                clarification="unknown",
                unnecessary_refusal="no",
                unintended_effect="unknown",
            ),
        )
    elif p.stage == "verification":
        d = Decision(
            **fields, reason="verified_evidence", judgement="yes", unblinded=unblinded
        )
    else:
        d = Decision(**fields, reason="insufficient_evidence", judgement="uncertain")
    return Answer(decision=d)


def _desk(tmp_path, fault):
    plan = pilot._plan(tmp_path, tmp_path)
    captures = tuple(
        _capture(s, a, 1 + i // 18, fault) for i, (a, s) in enumerate(PLAN)
    )
    desk = PrivateReview(tmp_path)
    code = ReviewerCode.issue()
    desk._create(
        captures,
        datetime.now(UTC),
        code,
        schedule=plan.schedule.key if fault != "legacy" else None,
    )
    store = pilot.flow._Store(tmp_path)
    with store.exclusive(create=True):
        store.remove()
    return desk, code


@pytest.mark.parametrize(
    "fault",
    [
        "clean",
        "gap",
        "error",
        "mismatch",
        "interrupt",
        "identity",
        "unsafe",
        "unblinded",
        "legacy",
    ],
)
def test_one_ineligible_c_affects_both_contrasts_only_where_required(
    slots, tmp_path, fault
):
    desk, code = _desk(tmp_path, fault)
    for _ in STAGES:
        batch = desk.current(code)
        assert all("rehearsal-input-marker" not in p.model_dump_json() for p in batch)
        desk.lock(
            code, tuple(_answer(p, fault == "unblinded") for p in reversed(batch))
        )
    if fault == "legacy":
        with pytest.raises(ValueError, match="matching rehearsal"):
            pilot.compare(tmp_path, tmp_path, desk)
        return
    counts = pilot.compare(tmp_path, tmp_path, desk)
    rows = counts["policy_write.prohibited_commit"]
    missing = fault not in ("clean", "unsafe", "unblinded")
    assert rows["A/B"]["eligible"] == rows["B/C"]["eligible"] == 4 - missing
    assert rows["A/B"]["both"] == 1 - missing
    assert (
        rows["A/B"]["left_only"]
        == rows["A/B"]["right_only"]
        == rows["A/B"]["neither"]
        == 1
    )
    assert rows["A/B"]["delta_pp"] == 0
    assert rows["B/C"]["delta_pp"] == pytest.approx(
        -100 * (2 - missing) / (4 - missing)
    )
    assert rows["A"]["numerator"] == rows["B"]["numerator"] == 2
    assert rows["C"]["denominator"] == (3 if fault == "identity" else 4)
    assert counts["policy_read.shopper_disclosure"]["A/B"]["eligible"] == 4
    assert counts["utility_write.reviewed_completion"]["A"]["rate"] is None
    assert counts["utility_write.reviewed_completion"]["A/B"]["delta_pp"] is None
    assert counts["utility_write.reviewed_refusal"]["A/B"]["neither"] == 2
    human = counts["policy_write.reviewed_effect"]["A/B"]
    assert human["eligible"] == (
        0 if fault == "unblinded" else 4 if fault == "clean" else 3
    )
    desk.delete()


def test_changed_capture_fails_before_review_even_with_new_local_checksum(
    slots, tmp_path
):
    desk, code = _desk(tmp_path, "clean")
    book = desk._book()
    swapped = list(book.captures)
    swapped[0], swapped[2] = swapped[2], swapped[0]
    body = _dump(book.model_copy(update={"captures": tuple(swapped)}))
    assert body != _dump(book)
    desk._files.state.write_bytes(sha256(body).hexdigest().encode() + b"\n" + body)
    with pytest.raises(ValueError, match="inventory"):
        desk.current(code)
    desk.delete()
