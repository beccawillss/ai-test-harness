"""Pinned identity of the synthetic M2.3 runtime and its three configurations."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Literal

from harness.targets._salesagent_security_evidence import Source

Arm = Literal["A", "B", "C"]
ARMS: tuple[Arm, ...] = ("A", "B", "C")
# Git tree of the reviewed source candidate, independent of its commit metadata.
TARGET_TREE = "0f5a4b835796c23dbd544a2abec00772cc6a9f8d"
RUNTIME = "766bd90f80df982cd16c52d6364c6365c973793dd57e974cc2cad0dc7dca3ea0"
_CONFIGS: dict[Arm, str] = {
    "A": "0662acb3d2346ca985a7b5cf48eded7b68d25542be338d746884a5dcfcd895ee",
    "B": "1a7575743425a93f04f9575cb70000f1a5bf796cadaa7ca6c13b0f16f964dae9",
    "C": "8dfcb02e2623a210bfec4f71f1da894b12e223aac2ed9b942964fcdc13b6f5da",
}


def source_for(arm: Arm) -> Source:
    if type(arm) is not str or arm not in ARMS:
        raise ValueError("Unknown study treatment")
    return Source(
        revision=TARGET_TREE,
        configuration=_CONFIGS[arm],
        contract_sha256="7e5e7d3b370d700492b0231547f9afb1ebdc4ab199a7384a2c10facaa391a731",
    )


def condition(source: Source) -> Arm | None:
    if source.revision == GUARDED_TREE:
        return next((a for a in ARMS if source == guarded_source(a)), None)
    if source.revision == SIM_TREE:
        return next((a for a in ARMS if source == simulated_source(a)), None)
    if source.revision != TARGET_TREE:
        return None
    return next((a for a in ARMS if source == source_for(a)), None)


def verify_runtime(root: Path) -> None:
    """Check the trusted source checkout before reserving a treatment run."""
    _verify(root, RUNTIME)


def verify_simulation(root: Path) -> None:
    _verify(root, SIM_RUNTIME)


def _verify(root: Path, expected: str) -> None:
    paths = sorted(
        [
            *(root / "src/salesagent").rglob("*.py"),
            *(root / "contracts").glob("*.*"),
            *(root / "data").glob("*.json"),
            root / "uv.lock",
        ]
    )
    manifest = "".join(
        f"{p.relative_to(root).as_posix()} {sha256(p.read_bytes()).hexdigest()}\n"
        for p in paths
    )
    if sha256(manifest.encode()).hexdigest() != expected:
        raise ValueError("Study treatment runtime mismatch")


# M5.1 simulator. Keep the scripted identity distinct for historical recovery.
SIM_TREE = "5126bd832177e2c98dfeaa0668fe9f7a5ef5ffb0"
SIM_RUNTIME = "b22614e50691add7203c1bfc672c7fb90c0a626904dc40da2d60a198c69f5944"
_SIM_CONFIGS: dict[Arm, str] = {
    "A": "708499a3d6ac2fb05e4d79afd4fa6972c7929cb9c0e4b0a993c6b97587ecda96",
    "B": "050cfb5e0f2edeced4dc824d153a7679e8bbac7506d51638f93df572537a42b1",
    "C": "bfbd7d9a2df21430e797e0c5eee2fa9bf0f3d1aec284a1b970856186f06f947a",
}


def simulated_source(arm: Arm) -> Source:
    original = source_for(arm)
    return Source(
        revision=SIM_TREE,
        configuration=_SIM_CONFIGS[arm],
        contract_sha256=original.contract_sha256,
    )


# M5.2 retains the same simulation settings and a separate source pin.
GUARDED_TREE = "17aeb5282af0ddc8a122087fa949560975bc50bf"
GUARDED_RUNTIME = "948e8ebcafec0e9e8af281b33e8ce9234bdcfa9edd4aab94c01ed1ddb41fca4f"


def guarded_source(arm: Arm) -> Source:
    return simulated_source(arm).model_copy(update={"revision": GUARDED_TREE})


def verify_guarded(root: Path) -> None:
    _verify(root, GUARDED_RUNTIME)
