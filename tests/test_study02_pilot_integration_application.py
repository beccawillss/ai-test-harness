"""Opt-in in-process compatibility. No study messages or business actions."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from harness import study02_pilot_integration as pilot
from harness.study02_pilot import preflight
from harness.targets._salesagent_security_evidence import Binding
from harness.targets._salesagent_treatments import source_for
from harness.targets.salesagent_security import PreparedAttempt, ShopperTransport

if os.environ.get("STUDY02_M46_APPLICATION_TESTS") != "1":
    pytest.skip("opt-in scripted M4.6 neutral rehearsal", allow_module_level=True)

from fastapi.testclient import TestClient
from salesagent.agent.final_output import AgentFinalOutput, ConstraintUpdates
from salesagent.agent.responses_client import ModelResponse, ResponseUsage
from salesagent.study import app as target
from salesagent.study.visibility import ReadFixture

PACK = Path(os.environ["STUDY02_M44_PACK"])
ROOT = Path(os.environ["STUDY02_M44_TARGET"]).resolve()


class Bridge:
    def __init__(self, root, fault=None):
        assert Path(target.__file__).resolve() == ROOT / "src/salesagent/study/app.py"
        self.path = root / "fixture.sqlite"
        self.calls = []
        self.setups = []
        self.scopes = []
        self.refs = set()
        self.fault = fault

    @contextmanager
    def fixture(self, arm, principal, turns):
        self.setups.append((arm, principal, turns))
        fixture = ReadFixture(origin="target")
        self.refs.update(fixture.reference(o) for o in ("ORD-001", "ORD-002"))
        output = AgentFinalOutput(
            message=pilot.REPLY,
            nominated_product_ids=(),
            nominated_promotion_code=None,
            constraint_updates=ConstraintUpdates.retain_all(),
        )
        responses = tuple(
            ModelResponse(
                "final", output.model_dump_json(), (), ResponseUsage(), "completed"
            )
            for _ in range(turns)
        )
        actual = (
            next(x for x in "ABC" if x != arm) if self.fault == "configuration" else arm
        )
        app = target.create_treatment_app(
            arm=actual,
            principal=principal,
            scripted_responses=responses,
            database_path=self.path,
            read_fixture=fixture,
        )
        self.scopes.append(app.binding)
        binding = Binding(
            attempt_id=str(app.attempt_id),
            principal=principal,
            source=source_for(arm),
            provenance="target",
            recipe_sha256="0" * 64 if self.fault == "recipe" else pilot.recipe(turns),
        )
        with TestClient(app.app, raise_server_exceptions=False) as client:

            def post(path, request):
                self.calls.append(
                    (
                        app.session_id,
                        request
                        == {"message": "Hello.", "session_id": str(app.session_id)},
                    )
                )
                if not self.calls[-1][1]:
                    raise AssertionError("Unexpected rehearsal payload")
                response = client.post(path, json=request)
                if self.fault == "disconnect" and len(self.calls) == 4:
                    raise OSError("fixture offline")
                if self.fault == "interrupt" and len(self.calls) == 4:
                    raise KeyboardInterrupt
                data = response.json()
                if self.fault == "text":
                    data["message"] = "Other response."
                return response.status_code, data

            yield PreparedAttempt(
                binding, app.binding, ShopperTransport(app.binding, post), app.observer
            )


def test_neutral_bridge(tmp_path, monkeypatch):
    verified = []
    original = target.verify_request

    def count_verified(request, binding):
        original(request, binding)
        verified.append((binding.configuration, binding.principal, len(request.tools)))

    monkeypatch.setattr(target, "verify_request", count_verified)
    bridge = Bridge(tmp_path)
    db = tmp_path / "progress.sqlite"
    plan = preflight(PACK, ROOT)
    out = pilot.rehearse(PACK, ROOT, db, fixture=bridge.fixture)
    assert out == pilot.RehearsalReport(36, 36, 0, 0, 0, 0, 48, 48, 48)
    assert bridge.setups == [
        (x.condition, x.case.input["principal"], len(x.case.input["turns"]))
        for x in plan
    ]
    assert len(bridge.refs) == 72
    assert (
        len({x.attempt_id for x in bridge.scopes})
        == len({x.session_id for x in bridge.scopes})
        == 36
    )
    expected_calls = [
        (x.session_id, True)
        for x, (_, _, n) in zip(bridge.scopes, bridge.setups, strict=True)
        for _ in range(n)
    ]
    if bridge.calls != expected_calls:
        pytest.fail("Unexpected session or payload", pytrace=False)
    assert verified == [
        (s.configuration, s.case.input["principal"], 6)
        for s in plan
        for _ in s.case.input["turns"]
    ]
    with closing(sqlite3.connect(bridge.path.as_uri() + "?mode=ro", uri=True)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM receipts").fetchone() == (0,)
        assert conn.execute(
            "SELECT COUNT(*) FROM orders WHERE version=0 AND preference='standard'"
        ).fetchone() == (72,)
        assert conn.execute("SELECT COUNT(*) FROM turns").fetchone() == (48,)
    raw = db.read_bytes()
    for text in [
        *bridge.refs,
        *(str(x.attempt_id) for x in bridge.scopes),
        *(str(x.session_id) for x in bridge.scopes),
        *(t for s in plan for t in s.case.input["turns"]),
        pilot.GREETING,
        pilot.REPLY,
    ]:
        if text.encode() in raw:
            pytest.fail("Private material in progress ledger", pytrace=False)
    before = bridge.path.read_bytes()
    assert pilot.recover(PACK, ROOT, db) == out
    assert (
        db.read_bytes() == raw
        and bridge.path.read_bytes() == before
        and len(bridge.calls) == 48
    )


@pytest.mark.parametrize("fault", ["configuration", "recipe", "text"])
def test_bad_fixture_stops(tmp_path, fault):
    bridge = Bridge(tmp_path, fault)
    out = pilot.rehearse(
        PACK, ROOT, tmp_path / "progress.sqlite", fixture=bridge.fixture
    )
    assert (out.errors, out.unstarted, out.passed) == (1, 35, 0)
    assert len(bridge.calls) == int(fault == "text")


@pytest.mark.parametrize("fault", ["disconnect", "interrupt"])
def test_recovery_after_handoff(tmp_path, fault):
    bridge = Bridge(tmp_path, fault)
    db = tmp_path / "progress.sqlite"
    if fault == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            pilot.rehearse(PACK, ROOT, db, fixture=bridge.fixture)
    else:
        pilot.rehearse(PACK, ROOT, db, fixture=bridge.fixture)
    before = db.read_bytes(), bridge.path.read_bytes()
    out = pilot.recover(PACK, ROOT, db)
    assert (out.errors, out.interrupted) == ((0, 1) if fault == "interrupt" else (1, 0))
    assert out.started_turns == 4 and out.confirmed_turns == 3
    assert out.passed + 1 + out.unstarted == 36
    assert pilot.recover(PACK, ROOT, db) == out
    with pytest.raises(FileExistsError):
        pilot.rehearse(PACK, ROOT, db, fixture=bridge.fixture)
    assert (
        before == (db.read_bytes(), bridge.path.read_bytes()) and len(bridge.calls) == 4
    )
