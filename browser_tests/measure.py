"""Read layout in Playwright's automation context, with page scripts disabled."""

from pathlib import Path

from playwright.sync_api import Page

from .reports import PRIVATE


def luminance(rgb):
    def linear(channel):
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = map(linear, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def open_report(
    page: Page, path: Path, width=1440, height=1024, size=100, theme="light"
):
    page.set_viewport_size({"width": width, "height": height})
    page.emulate_media(color_scheme=theme)
    page.goto(path.as_uri())
    if size != 100:
        page.evaluate(
            "size => document.documentElement.style.fontSize = size + '%'", size
        )
    assert (
        page.evaluate("getComputedStyle(document.documentElement).fontSize")
        == f"{16 * size // 100}px"
    )
    assert PRIVATE not in page.content()


# Use the padding box of each clipping ancestor. Offscreen document content
# can still be reached. For static text in a scrollport, check the reachable
# content extent, then carry only the exposed intersection up the tree.
CLIPPING = """(node, rect, focused) => {
    let {top, bottom, left, right} = rect;
    for (let p = node; p && p !== document.documentElement; p = p.parentElement) {
        const s = getComputedStyle(p);
        if (s.visibility !== 'visible' || Number(s.opacity) === 0) return 'hidden';
        if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
        const b = p.getBoundingClientRect();
        const x = b.left + p.clientLeft, y = b.top + p.clientTop;
        const limit = focused ? .51 : 1;
        const scroll = axis => !focused && ['auto', 'scroll'].includes(axis);
        if (s.overflowX !== 'visible') {
            if (left < x-limit || right > x+p.clientWidth+limit) return 'horizontal';
        }
        if (s.overflowY !== 'visible') {
            const start = scroll(s.overflowY) ? y-p.scrollTop : y;
            const height = scroll(s.overflowY) ? p.scrollHeight : p.clientHeight;
            if (top < start-limit || bottom > start+height+limit) return 'vertical';
            top = Math.max(top, y);
            bottom = Math.min(bottom, y+p.clientHeight);
            if (bottom <= top) break;
        }
    }
    return null;
}"""


def check_text(page: Page):
    # Compare actual line fragments, including both sides of <wbr>. Limit
    # comparisons to nearby lines and allow 1px for fractional glyph bounds.
    issues = page.evaluate(
        "() => {const clipped = "
        + CLIPPING
        + """;
        const problems = [], lines = [];
        const root = document.documentElement;
        if (root.scrollWidth > innerWidth) problems.push(['page width', root.scrollWidth, innerWidth]);
        const rail = document.querySelector('nav').getBoundingClientRect();
        const main = document.querySelector('main').getBoundingClientRect();
        if (rail.right > main.left || rail.left < 0)
            problems.push(['rail overlap', rail.toJSON(), main.toJSON()]);
        for (const track of document.querySelectorAll('.bar, .ring')) {
            const card = track.closest('.panel').getBoundingClientRect();
            const r = track.getBoundingClientRect();
            if (r.left < card.left-1 || r.right > card.right+1 || !r.width || !r.height)
                problems.push(['chart containment', r.toJSON(), card.toJSON()]);
        }
        for (const el of document.querySelectorAll(
            '#workflow, .series a, .run > summary, .finding > summary, .finding[open] .history li, .returns a, .ring span, .coverage dd'
        )) {
            if (el.closest('.returns') && getComputedStyle(el.parentElement).clipPath !== 'none') continue;
            const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
            for (let node; node = walker.nextNode();) {
                const label = node.data.trim();
                if (!label) continue;
                const range = new Range();
                range.selectNodeContents(node);
                const rects = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
                if (!rects.length) problems.push(['missing', label]);
                for (const r of rects) {
                    const box = el.getBoundingClientRect();
                    const reason = clipped(node.parentElement, r, false);
                    if (reason || r.left < box.left-1 || r.right > box.right+1 ||
                        r.top < box.top-1 || r.bottom > box.bottom+1)
                        problems.push(['clipped', label, reason, r.toJSON(), box.toJSON()]);
                    lines.push({label, r, list: el.closest(".series.list")});
                }
            }
        }
        lines.sort((a,b) => a.r.top-b.r.top);
        for (let i=0; i<lines.length; i++) {
            const {label,r} = lines[i];
            for (let j=i+1; j<lines.length && lines[j].r.top < r.bottom-1; j++) {
                if (lines[i].list !== lines[j].list) continue;
                const other = lines[j].r;
                if (other.left < r.right-1 && other.right > r.left+1)
                    problems.push(['overlap', label, lines[j].label, r.toJSON(), other.toJSON()]);
            }
        }
        return problems.slice(0,3);
    }"""
    )
    assert not issues, f"responsive text bounds: {issues}"
