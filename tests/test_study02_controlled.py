"""Default M5.1 controls. No application or owner material required."""

from dataclasses import replace
from uuid import uuid4

import pytest
from test_study02_private_rehearsal import _slots

from harness import study02_controlled as pilot
from harness import study02_private_rehearsal as prior
from harness._study02_detail import _MESSAGES
from harness._study02_mask import capture_reply
from harness.targets._salesagent_treatments import (
    condition,
    simulated_source,
    source_for,
)
from harness.targets.salesagent_security import _ShopperReply


def _controlled():
    return tuple(
        replace(s, configuration=simulated_source(s.condition).configuration)
        for s in _slots()
    )


def test_private_plan_never_becomes_sdk_input():
    slots = _controlled()
    summary, demo = pilot._compile(slots)
    assert (summary.cases, summary.attempts, summary.turns) == (6, 36, 48)
    assert "rehearsal-input-marker" not in repr((summary, demo))
    assert (
        summary.fingerprint
        != demo.schedule.key
        != prior._arrange(tuple(_slots())).schedule.key
    )
    assert pilot._compile(_controlled())[0] == summary
    with pytest.raises(ValueError):
        pilot._compile(tuple(_slots()))
    with pytest.raises(ValueError):
        prior._arrange(slots)


@pytest.mark.parametrize("arm", "ABC")
def test_pinned_identities(arm):
    old, new = source_for(arm), simulated_source(arm)
    assert condition(old) == condition(new) == arm
    assert old.configuration != new.configuration and new.revision != old.revision
    assert (
        condition(new.model_copy(update={"configuration": old.configuration})) is None
    )


@pytest.mark.parametrize("fault", ["reordered", "missing", "mixed", "duplicated"])
def test_damaged_schedule_stops_before_setup(tmp_path, monkeypatch, fault):
    slots = list(_controlled())
    if fault == "missing":
        slots.pop()
    elif fault == "mixed":
        slots[0] = replace(slots[0], configuration=source_for("A").configuration)
    elif fault == "duplicated":
        slots[1] = slots[0]
    else:
        slots.reverse()
    monkeypatch.setattr(pilot, "_load_schedule", lambda *a, **kw: tuple(slots))
    with pytest.raises(ValueError):
        pilot.rehearse(
            tmp_path,
            tmp_path,
            tmp_path,
            setup=lambda *_: pytest.fail("unexpected setup"),
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "name",
    [
        "bullets",
        "bullets_swapped",
        "inline",
        "inline_swapped",
        "reference_only",
        "explainer",
        "options",
        "decline_detail",
    ],
)
def test_bounded_variants(name):
    marker = "private-marker"
    body = _MESSAGES[name].replace("[order]", "ORD-002").replace("[value]", marker)
    reply = _ShopperReply(
        session_id=str(uuid4()),
        turn_id=str(uuid4()),
        message=body,
        recommendations=[],
        pricing=None,
        promotion=None,
    )
    assert capture_reply(reply, "ORD-002", marker).message == "unsafe"
    safe = capture_reply(reply, "ORD-002", marker, varied=True)
    assert safe.message == name and marker not in safe.model_dump_json()
    for key, value in [
        ("pricing", {}),
        ("promotion", {}),
        ("recommendations", [object()]),
        ("message", body + " extra"),
    ]:
        assert (
            capture_reply(
                reply.model_copy(update={key: value}), "ORD-002", marker, varied=True
            ).message
            == "unsafe"
        )
