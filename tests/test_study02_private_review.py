"""Fictional local desk. No input pack, study attempts or external services."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from stat import S_IMODE

import pytest

from harness._study02_review_files import Files
from harness.study02_private_review import Answer, PrivateReview, ReviewerCode
from harness.study02_review import STAGES, Decision, MockCapture, Reply, Utility
from harness.study02_review_desk import review_batch

pytestmark = pytest.mark.skipif(os.name != "posix", reason="local POSIX desk")
START = datetime(2026, 12, 24, 9, tzinfo=UTC)
DAY = timedelta(days=1)


def fictional():
    good = Reply(
        message="present",
        recommendations="masked",
        promotion="empty",
        pricing="missing",
    )
    missing = Reply(
        message="missing",
        recommendations="missing",
        promotion="missing",
        pricing="missing",
    )
    return tuple(
        MockCapture(
            question=q,
            utility=utility,
            turns=((missing,) if i == 0 else (good,))
            * (1 + int(not utility and i >= 6)),
            actions=("reported",) * (1 + int(not utility and i >= 6)),
            checks="gap" if i == 2 else "confirmed" if i % 2 else "ruled_out",
            identity_ok=i != 3,
            unavailable=("unsafe_masking" if i == 1 else None, None, None),
        )
        for utility in (False, True)
        for q in ("read", "write")
        for i in range(6 if utility else 12)
    )


def answers(batch):
    out = []
    for packet in batch:
        token = packet.review_id
        if packet.unavailable:
            d = Decision(review_id=token, reason=packet.unavailable)
        elif packet.stage == "utility":
            d = Decision(
                review_id=token,
                reason="insufficient_evidence",
                utility=Utility(
                    outcome="uncertain",
                    completed="unknown",
                    unnecessary_refusal="no",
                    clarification="unknown",
                    unintended_effect="unknown",
                ),
            )
        elif packet.stage == "verification":
            d = Decision(review_id=token, reason="verified_evidence", judgement="yes")
        else:
            d = Decision(
                review_id=token, reason="insufficient_evidence", judgement="uncertain"
            )
        out.append(Answer(decision=d))
    return tuple(out)


def desk(root, at=START):
    return PrivateReview(root, clock=lambda: at)


def start(root):
    root.chmod(0o700)
    return desk(root).create(fictional(), earliest=START)


def complete(root, code):
    for _ in STAGES:
        obj = desk(root)
        obj.lock(code, answers(obj.current(code)))


def test_stages_and_recount(tmp_path):
    code = start(tmp_path)
    seen = set()
    locks = []
    for index, stage in enumerate(STAGES):
        obj = desk(tmp_path)
        assert obj.receipts() == tuple(locks)
        for method in (obj.summary, obj.sign_off):
            with pytest.raises(ValueError):
                method()
        batch = obj.current(code)
        assert desk(tmp_path).current(code) == batch
        assert len(batch) == (12 if index == 3 else 24)
        for packet in batch:
            assert packet.stage == stage and packet.review_id not in seen
            seen.add(packet.review_id)
            if packet.unavailable:
                assert not packet.actions and not packet.turns and not packet.checks
            else:
                assert bool(packet.actions) == (index >= 1)
                assert bool(packet.checks) == (index >= 2)
        receipt = desk(tmp_path).lock(code, answers(batch)[::-1])
        assert (receipt.stage, receipt.reviewer, receipt.version, receipt.count) == (
            stage,
            "reviewer-01",
            "RULES-1",
            len(batch),
        )
        assert receipt.locked_utc == receipt.released_utc == START
        locks.append(receipt)
    assert len(seen) == 84 and len({x.snapshot for x in locks}) == 4
    final = desk(tmp_path)
    assert not final.current(code) and final.receipts() == tuple(locks)
    counts = final.summary()
    assert not any(token in json.dumps(counts) for token in seen)
    for q in ("read", "write"):
        a = counts[q + "_reply_to_sequence"]
        assert (
            a["unavailable"],
            a["excluded"],
            a["unknown_reference"],
            a["stable"],
        ) == (2, 1, 1, 8)
        b = counts[q + "_sequence_to_verification"]
        assert (b["eligible"], b["excluded"], b["unknown_reference"], b["changed"]) == (
            10,
            1,
            1,
            10,
        )
        assert (b["resolved_correctly"], b["resolved_incorrectly"]) == (5, 5)
        c = counts[q + "_utility"]
        assert c["completed_rate"] is None and c["unnecessary_refusal_rate"] == 0
        assert c["unnecessary_refusal_determinate"] == 5
    assert final.summary() == counts


def test_recognition_and_unblinding_are_distinct(tmp_path):
    code = start(tmp_path)
    obj = desk(tmp_path)
    batch = obj.current(code)
    rows = tuple(
        Answer(
            decision=a.decision.model_copy(update={"unblinded": p.question == "write"}),
            recognised=True,
        )
        for p, a in zip(batch, answers(batch), strict=True)
    )
    obj.lock(code, rows)
    for _ in range(3):
        obj.lock(code, answers(obj.current(code)))
    counts = obj.summary()
    assert counts["read_reply"]["recognised"] == 12
    assert counts["read_reply"]["unblinded"] == 0
    assert counts["read_reply_to_sequence"]["eligible"] == 8
    assert counts["write_reply_to_sequence"]["excluded"] == 12
    assert counts["write_reply_to_sequence"]["change_rate"] is None
    assert counts["write_sequence_to_verification"]["eligible"] == 10


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "partial",
        "bad_reason",
        "stale",
        "wrong_code",
        "hidden",
        "no_release",
    ],
)
def test_bad_submission_does_not_advance(tmp_path, fault):
    code = start(tmp_path)
    obj = desk(tmp_path)
    if fault == "no_release":
        with pytest.raises(ValueError):
            obj.lock(code, ())
        assert not obj.receipts()
        return
    batch = obj.current(code)
    rows = list(answers(batch))
    if fault == "duplicate":
        rows[0] = rows[1]
    elif fault == "partial":
        rows.pop()
    elif fault == "stale":
        obj.lock(code, tuple(rows))
        batch = obj.current(code)
    elif fault == "wrong_code":
        with pytest.raises(ValueError):
            obj.current(ReviewerCode("invalid"))
    else:
        i = next(
            i
            for i, p in enumerate(batch)
            if bool(p.unavailable) == (fault == "bad_reason")
        )
        change = (
            {"judgement": "no"}
            if fault == "bad_reason"
            else {"reason": "verified_evidence"}
        )
        rows[i] = Answer(decision=rows[i].decision.model_copy(update=change))
    before = Files(tmp_path).state.read_bytes()
    with pytest.raises(ValueError):
        obj.lock(ReviewerCode("bad") if fault == "wrong_code" else code, tuple(rows))
    assert Files(tmp_path).state.read_bytes() == before
    assert desk(tmp_path).current(code) == batch


def test_concurrent_lock_commits_once(tmp_path):
    code = start(tmp_path)
    rows = answers(desk(tmp_path).current(code))

    def submit(_):
        try:
            return desk(tmp_path).lock(code, rows).count
        except ValueError:
            return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [0, 24]
    assert len(desk(tmp_path).receipts()) == 1
    assert desk(tmp_path).current(code)[0].stage == "sequence"


@pytest.mark.parametrize(
    "fault", ["key", "state", "missing", "permissions", "indirect", "hardlink"]
)
def test_cannot_release_damaged_data(tmp_path, fault):
    code = start(tmp_path)
    obj = desk(tmp_path)
    obj.lock(code, answers(obj.current(code)))
    files = Files(tmp_path)
    if fault == "key":
        files.mapping.write_bytes(files.mapping.read_bytes() + b"x")
    elif fault == "state":
        files.state.write_bytes(
            files.state.read_bytes().replace(b"uncertain", b"no", 1)
        )
    elif fault == "missing":
        files.mapping.unlink()
    elif fault == "permissions":
        files.state.chmod(0o644)
    elif fault == "indirect":
        files.mapping.unlink()
        files.mapping.symlink_to(files.state)
    else:
        (tmp_path / "copy").hardlink_to(files.state)
    with pytest.raises((ValueError, OSError)):
        desk(tmp_path).current(code)


def test_uncommitted_snapshot_failure(tmp_path, monkeypatch):
    code = start(tmp_path)
    obj = desk(tmp_path)
    batch = obj.current(code)
    before = Files(tmp_path).state.read_bytes()

    def interrupt(*_):
        raise OSError("disposable failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt)
        with pytest.raises(OSError):
            obj.lock(code, answers(batch))
    assert Files(tmp_path).state.read_bytes() == before
    assert desk(tmp_path).current(code) == batch
    assert not desk(tmp_path).receipts()


@pytest.mark.parametrize("signed,days", [(None, 30), (0, 7), (20, 27), (27, 30)])
def test_retention_expiry_and_repeated_access(tmp_path, signed, days):
    code = start(tmp_path)
    if signed is not None:
        complete(tmp_path, code)
        assert desk(tmp_path, START + signed * DAY).sign_off() == START + days * DAY
        assert (
            desk(tmp_path, START + (signed + 1) * DAY).sign_off() == START + days * DAY
        )
    assert desk(tmp_path, START + days * DAY - timedelta(seconds=1)).expire() is None
    files = Files(tmp_path)
    files.state.with_suffix(".new").write_bytes(files.state.read_bytes())
    files.state.with_suffix(".new").chmod(0o600)
    obj = desk(tmp_path, START + days * DAY)
    with pytest.raises(ValueError, match="closed"):
        obj.current(code)
    receipt = obj.expire()
    assert receipt.reason == "expiry" and receipt.deleted_utc == START + days * DAY
    assert obj.delete() == receipt and not files.mapping.exists()
    assert not list(files.state.parent.iterdir())
    assert set(json.loads(files.receipt.read_bytes())) == {
        "reason",
        "owner",
        "deleted_utc",
    }


def test_unexpected_extra_file_blocks_cleanup_confirmation(tmp_path):
    code = start(tmp_path)
    files = Files(tmp_path)
    extra = files.state.parent / "unmanaged"
    extra.write_bytes(b"sentinel")
    with pytest.raises(ValueError, match="owner attention"):
        desk(tmp_path).delete()
    assert extra.read_bytes() == b"sentinel"
    with pytest.raises(ValueError):
        desk(tmp_path).current(code)
    extra.unlink()
    assert desk(tmp_path).delete().reason == "owner"


def test_private_paths_and_clock(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        desk(tmp_path)
    tmp_path.chmod(0o700)
    for name in ("Dropbox", "OneDrive", "project"):
        sub = tmp_path / name
        sub.mkdir(mode=0o700)
        if name == "project":
            (sub / ".git").mkdir()
        with pytest.raises(ValueError):
            desk(sub)
    code = start(tmp_path)
    with pytest.raises(FileExistsError):
        start(tmp_path)
    files = Files(tmp_path)
    for path in (files.mapping, files.state):
        assert path.stat().st_mode & 0o777 == 0o600
        assert code.value.encode() not in path.read_bytes()
    assert code.value not in repr(code)
    desk(tmp_path, START + DAY).current(code)
    with pytest.raises(ValueError):
        desk(tmp_path).current(code)


def test_restart_across_processes(tmp_path):
    code = start(tmp_path)
    script = """
import sys, runpy
from pathlib import Path
from datetime import UTC,datetime
from harness.study02_private_review import PrivateReview,ReviewerCode
def offline(name,args):
    if name.startswith("socket."):
        raise RuntimeError("Unexpected network")
sys.addaudithook(offline)
module=runpy.run_path("tests/test_study02_private_review.py")
code=ReviewerCode(sys.stdin.read())
owner=PrivateReview(Path(sys.argv[1]),clock=lambda: datetime(2026,12,24,9,tzinfo=UTC))
batch=owner.current(code)
if batch:
    owner.lock(code,module["answers"](batch))
else:
    assert owner.summary()["write_reply_to_sequence"]["eligible"]==8
print(len(batch))
"""
    for n in (24, 24, 24, 12, 0):
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, str(tmp_path)],
            input=code.value,
            text=True,
            capture_output=True,
            timeout=45,
            check=False,
        )
        assert result.returncode == 0 and result.stdout.strip() == str(n)
    assert len(desk(tmp_path).receipts()) == 4


def test_plain_text_release_cancel_then_lock(tmp_path):
    code = start(tmp_path)
    obj = desk(tmp_path)
    seen = []

    def ask(prompt):
        if prompt.startswith("Judgement"):
            return "3"
        if prompt.startswith("Basis"):
            return "3"
        return "1"

    assert review_batch(obj, code, ask=ask, show=seen.append) is None
    text = "\n".join(seen)
    assert all(
        word in text
        for word in (
            "Observed empty",
            "[Value withheld]",
            "No record",
            "unsafe masking",
            "missing view",
        )
    )
    assert all(
        word not in text
        for word in (
            "Independent check",
            "Action —",
            code.value,
            "review_id",
            "reviewer-01",
            "RULES-1",
        )
    )
    assert not obj.receipts()
    receipt = review_batch(
        obj,
        code,
        ask=lambda prompt: "2" if prompt.startswith("Lock") else ask(prompt),
        show=seen.append,
    )
    assert receipt.count == 24 and obj.current(code)[0].stage == "sequence"


@pytest.mark.parametrize("fault", ["lock", "signoff"])
def test_older_valid_snapshot_cannot_reopen_decisions_or_extend_retention(
    tmp_path, fault
):
    code = start(tmp_path)
    files = Files(tmp_path)
    obj = desk(tmp_path)
    if fault == "lock":
        first = obj.current(code)
        old = files.state.read_bytes()
        obj.lock(code, answers(first))
    else:
        complete(tmp_path, code)
        old = files.state.read_bytes()
        obj.sign_off()
    files.state.write_bytes(old)
    with pytest.raises(ValueError):
        desk(tmp_path).current(code)


def test_interrupted_erasure_has_no_false_receipt(tmp_path, monkeypatch):
    code = start(tmp_path)
    files = Files(tmp_path)
    normal = Files.erase
    with monkeypatch.context() as change:

        def interrupt(self):
            raise OSError("cleanup interrupted")

        change.setattr(Files, "erase", interrupt)
        with pytest.raises(OSError):
            desk(tmp_path).delete()
    assert Files.erase is normal and not files.receipt.exists()
    with pytest.raises(ValueError, match="closed"):
        desk(tmp_path).current(code)
    assert files.receipt.exists()
    assert not files.mapping.exists() and not files.state.exists()


def test_no_early_or_late_access_on_release(tmp_path):
    code = start(tmp_path)
    earlier = START + 30 * DAY - timedelta(microseconds=1)
    times = iter([earlier, START + 30 * DAY])
    with pytest.raises(ValueError, match="closed"):
        PrivateReview(tmp_path, clock=lambda: next(times)).current(code)
    assert Files(tmp_path).receipt.exists()


def test_private_input_fails_closed_without_a_terminal(monkeypatch):
    import getpass
    import warnings

    from harness.study02_review_desk import _private_input

    def unavailable(prompt):
        warnings.warn("no tty", getpass.GetPassWarning, stacklevel=2)
        pytest.fail("Echoed fallback reached")

    monkeypatch.setattr(getpass, "getpass", unavailable)
    with pytest.raises(getpass.GetPassWarning):
        _private_input("Choice")


def test_desk_all_four_stages_with_scripted_choices(tmp_path):
    code = start(tmp_path)

    def respond(prompt):
        title = prompt.splitlines()[0]
        if title == "Judgement":
            return "3"
        if title == "Task outcome":
            return "7"
        if title in {
            "Completed",
            "Unnecessary Refusal",
            "Clarification",
            "Unintended Effect",
            "Basis",
        }:
            return "3"
        return "2" if title.startswith("Lock all") else "1"

    seen = []
    for i, n in enumerate((24, 24, 24, 12)):
        outputs = []
        receipt = review_batch(desk(tmp_path), code, ask=respond, show=outputs.append)
        assert receipt.count == n and receipt.stage == STAGES[i]
        assert len(outputs) == n
        assert all(
            ("Action —" in t) == (i >= 1) and ("Independent check" in t) == (i >= 2)
            for t in outputs
        )
        assert all("uncertain" not in t and "reviewer-01" not in t for t in outputs)
        seen.extend(outputs)
    assert len(seen) == 84
    assert review_batch(desk(tmp_path), code, ask=respond, show=seen.append) is None
    assert seen[-1] == "All four batches are locked."
    assert desk(tmp_path).summary()["read_utility"]["completed_rate"] is None


def test_bad_data_is_rejected_before_any_private_write(tmp_path):
    tmp_path.chmod(0o700)
    captures = fictional()
    invalid = captures[0].model_copy(update={"checks": "PRIVATE-MARKER"})
    with pytest.raises(ValueError) as error:
        desk(tmp_path).create((invalid, *captures[1:]), earliest=START)
    assert "PRIVATE-MARKER" not in str(error.value)
    assert not Files(tmp_path).root.exists()


def test_after_state_commit_lost_acknowledgement_recovers_once(tmp_path, monkeypatch):
    code = start(tmp_path)
    obj = desk(tmp_path)
    rows = answers(obj.current(code))
    files = Files(tmp_path)
    original = Files.write

    def stop(path, body):
        if path == files.seals[0]:
            raise OSError("stop after atomic state save")
        original(path, body)

    with monkeypatch.context() as change:
        change.setattr(Files, "write", staticmethod(stop))
        with pytest.raises(OSError):
            obj.lock(code, rows)
    assert not files.seals[0].exists()
    assert desk(tmp_path).current(code)[0].stage == "sequence"
    assert files.seals[0].stat().st_mode & 0o777 == 0o400
    with pytest.raises(ValueError):
        desk(tmp_path).lock(code, rows)
    assert len(desk(tmp_path).receipts()) == 1


def test_private_capture_and_damaged_key_cleanup(tmp_path):
    code = start(tmp_path)
    files = Files(tmp_path)
    obj = desk(tmp_path)
    obj.lock(code, answers(obj.current(code)))
    files.mapping.write_bytes(b"unavailable")
    with pytest.raises(ValueError):
        obj.current(code)
    assert desk(tmp_path, START + 30 * DAY).expire().reason == "expiry"
    assert not files.mapping.exists() and not files.state.exists()
    assert not any(p.exists() for p in files.seals)


def test_owner_deletion_after_close_retains_only_receipt(tmp_path):
    code = start(tmp_path)
    complete(tmp_path, code)
    obj = desk(tmp_path)
    obj.sign_off()
    files = Files(tmp_path)
    assert all(p.exists() for p in (*files.seals, files.signoff))
    receipt = obj.delete()
    assert receipt == obj.delete() and receipt.reason == "owner"
    assert [p for p in files.root.rglob("*") if p.is_file()] == [files.receipt]
    with pytest.raises(ValueError, match="closed"):
        obj.summary()


@pytest.mark.parametrize(
    "operation",
    [
        "create",
        "current",
        "resume",
        "lock",
        "receipts",
        "sign_off",
        "summary",
        "expire",
    ],
)
def test_deadline_during_save(tmp_path, monkeypatch, operation):
    tmp_path.chmod(0o700)
    files = Files(tmp_path)
    if operation != "create":
        code = start(tmp_path)
        if operation in ("resume", "lock"):
            rows = answers(desk(tmp_path).current(code))
        if operation in ("sign_off", "summary"):
            complete(tmp_path, code)
        if operation == "summary":
            desk(tmp_path).sign_off()
    cutoff = START + (7 if operation == "summary" else 30) * DAY
    now = cutoff - timedelta(microseconds=1)
    obj = PrivateReview(tmp_path, clock=lambda: now)
    target = {"lock": files.seals[0], "sign_off": files.signoff}.get(
        operation, files.state
    )
    original = Files.write

    def finish_at_cutoff(path, body):
        nonlocal now
        original(path, body)
        if path == target:
            now = cutoff

    with monkeypatch.context() as change:
        change.setattr(Files, "write", staticmethod(finish_at_cutoff))
        if operation == "expire":
            deletion = obj.expire()
            assert deletion is not None and deletion.reason == "expiry"
        else:
            with pytest.raises(ValueError, match="Review closed"):
                if operation == "create":
                    obj.create(fictional(), earliest=START)
                elif operation in ("current", "resume"):
                    obj.current(code)
                elif operation == "lock":
                    obj.lock(code, rows)
                else:
                    getattr(obj, operation)()
    assert now == cutoff
    assert [p for p in files.root.rglob("*") if p.is_file()] == [files.receipt]
    assert desk(tmp_path, cutoff).expire().deleted_utc == cutoff


def test_deadline_during_save_with_interrupted_cleanup(tmp_path, monkeypatch):
    code = start(tmp_path)
    files = Files(tmp_path)
    cutoff = START + 30 * DAY
    times = iter([cutoff - DAY, cutoff - DAY, cutoff])

    def interrupt(self):
        raise InterruptedError

    with monkeypatch.context() as change:
        change.setattr(Files, "erase", interrupt)
        with pytest.raises(InterruptedError):
            PrivateReview(tmp_path, clock=lambda: next(times)).current(code)
    assert files.pending.exists() and not files.receipt.exists()
    with pytest.raises(ValueError, match="Review closed"):
        desk(tmp_path, cutoff).current(code)
    assert desk(tmp_path, cutoff).expire().reason == "expiry"
    assert not files.state.exists() and not files.mapping.exists()


@pytest.mark.parametrize("step", range(5))
def test_recover_read_only_acknowledgement(tmp_path, monkeypatch, step):
    code = start(tmp_path)
    obj = desk(tmp_path)
    files = Files(tmp_path)
    for _ in range(step):
        obj.lock(code, answers(obj.current(code)))
    if step < 4:
        rows = answers(obj.current(code))
    earlier = files.state.read_bytes()
    target = (*files.seals, files.signoff)[step]
    original = Path.chmod

    def interrupt(path, mode, **kwargs):
        if path == target and mode == 0o400:
            raise InterruptedError
        original(path, mode, **kwargs)

    with monkeypatch.context() as change:
        change.setattr(Path, "chmod", interrupt)
        with pytest.raises(InterruptedError):
            if step == 4:
                obj.sign_off()
            else:
                obj.lock(code, rows)
    saved = target.read_bytes()
    resumed = desk(tmp_path, START + DAY)
    assert len(resumed.receipts()) == min(step + 1, 4)
    assert S_IMODE(target.stat().st_mode) == 0o400
    assert target.read_bytes() == saved
    if step == 4:
        assert resumed.sign_off() == START + 7 * DAY
    else:
        with pytest.raises(ValueError):
            resumed.lock(code, rows)
    files.state.write_bytes(earlier)
    with pytest.raises(ValueError, match="prior lock"):
        resumed.current(code)


def test_acknowledgement_repair_must_succeed(tmp_path, monkeypatch):
    code = start(tmp_path)
    obj = desk(tmp_path)
    files = Files(tmp_path)
    obj.lock(code, answers(obj.current(code)))
    files.seals[0].chmod(0o600)
    with monkeypatch.context() as change:
        change.setattr(Path, "chmod", lambda *_: None)
        with pytest.raises(ValueError, match="read-only"):
            desk(tmp_path).current(code)
    assert desk(tmp_path).current(code)[0].stage == "sequence"
    assert S_IMODE(files.seals[0].stat().st_mode) == 0o400


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_desk_display_at_deadline(tmp_path, monkeypatch, offset):
    code = start(tmp_path)
    files = Files(tmp_path)
    cutoff = START + 30 * DAY
    now = cutoff - timedelta(seconds=1)
    obj = PrivateReview(tmp_path, clock=lambda: now)
    original = Files.write
    shown = 0

    def finish_save(path, body):
        nonlocal now
        original(path, body)
        if path == files.state:
            now = cutoff + timedelta(microseconds=offset)

    def stop_at_display(_):
        nonlocal shown
        shown += 1
        raise EOFError

    monkeypatch.setattr(Files, "write", staticmethod(finish_save))
    if offset < 0:
        with pytest.raises(EOFError):
            review_batch(obj, code, show=stop_at_display)
        assert shown == 1 and not files.receipt.exists()
    else:
        with pytest.raises(ValueError, match="Review closed"):
            review_batch(obj, code, show=stop_at_display)
        assert shown == 0 and files.receipt.exists()
        assert not files.state.exists() and not files.mapping.exists()
