"""Capture the cover, the README screenshots and the demo GIF from the running stack.

Runs inside the `capture` container (headless Chromium) and may only reach the compose
services named in CAPTURE_ALLOWED_HOSTS:
    python capture.py cover /out   -> 00-cover.png (static HTML, fonts inlined, no network)
    python capture.py shots /out   -> 01..05 PNGs (1600 x 1000)
    python capture.py gif   /out   -> demo.gif (<= 20 s)
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Browser, BrowserContext, Page, Route, sync_playwright

ALLOWED = frozenset(os.environ.get("CAPTURE_ALLOWED_HOSTS", "").split(","))
APP, LEDGER = "http://app:8000", "http://accounting-mock:8000"
SIZE = {"width": 1600, "height": 1000}
FONTS = Path(os.environ.get("FONT_DIR", "/fonts"))
FFMPEG = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"


def _guard(route: Route) -> None:
    if (urlsplit(route.request.url).hostname or "") in ALLOWED:
        route.continue_()
    else:
        route.abort()


def _context(browser: Browser, **kwargs: object) -> BrowserContext:
    context = browser.new_context(**kwargs)  # type: ignore[arg-type]
    context.route("**/*", _guard)
    return context


def _font_css() -> str:
    faces = {
        "Fraunces": ("fraunces-latin-wght-normal.woff2", "100 900"),
        "Hanken": ("hanken-grotesk-latin-wght-normal.woff2", "100 900"),
        "Plex Mono": ("ibm-plex-mono-latin-600-normal.woff2", "600"),
        "Plex Mono ": ("ibm-plex-mono-latin-400-normal.woff2", "400"),
    }
    css = []
    for family, (name, weight) in faces.items():
        data = base64.b64encode((FONTS / name).read_bytes()).decode()
        css.append(
            f'@font-face {{ font-family: "{family.strip()}"; font-weight: {weight}; '
            f'src: url(data:font/woff2;base64,{data}) format("woff2"); }}'
        )
    return "<style>" + "\n".join(css) + "</style>"


def cover(out: Path) -> None:
    """Render capture/cover.html with the project's fonts inlined."""
    html = (Path(__file__).parent / "cover.html").read_text(encoding="utf-8")
    html = html.replace("</head>", _font_css() + "</head>", 1)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=SIZE)
        page.route("**/*", lambda route: route.abort())
        page.set_content(html)
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(300)
        page.screenshot(path=out / "00-cover.png")
        browser.close()


def _login(page: Page) -> None:
    page.goto(f"{APP}/login", wait_until="networkidle")
    page.fill("input[name=username]", os.environ.get("REVIEWER_USERNAME", "reviewer"))
    page.fill("input[name=password]", os.environ["REVIEWER_PASSWORD"])
    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle")


def _open(page: Page, filename: str, tab: str = "all") -> None:
    page.goto(f"{APP}/?tab={tab}", wait_until="networkidle")
    page.locator("a.doc-link", has_text=filename).first.click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)


def _focus(page: Page, field: str) -> None:
    """Hover a field so its source region lights up on the page."""
    page.locator(f"[data-field='{field}']:not(rect)").first.hover()
    page.wait_for_timeout(400)


def shots(out: Path) -> None:
    """Review (arithmetic error), review (scan), queue, duplicate, accounting ledger."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = _context(browser, viewport=SIZE).new_page()
        _login(page)
        _open(page, "inv-27.pdf")
        _focus(page, "items.0")
        page.screenshot(path=out / "01-review-line-error.png")
        _open(page, "inv-30-scan.png")
        _focus(page, "invoice_number")
        page.screenshot(path=out / "02-review-scanned.png")
        page.goto(f"{APP}/?tab=review", wait_until="networkidle")
        page.screenshot(path=out / "03-queue.png")
        _open(page, "inv-45-scan.pdf")
        page.screenshot(path=out / "04-duplicate.png")
        page.goto(f"{LEDGER}/", wait_until="networkidle")
        page.screenshot(path=out / "05-accounting-ledger.png")
        browser.close()


def look(out: Path) -> None:
    """Every screen at desktop and phone width (for design review, not for the README)."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name, viewport in (("desk", SIZE), ("phone", {"width": 390, "height": 844})):
            page = _context(browser, viewport=viewport).new_page()
            page.goto(f"{APP}/login", wait_until="networkidle")
            page.screenshot(path=out / f"look-{name}-login.png", full_page=True)
            _login(page)
            for tab in ("review", "done", "failed"):
                page.goto(f"{APP}/?tab={tab}", wait_until="networkidle")
                page.screenshot(path=out / f"look-{name}-queue-{tab}.png", full_page=True)
            for f in ("inv-27.pdf", "inv-39.pdf", "ctr-05-scan.pdf", "rcp-04-photo.jpg"):
                _open(page, f)
                page.screenshot(path=out / f"look-{name}-{f}.png", full_page=name == "phone")
            page.goto(f"{APP}/exports", wait_until="networkidle")
            page.screenshot(path=out / f"look-{name}-exports.png")
            page.goto(f"{APP}/documents/nope", wait_until="networkidle")
            page.screenshot(path=out / f"look-{name}-404.png")
        browser.close()


def gif(out: Path) -> None:
    """The wow moment first: a scanned invoice, the uncertain field lit up, fixed, booked."""
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch()
        setup = _context(browser, viewport={"width": 1280, "height": 800})
        page = setup.new_page()
        _login(page)  # before recording: the GIF opens on the review screen
        page.goto(f"{APP}/?tab=review", wait_until="networkidle")
        href = page.locator("a.doc-link", has_text="inv-29-scan.pdf").first.get_attribute("href")
        page.goto(f"{APP}{href}", wait_until="networkidle")  # renders and caches the page image
        state = setup.storage_state()
        setup.close()
        context = _context(
            browser,
            viewport={"width": 1280, "height": 800},
            record_video_dir=tmp,
            record_video_size={"width": 1280, "height": 800},
            storage_state=state,
        )
        page = context.new_page()
        page.goto(f"{APP}{href}", wait_until="networkidle")
        page.wait_for_timeout(1200)
        box = page.locator("input#v-invoice_number")
        box.click()
        page.wait_for_timeout(1500)
        box.press("End")
        page.wait_for_timeout(300)
        box.press("Enter")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        page.locator("button[name=action][value=approve]").hover()
        page.wait_for_timeout(600)
        number = page.locator("input#v-invoice_number").input_value()
        page.locator("button[name=action][value=approve]").click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1200)
        for _ in range(20):  # the worker books the bill within a few seconds
            page.goto(f"{LEDGER}/", wait_until="networkidle")
            if page.get_by_text(number).count():
                break
            page.wait_for_timeout(700)
        page.get_by_text(number).first.evaluate("e => e.closest('tr').classList.add('fresh')")
        page.wait_for_timeout(4000)
        video = page.video
        context.close()
        browser.close()
        if video is None:
            raise RuntimeError("video recording was not enabled")
        _to_gif(Path(video.path()), Path(tmp), out / "demo.gif")


def _to_gif(webm: Path, tmp: Path, target: Path) -> None:
    palette = tmp / "palette.png"
    scale = "fps=12,scale=1024:-1:flags=lanczos"
    base = [FFMPEG, "-y", "-loglevel", "error"]
    trim = ["-ss", "0.6", "-t", "19"]  # skip the first frames while the browser paints
    subprocess.run(
        [*base, *trim, "-i", str(webm), "-vf", f"{scale},palettegen", str(palette)], check=True
    )
    subprocess.run(
        [
            *base,
            *trim,
            "-i",
            str(webm),
            "-i",
            str(palette),
            "-lavfi",
            f"{scale}[x];[x][1:v]paletteuse=dither=sierra2_4a",
            str(target),
        ],
        check=True,
    )


if __name__ == "__main__":
    mode, target_dir = sys.argv[1], Path(sys.argv[2])
    {"cover": cover, "shots": shots, "gif": gif, "look": look}[mode](target_dir)
