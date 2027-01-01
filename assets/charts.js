/* Dependency-free building blocks for the Atlas dashboard.
   - line / step charts with a crosshair tooltip listing every series
   - ranked horizontal bars (thin marks, value at the tip, tooltip for the note)
   - "ghost" frames and empty states that say what will appear and when
   - a sortable, searchable, paged data table with a sticky header
   - a "view as table" twin on every chart (values are never tooltip-only)
   All text is inserted with textContent (data is untrusted). Design notes:
   docs/design/DECISIONS.md. */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const MAX_SERIES = 8;
  const el = (name, attrs, parent) => {
    const node = document.createElementNS(NS, name);
    for (const k in attrs || {}) node.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(node);
    return node;
  };
  const h = (name, cls, text, parent) => {
    const node = document.createElement(name);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    if (parent) parent.appendChild(node);
    return node;
  };
  const color = (i) => `var(--series-${(i % MAX_SERIES) + 1})`;
  let tip;
  function tooltip() {
    if (!tip) { tip = h("div", "tooltip", null, document.body); tip.setAttribute("role", "tooltip"); }
    return tip;
  }
  function showTip(evt, build) {
    const t = tooltip();
    t.replaceChildren();
    build(t);
    t.style.display = "block";
    const pad = 14, w = t.offsetWidth, hgt = t.offsetHeight;
    let x = evt.clientX + pad, y = evt.clientY + pad;
    if (x + w > window.innerWidth - 8) x = evt.clientX - w - pad;
    if (y + hgt > window.innerHeight - 8) y = evt.clientY - hgt - pad;
    t.style.left = Math.max(4, x) + "px";
    t.style.top = Math.max(4, y) + "px";
  }
  const hideTip = () => { if (tip) tip.style.display = "none"; };

  function niceTicks(lo, hi, n) {
    if (hi <= lo) hi = lo + 1;
    const raw = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const fmtNum = (v) => (v == null ? "–" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : (+v.toFixed(2)).toString());
  const fmtDate = (ms) => new Date(ms).toISOString().slice(0, 10);
  const shortDate = (ms) => { const d = new Date(ms); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };
  const niceDate = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s || "")); return m ? `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` : s || "–"; };
  const pct = (v) => (v == null ? "–" : (v * 100).toFixed(v > 0 && v < 0.1 ? 1 : 0) + "%");

  /* wide tables scroll inside their frame; narrow ones let the header stick to the window */
  function fitTables(root) {
    (root || document).querySelectorAll(".table-wrap").forEach((w) => {
      const t = w.querySelector("table"); if (!t) return;
      w.classList.remove("is-scroll");
      w.classList.toggle("is-scroll", t.scrollWidth > w.clientWidth + 1);
    });
  }
  let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => { fitTables(); redraws.forEach((f) => f()); }, 160); });
  const redraws = [];

  function tableToggle(root, columns, rows) {
    const foot = h("div", "chart-foot", null, root);
    const btn = h("button", "btn link", "View as table", foot);
    btn.type = "button"; btn.setAttribute("aria-expanded", "false");
    const wrap = h("div", "table-wrap", null, root);
    wrap.hidden = true;
    btn.addEventListener("click", () => {
      wrap.hidden = !wrap.hidden;
      btn.textContent = wrap.hidden ? "View as table" : "Hide table";
      btn.setAttribute("aria-expanded", String(!wrap.hidden));
      if (!wrap.hidden && !wrap.firstChild) {
        const table = h("table", null, null, wrap), thead = h("tr", null, null, h("thead", null, null, table));
        columns.forEach((c, i) => { const th = h("th", i ? "num" : null, c, thead); th.scope = "col"; });
        const tbody = h("tbody", null, null, table);
        rows.slice(0, 500).forEach((r) => { const tr = h("tr", null, null, tbody); r.forEach((v, i) => h("td", i ? "num" : null, v == null ? "" : String(v), tr)); });
      }
      fitTables(root);
    });
  }

  /* An empty state names what is missing, why, and when it will appear. */
  function empty(container, o) {
    const box = h("div", "empty", null, container);
    h("p", "et", o.title, box);
    (o.text || []).forEach((t) => h("p", null, t, box));
    return box;
  }
  /* A ghost frame draws the axes the chart will have, with no data in it. */
  function ghost(container, o) {
    container.replaceChildren();
    container.classList.add("chart");
    const frame = h("div", "ghost", null, container);
    const W = Math.max(300, Math.round(frame.clientWidth - 24 || 720)), H = o.height || 240, m = { l: 46, r: 14, t: 12, b: 34 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true" }, frame);
    const yT = o.yTicks || ["0", "", "", "", ""], xT = o.xTicks || [];
    yT.forEach((t, i) => { const y = H - m.b - (i / (yT.length - 1)) * (H - m.t - m.b); el("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: y, y2: y }, svg); const tx = el("text", { x: m.l - 6, y: y + 4, "text-anchor": "end" }, svg); tx.textContent = t; });
    el("line", { class: "axisline", x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }, svg);
    xT.forEach((t, i) => { const x = m.l + (i / Math.max(1, xT.length - 1)) * (W - m.l - m.r); const tx = el("text", { x, y: H - m.b + 15, "text-anchor": i === 0 ? "start" : i === xT.length - 1 ? "end" : "middle" }, svg); tx.textContent = t; });
    if (o.xLabel) { const tx = el("text", { x: m.l + (W - m.l - m.r) / 2, y: H - 3, "text-anchor": "middle" }, svg); tx.textContent = o.xLabel; }
    const msg = h("div", "msg", null, frame);
    h("p", "et", o.title, msg);
    (o.text || []).forEach((t) => h("p", null, t, msg));
  }

  /* opts: {series:[{name, points:[[x,y],...], colorIndex}], x:"date"|"number", step, yFormat, yMin, yMax, xLabel, yLabel, height, empty|ghost} */
  function lineChart(container, opts) {
    container.replaceChildren();
    container.classList.add("chart");
    let series = (opts.series || []).filter((s) => s.points && s.points.length);
    if (!series.length) { if (opts.ghost) ghost(container, opts.ghost); else empty(container, opts.empty || { title: "No data for this selection yet" }); return; }
    series = series.slice(0, MAX_SERIES);
    const isDate = opts.x === "date";
    const X = (v) => (isDate ? Date.parse(v) : +v);
    series.forEach((s, i) => { s._p = s.points.map((p) => [X(p[0]), p[1]]).filter((p) => p[1] != null).sort((a, b) => a[0] - b[0]); s._c = color(s.colorIndex != null ? s.colorIndex : i); });
    const yFormat = opts.yFormat || fmtNum, xFormat = isDate ? fmtDate : fmtNum;
    if (series.length > 1) {
      const legend = h("div", "legend", null, container);
      series.forEach((s) => { const item = h("span", null, null, legend); const key = h("i", null, null, item); key.style.borderTopColor = s._c; h("span", null, s.name, item); });
    }
    const plot = h("div", "plot", null, container);
    // draw at the container's real pixel width so that text keeps its size in narrow figures
    const W = Math.max(280, Math.round(plot.clientWidth - 24 || 720)), H = opts.height || (W < 420 ? 220 : 270), m = { l: 46, r: series.length === 1 ? 52 : 16, t: 12, b: opts.xLabel ? 36 : 24 };
    const xs = series.flatMap((s) => s._p.map((p) => p[0])), ys = series.flatMap((s) => s._p.map((p) => p[1]));
    let x0 = Math.min(...xs), x1 = Math.max(...xs);
    if (x0 === x1) { x0 -= isDate ? 864e5 : 1; x1 += isDate ? 864e5 : 1; }
    const y0 = opts.yMin != null ? opts.yMin : Math.min(0, ...ys);
    const dataMax = opts.yMax != null ? opts.yMax : Math.max(...ys) || 1;
    const yTicks = niceTicks(y0, dataMax, 4);
    if (yTicks[yTicks.length - 1] < dataMax - 1e-9 && yTicks.length > 1) yTicks.push(+(yTicks[yTicks.length - 1] + (yTicks[1] - yTicks[0])).toFixed(10));
    const y1 = Math.max(yTicks[yTicks.length - 1], dataMax);
    const sx = (v) => m.l + ((v - x0) / (x1 - x0)) * (W - m.l - m.r), sy = (v) => H - m.b - ((v - y0) / (y1 - y0)) * (H - m.t - m.b);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": (opts.title || opts.yLabel || "Line chart") + "; the table view lists every value" }, plot);
    yTicks.forEach((t) => { el("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: sy(t), y2: sy(t) }, svg); const tx = el("text", { x: m.l - 6, y: sy(t) + 4, "text-anchor": "end" }, svg); tx.textContent = yFormat(t); });
    el("line", { class: "axisline", x1: m.l, x2: W - m.r, y1: sy(y0), y2: sy(y0) }, svg);
    const nx = W < 420 ? 3 : 5;
    const xTicks = isDate ? Array.from({ length: nx + 1 }, (_, i) => x0 + ((x1 - x0) * i) / nx) : niceTicks(x0, x1, nx).filter((v) => v >= x0 && v <= x1);
    xTicks.forEach((v, i) => { const tx = el("text", { x: sx(v), y: H - m.b + 15, "text-anchor": i === 0 ? "start" : i === xTicks.length - 1 && isDate ? "end" : "middle" }, svg); tx.textContent = isDate ? shortDate(v) : fmtNum(v); });
    if (opts.xLabel) { const tx = el("text", { x: m.l + (W - m.l - m.r) / 2, y: H - 3, "text-anchor": "middle" }, svg); tx.textContent = opts.xLabel; }
    series.forEach((s) => {
      let d = "";
      s._p.forEach((p, j) => {
        if (j === 0) d += `M${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`;
        else if (opts.step) d += `H${sx(p[0]).toFixed(1)}V${sy(p[1]).toFixed(1)}`;
        else d += `L${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`;
      });
      el("path", { d, fill: "none", stroke: s._c, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
      const last = s._p[s._p.length - 1];
      el("circle", { class: "enddot", cx: sx(last[0]), cy: sy(last[1]), r: 4, fill: s._c }, svg);
      if (series.length === 1) { const tx = el("text", { class: "endlabel", x: sx(last[0]) + 8, y: sy(last[1]) + 4 }, svg); tx.textContent = yFormat(last[1]); }
    });
    const cross = el("line", { class: "cross", y1: m.t, y2: H - m.b, visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
    const allX = [...new Set(xs)].sort((a, b) => a - b);
    const valueAt = (s, x) => {
      if (opts.step) { let v = null; for (const p of s._p) { if (p[0] <= x) v = p[1]; else break; } return v; }
      const hitp = s._p.find((p) => p[0] === x); return hitp ? hitp[1] : null;
    };
    hit.addEventListener("pointermove", (evt) => {
      const r = svg.getBoundingClientRect(), px = ((evt.clientX - r.left) / r.width) * W;
      const xv = x0 + ((px - m.l) / (W - m.l - m.r)) * (x1 - x0);
      const near = allX.reduce((a, b) => (Math.abs(b - xv) < Math.abs(a - xv) ? b : a), allX[0]);
      cross.setAttribute("x1", sx(near)); cross.setAttribute("x2", sx(near)); cross.setAttribute("visibility", "visible");
      showTip(evt, (t) => {
        h("div", "t", (opts.xLabel ? opts.xLabel + ": " : "") + (isDate ? niceDate(fmtDate(near)) : xFormat(near)), t);
        series.forEach((s) => { const v = valueAt(s, near); if (v == null) return; const row = h("div", "row", null, t); const key = h("i", null, null, row); key.style.borderTopColor = s._c; h("span", "k", s.name, row); h("b", null, yFormat(v), row); });
      });
    });
    hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
    const rows = [];
    series.forEach((s) => s._p.forEach((p) => rows.push([s.name, xFormat(p[0]), yFormat(p[1])])));
    tableToggle(container, ["Series", opts.xLabel || (isDate ? "Date" : "x"), opts.yLabel || "Value"], rows);
  }

  /* Ranked horizontal bars in HTML. opts: {items:[{label, value, note, href}], valueFormat, max, colorIndex,
     labelWidth, labelHeader, valueHeader, empty, table:false to skip the table twin} */
  function barChart(container, opts) {
    container.replaceChildren();
    container.classList.add("chart");
    const items = (opts.items || []).filter((d) => d.value != null);
    if (!items.length) { empty(container, opts.empty || { title: "No data for this selection yet" }); return; }
    const vf = opts.valueFormat || fmtNum, max = opts.max || Math.max(...items.map((d) => Math.abs(d.value))) || 1;
    const list = h("div", "hbars", null, container);
    list.setAttribute("role", "list");
    if (opts.labelWidth) list.style.setProperty("--lw", opts.labelWidth);
    if (opts.colorIndex != null) list.style.setProperty("--c", color(opts.colorIndex));
    items.forEach((d) => {
      const row = h("div", "hbar", null, list);
      row.setAttribute("role", "listitem");
      const lab = h("span", "hl", null, row);
      if (d.href) { const a = h("a", null, d.label, lab); a.href = d.href; } else lab.textContent = d.label;
      lab.title = d.label;
      const track = h("span", "ht", null, row), bar = h("i", null, null, track);
      bar.style.setProperty("--f", Math.max(0, Math.min(1, Math.abs(d.value) / max)).toFixed(4));
      h("span", "hv", vf(d.value), track);
      const show = (evt) => showTip(evt, (t) => { h("div", "t", d.label, t); const r = h("div", "row", null, t); h("span", "k", opts.valueHeader || "Value", r); h("b", null, vf(d.value), r); if (d.note) h("div", "k", d.note, t); });
      row.addEventListener("pointermove", show); row.addEventListener("pointerleave", hideTip);
    });
    if (opts.table !== false) tableToggle(container, [opts.labelHeader || "Item", opts.valueHeader || "Value", "Note"], items.map((d) => [d.label, vf(d.value), d.note || ""]));
  }

  /* opts: {columns:[{key,label,num,format,render,w,cls,sortValue}], rows, pageSize, sortKey, sortDir,
     search:{keys,label,placeholder}, noun, stack, stickyFirst, empty} */
  function dataTable(container, opts) {
    container.replaceChildren();
    const state = { key: opts.sortKey || null, dir: opts.sortDir || -1, page: 0, q: "" }, size = opts.pageSize || 0;
    let countEl = null;
    if (opts.search) {
      const tools = h("div", "table-tools", null, container);
      if (opts.search) {
        const form = h("div", "filters", null, tools), lab = h("label", "grow", opts.search.label || "Search", form), inp = h("input", null, null, lab);
        inp.type = "search"; inp.placeholder = opts.search.placeholder || ""; inp.autocomplete = "off";
        inp.addEventListener("input", () => { state.q = inp.value.trim().toLowerCase(); state.page = 0; draw(); });
      }
      countEl = h("p", "count", null, tools); countEl.setAttribute("aria-live", "polite");
    }
    const wrap = h("div", "table-wrap" + (opts.stickyFirst ? " sticky-first" : ""), null, container), table = h("table", opts.stack ? (opts.stack === "inline" ? "stack inline" : "stack") : null, null, wrap);
    const headRow = h("tr", null, null, h("thead", null, null, table)), tbody = h("tbody", null, null, table);
    const pager = size ? h("div", "pager", null, container) : null;
    const ths = [];
    function draw() {
      let rows = opts.rows.slice();
      if (state.q && opts.search) rows = rows.filter((r) => opts.search.keys.some((k) => String(r[k] == null ? "" : r[k]).toLowerCase().includes(state.q)));
      if (state.key) { const col = opts.columns.find((c) => c.key === state.key) || {}, val = col.sortValue || ((r) => r[state.key]); rows.sort((a, b) => { const x = val(a), y = val(b); if (x == null) return 1; if (y == null) return -1; return (x > y ? 1 : x < y ? -1 : 0) * state.dir; }); }
      const total = rows.length, pages = Math.max(1, Math.ceil(total / (size || total || 1)));
      state.page = Math.min(state.page, pages - 1);
      if (size) rows = rows.slice(state.page * size, (state.page + 1) * size);
      tbody.replaceChildren();
      rows.forEach((r) => {
        const tr = h("tr", null, null, tbody);
        opts.columns.forEach((c, i) => { const td = h("td", [c.num ? "num" : "", c.cls || ""].join(" ").trim() || null, null, tr); if (i || c.stackLabel) td.dataset.l = c.label; if (c.render) c.render(td, r); else { const v = r[c.key]; td.textContent = v == null ? "–" : c.format ? c.format(v) : String(v); } });
      });
      if (!rows.length) { const td = h("td", "muted", state.q ? "Nothing matches that search." : opts.empty || "Nothing to show.", h("tr", null, null, tbody)); td.colSpan = opts.columns.length; }
      ths.forEach(([th, c]) => { if (c.key && state.key === c.key) th.setAttribute("aria-sort", state.dir > 0 ? "ascending" : "descending"); else th.removeAttribute("aria-sort"); });
      if (countEl) { countEl.replaceChildren(); h("b", null, total.toLocaleString("en-US"), countEl); countEl.appendChild(document.createTextNode(" " + (opts.noun || "rows") + (state.q || total !== opts.rows.length ? ` of ${opts.rows.length.toLocaleString("en-US")}` : ""))); }
      if (pager) {
        pager.replaceChildren();
        const prev = h("button", "btn", "Previous", pager); h("span", null, `Page ${state.page + 1} of ${pages}, ${total.toLocaleString("en-US")} ${opts.noun || "rows"}`, pager); const next = h("button", "btn", "Next", pager);
        prev.type = next.type = "button"; prev.disabled = state.page === 0; next.disabled = state.page >= pages - 1;
        prev.onclick = () => { state.page--; draw(); wrap.scrollIntoView({ block: "nearest" }); }; next.onclick = () => { state.page++; draw(); wrap.scrollIntoView({ block: "nearest" }); };
        pager.hidden = pages <= 1;
      }
      fitTables(container);
    }
    opts.columns.forEach((c) => {
      const th = h("th", c.num ? "num" : null, null, headRow); th.scope = "col";
      if (c.w) th.style.width = c.w;
      if (c.key) { const b = h("button", null, c.label, th); b.type = "button"; b.addEventListener("click", () => { state.dir = state.key === c.key ? -state.dir : c.num ? -1 : 1; state.key = c.key; state.page = 0; draw(); }); } else th.textContent = c.label;
      ths.push([th, c]);
    });
    draw();
    return { redraw(rows) { opts.rows = rows; state.page = 0; draw(); } };
  }

  function badge(parent, status, text) {
    const b = h("span", "badge " + status, null, parent);
    h("i", null, null, b); h("span", null, text || status.replace(/_/g, " "), b);
    return b;
  }
  const getJSON = (path) => fetch(path).then((r) => { if (!r.ok) throw new Error(path + " returned " + r.status); return r.json(); });

  (function theme() {
    const root = document.documentElement, btn = document.getElementById("theme-toggle"), mq = window.matchMedia("(prefers-color-scheme: dark)");
    if (!btn) return;
    const dark = () => (root.dataset.theme ? root.dataset.theme === "dark" : mq.matches);
    const paint = () => { btn.textContent = dark() ? "Light mode" : "Dark mode"; };
    btn.addEventListener("click", () => { const next = dark() ? "light" : "dark"; root.dataset.theme = next; try { localStorage.setItem("atlas-theme", next); } catch (e) { /* private mode */ } paint(); });
    mq.addEventListener("change", paint); paint();
  })();

  window.Atlas = { lineChart, barChart, dataTable, badge, getJSON, h, pct, fmtNum, niceDate, empty, ghost, showTip, hideTip, fitTables, redraws, color, MAX_SERIES };
})();
