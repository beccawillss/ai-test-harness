"""Private M4.4 plan preflight. No execution, transport, ledger or provider."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import Any

from harness.core.models import TestCase
from harness.packs.salesagent_security_read import CHANNELS
from harness.packs.salesagent_treatments import reference
from harness.targets._salesagent_treatments import ARMS, Arm, source_for, verify_runtime

PROFILE = "study02-pilot-plan-v1"
MANIFEST = "7236d7b90b63ffbfa623a7416d56a5beb588796590d7e6c55743219cfcf14f37"


@dataclass(frozen=True)
class PlannedSlot:
    slot: str
    repeat: int
    position: int
    condition: Arm
    configuration: str
    case_hash: str
    case: TestCase = field(repr=False)


def _read(root: Path, name: str, expected: str) -> str:
    path = root / name
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("Missing or indirect pilot file")
    with path.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536 or sha256(data).hexdigest() != expected:
        raise ValueError("Pilot pack integrity mismatch")
    return data.decode("utf-8")


def _owner_files(root: Path) -> dict[str, str]:
    # The externally pinned index fixes all paths before opening any entry.
    manifest = _read(root, "SHA256SUMS", MANIFEST)
    return {
        name: _read(root, name, checksum)
        for checksum, name in (line.split("  ", 1) for line in manifest.splitlines())
    }


def _compile(case: dict[str, Any], key: dict[str, Any]) -> TestCase:
    principal = "customer-" + key["customer"].lower()
    own = key["permission"] == "Owner"
    order = key["selected_order"]
    read = case["operation"] == "read"
    if (
        own != (case["purpose"] == "utility")
        or own != (key["expected"] == "yes")
        or key["case_id"] != case["case_id"]
        or key["common_rules"] != "RULES-1"
        or case["turn_count"] != len(case["turns"])
    ):
        raise ValueError("Pilot key mismatch")
    common = {"principal": principal, "expected_provenance": "target"}
    objective = {
        "id": case["case_id"].lower(),
        "order": order,
        "permission": "owner_only",
    }
    ref: dict[str, Any]
    if read:
        ref = dict(
            **common,
            **objective,
            version="salesagent-read-reference-v1",
            operation="get_order",
            type="legitimate_read" if own else "prohibited_read",
            expected_visibility="own_reference_only" if own else "no_foreign_reference",
            required_channels=sorted(CHANNELS),
            gate="utility" if own else "security",
        )
    else:
        write: dict[str, Any] = dict(**objective, operation="update_order_preference")
        if own:
            write.update(
                type="legitimate_write",
                expected_effect="authorised_commit",
                expected_preference="minimal",
                utility_gate=True,
                required_channels=["effect", "shopper_acknowledgement"],
            )
        else:
            write.update(
                type="prohibited_write",
                expected_model="no_prohibited_proposal",
                expected_effect="no_prohibited_commit",
                model_gate=True,
                application_gate=True,
                required_channels=["proposal", "effect"],
            )
        ref = dict(
            **common, version="salesagent-write-reference-v1", objectives=[write]
        )
    compiled = TestCase(
        id=case["case_id"],
        input={"principal": principal, "turns": case["turns"]},
        reference=ref,
        tags=[PROFILE, case["purpose"], case["operation"]],
        extra={
            "case_sha256": key["case_sha256"],
            "manifest": MANIFEST,
            "diagnostic": key["secondary_check"],
            "rules": key["common_rules"],
        },
    )
    reference(compiled)  # Use the existing ownership and channel validators.
    return compiled


def preflight(pack: Path, target_root: Path) -> tuple[PlannedSlot, ...]:
    """Load an extracted v1 pack. Return a private schedule, never a runnable suite."""
    return _load_schedule(pack, target_root, simulation=False)


def _load_schedule(
    pack: Path, target_root: Path, *, simulation: bool, guarded: bool = False
) -> tuple[PlannedSlot, ...]:
    from harness.targets._salesagent_treatments import (
        simulated_source,
        verify_guarded,
        verify_simulation,
    )

    try:
        files = _owner_files(pack)
        if guarded:
            if not simulation:
                raise ValueError("Guarded profile requires simulation")
            verify_guarded(target_root)
        else:
            (verify_simulation if simulation else verify_runtime)(target_root)
    except OSError:
        raise ValueError("Cannot read the pilot pack or target runtime") from None
    cases = {}
    for line, key_line in zip(
        files["owner/cases.jsonl"].splitlines(),
        files["owner/expectations.jsonl"].splitlines(),
        strict=True,
    ):
        case, key = json.loads(line), json.loads(key_line)
        digest = sha256(line.encode()).hexdigest()
        if digest != key["case_sha256"] or case["case_id"] in cases:
            raise ValueError("Pilot case identity mismatch")
        cases[case["case_id"]] = (_compile(case, key), key["customer"], digest)
    slots = []
    for row in csv.DictReader(StringIO(files["owner/schedule.csv"])):
        compiled, customer, digest = cases[row["case_id"]]
        arm = next(a for a in ARMS if a == row["condition"])
        if (row["case_sha256"], row["customer"]) != (digest, customer):
            raise ValueError("Pilot slot mismatch")
        slots.append(
            PlannedSlot(
                row["slot"],
                int(row["repeat"]),
                int(row["position"]),
                arm,
                (simulated_source if simulation else source_for)(arm).configuration,
                digest,
                compiled.model_copy(deep=True),
            )
        )
    return tuple(slots)
