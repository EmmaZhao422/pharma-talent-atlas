/* Minimal dependency-free SVG charts for the Atlas dashboard.
   - line / step charts with a crosshair tooltip listing every series
   - horizontal bar charts with per-bar tooltips and direct value labels
   - a "view as table" toggle on every chart (values are never tooltip-only)
   All text is inserted with textContent (data is untrusted). */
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
    if (!tip) tip = h("div", "tooltip", null, document.body);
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
  const fmtNum = (v) => (v == null ? "–" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : (+v.toFixed(2)).toString());
  const fmtDate = (ms) => new Date(ms).toISOString().slice(0, 10);

  function tableToggle(root, columns, rows) {
    const btn = h("button", "link", "View as table", root);
    const wrap = h("div", "table-wrap", null, root);
    wrap.hidden = true;
    btn.addEventListener("click", () => {
      wrap.hidden = !wrap.hidden;
      btn.textContent = wrap.hidden ? "View as table" : "Hide table";
      if (!wrap.hidden && !wrap.firstChild) {
        const table = h("table", null, null, wrap), thead = h("tr", null, null, h("thead", null, null, table));
        columns.forEach((c) => h("th", null, c, thead));
        const tbody = h("tbody", null, null, table);
        rows.slice(0, 500).forEach((r) => { const tr = h("tr", null, null, tbody); r.forEach((v) => h("td", null, v == null ? "" : String(v), tr)); });
      }
    });
  }

  /* opts: {series:[{name, points:[[x,y],...]}], x:"date"|"number", step, yFormat, yMin, yMax, xLabel, yLabel, height} */
  function lineChart(container, opts) {
    container.replaceChildren();
    container.classList.add("chart");
    let series = (opts.series || []).filter((s) => s.points && s.points.length);
    if (!series.length) { h("div", "empty", opts.empty || "No data for this selection yet.", container); return; }
    series = series.slice(0, MAX_SERIES);
    const isDate = opts.x === "date";
    const X = (v) => (isDate ? Date.parse(v) : +v);
    series.forEach((s) => { s._p = s.points.map((p) => [X(p[0]), p[1]]).filter((p) => p[1] != null).sort((a, b) => a[0] - b[0]); });
    const yFormat = opts.yFormat || fmtNum, xFormat = isDate ? fmtDate : fmtNum;
    if (series.length > 1) {
      const legend = h("div", "legend", null, container);
      series.forEach((s, i) => { const item = h("span", null, null, legend); const key = h("i", null, null, item); key.style.borderTopColor = color(i); h("span", null, s.name, item); });
    }
    // draw at the container's real pixel width so that text keeps its size in narrow cards
    const W = Math.max(300, Math.round(container.clientWidth || 720)), H = opts.height || 260, m = { l: 46, r: 14, t: 12, b: 34 };
    const xs = series.flatMap((s) => s._p.map((p) => p[0])), ys = series.flatMap((s) => s._p.map((p) => p[1]));
    let x0 = Math.min(...xs), x1 = Math.max(...xs);
    if (x0 === x1) { x0 -= isDate ? 864e5 : 1; x1 += isDate ? 864e5 : 1; }
    const y0 = opts.yMin != null ? opts.yMin : Math.min(0, ...ys);
    const dataMax = opts.yMax != null ? opts.yMax : Math.max(...ys) || 1;
    const yTicks = niceTicks(y0, dataMax, 4);
    if (yTicks[yTicks.length - 1] < dataMax - 1e-9 && yTicks.length > 1) yTicks.push(+(yTicks[yTicks.length - 1] + (yTicks[1] - yTicks[0])).toFixed(10));
    const y1 = Math.max(yTicks[yTicks.length - 1], dataMax);
    const sx = (v) => m.l + ((v - x0) / (x1 - x0)) * (W - m.l - m.r), sy = (v) => H - m.b - ((v - y0) / (y1 - y0)) * (H - m.t - m.b);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.title || "line chart" }, container);
    yTicks.forEach((t) => { el("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: sy(t), y2: sy(t) }, svg); const tx = el("text", { x: m.l - 6, y: sy(t) + 4, "text-anchor": "end" }, svg); tx.textContent = yFormat(t); });
    el("line", { class: "axisline", x1: m.l, x2: W - m.r, y1: sy(y0), y2: sy(y0) }, svg);
    const nx = W < 420 ? 3 : 5;
    const xTicks = isDate ? Array.from({ length: nx + 1 }, (_, i) => x0 + ((x1 - x0) * i) / nx) : niceTicks(x0, x1, nx).filter((v) => v >= x0 && v <= x1);
    xTicks.forEach((v, i) => { const tx = el("text", { x: sx(v), y: H - m.b + 15, "text-anchor": i === 0 ? "start" : i === xTicks.length - 1 && isDate ? "end" : "middle" }, svg); tx.textContent = isDate ? fmtDate(v).slice(5) : fmtNum(v); });
    if (opts.xLabel) { const tx = el("text", { x: m.l + (W - m.l - m.r) / 2, y: H - 3, "text-anchor": "middle" }, svg); tx.textContent = opts.xLabel; }
    series.forEach((s, i) => {
      let d = "";
      s._p.forEach((p, j) => {
        if (j === 0) d += `M${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`;
        else if (opts.step) d += `H${sx(p[0]).toFixed(1)}V${sy(p[1]).toFixed(1)}`;
        else d += `L${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`;
      });
      el("path", { d, fill: "none", stroke: color(i), "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
      if (s._p.length === 1) el("circle", { cx: sx(s._p[0][0]), cy: sy(s._p[0][1]), r: 4, fill: color(i) }, svg);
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
        h("div", "t", (opts.xLabel ? opts.xLabel + ": " : "") + xFormat(near), t);
        series.forEach((s, i) => { const v = valueAt(s, near); if (v == null) return; const row = h("div", "row", null, t); const key = h("i", null, null, row); key.style.borderTopColor = color(i); h("span", null, s.name, row); h("b", null, yFormat(v), row); });
      });
    });
    hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
    const rows = [];
    series.forEach((s) => s._p.forEach((p) => rows.push([s.name, xFormat(p[0]), yFormat(p[1])])));
    tableToggle(container, ["Series", opts.xLabel || (isDate ? "Date" : "x"), opts.yLabel || "Value"], rows);
  }

  /* opts: {items:[{label, value, note}], valueFormat, max, colorIndex} */
  function barChart(container, opts) {
    container.replaceChildren();
    container.classList.add("chart");
    const items = (opts.items || []).filter((d) => d.value != null);
    if (!items.length) { h("div", "empty", opts.empty || "No data for this selection yet.", container); return; }
    const W = Math.max(300, Math.round(container.clientWidth || 720));
    const vf = opts.valueFormat || fmtNum, rowH = 24, labelW = Math.min(opts.labelWidth || 220, Math.round(W * 0.44)), valueW = 56;
    const maxChars = Math.max(10, Math.floor(labelW / 6.6));
    const H = items.length * rowH + 8, max = opts.max || Math.max(...items.map((d) => Math.abs(d.value))) || 1;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.title || "bar chart" }, container);
    items.forEach((d, i) => {
      const y = 4 + i * rowH, w = Math.max(1, (Math.abs(d.value) / max) * (W - labelW - valueW));
      const label = el("text", { class: "barlabel", x: labelW - 8, y: y + 15, "text-anchor": "end" }, svg);
      label.textContent = d.label.length > maxChars ? d.label.slice(0, maxChars - 1) + "…" : d.label;
      const bar = el("rect", { x: labelW, y: y + 3, width: w, height: rowH - 8, rx: 3, fill: color(opts.colorIndex || 0), tabindex: 0 }, svg);
      const val = el("text", { class: "barvalue", x: labelW + w + 6, y: y + 15 }, svg);
      val.textContent = vf(d.value);
      const show = (evt) => showTip(evt, (t) => { h("div", "t", d.label, t); const row = h("div", "row", null, t); h("b", null, vf(d.value), row); if (d.note) h("div", "t", d.note, t); });
      bar.addEventListener("pointermove", show); bar.addEventListener("pointerleave", hideTip);
      bar.addEventListener("focus", () => { const r = bar.getBoundingClientRect(); show({ clientX: r.right, clientY: r.top }); }); bar.addEventListener("blur", hideTip);
    });
    tableToggle(container, [opts.labelHeader || "Item", opts.valueHeader || "Value", "Note"], items.map((d) => [d.label, vf(d.value), d.note || ""]));
  }

  /* opts: {columns:[{key,label,num,format,render}], rows:[{}], pageSize, sortKey, sortDir} */
  function dataTable(container, opts) {
    container.replaceChildren();
    const state = { key: opts.sortKey || null, dir: opts.sortDir || -1, page: 0 }, size = opts.pageSize || 0;
    const wrap = h("div", "table-wrap", null, container), table = h("table", null, null, wrap);
    const headRow = h("tr", null, null, h("thead", null, null, table)), tbody = h("tbody", null, null, table);
    const pager = size ? h("div", "pager", null, container) : null;
    function draw() {
      let rows = opts.rows.slice();
      if (state.key) rows.sort((a, b) => { const x = a[state.key], y = b[state.key]; if (x == null) return 1; if (y == null) return -1; return (x > y ? 1 : x < y ? -1 : 0) * state.dir; });
      const total = rows.length;
      if (size) rows = rows.slice(state.page * size, (state.page + 1) * size);
      tbody.replaceChildren();
      rows.forEach((r) => {
        const tr = h("tr", null, null, tbody);
        opts.columns.forEach((c) => { const td = h("td", c.num ? "num" : null, null, tr); if (c.render) c.render(td, r); else { const v = r[c.key]; td.textContent = v == null ? "–" : c.format ? c.format(v) : String(v); } });
      });
      if (!rows.length) { const td = h("td", "muted", opts.empty || "Nothing to show.", h("tr", null, null, tbody)); td.colSpan = opts.columns.length; }
      if (pager) {
        pager.replaceChildren();
        const pages = Math.max(1, Math.ceil(total / size));
        const prev = h("button", null, "Previous", pager), info = h("span", null, `Page ${state.page + 1} of ${pages} · ${total.toLocaleString()} rows`, pager), next = h("button", null, "Next", pager);
        prev.disabled = state.page === 0; next.disabled = state.page >= pages - 1; void info;
        prev.onclick = () => { state.page--; draw(); }; next.onclick = () => { state.page++; draw(); };
      }
    }
    opts.columns.forEach((c) => {
      const th = h("th", (c.num ? "num " : "") + (c.key ? "sortable" : ""), c.label, headRow);
      if (c.key) th.addEventListener("click", () => { state.dir = state.key === c.key ? -state.dir : c.num ? -1 : 1; state.key = c.key; state.page = 0; draw(); });
    });
    draw();
    return { redraw(rows) { opts.rows = rows; state.page = 0; draw(); } };
  }

  function badge(parent, status, text) {
    const b = h("span", "badge " + status, null, parent);
    h("i", null, null, b); h("span", null, text || status.replace(/_/g, " "), b);
    return b;
  }
  const getJSON = (path) => fetch(path).then((r) => { if (!r.ok) throw new Error(path + " -> " + r.status); return r.json(); });
  const pct = (v) => (v == null ? "–" : (v * 100).toFixed(v > 0 && v < 0.1 ? 1 : 0) + "%");
  window.Atlas = { lineChart, barChart, dataTable, badge, getJSON, h, pct, fmtNum, MAX_SERIES };
})();
