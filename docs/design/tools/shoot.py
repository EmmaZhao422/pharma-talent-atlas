"""Screenshot helper for the design pass (Playwright, installed Chrome).

usage: shoot.py BASE_URL OUT_DIR PREFIX SPEC [SPEC ...] [--views desktop,tablet,mobile] [--themes light,dark]
SPEC is name=path[@scrollY][!js]  e.g.  home=index.html  stream=index.html#stream@1800
Viewport shots (not full page) so text stays legible; add @y for further segments,
or use name=path@full for a full-page capture. Prints console errors and horizontal
overflow for every page/viewport.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

VIEWS = {"desktop": (1440, 900), "tablet": (900, 1100), "mobile": (390, 844)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("specs", nargs="+")
    ap.add_argument("--views", default="desktop,tablet,mobile")
    ap.add_argument("--themes", default="light,dark")
    ap.add_argument("--wait", type=int, default=700)
    ap.add_argument("--reduced", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    problems = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for view in a.views.split(","):
            w, h = VIEWS[view]
            for theme in a.themes.split(","):
                ctx = browser.new_context(viewport={"width": w, "height": h}, color_scheme=theme,
                                          device_scale_factor=1,
                                          reduced_motion="reduce" if a.reduced else "no-preference")
                page = ctx.new_page()
                errors: list[str] = []
                page.on("console", lambda m, e=errors: e.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
                page.on("pageerror", lambda ex, e=errors: e.append(f"pageerror: {ex}"))
                page.on("requestfailed", lambda r, e=errors: e.append(f"requestfailed: {r.url}"))
                page.on("response", lambda r, e=errors: e.append(f"http {r.status}: {r.url}") if r.status >= 400 else None)
                external: list[str] = []
                page.on("request", lambda r, x=external: x.append(r.url) if not r.url.startswith(a.base.split("/", 3)[0] + "//" + a.base.split("/")[2]) and not r.url.startswith("data:") else None)
                for spec in a.specs:
                    name, rest = spec.split("=", 1)
                    js = None
                    if "!" in rest:
                        rest, js = rest.split("!", 1)
                    scroll = "0"
                    if "@" in rest:
                        rest, scroll = rest.rsplit("@", 1)
                    errors.clear()
                    page.goto("about:blank")
                    page.goto(a.base.rstrip("/") + "/" + rest, wait_until="networkidle")
                    page.wait_for_timeout(a.wait)
                    if js:
                        page.evaluate(js)
                        page.wait_for_timeout(350)
                    over = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth, document.documentElement.scrollHeight]")
                    suffix = f"{view}" + ("-dark" if theme == "dark" else "")
                    path = out / f"{a.prefix}-{name}-{suffix}.png"
                    if scroll == "full":
                        page.screenshot(path=str(path), full_page=True)
                    elif scroll == "keep":
                        page.screenshot(path=str(path))
                    else:
                        page.evaluate(f"window.scrollTo(0, {int(scroll)})")
                        page.wait_for_timeout(250)
                        page.screenshot(path=str(path))
                    flag = ""
                    if over[0] > over[1] + 1:
                        flag = f"  OVERFLOW scrollWidth={over[0]} > {over[1]}"
                        problems += 1
                    if errors:
                        problems += 1
                    print(f"{path.name}: height={over[2]}{flag}" + ("  ERRORS: " + " | ".join(errors[:6]) if errors else ""))
                if external:
                    problems += 1
                    print("  EXTERNAL REQUESTS:", sorted(set(external))[:8])
                ctx.close()
        browser.close()
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
