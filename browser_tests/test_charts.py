from datetime import UTC, datetime
from io import BytesIO
from math import cos, pi, sin

import pytest
from PIL import Image

from .measure import check_text, luminance, open_report
from .reports import LONG_NAME, SIX, report, run_label


def check_segments(page, counts, scale, vertical):
    # Pseudo-elements have no DOMRect. Read their used sizes and check
    # against the rendered track, independent of the declared CSS variables.
    bars = page.locator(".bar").evaluate_all("""bars => bars.map(el => {
        const r = el.getBoundingClientRect();
        const segment = part => {
            const s = getComputedStyle(el, part);
            return [parseFloat(s.width), parseFloat(s.height)];
        };
        return {x:r.x, top:r.top, bottom:r.bottom, width:r.width, height:r.height,
                solid:segment('::before'), hatch:segment('::after')};
    })""")
    assert len(bars) == len(counts)
    ticks = page.locator(".axis span").evaluate_all(
        "els => els.flatMap(el => [...el.getClientRects()].map(r => [el.textContent, r.top]))"
    )
    if vertical:
        assert [int(label.replace(",", "")) for label, _ in ticks] == list(
            range(scale, -1, -scale // 4)
        )
        assert ticks[0][1] < ticks[-1][1]
        for i, (_, y) in enumerate(ticks):
            assert y == pytest.approx(ticks[0][1] + i * bars[0]["height"] / 4, abs=1)
    else:
        assert not ticks
    for bar, (linked, total) in zip(bars, counts, strict=True):
        if vertical:
            assert bar["top"] == pytest.approx(ticks[0][1], abs=1)
            assert bar["bottom"] == pytest.approx(ticks[-1][1], abs=1)
        else:
            assert bar["x"] == pytest.approx(bars[0]["x"], abs=1)
            assert bar["width"] == pytest.approx(bars[0]["width"], abs=1)
        length = bar["height" if vertical else "width"]
        assert length > 0
        for key, amount in (("solid", linked), ("hatch", total - linked)):
            actual = bar[key][int(vertical)]
            # Fractional grid/flex tracks can snap to the adjacent CSS pixel.
            assert abs(actual - length * amount / scale) <= 1, (
                f"{key} segment size: {amount}/{scale}, {bar}"
            )


def capture_entry(link, number):
    # Compare the same link with and without text paint. Keep the layout,
    # bars and gridlines intact, including when the list must scroll.
    image = Image.open(BytesIO(link.screenshot())).convert("RGB")
    hidden = link.screenshot(
        style=".series a > span:last-child, .series .bar span { opacity: 0 !important }"
    )
    background = Image.open(BytesIO(hidden)).convert("RGB")
    assert image.size == background.size
    track, labels = link.evaluate("""a => {
        const origin = a.getBoundingClientRect();
        const box = r => [r.left-origin.left, r.top-origin.top,
                          r.right-origin.left, r.bottom-origin.top].map(Math.round);
        const track = a.querySelector('.bar');
        const labels = [a.lastElementChild, track.querySelector('span')].map(el => {
            const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
            const chars = [], range = new Range();
            for (let node; node = walker.nextNode();) {
                for (let i=0; i<node.length; i++) {
                    if (!node.data[i].trim()) continue;
                    range.setStart(node,i);
                    range.setEnd(node,i+1);
                    chars.push([node.data[i], box(range.getBoundingClientRect())]);
                }
            }
            return chars;
        });
        return [box(track.getBoundingClientRect()), labels];
    }""")
    for kind, chars in zip(("run label", "value"), labels, strict=True):
        assert chars, f"chart text paint: missing {kind} for run {number}"
        for index, (char, (left, top, right, bottom)) in enumerate(chars, 1):
            # Allow antialiasing and different glyph shapes. Require ink
            # across part of each letter/digit's height, even at 200%.
            rows = 0
            for y in range(max(0, top), min(image.height, bottom)):
                for x in range(max(0, left), min(image.width, right)):
                    ink = image.getpixel((x, y))
                    surface = background.getpixel((x, y))
                    if ink == surface:
                        continue
                    low, high = sorted((luminance(ink), luminance(surface)))
                    if (high + 0.05) / (low + 0.05) >= 3:
                        rows += 1
                        break
            minimum = max(1, (bottom - top) // 4) if char.isalnum() else 1
            assert rows >= minimum, (
                f"chart text paint: run {number} {kind} character {index}, "
                f"{rows} contrasting rows, expected at least {minimum}"
            )
    return image.crop(track)


def check_paint(page, counts, scale, vertical):
    # Read the entire length along three central pixel lines. The horizontal
    # track is the bottom .6rem of the grid. CSS and screenshot pixels agree
    # at device scale 1. Skip two pixels around joins and rounded endpoints
    # for fractional locator crops, track snapping and antialiasing.
    rem = page.evaluate(
        "parseFloat(getComputedStyle(document.documentElement).fontSize)"
    )
    for index, (linked, total) in enumerate(counts):
        image = capture_entry(page.locator(".series a").nth(index), index + 1)
        w, h = image.size
        length = h if vertical else w
        middle = w // 2 if vertical else h - round(0.3 * rem)
        join, end = length * linked / scale, length * total / scale
        stripe = base = 0
        for pos in range(2, length - 2):
            if min(abs(pos - join), abs(pos - end)) < 2:
                continue
            where = (
                f"run {index + 1} pixel {pos}, solid to {join:.1f}, hatch to {end:.1f}"
            )
            for cross in range(middle - 1, middle + 2):
                rgb = image.getpixel((cross, h - 1 - pos) if vertical else (pos, cross))
                r, g, b = rgb
                solid = b > r > g and b - g > 45 and r - g >= 15
                hatch = r > g + 20 and g >= b and r >= 155
                if pos < join:
                    assert solid, f"solid paint {where}: {rgb}"
                elif pos < end:
                    assert hatch, f"hatched paint {where}: {rgb}"
                    stripe += g < 175
                    base += g > 195
                else:
                    assert not (solid or hatch), f"excess paint {where}: {rgb}"
        if linked < total:
            assert base and stripe, (
                f"hatched paint run {index + 1}: base={base}, stripe={stripe}"
            )


def check_entries(page, counts):
    links = page.locator(".series a")
    rows = page.locator(".run > summary")
    assert links.count() == rows.count() == len(counts)
    for i, count in enumerate(counts, 1):
        label = run_label(i)
        number = f"Run {i:02}"
        value, description = "Unknown", "Command count unknown"
        if count is not None:
            linked, total = count
            value = f"{linked:,}/{total:,}" if total else "0"
            description = (
                f"commands with a reference, {linked:,} of {total:,}"
                if total
                else "No commands"
            )
        link = links.nth(i - 1)
        visible = link.locator(":scope > span:last-child").inner_text()
        assert visible == number, f"visible run label: expected {number}, got {visible}"
        assert link.locator(".bar span").inner_text() == value
        name = f"{number}, {description}. {label}"
        assert link.and_(
            page.get_by_role("link", name=name, exact=True)
        ).is_visible(), (
            f"accessible name: expected {name}, got {link.get_attribute('aria-label')}"
        )
        target = f"run-{i}"
        assert link.get_attribute("href") == f"#{target}", (
            f"chart destination: expected #{target}, got {link.get_attribute('href')}"
        )
        row = rows.nth(i - 1)
        assert (
            page.locator(f"#{target}").count() == 1
            and row.get_attribute("id") == target
        )
        assert row.locator(".number").inner_text() == f"{i:02}"
        assert row.locator("strong").inner_text() == label
        start = row.locator("time").get_attribute("datetime")
        assert datetime.fromisoformat(start) == datetime(2026, 1, i, 12, tzinfo=UTC)


def check_ring(page):
    image = Image.open(BytesIO(page.locator(".ring").screenshot())).convert("RGB")
    w, h = image.size
    # One sample per degree through the annulus. Allow two edge samples
    # for integer pixel centres and antialiasing at the two boundaries.
    purple = peach = 0
    for degree in range(360):
        angle = degree * pi / 180
        r, g, b = image.getpixel(
            (int(w * (0.5 + 0.45 * sin(angle))), int(h * (0.5 - 0.45 * cos(angle))))
        )
        purple += b > r > g
        peach += r > g > b
    assert abs(purple - 360 * 65 / 77) <= 2 and abs(peach - 360 * 12 / 77) <= 2, (
        f"ring paint: expected 304 and 56 degrees, got {purple} and {peach}"
    )


@pytest.mark.parametrize(
    "width,size,theme,vertical",
    [
        (1440, 100, "light", True),
        (1440, 100, "dark", True),
        (768, 100, "light", True),
        (390, 100, "dark", False),
        (369, 200, "light", False),
        (320, 200, "dark", False),
    ],
)
def test_chart(page, workflow, width, size, theme, vertical):
    open_report(page, workflow, width, size=size, theme=theme)
    assert page.locator(".bar span").all_inner_texts() == [
        "10/16",
        "15/15",
        "11/15",
        "13/13",
        "9/11",
        "7/7",
    ]
    check_entries(page, SIX)
    assert page.locator(".coverage dd").all_inner_texts() == ["65 of 77", "65", "12"]
    assert page.locator(".ring").inner_text() == "84.4%"
    assert "Counts from 6 of 6 runs" in page.locator(".coverage").inner_text()
    assert page.get_by_role("region", name="Command references by run").is_visible()
    assert page.get_by_role("region", name="Reference coverage").is_visible()
    check_segments(page, SIX, 16, vertical)
    check_text(page)
    check_paint(page, SIX, 16, vertical)
    if size == 100:
        check_ring(page)


@pytest.mark.parametrize(
    "counts,labels,coverage,note",
    [
        ([None], ["Unknown"], "Unknown", "Counts unavailable."),
        ([(0, 0)], ["0"], "0 of 0", "No commands recorded."),
        ([None, (0, 0), (1, 4)], ["Unknown", "0", "1/4"], "1 of 4", "25.0%"),
    ],
)
def test_missing(page, tmp_path, counts, labels, coverage, note):
    open_report(page, report(tmp_path, counts))
    assert page.locator(".bar span").all_inner_texts() == labels
    check_entries(page, counts)
    check_text(page)
    check_paint(page, [count or (0, 0) for count in counts], 4, True)
    panel = page.locator(".coverage").inner_text()
    assert note in panel and page.locator(".coverage dd").first.inner_text() == coverage
    assert (
        f"Counts from {len(counts) - counts.count(None)} of {len(counts)} run" in panel
    )
    assert "Evidence inspection is unverified." in panel
    assert "Missing values are unknown." in page.locator(".evidence-panel").inner_text()
    if len(counts) == 1:
        assert "%" not in panel and not page.locator(".ring").count()


@pytest.mark.parametrize(
    "width,size,n,total,vertical",
    [
        (320, 200, 9, 16, False),
        (369, 100, 6, 1001, False),
        (1440, 100, 9, 16, False),
        (1440, 100, 6, 1001, False),
        (1440, 100, 8, 999, True),
    ],
)
def test_stress(page, tmp_path, width, size, n, total, vertical):
    counts = [(total, total)] * n
    open_report(page, report(tmp_path, counts, long=True), width, size=size)
    assert page.locator("#workflow").inner_text() == LONG_NAME
    assert "unknown_code" in page.locator(".finding strong").first.text_content()
    assert page.locator(".bar span").all_inner_texts() == [f"{total:,}/{total:,}"] * n
    check_entries(page, counts)
    scale = {16: 16, 999: 1000, 1001: 1004}[total]
    check_segments(page, counts, scale, vertical)
    check_text(page)
    check_paint(page, counts, scale, vertical)


@pytest.mark.parametrize("width,vertical", [(1440, True), (390, False)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_extremes(page, tmp_path, width, vertical, theme):
    counts = [(0, 0), (0, 4), (4, 4), (2, 4)]
    open_report(page, report(tmp_path, counts), width, theme=theme)
    check_entries(page, counts)
    check_segments(page, counts, 4, vertical)
    check_text(page)
    check_paint(page, counts, 4, vertical)
