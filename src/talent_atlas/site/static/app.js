/* Page logic for the Atlas dashboard. Each page reads the JSON files documented in
   docs/data_contract.md and renders with the helpers in charts.js. */
(function () {
  "use strict";
  const A = window.Atlas, h = A.h;
  const $ = (id) => document.getElementById(id);
  const fail = (err) => { console.error(err); const m = document.querySelector("main"); h("div", "caveat", "Could not load data: " + err.message, m); };
  const fillSelect = (sel, options, value) => { sel.replaceChildren(); options.forEach((o) => { const opt = h("option", null, o.label, sel); opt.value = o.value; }); if (value != null) sel.value = value; };
  const tile = (parent, value, key) => { const t = h("div", "tile", null, parent); h("div", "v", value, t); h("div", "k", key, t); };
  const link = (td, text, href) => { const a = h("a", null, text, td); a.href = href; return a; };
  const titleCase = (s) => (s || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  const param = (k) => new URLSearchParams(location.search).get(k);

  function overview() {
    Promise.all(["meta", "companies", "crawl_health", "explorer"].map((n) => A.getJSON(`data/${n}.json`))).then(([meta, companies, health, explorer]) => {
      const c = meta.counts, tiles = $("tiles");
      tile(tiles, c.companies_with_data.toLocaleString(), "companies with data");
      tile(tiles, c.postings_open.toLocaleString(), "open postings");
      tile(tiles, c.postings_tracked.toLocaleString(), "postings tracked");
      tile(tiles, c.postings_with_description.toLocaleString(), "with description analysed");
      tile(tiles, c.crawl_days.toLocaleString(), "crawl days");
      tile(tiles, meta.data_through || "–", "data through");
      const cov = health.coverage || {}, by = cov.by_coverage || {};
      $("coverage-text").textContent = cov.companies
        ? `${by.ok || 0} of ${cov.companies} registry companies have a verified, permitted route; ${by.untested || 0} untested; ${by.no_permitted_route || 0} have no permitted route (gated, disallowed or not found). Coverage is not complete and the gaps are not random.`
        : "Registry coverage is unavailable for this build.";
      A.dataTable($("coverage"), { pageSize: 15, sortKey: "rank", sortDir: 1, rows: health.registry || [], columns: [
        { key: "rank", label: "#", num: true }, { key: "name", label: "Company" },
        { key: "coverage", label: "Coverage", render: (td, r) => A.badge(td, r.coverage) },
        { key: "route", label: "Route used" },
        { label: "All routes", render: (td, r) => { td.textContent = (r.routes || []).map((x) => `${x.ats}: ${x.status}`).join(" · ") || "none found"; } },
      ] });
      A.dataTable($("companies"), { sortKey: "open_postings", pageSize: 20, rows: companies, columns: [
        { key: "name", label: "Company", render: (td, r) => link(td, r.name, `company.html?c=${encodeURIComponent(r.company)}`) },
        { key: "open_postings", label: "Open", num: true }, { key: "rd_open", label: "R&D open", num: true },
        { key: "new_28d", label: "New (28 d)", num: true }, { key: "closed_total", label: "Closed", num: true },
        { key: "median_days", label: "Median days open", num: true, format: A.fmtNum },
        { key: "hhi", label: "Site HHI", num: true, format: (v) => v.toFixed(2) }, { key: "top_site", label: "Largest hub" },
        { label: "Top modalities", render: (td, r) => { td.textContent = (r.top_modalities || []).join(", ") || "–"; } },
      ] });
      A.dataTable($("health"), { sortKey: "name", sortDir: 1, pageSize: 20, rows: health.latest, columns: [
        { key: "name", label: "Company" }, { key: "ats", label: "Route" }, { key: "crawl_date", label: "Last crawl" },
        { key: "status", label: "Status", render: (td, r) => A.badge(td, r.status) },
        { key: "fetched", label: "Fetched", num: true }, { key: "reported_total", label: "Reported total", num: true },
        { key: "details_pending", label: "Descriptions pending", num: true }, { key: "requests", label: "Requests", num: true },
        { label: "Days complete / other", render: (td, r) => { const d = r.days_by_status || {}; const ok = d.complete || 0; const other = Object.values(d).reduce((a, b) => a + b, 0) - ok; td.textContent = `${ok} / ${other}`; } },
      ] });
      const alerts = (explorer.alerts || []).filter((a) => a.alert);
      A.dataTable($("alerts"), { rows: alerts, empty: "No alerts: either nothing changed or there is not enough history yet (alerts need a baseline and a recent window with at least 20 new postings each).", columns: alertColumns(explorer) });
    }).catch(fail);
  }
  function alertColumns(explorer) {
    const names = Object.fromEntries((explorer.companies || []).map((c) => [c.company, c.name]));
    return [
      { key: "company", label: "Company", format: (v) => names[v] || v }, { key: "facet", label: "Facet", format: titleCase },
      { key: "concept_id", label: "Concept", render: (td, r) => { td.textContent = explorer.labels[`${r.facet}:${r.concept_id}`] || r.concept_id; } },
      { key: "direction", label: "Direction" }, { key: "share_baseline", label: "Baseline share", num: true, format: A.pct },
      { key: "share_recent", label: "Recent share", num: true, format: A.pct }, { key: "rate_ratio", label: "Rate ratio", num: true, format: (v) => v.toFixed(2) + "×" },
      { key: "k_recent", label: "Recent n", num: true }, { key: "q_value", label: "q", num: true, format: (v) => (v < 0.001 ? "<0.001" : v.toFixed(3)) },
    ];
  }

  function company() {
    A.getJSON("data/companies.json").then((companies) => {
      const sel = $("co-select");
      companies.sort((a, b) => a.name.localeCompare(b.name));
      fillSelect(sel, companies.map((c) => ({ value: c.company, label: c.name })), param("c") || (companies[0] || {}).company);
      const draw = () => {
        const summary = companies.find((c) => c.company === sel.value);
        if (!summary) return;
        history.replaceState(null, "", `company.html?c=${encodeURIComponent(sel.value)}`);
        A.getJSON(`data/company/${sel.value}.json`).then((d) => drawCompany(summary, d)).catch(fail);
      };
      sel.addEventListener("change", draw);
      draw();
    }).catch(fail);
  }
  function drawCompany(s, d) {
    $("co-title").textContent = s.name;
    $("co-lede").textContent = `Tracked since ${s.first_crawl}; last crawl ${s.last_crawl}.`;
    const tiles = $("co-tiles"); tiles.replaceChildren();
    tile(tiles, s.open_postings.toLocaleString(), "open postings"); tile(tiles, s.rd_open.toLocaleString(), "open R&D postings");
    tile(tiles, s.new_28d.toLocaleString(), "new in last 28 days"); tile(tiles, s.closed_total.toLocaleString(), "closed since tracking began");
    tile(tiles, s.median_days == null ? "–" : A.fmtNum(s.median_days), "median days open (KM)");
    tile(tiles, `${s.with_description.toLocaleString()} / ${s.open_postings.toLocaleString()}`, "open postings with description analysed");
    A.lineChart($("co-stock"), { x: "date", yLabel: "Open postings", series: [{ name: "Open postings", points: d.stock_flow.map((r) => [r.date, r.stock]) }] });
    const weeks = {};
    d.velocity.forEach((r) => { const w = (weeks[r.week] = weeks[r.week] || { n: 0, c: 0 }); w.n += r.new_postings; w.c += r.closed_postings; });
    const wk = Object.keys(weeks).sort();
    A.lineChart($("co-flow"), { x: "date", xLabel: "Week starting", yLabel: "Postings", empty: "Nothing yet: new and closed postings can only be counted from the second crawl day on.", series: [
      { name: "New", points: wk.map((w) => [w, weeks[w].n]) }, { name: "Closed", points: wk.map((w) => [w, weeks[w].c]) }] });
    const total = s.open_postings || 1;
    A.barChart($("co-function"), { labelHeader: "Function", valueHeader: "Open postings", items: d.function_mix.map((r) => ({ label: titleCase(r.function), value: r.postings, note: A.pct(r.postings / total) + " of open postings" })) });
    A.barChart($("co-seniority"), { labelHeader: "Seniority", valueHeader: "Open postings", colorIndex: 2, items: d.seniority_mix.map((r) => ({ label: titleCase(r.seniority), value: r.postings, note: A.pct(r.postings / total) + " of open postings" })) });
    const concept = (facet, n) => d.concepts.filter((r) => r.facet === facet).sort((a, b) => b.postings - a.postings).slice(0, n).map((r) => ({ label: r.label, value: r.share, note: `${r.postings} open postings` }));
    A.barChart($("co-modality"), { valueFormat: A.pct, labelHeader: "Modality", valueHeader: "Share", items: concept("modality", 12) });
    A.barChart($("co-skill"), { valueFormat: A.pct, labelHeader: "Skill", valueHeader: "Share", colorIndex: 2, items: concept("skill", 15) });
    A.barChart($("co-ta"), { valueFormat: A.pct, labelHeader: "Therapeutic area", valueHeader: "Share", colorIndex: 6, items: concept("therapeutic_area", 10) });
    const hs = d.hub_summary || {};
    $("co-hub-sub").textContent = hs.hhi != null ? `${hs.n_sites} sites; HHI ${hs.hhi.toFixed(2)} (≈ ${hs.effective_sites} equally sized sites). Multi-location postings are split evenly.` : "No location data.";
    A.barChart($("co-hubs"), { valueFormat: A.pct, labelHeader: "Site", valueHeader: "Share", colorIndex: 0, items: d.hubs.map((r) => ({ label: r.site, value: r.share, note: `${r.postings} postings` })) });
    A.lineChart($("co-survival"), { x: "number", step: true, yMin: 0, yMax: 1, yFormat: A.pct, xLabel: "Days since posted", yLabel: "Still open",
      empty: "Not enough closures yet to estimate durations (needs at least 20 postings and one observed closure).",
      series: [{ name: "Still open", points: [[0, 1]].concat(d.survival.map((r) => [r.t, r.survival])) }] });
    A.dataTable($("co-similar"), { rows: d.similar, empty: "Needs at least two companies with tagged postings.", columns: [
      { key: "rank", label: "#", num: true }, { key: "other_name", label: "Company", render: (td, r) => link(td, r.other_name, `company.html?c=${encodeURIComponent(r.other)}`) },
      { key: "similarity", label: "Cosine similarity", num: true, format: (v) => v.toFixed(3) }] });
    A.barChart($("co-terms"), { labelHeader: "Term", valueHeader: "z", colorIndex: 6, empty: "No description text available for term statistics in this build.",
      items: d.terms.slice(0, 25).map((r) => ({ label: r.term, value: r.z, note: `${r.count_group} uses here vs ${r.count_rest} elsewhere` })) });
  }

  function explorer() {
    A.getJSON("data/explorer.json").then((ex) => {
      const facetSel = $("ex-facet"), coSel = $("ex-company");
      fillSelect(coSel, [{ value: "(all)", label: "All companies" }].concat(ex.companies.map((c) => ({ value: c.company, label: c.name })).sort((a, b) => a.label.localeCompare(b.label))), "(all)");
      const draw = () => {
        const facet = facetSel.value, co = coSel.value;
        let series = [], latest = [], lastWeek = null;
        if (facet === "function") {
          const rows = ex.velocity.filter((r) => r.company === co);
          const totals = {};
          rows.forEach((r) => { totals[r.function] = (totals[r.function] || 0) + r.new_postings; });
          const top = Object.keys(totals).sort((a, b) => totals[b] - totals[a]);
          lastWeek = rows.map((r) => r.week).sort().pop();
          series = top.slice(0, A.MAX_SERIES).map((f) => ({ name: titleCase(f), points: rows.filter((r) => r.function === f).map((r) => [r.week, r.new_postings]) }));
          latest = top.map((f) => ({ label: titleCase(f), value: (rows.find((r) => r.function === f && r.week === lastWeek) || {}).new_postings || 0 }));
          $("ex-title").textContent = "New postings per week by function";
          $("ex-sub").textContent = `Top ${Math.min(top.length, A.MAX_SERIES)} of ${top.length} functions by volume. Postings already open at the first crawl are excluded; reposts are not counted as new.`;
          A.barChart($("ex-bars"), { items: latest, labelHeader: "Function", valueHeader: `New postings, week of ${lastWeek}` });
        } else {
          const rows = ex.demand.filter((r) => r.facet === facet && r.company === co);
          const totals = {};
          rows.forEach((r) => { totals[r.concept_id] = (totals[r.concept_id] || 0) + r.mentions; });
          const top = Object.keys(totals).sort((a, b) => totals[b] - totals[a]);
          lastWeek = rows.map((r) => r.period_start).sort().pop();
          const lab = (c) => ex.labels[`${facet}:${c}`] || c;
          series = top.slice(0, A.MAX_SERIES).map((c) => ({ name: lab(c), points: rows.filter((r) => r.concept_id === c).map((r) => [r.period_start, r.share]) }));
          latest = top.map((c) => { const r = rows.find((x) => x.concept_id === c && x.period_start === lastWeek); return { label: lab(c), value: r ? r.share : 0, note: r ? `${r.mentions} of ${r.new_postings} new postings` : "0 mentions" }; }).sort((a, b) => b.value - a.value);
          $("ex-title").textContent = `Share of new postings mentioning each ${titleCase(facet).toLowerCase()}`;
          $("ex-sub").textContent = `Top ${Math.min(top.length, A.MAX_SERIES)} of ${top.length} concepts by mentions; a posting can mention several. Weeks with few new postings are noisy.`;
          A.barChart($("ex-bars"), { items: latest, valueFormat: A.pct, labelHeader: "Concept", valueHeader: `Share, week of ${lastWeek}` });
        }
        A.lineChart($("ex-chart"), { x: "date", xLabel: "Week starting", series, yFormat: facet === "function" ? A.fmtNum : A.pct, yMin: 0, yLabel: facet === "function" ? "New postings" : "Share" });
      };
      facetSel.addEventListener("change", draw); coSel.addEventListener("change", draw);
      draw();
      A.dataTable($("ex-alerts"), { pageSize: 15, rows: ex.alerts, empty: "No tests could be run yet: each needs at least 20 new postings in both the baseline and the recent window.",
        columns: alertColumns(ex).concat([{ key: "alert", label: "Alert", render: (td, r) => { if (r.alert) A.badge(td, "partial", "alert"); else td.textContent = "–"; } }]) });
    }).catch(fail);
  }

  function survival() {
    A.getJSON("data/survival.json").then((sv) => {
      const sel = $("sv-group");
      const draw = () => {
        const g = sel.value, rows = sv.summary.filter((r) => r.group_type === g).sort((a, b) => b.n - a.n);
        const top = rows.slice(0, A.MAX_SERIES);
        $("sv-sub").textContent = `${top.length} largest of ${rows.length} groups with at least 20 postings and one closure. Step curves start at 100% on day 0.`;
        A.lineChart($("sv-chart"), { x: "number", step: true, yMin: 0, yMax: 1, yFormat: A.pct, xLabel: "Days since posted", yLabel: "Still open",
          empty: "No group has enough observed closures yet. Durations need weeks of daily crawls.",
          series: top.map((r) => ({ name: g === "company" ? r.name : titleCase(r.group), points: [[0, 1]].concat((sv.curves[`${g}:${r.group}`] || []).map((p) => [p.t, p.survival])) })) });
        const t = sv.tests[`logrank_${g}`];
        $("sv-test").textContent = (t ? `Log-rank test across ${t.groups} groups: χ² = ${t.statistic.toFixed(1)}, ${t.dof} d.f., p = ${t.p_value < 0.001 ? "<0.001" : t.p_value.toFixed(3)}. ` : "Log-rank test not available (too few groups or events). ") +
          `${sv.tests.n_usable.toLocaleString()} of ${sv.tests.n_postings.toLocaleString()} postings usable; ${sv.tests.n_excluded_unknown_origin.toLocaleString()} excluded because their posting date is unknown and they were already open at the first crawl.`;
        A.dataTable($("sv-table"), { rows, sortKey: "n", empty: "No groups yet.", columns: [
          { key: "group", label: titleCase(g), format: (v) => v, render: (td, r) => { td.textContent = g === "company" ? r.name : titleCase(r.group); } },
          { key: "n", label: "Postings", num: true }, { key: "events", label: "Closures", num: true }, { key: "left_truncated", label: "Entered late", num: true },
          { key: "q25_days", label: "25% closed by (days)", num: true }, { key: "median_days", label: "Median days", num: true },
          { key: "s30", label: "Open at 30 d", num: true, format: A.pct }, { key: "s60", label: "Open at 60 d", num: true, format: A.pct }, { key: "s90", label: "Open at 90 d", num: true, format: A.pct }] });
      };
      sel.addEventListener("change", draw); draw();
    }).catch(fail);
  }

  function terms() {
    A.getJSON("data/terms.json").then((tm) => {
      const typeSel = $("tm-type"), groupSel = $("tm-group");
      const label = (type, g) => (type === "company" ? tm.names[g] || g : titleCase(g));
      const fill = () => { const type = typeSel.value; const groups = Object.keys(tm.groups).filter((k) => k.startsWith(type + ":")).map((k) => k.slice(type.length + 1)); fillSelect(groupSel, groups.map((g) => ({ value: g, label: label(type, g) })).sort((a, b) => a.label.localeCompare(b.label))); };
      const draw = () => {
        const rows = tm.groups[`${typeSel.value}:${groupSel.value}`] || [];
        $("tm-title").textContent = groupSel.value ? `Top terms: ${label(typeSel.value, groupSel.value)}` : "Top terms";
        A.barChart($("tm-chart"), { labelHeader: "Term", valueHeader: "z", empty: "No term statistics in this build (description text unavailable, or fewer than two groups with five descriptions).",
          items: rows.map((r) => ({ label: r.term, value: r.z, note: `${r.count_group} uses in this group vs ${r.count_rest} elsewhere` })) });
      };
      typeSel.addEventListener("change", () => { fill(); draw(); }); groupSel.addEventListener("change", draw);
      fill(); draw();
      A.dataTable($("tm-topics"), { rows: tm.topics, empty: "Topic model not fitted (needs at least 60 descriptions).", sortKey: "share", columns: [
        { key: "topic", label: "#", num: true }, { key: "share", label: "Mean weight", num: true, format: A.pct }, { key: "terms", label: "Top terms" }] });
      const ev = tm.classifier_eval || {}, rows = [];
      const gold = ev.gold_rules || {};
      if (gold.function) rows.push({ what: `Rules vs gold titles: function (n = ${gold.n})`, accuracy: gold.function.accuracy, macro_f1: gold.function.macro_f1 });
      if (gold.seniority) rows.push({ what: `Rules vs gold titles: seniority (n = ${gold.n})`, accuracy: gold.seniority.accuracy, macro_f1: gold.seniority.macro_f1 });
      const cv = ev.silver_cv || {};
      if (cv.accuracy != null) rows.push({ what: `Text model vs rule labels, ${cv.cv} (n = ${cv.n})`, accuracy: cv.accuracy, macro_f1: cv.macro_f1 });
      A.dataTable($("tm-eval"), { rows, empty: "No evaluation available in this build.", columns: [{ key: "what", label: "Evaluation" }, { key: "accuracy", label: "Accuracy", num: true, format: A.pct }, { key: "macro_f1", label: "Macro F1", num: true, format: (v) => v.toFixed(3) }] });
    }).catch(fail);
  }

  function postings() {
    A.getJSON("data/postings.json").then((ps) => {
      const idx = Object.fromEntries(ps.columns.map((c, i) => [c, i]));
      const rows = ps.rows.map((r) => Object.fromEntries(ps.columns.map((c, i) => [c, r[i]])));
      rows.forEach((r) => { r.company_name = ps.names[r.company] || r.company; r._t = (r.title || "").toLowerCase() + " " + (r.modalities || "").toLowerCase(); });
      void idx;
      const companies = [...new Set(rows.map((r) => r.company))].map((c) => ({ value: c, label: ps.names[c] || c })).sort((a, b) => a.label.localeCompare(b.label));
      const functions = [...new Set(rows.map((r) => r.function).filter(Boolean))].sort().map((f) => ({ value: f, label: titleCase(f) }));
      fillSelect($("ps-company"), [{ value: "", label: "All companies" }].concat(companies), param("c") || "");
      fillSelect($("ps-function"), [{ value: "", label: "All functions" }].concat(functions), "");
      const table = A.dataTable($("ps-table"), { pageSize: 50, sortKey: "first_seen", rows: [], empty: "No postings match.", columns: [
        { key: "title", label: "Title", render: (td, r) => { const a = link(td, r.title, r.apply_url); a.rel = "noopener noreferrer"; a.target = "_blank"; } },
        { key: "company_name", label: "Company" }, { key: "function", label: "Function", format: titleCase }, { key: "seniority", label: "Seniority", format: titleCase },
        { key: "city", label: "City" }, { key: "country", label: "Country" }, { key: "first_seen", label: "First seen" }, { key: "last_seen", label: "Last seen" },
        { key: "status", label: "Status", format: titleCase }, { key: "modalities", label: "Modalities" }] });
      const apply = () => {
        const q = $("ps-q").value.trim().toLowerCase(), c = $("ps-company").value, f = $("ps-function").value, s = $("ps-status").value;
        table.redraw(rows.filter((r) => (!q || r._t.includes(q)) && (!c || r.company === c) && (!f || r.function === f) && (!s || r.status === s)));
      };
      ["ps-q", "ps-company", "ps-function", "ps-status"].forEach((id) => $(id).addEventListener("input", apply));
      apply();
      if (ps.truncated) h("div", "caveat", `Showing the ${ps.rows.length.toLocaleString()} most recent of ${ps.total.toLocaleString()} postings; the full table is on the Downloads page.`, $("ps-table"));
    }).catch(fail);
  }

  function downloads() {
    A.getJSON("data/downloads.json").then((list) => {
      const kb = (v) => (v / 1024).toFixed(0) + " KB";
      A.dataTable($("dl-table"), { rows: list, columns: [
        { key: "name", label: "Table" }, { key: "rows", label: "Rows", num: true, format: (v) => v.toLocaleString() }, { key: "columns", label: "Columns", num: true },
        { label: "CSV", render: (td, r) => link(td, `${r.name}.csv (${kb(r.csv_bytes)})`, `downloads/${r.name}.csv`) },
        { label: "Parquet", render: (td, r) => link(td, `${r.name}.parquet (${kb(r.parquet_bytes)})`, `downloads/${r.name}.parquet`) }] });
    }).catch(fail);
  }
  window.AtlasPages = { overview, company, explorer, survival, terms, postings, downloads };
})();
