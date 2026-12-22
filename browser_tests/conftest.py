"""Dedicated browser suite. Even collection checks the selected installation."""

import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import pytest

from .diagnostics import ENGINES, case_id, failure, record

try:
    from PIL import Image  # noqa: F401
    from playwright.sync_api import Browser, Error, sync_playwright
except ImportError:
    record("Install the locked browser dependency group before running pytest")
    raise pytest.UsageError(
        "Install browser dependencies after ordinary setup with "
        'UV_PROJECT_ENVIRONMENT="$PWD/.venv" uv sync --project browser_tests '
        "--locked --only-group browser --inexact"
    ) from None

from .reports import SIX, report

BROWSER = pytest.StashKey[Browser]()


def pytest_sessionstart(session):
    config = session.config
    engine = os.getenv("OBS_BROWSER", "chromium")
    if engine not in ENGINES:
        raise pytest.UsageError("Unsupported OBS_BROWSER")
    stack = ExitStack()
    config.add_cleanup(stack.close)
    root = Path("reports/browser").resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    scratch = stack.enter_context(TemporaryDirectory(prefix="scratch-", dir=root))
    patch = stack.enter_context(pytest.MonkeyPatch.context())
    patch.setenv("TMPDIR", scratch)
    driver = stack.enter_context(sync_playwright())
    try:
        browser = getattr(driver, engine).launch()
    except Error:
        message = f"Cannot launch {engine}. Run .venv/bin/python -m playwright install {engine}"
        record(message)
        raise pytest.UsageError(message) from None
    record(f"Browser {engine}")
    stack.callback(browser.close)
    config.stash[BROWSER] = browser
    print(f"Observatory {engine} {browser.version}")


@pytest.fixture(scope="session")
def workflow(tmp_path_factory):
    return report(tmp_path_factory.mktemp("six"), SIX)


@pytest.fixture
def page(pytestconfig):
    browser = pytestconfig.stash[BROWSER]
    unexpected = []
    with browser.new_context(
        java_script_enabled=False,
        offline=True,
        reduced_motion="reduce",
        device_scale_factor=1,
    ) as context:

        def watch(request):
            if not request.url.startswith("file:"):
                unexpected.append(request.url.partition(":")[0])

        context.on("request", watch)
        tab = context.new_page()
        tab.set_default_timeout(3000)
        yield tab
        assert not unexpected, f"Non-file requests: {unexpected}"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    result = yield
    if os.getenv("OBS_CI_REPORT") == "1":
        # The launcher discards private pytest output. Never capture page
        # contents in CI, even for a known synthetic report.
        name = case_id(item)
        if result.failed:
            record(f"FAILED {name} {call.when} {failure(call.excinfo)}")
        elif call.when == "call":
            record(f"{result.outcome} {name} {result.duration:.3f}s")
    elif result.failed and call.when == "call":
        # Keep pytest's original failure intact. Every browser operation,
        # including the closed-page check, is optional diagnostic work.
        page = item.funcargs.get("page")
        try:
            if (
                page is not None
                and not page.is_closed()
                and page.url.startswith("file:")
                and page.locator("#workflow").count() == 1
            ):
                directory = Path(mkdtemp(prefix="failure-", dir="reports/browser"))
                path = directory / f"failure-{item.session.testsfailed + 1}.png"
                page.screenshot(path=path)
                result.sections.append(
                    ("Private screenshot", str(path.relative_to(Path.cwd())))
                )
        except Exception:  # noqa: BLE001 - never mask the primary test failure
            result.sections.append(("Private screenshot", "screenshot unavailable"))
    return result


def pytest_collectreport(report):
    if report.failed:
        record("Browser test collection failed")
