"""Share structured results only. Raw pytest and driver streams stay out of CI."""

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

OUTPUT = Path("reports/browser/ci")
LOG = OUTPUT / "pytest.log"


ENGINES = ("chromium", "firefox", "webkit")
TESTS = {
    "test_chart",
    "test_missing",
    "test_stress",
    "test_extremes",
    "test_chart_focus",
    "test_chart_destination",
    "test_rail",
    "test_skip",
    "test_largest_plot_focus",
    "test_shared_return",
    "test_return_and_back",
}
# Only public scenario dimensions can appear verbatim. An unfamiliar
# parameter (including arbitrary pytest IDs) gets an opaque stable ID.
DIMENSION = re.compile(
    r"[0-9]{1,4}(?:[.][0-9]%)?|light|dark|True|False|main|Overview|"
    r"timeline|Runs|findings|Findings|evidence|Evidence"
)


def record(message):
    if os.getenv("OBS_CI_REPORT") == "1":
        with LOG.open("a", encoding="utf-8") as stream:
            print(message, file=stream)


def case_id(item):
    name = getattr(item, "originalname", None)
    token = hashlib.sha256(item.nodeid.encode("utf-8")).hexdigest()[:12]
    if name not in TESTS:
        return f"case-{token}"
    if item.name == name:
        return name
    params = getattr(getattr(item, "callspec", None), "id", "")
    if len(params) <= 80 and all(DIMENSION.fullmatch(p) for p in params.split("-")):
        return f"{name}[{params}]"
    return f"{name}[case-{token}]"


def failure(excinfo):
    # Neither exception strings nor arbitrary class, function or file
    # names are safe to publish. Only emit known categories and source lines.
    if excinfo is None:
        return "test failure"
    category = type(excinfo.value).__name__
    if category not in {
        "AssertionError",
        "Error",
        "TimeoutError",
        "ValueError",
        "ExceptionGroup",
        "OSError",
        "RuntimeError",
    }:
        category = "unexpected error"
    locations = []
    for entry in excinfo.traceback:
        path = Path(str(entry.path))
        if path.parent.name == "browser_tests" and path.name in {
            "test_charts.py",
            "test_keyboard.py",
            "measure.py",
            "reports.py",
            "conftest.py",
        }:
            locations.append(f"{path.name}:{entry.lineno + 1}")
    return " ".join([category, *locations[-3:]])


def main():
    # Fail closed on stale output. No raw stdout/stderr, including import,
    # collection and process startup errors, crosses the child boundary.
    if OUTPUT.exists():
        print("Use a fresh checkout directory for CI diagnostics")
        return 4
    OUTPUT.mkdir(mode=0o700, parents=True)
    engine = os.getenv("OBS_BROWSER", "chromium")
    if engine not in ENGINES:
        engine = "unsupported"
    LOG.write_text(f"Observatory {engine}\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "browser_tests"],
        env={**os.environ, "OBS_CI_REPORT": "1"},
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    code = result.returncode
    status = {
        0: "passed",
        1: "test failure",
        2: "interrupted or collection failed",
        3: "pytest internal error",
        4: "setup or usage error",
        5: "no tests collected",
    }
    with LOG.open("a", encoding="utf-8") as stream:
        print(
            f"pytest exit {code} ({status.get(code, 'process failure')})", file=stream
        )
    print(LOG.read_text(encoding="utf-8"), end="")
    return code


if __name__ == "__main__":
    sys.exit(main())
