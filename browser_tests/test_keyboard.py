"""Use the keyboard for every focus and scroll transition."""

import sys
from io import BytesIO
from math import ceil, floor
from time import monotonic

import pytest
from PIL import Image

from .measure import CLIPPING, check_text, luminance, open_report
from .reports import report


def tab(page, reverse=False):
    webkit = page.context.browser.browser_type.name == "webkit"
    option = "Alt+" if webkit and sys.platform == "darwin" else ""
    page.keyboard.press(option + ("Shift+" if reverse else "") + "Tab")


def check_stroke(page, info):
    # A viewport crop cannot scroll the focused element into view. Sample
    # all four straight edges away from corners, at CSS pixel scale.
    r, edge, width = info["rect"], info["edge"], info["width"]
    left, top = r["left"] - edge, r["top"] - edge
    right, bottom = r["right"] + edge, r["bottom"] + edge
    x, y = max(0, floor(left) - 3), max(0, floor(top) - 3)
    clip = {
        "x": x,
        "y": y,
        "width": ceil(right) + 3 - x,
        "height": ceil(bottom) + 3 - y,
    }
    image = Image.open(BytesIO(page.screenshot(clip=clip))).convert("RGB")
    # Native focus scrolling can continue between layout and capture.
    if (
        page.evaluate("""() => {
        const el = document.activeElement;
        return (el.matches('main') ? el.querySelector('h1') : el).getBoundingClientRect().top;
    }""")
        != r["top"]
    ):
        return False

    def distance(pixel):
        return max(abs(a - b) for a, b in zip(pixel, info["rgb"], strict=True))

    contrasts = 0
    samples = 20
    for side, outer, direction in [
        ("left", left, 1),
        ("right", right, -1),
        ("top", top, 1),
        ("bottom", bottom, -1),
    ]:
        vertical = side in ("left", "right")
        start, end = (top - y, bottom - y) if vertical else (left - x, right - x)
        boundary = outer - (x if vertical else y)
        center = floor(boundary + direction * width / 2)
        # Either side can face a glyph, rail icon or neighbouring bar.
        # Require a contrasting surface within two pixels of the stroke.
        adjacent = [
            floor(boundary + direction * delta)
            for delta in (-1, -2, width + 1, width + 2)
            if 0
            <= floor(boundary + direction * delta)
            < (image.width if vertical else image.height)
        ]
        painted = 0
        side_contrasts = 0
        for i in range(1, samples + 1):
            pos = floor(start + (end - start) * (i / (samples + 1)))

            # A fractional clip origin and a snapped viewport can place
            # the centre on the neighbouring device pixel in Firefox.
            stroke = min(
                (
                    image.getpixel((c, pos) if vertical else (pos, c))
                    for c in (center, center - 1, center + 1)
                    if 0 <= c < (image.width if vertical else image.height)
                ),
                key=distance,
            )
            # Allow small raster/color differences. Check contrast on what
            # was actually painted, including compositing and occlusion.
            painted += distance(stroke) <= 12
            for point in adjacent:
                surface = image.getpixel((point, pos) if vertical else (pos, point))
                a, b = sorted([luminance(stroke), luminance(surface)])
                if (b + 0.05) / (a + 0.05) >= 3:
                    side_contrasts += 1
                    break
        # A nearby glyph or a border can intersect isolated samples.
        assert painted >= samples - 2, (
            f"focus paint {side}: {painted}/{samples}, {info}"
        )
        contrasts += side_contrasts
        # The page and selected icon can both be pale. Check each rail edge
        # separately so the top and bottom cannot mask low-contrast sides.
        if info["rail"]:
            assert side_contrasts >= samples - 2, (
                f"rail focus contrast {side}: {side_contrasts}/{samples} at 3:1"
            )
    # At least two thirds of the sampled perimeter must stand out at
    # 3:1. An inset stroke may border the icon on one side and the page
    # on the other. Still require actual paint on every edge above.
    assert contrasts * 3 >= 2 * 4 * samples, (
        f"focus contrast: {contrasts}/{4 * samples} at 3:1"
    )
    return True


def focused(page, selector):
    # The title marks main focus. Firefox may finish native focus scrolling
    # after the key event. Wait for the whole stroke, not just intersection.
    deadline = monotonic() + 2
    while True:
        info = page.evaluate(
            "selector => { const clipped = "
            + CLIPPING
            + """;
            const active = document.activeElement;
            const el = active.matches('main') ? active.querySelector('h1') : active;
            const r = el.getBoundingClientRect(), s = getComputedStyle(el);
            const offset = parseFloat(s.outlineOffset);
            const width = parseFloat(s.outlineWidth);
            const edge = width + offset;
            const ctx = document.createElement('canvas').getContext('2d');
            ctx.fillStyle = s.outlineColor;
            ctx.fillRect(0,0,1,1);
            const [red,green,blue,alpha] = ctx.getImageData(0,0,1,1).data;
            let opacity = alpha/255;
            for (let p=el; p; p=p.parentElement) opacity *= Number(getComputedStyle(p).opacity);
            const clip = clipped(el.parentElement, {
                left:r.left-edge, right:r.right+edge, top:r.top-edge, bottom:r.bottom+edge
            }, true);
            const range = new Range();
            range.selectNodeContents(el);
            const textVisible = [...range.getClientRects()].every(t =>
                t.top >= -.51 && t.bottom <= innerHeight+.51 &&
                t.left >= -.51 && t.right <= innerWidth+.51);
            const label = el.querySelector('.bar span');
            let clearance = null;
            if (label) {
                const range = new Range();
                range.selectNodeContents(label);
                const t = range.getBoundingClientRect();
                clearance = Math.min(t.top-r.top, r.bottom-t.bottom,
                                     t.left-r.left, r.right-t.right) + offset;
            }
            return {active: active.id || active.hash || active.tagName,
                    matched: active.matches(selector), rail: active.matches('nav a'),
                    rect: r.toJSON(), clearance,
                    clip, width, edge, opacity, rgb:[red,green,blue],
                    outline: active.matches(':focus-visible') && width >= 2 &&
                             s.outlineStyle !== 'none',
                    visible: textVisible && Math.min(r.left, r.top, innerWidth-r.right,
                                      innerHeight-r.bottom) >= edge-.51};
        }""",
            selector,
        )
        if info["matched"] and info["visible"] and info["outline"]:
            assert info["opacity"] > 0, f"focus opacity: {info['opacity']}"
            assert not info["clip"], f"focus clipped: {info['clip']}"
            if info["clearance"] is not None:
                assert info["clearance"] > 0, f"chart focus crosses label: {info}"
            if check_stroke(page, info):
                return
        assert monotonic() < deadline, f"expected visible focus on {selector}: {info}"
        page.wait_for_timeout(30)


def seek(page, selector):
    # Scrollable nav can add a stop in Firefox. Only seek the start of
    # a sequence. Each subsequent step is checked individually.
    for _ in range(12):
        tab(page)
        if page.evaluate("s => document.activeElement.matches(s)", selector):
            focused(page, selector)
            return
    pytest.fail(f"Could not tab to {selector}")


def jump(page, target):
    page.keyboard.press("Enter")
    focused(page, target)
    assert page.url.partition("#")[2] == target[1:]


@pytest.mark.parametrize(
    "target,name",
    [
        ("main", "Overview"),
        ("timeline", "Runs"),
        ("findings", "Findings"),
        ("evidence", "Evidence"),
    ],
)
@pytest.mark.parametrize(
    "width,theme",
    [pytest.param(390, "dark", id=pytest.HIDDEN_PARAM), (320, "light"), (320, "dark")],
)
def test_rail(page, workflow, target, name, width, theme):
    open_report(page, workflow, width, 844, 200, theme)
    link = page.get_by_role("navigation").get_by_role("link", name=name, exact=True)
    assert link.is_visible()
    assert link.locator("svg").is_visible()
    assert link.bounding_box()["x"] < page.locator("main").bounding_box()["x"]
    seek(page, f'nav a[href="#{target}"]')
    jump(page, f"#{target}")


def test_skip(page, workflow):
    open_report(page, workflow, 390, 844, 200)
    assert page.locator(".skip").bounding_box()["y"] < 0
    tab(page)
    focused(page, ".skip")
    jump(page, "#main")


def chart_traversal(page, count=6):
    seek(page, ".result a")
    for i in range(1, count + 1):
        tab(page)
        focused(page, f'.series a[href="#run-{i}"]')
    for i in range(count - 1, 0, -1):
        tab(page, reverse=True)
        focused(page, f'.series a[href="#run-{i}"]')
    jump(page, "#run-1")


@pytest.mark.parametrize(
    "width,height,size,theme",
    [
        (1440, 1024, 100, "light"),
        (1440, 1024, 100, "dark"),
        (390, 844, 200, "dark"),
    ],
)
def test_chart_focus(page, workflow, width, height, size, theme):
    open_report(page, workflow, width, height, size, theme)
    chart_traversal(page)


@pytest.mark.parametrize("number", range(1, 7))
def test_chart_destination(page, workflow, number):
    open_report(page, workflow, 390, 844)
    seek(page, f'.series a[href="#run-{number}"]')
    jump(page, f"#run-{number}")


def test_largest_plot_focus(page, tmp_path):
    open_report(page, report(tmp_path, [(999, 999)] * 8), 1600, 1950, 200)
    chart_traversal(page, 8)


def toggle(page, target, opened):
    page.keyboard.press("Enter")
    assert page.locator(target).evaluate("s => s.parentElement.open") == opened
    focused(page, target)


def finding_trip(page, number, run, position):
    finding = f"#finding-CASE-0{number}"
    seek(page, 'nav a[href="#findings"]')
    jump(page, "#findings")
    for i in range(1, number + 1):
        tab(page)
        focused(page, f"#finding-CASE-0{i}")
    if number == 3:
        tab(page)
        focused(page, "#finding-CASE-04")
        tab(page, reverse=True)
        focused(page, finding)
    toggle(page, finding, True)
    check_text(page)
    tab(page)
    first_run = 1 if number == 3 else 4
    focused(page, f'.history a[href="#run-{first_run}"]')
    tab(page)
    focused(page, f'.history a[href="#run-{run}"]')
    jump(page, f"#run-{run}")
    toggle(page, f"#run-{run}", True)
    toggle(page, f"#run-{run}", False)
    for i in range(position):
        tab(page)
        expected = i + 1 if position == 3 else number
        assert page.locator(":focus").inner_text() == f"Return to CASE-0{expected}"
        focused(page, ".returns a")
    if position == 3:
        tab(page)
        focused(page, '.returns a[href="#finding-CASE-04"]')
        tab(page, reverse=True)
        focused(page, ".returns a")
    assert page.locator(":focus").inner_text() == f"Return to CASE-0{number}"
    page.keyboard.press("Enter")
    fragment = page.url.partition("#")[2]
    assert fragment == finding[1:], (
        f"wrong return destination: expected {finding}, got #{fragment}"
    )
    focused(page, finding)
    assert page.locator(".finding[open] > summary").get_attribute("id") == finding[1:]


@pytest.mark.parametrize("width,height,size", [(320, 568, 200), (1440, 1024, 100)])
def test_shared_return(page, workflow, width, height, size):
    open_report(page, workflow, width, height, size, "dark")
    finding_trip(page, 3, 3, 3)


@pytest.mark.parametrize(
    "width,height", [(320, 844), (368, 844), (369, 844), (390, 844), (320, 568)]
)
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_return_and_back(page, workflow, width, height, theme):
    open_report(page, workflow, width, height, 200, theme)
    finding_trip(page, 5, 5, 1)
    tab(page)
    tab(page)
    focused(page, '.history a[href="#run-5"]')
    jump(page, "#run-5")
    page.go_back(wait_until="commit")
    assert page.url.partition("#")[2] == "finding-CASE-05"
    # OBS-05. Record native restoration separately from the required explicit
    # return above. Only WebKit's verified tall phone journey gates on focus.
    if page.context.browser.browser_type.name == "webkit" and height == 844:
        focused(page, ".finding[open] > #finding-CASE-05")
    state = page.evaluate("""() => {
        const el = document.querySelector('#finding-CASE-05');
        const r = el.getBoundingClientRect();
        return {focused: el === document.activeElement, open: el.parentElement.open,
                top:r.top, bottom:r.bottom, visible:r.top>=0 && r.bottom<=innerHeight};
    }""")
    print("Native Back", width, height, theme, state)
