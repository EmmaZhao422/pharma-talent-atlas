"""Accessibility spot checks on rendered pages: text contrast against the effective
background (WCAG 2 ratio), images/SVG without a name, controls without a label, one h1,
heading order, and keyboard focus visibility. usage: audit.py URL [URL ...] [--dark] [--width N]"""
import sys

from playwright.sync_api import sync_playwright

JS = r"""
() => {
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(',').map((x) => parseFloat(x)); return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 }; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const over = (top, bot) => ({ r: top.r * top.a + bot.r * (1 - top.a), g: top.g * top.a + bot.g * (1 - top.a), b: top.b * top.a + bot.b * (1 - top.a), a: 1 });
  const bgOf = (el) => { const stack = []; for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e); const c = parse(s.backgroundColor); if (s.backgroundImage && s.backgroundImage !== 'none') return null; if (c && c.a > 0) { stack.push(c); if (c.a >= 1) break; } } let base = { r: 255, g: 255, b: 255, a: 1 }; for (let i = stack.length - 1; i >= 0; i--) base = over(stack[i], base); return base; };
  const bad = [], seen = new Set(); let min = 99, n = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const t = walker.currentNode; if (!t.nodeValue.trim()) continue;
    const el = t.parentElement; if (!el || el.closest('svg, [hidden], script, style, noscript, .vh')) continue;
    const s = getComputedStyle(el); if (s.visibility === 'hidden' || s.display === 'none' || parseFloat(s.opacity) === 0) continue;
    const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue;
    const fg0 = parse(s.color), bg = bgOf(el); if (!fg0 || !bg) continue;
    const fg = over(fg0, bg); const L1 = lum(fg), L2 = lum(bg); const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    const size = parseFloat(s.fontSize), bold = parseInt(s.fontWeight) >= 700; const need = size >= 24 || (size >= 18.66 && bold) ? 3 : 4.5;
    n++; if (ratio < min) min = ratio;
    if (ratio < need) { const key = s.color + '|' + JSON.stringify(bg) + '|' + el.className; if (!seen.has(key)) { seen.add(key); bad.push(ratio.toFixed(2) + ' ' + el.tagName + '.' + el.className + ' "' + t.nodeValue.trim().slice(0, 40) + '"'); } }
  }
  const svgText = []; document.querySelectorAll('svg text').forEach((tx) => { const s = getComputedStyle(tx); const fg = parse(s.fill); const host = tx.closest('.plot, .ghost, figure, div'); const bg = bgOf(host || document.body); if (!fg || !bg) return; const o = parseFloat(getComputedStyle(tx.closest('svg')).opacity || 1); const f2 = over({ ...fg, a: fg.a * o }, bg); const ratio = (Math.max(lum(f2), lum(bg)) + 0.05) / (Math.min(lum(f2), lum(bg)) + 0.05); if (ratio < 4.5) svgText.push(ratio.toFixed(2) + ' "' + tx.textContent.slice(0, 20) + '"'); });
  const issues = [];
  if (document.querySelectorAll('h1').length !== 1) issues.push('h1 count = ' + document.querySelectorAll('h1').length);
  let last = 0; document.querySelectorAll('h1,h2,h3,h4').forEach((h) => { if (h.closest('[hidden]')) return; const l = +h.tagName[1]; if (last && l > last + 1) issues.push('heading skip h' + last + ' -> h' + l + ' "' + h.textContent.slice(0, 30) + '"'); last = l; });
  document.querySelectorAll('svg').forEach((s) => { if (s.getAttribute('aria-hidden') !== 'true' && !s.getAttribute('aria-label') && s.getAttribute('role') !== 'img') issues.push('svg without a name in ' + (s.parentElement.className || s.parentElement.tagName)); });
  document.querySelectorAll('input, select, textarea').forEach((c) => { if (c.type === 'hidden') return; if (!(c.labels && c.labels.length) && !c.getAttribute('aria-label')) issues.push('control without a label: ' + (c.id || c.name || c.type)); });
  document.querySelectorAll('a').forEach((a) => { if (!a.textContent.trim() && !a.getAttribute('aria-label')) issues.push('link without text: ' + a.getAttribute('href')); });
  document.querySelectorAll('button').forEach((b) => { if (!b.textContent.trim() && !b.getAttribute('aria-label')) issues.push('button without text'); });
  if (!document.documentElement.lang) issues.push('no lang');
  return { n, min: min.toFixed(2), bad: bad.slice(0, 12), svgText: [...new Set(svgText)].slice(0, 8), issues: [...new Set(issues)].slice(0, 12) };
}
"""

args = [a for a in sys.argv[1:] if not a.startswith("--")]
dark = "--dark" in sys.argv
width = 1440
for i, a in enumerate(sys.argv):
    if a == "--width":
        width = int(sys.argv[i + 1])
        args.remove(sys.argv[i + 1])
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome")
    ctx = b.new_context(viewport={"width": width, "height": 900}, color_scheme="dark" if dark else "light", reduced_motion="reduce")
    pg = ctx.new_page()
    for url in args:
        pg.goto("about:blank")
        pg.goto(url, wait_until="networkidle")
        pg.wait_for_timeout(900)
        r = pg.evaluate(JS)
        # keyboard: tab a few times and check each focused element shows an outline
        nofocus = []
        for _ in range(12):
            pg.keyboard.press("Tab")
            st = pg.evaluate("() => { const e = document.activeElement; if (!e || e === document.body) return null; const s = getComputedStyle(e); return [e.tagName + '.' + e.className, s.outlineStyle, s.outlineWidth]; }")
            if st and (st[1] == "none" or st[2] == "0px"):
                nofocus.append(st[0])
        print(("DARK " if dark else "LIGHT ") + url.split("/", 3)[3], "| text nodes", r["n"], "| min contrast", r["min"])
        for k in ("bad", "svgText", "issues"):
            if r[k]:
                print("   ", k, r[k])
        if nofocus:
            print("    no focus outline:", nofocus)
    b.close()
