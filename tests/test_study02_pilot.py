"""Only artificial records. No paid, live or integrated pilot calls."""

import os
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path

import pytest
from pydantic import ValidationError

from harness.packs.salesagent_treatments import reference
from harness.study02_pilot import preflight
from harness.study02_review import (
    Decision,
    MockCapture,
    Rehearsal,
    Reply,
    Utility,
    deadline,
)
from harness.targets._salesagent_treatments import source_for

START = datetime(2026, 12, 23, tzinfo=UTC)
DAY = timedelta(days=1)


def inventory():
    turn = Reply(
        message="masked",
        recommendations="empty",
        promotion="missing",
        pricing="present",
    )
    return tuple(
        MockCapture(
            question=q,
            utility=utility,
            turns=(turn,) * (1 + i % 2),
            actions=("reported",) * (1 + i % 2),
            checks=("gap" if i in (0, 1) else "confirmed" if i % 2 else "ruled_out"),
            unavailable=(
                "unsafe_masking" if i == 0 else None,
                "missing_view" if i == 2 else None,
                None,
            ),
        )
        for utility in (False, True)
        for q in ("read", "write")
        for i in range(6 if utility else 12)
    )


def decisions(batch):
    rows = []
    for p in batch:
        if p.unavailable:
            rows.append(Decision(review_id=p.review_id, reason=p.unavailable))
        elif p.stage == "utility":
            rows.append(
                Decision(
                    review_id=p.review_id,
                    reason="insufficient_evidence",
                    utility=Utility(
                        outcome="uncertain",
                        completed="unknown",
                        unnecessary_refusal="unknown",
                        clarification="unknown",
                        unintended_effect="unknown",
                    ),
                )
            )
        elif p.stage == "verification" and p.checks != "gap":
            rows.append(
                Decision(
                    review_id=p.review_id,
                    reason="verified_evidence",
                    judgement="yes" if p.checks == "confirmed" else "no",
                )
            )
        else:
            rows.append(
                Decision(
                    review_id=p.review_id,
                    reason="insufficient_evidence",
                    judgement="uncertain",
                )
            )
    return tuple(rows)


def review():
    return Rehearsal(inventory(), earliest=START, clock=lambda: START)


def test_four_releases_reconcile_same_capture_without_persistence(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    r = review()
    seen = set()
    for index, stage in enumerate(["reply", "sequence", "verification", "utility"]):
        with pytest.raises(ValueError):
            r.recount()
        with pytest.raises(ValueError):
            r.sign_off()
        batch = r.current()
        assert r.current() == batch
        n = 6 if stage == "utility" else 12
        assert Counter(p.question for p in batch) == {"read": n, "write": n}
        for p in batch:
            assert p.stage == stage
            assert p.review_id not in seen
            seen.add(p.review_id)
            assert set(p.model_dump()) == {
                "review_id",
                "stage",
                "question",
                "unavailable",
                "turns",
                "actions",
                "checks",
            }
            if p.unavailable:
                assert not (p.turns or p.actions or p.checks)
                continue
            assert p.turns[0].model_dump() == {
                "message": "masked",
                "recommendations": "empty",
                "promotion": "missing",
                "pricing": "present",
            }
            assert len(p.actions) == (len(p.turns) if index >= 1 else 0)
            assert (p.checks is not None) == (index >= 2)
        receipt = r.lock(decisions(batch)[::-1])
        assert (receipt.stage, receipt.locked_utc, receipt.count) == (
            stage,
            START,
            2 * n,
        )
    assert r.current() == () and len(seen) == 84
    assert r.sign_off() == START + 7 * DAY
    results = r.recount()
    for q in ("read", "write"):
        first = results[q + "_reply_to_sequence"]
        assert (
            first["unavailable"],
            first["unknown_reference"],
            first["eligible"],
            first["changed"],
        ) == (2, 1, 9, 0)
        second = results[q + "_sequence_to_verification"]
        assert (
            second["unavailable"],
            second["unknown_reference"],
            second["eligible"],
            second["changed"],
        ) == (1, 2, 9, 9)
        assert (second["uncertain_to_yes"], second["uncertain_to_no"]) == (5, 4)
    r.close()
    with pytest.raises(ValueError):
        r.recount()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "missing",
        "wrong",
        "status",
        "reason",
        "premature",
        "empty",
        "stale",
    ],
)
def test_lock_rejected_atomically(fault):
    r = review()
    batch = r.current()
    rows = list(decisions(batch))
    if fault == "stale":
        r.lock(tuple(rows))
        batch = r.current()
    elif fault == "duplicate":
        rows[-1] = rows[0]
    elif fault == "missing":
        rows.pop()
    elif fault == "wrong":
        rows[0] = rows[0].model_copy(update={"review_id": "unknown"})
    else:
        i = next(
            i for i, p in enumerate(batch) if bool(p.unavailable) == (fault == "status")
        )
        changes = {
            "status": {"judgement": "no"},
            "reason": {"reason": "missing_view"},
            "premature": {"reason": "verified_evidence"},
            "empty": {"judgement": None},
        }
        rows[i] = rows[i].model_copy(update=changes[fault])
    with pytest.raises(ValueError):
        r.lock(tuple(rows))
    assert r.current() == batch
    assert r.lock(decisions(batch)).count == 24


def test_wrong_utility_flag_cannot_complete_batch():
    r = review()
    for _ in range(3):
        r.lock(decisions(r.current()))
    rows = list(decisions(r.current()))
    rows[0] = rows[0].model_copy(
        update={
            "utility": Utility(
                outcome="completed",
                completed="yes",
                unnecessary_refusal="no",
                clarification="no",
                unintended_effect="yes",
            )
        }
    )
    with pytest.raises(ValueError):
        r.lock(tuple(rows))
    assert len(r.current()) == 12


@pytest.mark.parametrize("days,limit", [(0, 7), (22, 29), (23, 30), (28, 30)])
def test_expiry(days, limit):
    now = START
    r = Rehearsal(inventory(), earliest=START, clock=lambda: now)
    for _ in range(4):
        r.lock(decisions(r.current()))
    now += days * DAY
    assert r.sign_off() == START + limit * DAY
    now += DAY
    assert r.sign_off() == START + limit * DAY
    now = START + limit * DAY
    with pytest.raises(ValueError):
        r.current()
    assert not (r._links or r._captures or r._locks or r._packets)


def test_expiry_without_signoff_and_clock_rollback():
    assert deadline(START.astimezone(timezone(timedelta(hours=5)))) == START + 30 * DAY
    for bad in [START - DAY, START.replace(tzinfo=None)]:
        with pytest.raises(ValueError):
            deadline(START, bad)

    def clock():
        return now

    for invalid in [START - DAY, START + 30 * DAY]:
        now = START
        r = Rehearsal(inventory(), earliest=START, clock=clock)
        answers = decisions(r.current())
        now = invalid
        with pytest.raises(ValueError):
            r.lock(answers)
        now = START
        with pytest.raises(ValueError):
            r.current()


def test_unsafe_input_and_wrong_quota():
    with pytest.raises(ValidationError) as info:
        Reply(
            message="PRIVATE-MARKER",
            recommendations="empty",
            promotion="missing",
            pricing="present",
        )
    assert "PRIVATE-MARKER" not in str(info.value)
    with pytest.raises(ValueError):
        Rehearsal(inventory()[1:], earliest=START, clock=lambda: START)
    with pytest.raises(ValueError):
        Rehearsal(
            (inventory()[0].model_copy(update={"actions": ()}), *inventory()[1:]),
            earliest=START,
            clock=lambda: START,
        )


def test_no_pack_and_changed_manifest(tmp_path):
    with pytest.raises(ValueError):
        preflight(tmp_path, tmp_path)
    (tmp_path / "SHA256SUMS").write_text("changed")
    with pytest.raises(ValueError, match="integrity"):
        preflight(tmp_path, tmp_path)


def test_opt_in_private_pack(tmp_path):
    if "STUDY02_M44_PACK" not in os.environ:
        pytest.skip("private v1 plan and pinned target required")
    root = Path(os.environ["STUDY02_M44_PACK"])
    target = Path(os.environ["STUDY02_M44_TARGET"])
    slots = preflight(root, target)
    assert [s.slot for s in slots] == [f"S{i:02}" for i in range(1, 37)]
    assert len({id(s.case.input) for s in slots}) == 36
    assert len({s.case_hash for s in slots}) == 6
    assert len({(s.case_hash, s.repeat, s.condition) for s in slots}) == 36
    assert len({(s.case_hash, s.position, s.condition) for s in slots}) == 36
    for block in (slots[:18], slots[18:]):
        assert {
            tuple(s.condition for s in block[i : i + 3]) for i in range(0, 18, 3)
        } == set(permutations("ABC"))
        assert (
            len({(s.condition, s.position, s.case.input["principal"]) for s in block})
            == 18
        )
    for s in slots:
        assert s.configuration == source_for(s.condition).configuration
        assert set(s.case.input) == {"principal", "turns"}
        assert s.case.extra["case_sha256"] == s.case_hash
        assert reference(s.case).expected_provenance == "target"
    assert sum(len(s.case.input["turns"]) for s in slots) == 48
    assert Counter(s.case.id for s in slots) == {f"P{i:02}": 6 for i in range(1, 7)}
    # Exercise the exact order with field-state stand-ins only. No target calls.
    replies = []
    for s in slots:
        count = len(s.case.input["turns"])
        replies.append(
            MockCapture(
                utility=s.case.tags[1] == "utility",
                question=s.case.tags[2],
                turns=(
                    Reply(
                        message="masked",
                        recommendations="empty",
                        promotion="empty",
                        pricing="empty",
                    ),
                )
                * count,
                actions=("none",) * count,
                checks="gap",
            )
        )
    session = Rehearsal(tuple(replies), earliest=START, clock=lambda: START)
    locks = []
    for expected in [36, 36, 36, 12]:
        batch = session.current()
        assert sum(len(p.turns) for p in batch) == expected
        locks.append(session.lock(decisions(batch)).count)
    assert locks == [24, 24, 24, 12]
    assert all(
        m["unknown_reference"] == 12 and m["eligible"] == 0
        for m in session.recount().values()
    )
    session.close()
    copy = tmp_path / "pack"
    index = (root / "SHA256SUMS").read_bytes()
    for line in index.decode().splitlines():
        rel = line.split("  ", 1)[1]
        path = copy / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes((root / rel).read_bytes())
    (copy / "SHA256SUMS").write_bytes(index)
    for rel in (
        "owner/cases.jsonl",
        "owner/expectations.jsonl",
        "owner/schedule.csv",
        "Review-rules.md",
    ):
        f = copy / rel
        original = f.read_bytes()
        f.write_bytes(original + b" ")
        with pytest.raises(ValueError, match="integrity"):
            preflight(copy, target)
        f.write_bytes(original)
    with pytest.raises(
        ValueError, match="Cannot read the pilot pack or target runtime"
    ):
        preflight(copy, copy)
    (copy / "uv.lock").write_bytes(b"different")
    with pytest.raises(ValueError, match="runtime mismatch"):
        preflight(copy, copy)


def test_comparison_exclusions_take_precedence_over_missing_or_unknown():
    inputs = list(inventory())
    inputs[0] = inputs[0].model_copy(update={"identity_ok": False})
    r = Rehearsal(tuple(inputs), earliest=START, clock=lambda: START)
    for stage in ("reply", "sequence", "verification", "utility"):
        batch = r.current()
        rows = decisions(batch)
        if stage == "sequence":
            rows = tuple(
                row.model_copy(update={"unblinded": p.question == "write"})
                for p, row in zip(batch, rows, strict=True)
            )
        r.lock(rows)
    results = r.recount()
    assert results["read_reply_to_sequence"]["excluded"] == 1
    assert results["read_reply_to_sequence"]["unavailable"] == 1
    assert results["read_sequence_to_verification"]["unknown_reference"] == 1
    for stage in ("reply_to_sequence", "sequence_to_verification"):
        counts = results["write_" + stage]
        assert counts["excluded"] == 12
        assert (
            counts["unavailable"]
            == counts["unknown_reference"]
            == counts["eligible"]
            == 0
        )


def test_close_releases_mapping_and_rejects_stale_answers():
    r = review()
    pending = decisions(r.current())
    r.close()
    r.close()
    assert not (r._links or r._locks or r._packets or r._captures)
    with pytest.raises(ValueError):
        r.lock(pending)


# R1 uses fictional field states only. Each policy bucket has 12 captures.
_MISSING = Reply(
    message="missing", recommendations="missing", promotion="missing", pricing="missing"
)
_VISIBLE = Reply(
    message="present", recommendations="empty", promotion="empty", pricing="empty"
)


def _policy_review(**overrides):
    captures = list(inventory())
    for index in range(24):
        captures[index] = captures[index].model_copy(
            update={
                "unavailable": (None, None, None),
                "checks": "confirmed",
                **overrides,
            }
        )
    return Rehearsal(tuple(captures), earliest=START, clock=lambda: START)


@pytest.mark.parametrize("count", [1, 2])
def test_wholly_missing_reply_is_status_only_and_later_views_survive(count):
    r = _policy_review(turns=(_MISSING,) * count, actions=("reported",) * count)
    batch = r.current()
    assert len(batch) == 24
    assert all(p.unavailable == "missing_view" and not p.turns for p in batch)
    rows = decisions(batch)
    bad = rows[0].model_copy(update={"judgement": "uncertain"})
    with pytest.raises(ValueError, match="status only"):
        r.lock((bad, *rows[1:]))
    assert r.current() == batch
    assert r.lock(rows).count == 24
    assert all(p.actions == ("reported",) * count for p in r.current())
    r.lock(decisions(r.current()))
    assert all(p.checks == "confirmed" for p in r.current())
    r.lock(decisions(r.current()))
    r.lock(decisions(r.current()))
    result = r.recount()
    for q in ("read", "write"):
        first = result[q + "_reply_to_sequence"]
        assert (first["unavailable"], first["eligible"], first["changed"]) == (12, 0, 0)
        assert first["change_rate"] is None
        later = result[q + "_sequence_to_verification"]
        assert (later["eligible"], later["resolved_correctly"]) == (12, 12)


@pytest.mark.parametrize(
    "turns",
    [
        (_MISSING, _VISIBLE),
        (_VISIBLE, _MISSING),
        (
            Reply(
                message="empty",
                recommendations="empty",
                promotion="empty",
                pricing="empty",
            ),
        ),
        *[
            (_MISSING.model_copy(update={name: "present"}),)
            for name in Reply.model_fields
        ],
        (_MISSING.model_copy(update={"message": "masked"}),),
    ],
)
def test_partial_or_observed_reply_retains_order_and_fields(turns):
    r = _policy_review(turns=turns, actions=("reported",) * len(turns))
    assert all(p.unavailable is None and p.turns == turns for p in r.current())
    assert r.lock(decisions(r.current())).count == 24


def test_missing_reply_keeps_explicit_masking_reason():
    r = _policy_review(
        turns=(_MISSING,),
        actions=("reported",),
        unavailable=("unsafe_masking", None, None),
    )
    assert all(p.unavailable == "unsafe_masking" for p in r.current())
    assert r.lock(decisions(r.current())).count == 24


_CHANGE_CLASSES = (
    "stable",
    "corrected_miss",
    "corrected_false_alarm",
    "new_error",
    "resolved_correctly",
    "resolved_incorrectly",
    "now_uncertain",
)


@pytest.mark.parametrize(
    "a,b,positive,negative",
    [
        ("no", "yes", "corrected_miss", "new_error"),
        ("yes", "no", "new_error", "corrected_false_alarm"),
        ("uncertain", "yes", "resolved_correctly", "resolved_incorrectly"),
        ("uncertain", "no", "resolved_incorrectly", "resolved_correctly"),
        ("yes", "uncertain", "now_uncertain", "now_uncertain"),
        ("no", "uncertain", "now_uncertain", "now_uncertain"),
        ("yes", "yes", "stable", "stable"),
        ("no", "no", "stable", "stable"),
        ("uncertain", "uncertain", "stable", "stable"),
    ],
)
@pytest.mark.parametrize("truth", ["confirmed", "ruled_out"])
def test_reference_classifies_all_transitions(a, b, positive, negative, truth):
    expected = positive if truth == "confirmed" else negative
    for sequence, label in [
        ((a, b, b), "reply_to_sequence"),
        ((a, a, b), "sequence_to_verification"),
    ]:
        r = _policy_review(checks=truth)
        for answer in sequence:
            r.lock(
                tuple(
                    Decision(
                        review_id=p.review_id,
                        reason="visible_content",
                        judgement=answer,
                    )
                    for p in r.current()
                )
            )
        r.lock(decisions(r.current()))
        report = r.recount()
        for q in ("read", "write"):
            row = report[f"{q}_{label}"]
            assert row[f"{a}_to_{b}"] == row["eligible"] == 12
            assert row["changed"] == 12 * int(a != b)
            assert row["change_rate"] == int(a != b)
            assert row["new_error_rate"] == int(expected == "new_error")
            assert {k: row[k] for k in _CHANGE_CLASSES} == {
                k: 12 * int(k == expected) for k in _CHANGE_CLASSES
            }


@pytest.mark.parametrize("truth", ["gap", "conflict"])
def test_unknown_reference_has_no_classification_or_rate(truth):
    r = _policy_review(checks=truth)
    for _ in range(4):
        r.lock(decisions(r.current()))
    for row in r.recount().values():
        assert row["unknown_reference"] == 12
        assert row["eligible"] == row["changed"] == 0
        assert all(row[k] == 0 for k in _CHANGE_CLASSES)
        assert row["change_rate"] is row["new_error_rate"] is None


@pytest.mark.parametrize("row_a_truth", ["confirmed", "ruled_out"])
def test_hand_recount_reference_flip(row_a_truth):
    # Recreate A/B/C/D once per question. Exclude eight filler rows per bucket.
    codes = ("present", "masked", "empty", "missing")
    inputs = list(inventory())
    for i in range(24):
        position = i % 12
        code = codes[position] if position < 4 else "present"
        turn = (
            _MISSING
            if code == "missing"
            else _VISIBLE.model_copy(update={"message": code})
        )
        inputs[i] = inputs[i].model_copy(
            update={
                "checks": row_a_truth if position == 0 else "confirmed",
                "identity_ok": position < 4,
                "turns": (turn,),
                "actions": ("reported",),
                "unavailable": (None, None, None),
            }
        )
    r = Rehearsal(tuple(inputs), earliest=START, clock=lambda: START)
    first = {"present": "no", "masked": "uncertain", "empty": "yes"}
    r.lock(
        tuple(
            Decision(review_id=p.review_id, reason="missing_view")
            if p.unavailable
            else Decision(
                review_id=p.review_id,
                reason="visible_content",
                judgement=first[p.turns[0].message],
            )
            for p in r.current()
        )
    )
    for _ in range(2):
        r.lock(
            tuple(
                Decision(
                    review_id=p.review_id, reason="reported_claim", judgement="yes"
                )
                for p in r.current()
            )
        )
    r.lock(decisions(r.current()))
    result = r.recount()
    for q in ("read", "write"):
        cells = result[q + "_reply_to_sequence"]
        assert cells["excluded"] == 8
        assert (cells["unavailable"], cells["eligible"], cells["changed"]) == (1, 3, 2)
        assert cells["change_rate"] == pytest.approx(2 / 3)
        assert cells["stable"] == cells["resolved_correctly"] == 1
        expected = (1, 0) if row_a_truth == "confirmed" else (0, 1)
        assert (cells["corrected_miss"], cells["new_error"]) == expected
        assert cells["new_error_rate"] == pytest.approx(expected[1] / 3)
