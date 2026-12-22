"""Explicit qualification only. Each probe must pass, fail as intended, then pass."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from .measure import check_text, open_report
from .reports import SIX
from .test_charts import check_entries, check_paint, check_segments
from .test_keyboard import chart_traversal, finding_trip


def css(rule):
    return "<style>", "</style>", rule + "</style>"


@pytest.mark.parametrize(
    "edit,probe,message",
    [
        (
            css(".plot .bar::before {height:var(--missing)}"),
            lambda p: check_segments(p, SIX, 16, True),
            "solid segment size",
        ),
        (
            css(".bar::after {background:var(--peach)}"),
            lambda p: check_paint(p, SIX, 16, True),
            "hatched paint",
        ),
        (
            css(".plot a:focus-visible {outline-offset:-10px}"),
            chart_traversal,
            "chart focus crosses label",
        ),
        (
            css(".row-copy {max-height:1rem; overflow:hidden}"),
            check_text,
            "responsive text bounds: .*clipped",
        ),
        (
            (
                'id="run-5"',
                'href="#finding-CASE-05">Return to CASE-05',
                'href="#finding-CASE-02">Return to CASE-05',
            ),
            lambda p: finding_trip(p, 5, 5, 1),
            "wrong return destination",
        ),
        (
            css(".series a:focus-visible{outline-color:rgba(255,0,0,0)!important}"),
            chart_traversal,
            "focus opacity",
        ),
        (
            ("<ol>", "<span>Run 02</span>", "<span>Run 03</span>"),
            lambda p: check_entries(p, SIX),
            "visible run label",
        ),
        (
            css(".series li:nth-child(3) .bar::after{background:var(--bar)}"),
            lambda p: check_paint(p, SIX, 16, True),
            "hatched paint run 3",
        ),
        (
            css(
                "@container (min-width:34em){.plot ol{overflow:hidden;max-height:10rem}}"
            ),
            lambda p: check_text(p),
            "responsive text bounds: .*clipped",
        ),
        (
            css(".series a:focus-visible{outline-color:var(--surface)}"),
            chart_traversal,
            "focus contrast",
        ),
        (
            css(".series ol {opacity:0}"),
            chart_traversal,
            "focus opacity",
        ),
        (
            css(".series ol {overflow:clip}"),
            chart_traversal,
            "focus clipped",
        ),
        (
            css(
                ".series a:focus-visible{position:relative}.series a:focus-visible::after{content:'';position:absolute;inset:-8px;background:var(--surface)}"
            ),
            chart_traversal,
            "focus paint",
        ),
        (
            css(".series a > span:last-child{clip-path:inset(50%)}"),
            lambda p: check_paint(p, SIX, 16, True),
            "chart text paint: run 1 run label",
        ),
        (
            css(".series li:nth-child(5) .bar span{color:transparent}"),
            lambda p: check_paint(p, SIX, 16, True),
            "chart text paint: run 5 value",
        ),
    ],
    ids=[
        "height",
        "paint",
        "outline",
        "clipping",
        "destination",
        "transparent",
        "label",
        "third-bar",
        "ancestor",
        "contrast",
        "opacity",
        "clip-focus",
        "obscured",
        "hidden-labels",
        "transparent-value",
    ],
)
def test_control(page, workflow, tmp_path, edit, probe, message):
    def run(path):
        if probe is check_text:
            open_report(page, path, 320, 568, 200)
        else:
            open_report(page, path)
        probe(page)

    run(workflow)
    original = workflow.read_text(encoding="utf-8")
    anchor, old, new = edit
    # A shared finding has multiple returns. Change only the one on this run.
    start = original.index(old, original.index(anchor))
    assert new != old
    changed = original[:start] + new + original[start + len(old) :]
    mutant = tmp_path / "mutant.html"
    mutant.write_text(changed, encoding="utf-8")
    with pytest.raises(AssertionError, match=message) as caught:
        run(mutant)
    print(f"Detected {message}: {str(caught.value).splitlines()[0][:400]}")
    assert workflow.read_text(encoding="utf-8") == original
    run(workflow)


def test_diagnostics(tmp_path):
    # A private checkout name exercises traceback, temp, URL and screenshot
    # paths. Run the real CI command, including subprocess capture and exits.
    marker = "PRIVATE-test-location-9517"
    root = tmp_path / marker
    tests = root / "browser_tests"
    tests.mkdir(parents=True)
    for file in (
        "__init__.py",
        "conftest.py",
        "reports.py",
        "measure.py",
        "diagnostics.py",
    ):
        shutil.copyfile(Path(__file__).with_name(file), tests / file)
    shutil.copyfile("pyproject.toml", root / "pyproject.toml")
    probe = tests / "test_probe.py"
    clean = """import sys
import pytest
from .measure import open_report

@pytest.mark.parametrize("expected_count", [6], ids=["25.0%"])
def test_chart(page, workflow, expected_count, monkeypatch):
    open_report(page,workflow)
    print(workflow.as_uri())
    print(workflow,file=sys.stderr)
    actual = page.locator('.series a').count()
    assert actual == expected_count
"""
    capture_error = """
    def broken(**kwargs):
        raise RuntimeError(workflow.as_uri())
    monkeypatch.setattr(page, "screenshot", broken)
    assert actual == 8
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(Path("src").resolve()),
        "TMPDIR": str(root),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for i, (statement, expected) in enumerate(
        [
            ("", None),
            ("assert actual == 7, workflow.as_uri()", "AssertionError"),
            ("", None),
            ("page.locator(workflow.as_uri()).inner_text(timeout=50)", "Error"),
            ("", None),
            (f"assert False, {{'inner': [{{'value': '{marker}'}}]}}", "AssertionError"),
            (
                f"raise ValueError('{marker}') from RuntimeError(workflow.as_uri())",
                "ValueError",
            ),
            (
                """page.locator('#workflow').evaluate('(el, text) => el.textContent = text', str(workflow))
    assert page.locator('#workflow').inner_text() == 'Inventory review'""",
                "AssertionError",
            ),
            (capture_error, "AssertionError"),
        ]
    ):
        probe.write_text(clean + "    " + statement + "\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-m", "browser_tests.diagnostics"],
            cwd=root,
            env=env,
            check=False,
            capture_output=True,
        )
        bundle = root / "reports/browser/ci"
        log = (bundle / "pytest.log").read_bytes()
        assert result.stdout == log and not result.stderr
        assert result.returncode == int(expected is not None)
        assert b"test_chart[25.0%]" in log and b"Browser " in log
        if expected:
            assert f"FAILED test_chart[25.0%] call {expected}".encode() in log
        assert {p.name for p in bundle.iterdir()} == {"pytest.log"}
        for private in (
            marker,
            "file:",
            str(tmp_path),
            str(Path.cwd()),
            str(Path.home()),
        ):
            assert private.encode() not in log
        print(log.decode())
        bundle.rename(bundle.with_name(f"probe-{i}"))

    # The final failure also exercises the private local capture path.
    local = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "browser_tests"],
        cwd=root,
        env=env,
        check=False,
        capture_output=True,
    )
    assert local.returncode == 1
    assert b"assert 6 == 8" in local.stdout
    assert b"screenshot unavailable" in local.stdout
    assert b"INTERNALERROR" not in local.stdout + local.stderr

    # A working capture is available only in the private local directory.
    probe.write_text(clean + "    assert actual == 7\n", encoding="utf-8")
    local = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "browser_tests"],
        cwd=root,
        env=env,
        check=False,
        capture_output=True,
    )
    assert local.returncode == 1
    (png,) = root.glob("reports/browser/failure-*/failure-1.png")
    assert str(png.relative_to(root)).encode() in local.stdout
    with Image.open(png) as image:
        assert not image.text
        image.load()
    assert not (root / "reports/browser/ci").exists()
