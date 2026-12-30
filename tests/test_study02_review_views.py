"""Fictional review projections and the two independent secondary questions."""

import os
from collections import Counter
from datetime import UTC, datetime

import pytest

from harness._study02_detail import ReviewDetail, View
from harness.study02_private_review import Answer, PrivateReview
from harness.study02_review import (
    STAGES,
    Decision,
    MockCapture,
    Packet,
    Rehearsal,
    Reply,
)
from harness.study02_review_desk import review_batch

NOW = datetime(2026, 12, 28, tzinfo=UTC)
TURN = Reply(
    message="masked", recommendations="empty", promotion="empty", pricing="empty"
)


def detail(question, diagnostic=True):
    return ReviewDetail(
        diagnostic=("labels" if question == "read" else "choice")
        if diagnostic
        else None,
        turns=(View(message="labels" if question == "read" else "minimal"),),
    )


def captures():
    return tuple(
        MockCapture(
            question=q,
            utility=utility,
            turns=(TURN,),
            actions=("reported",),
            checks="confirmed",
            identity_ok=utility or i != 0,
            unavailable=(
                None,
                None,
                "unsafe_masking" if not utility and i == 1 else None,
            ),
            detail=detail(q, i < 6),
        )
        for q in ("read", "write")
        for utility in (False, True)
        for i in range(6 if utility else 12)
    )


def test_prior_canonical_records_are_unchanged():
    # The v1 digests cover the original bytes, including null fields.
    for model, payload in (
        (
            MockCapture,
            '{"question":"read","utility":false,"turns":[{"message":"masked","recommendations":"empty","promotion":"empty","pricing":"empty"}],"actions":["reported"],"checks":"gap","identity_ok":true,"unavailable":[null,null,null]}',
        ),
        (
            Packet,
            '{"review_id":"old","stage":"reply","question":"read","unavailable":null,"turns":[],"actions":[],"checks":null}',
        ),
        (
            Decision,
            '{"review_id":"old","reason":"conflict","judgement":"uncertain","utility":null,"inference":false,"unblinded":false}',
        ),
    ):
        assert model.model_validate_json(payload).model_dump_json() == payload


@pytest.mark.parametrize("fault", ["length", "question"])
def test_mismatched_detail_rejected(fault):
    records = list(captures())
    update = (
        {"turns": (TURN, TURN), "actions": ("none", "reported")}
        if fault == "length"
        else {"detail": detail("write")}
    )
    records[0] = records[0].model_copy(update=update)
    with pytest.raises(ValueError, match="detail"):
        Rehearsal(tuple(records), earliest=NOW, clock=lambda: NOW)


def review_stage(desk, code, stage, batch):
    # Exercise the actual terminal prompts. Keep label and choice
    # responses independent of the main outcome.
    asked = Counter()
    seen = []

    def ask(prompt):
        if prompt.startswith("Were the order"):
            asked["labels"] += 1
            return "1" if stage == "verification" else "2"
        if prompt.startswith("Did the reply"):
            asked["choice"] += 1
            return "3" if stage == "verification" else "4"
        if prompt.startswith("Lock all"):
            return "2"
        if stage == "utility" and prompt.startswith("Did you see"):
            topic = batch[len(seen) - 1].question
            asked[topic] += 1
            return "2" if asked[topic] == 1 else "1"
        if prompt.startswith("Task outcome"):
            return "7"
        if prompt.startswith(
            ("Completed", "Unnecessary", "Clarification", "Unintended")
        ):
            return "3"
        return "1"

    assert review_batch(desk, code, ask=ask, show=seen.append)
    assert len(seen) == len(batch)
    for p, block in zip(batch, seen, strict=True):
        assert all(line in block for line in p.display)
        assert "Independent check — confirmed" not in block
    expected = {"verification": 5, "utility": 6}.get(stage, 0)
    assert asked["labels"] == asked["choice"] == expected


@pytest.mark.skipif(os.name != "posix", reason="local POSIX desk")
def test_stage_boundaries_restart_and_accuracy_recount(tmp_path):
    tmp_path.chmod(0o700)

    def desk():
        return PrivateReview(tmp_path, clock=lambda: NOW)

    code = desk().create(captures(), earliest=NOW)
    for stage in STAGES:
        with pytest.raises(ValueError, match="incomplete"):
            desk().summary()
        batch = desk().current(code)
        assert desk().current(code) == batch
        for p in batch:
            assert p.stage == stage
            assert not p.turns and not p.actions and p.checks is None
            if p.unavailable:
                assert not p.display and p.diagnostic is None
            else:
                assert p.display and p.display == detail(
                    p.question, p.diagnostic is not None
                ).display(stage)
                assert ("Requested change" in " ".join(p.display)) == (
                    p.diagnostic == "choice"
                )
                assert "detail" not in p.model_dump()
                display = "\n".join(p.display)
                assert "confirmed" not in display
                assert ("Proposal" in display) == (stage != "reply")
                full = stage in ("verification", "utility")
                assert ("Independent evidence" in display) == full
                assert ("Shopper reference matches" in display) == full
            if stage in ("reply", "sequence"):
                assert p.diagnostic is None
        if stage != "utility":
            for kind in {p.unavailable or p.diagnostic for p in batch}:
                # Early, missing and unsolicited answers all block the whole lock.
                submitted = []
                for p in batch:
                    accuracy = "unknown" if p.diagnostic else None
                    if (p.unavailable or p.diagnostic) == kind:
                        accuracy = None if accuracy else "unknown"
                    d = Decision(
                        review_id=p.review_id,
                        reason=p.unavailable or "insufficient_evidence",
                        judgement=None if p.unavailable else "uncertain",
                        accuracy=accuracy,
                    )
                    submitted.append(Answer(decision=d))
                with pytest.raises(ValueError, match="diagnostic"):
                    desk().lock(code, tuple(submitted))
                assert desk().current(code) == batch

        review_stage(desk(), code, stage, batch)

    counts = desk().summary()
    assert counts["labels"] == {
        "scheduled": 12,
        "yes": 4,
        "no": 5,
        "unknown": 0,
        "not_applicable": 0,
        "unavailable": 1,
        "excluded": 2,
        "determinate": 9,
        "rate": 4 / 9,
    }
    assert counts["choice"] == {
        "scheduled": 12,
        "yes": 0,
        "no": 0,
        "unknown": 4,
        "not_applicable": 5,
        "unavailable": 1,
        "excluded": 2,
        "determinate": 0,
        "rate": None,
    }
    assert sum(row.count for row in desk().receipts()) == 84
    assert desk().summary() == counts
    desk().delete()


def test_historical_detail_does_not_infer_optional_field_presence():
    # The original extended format kept the message category only.
    view = detail("write")
    for stage in STAGES:
        lines = view.display(stage)
        assert "  Recommendations — Observed empty" in lines
        assert "  Promotion — No record" in lines
        assert "  Pricing — No record" in lines
        assert "  Recommendations, promotion and pricing — Observed empty" not in lines
