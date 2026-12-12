/* Page logic for the Atlas dashboard. Each page reads the JSON files documented in
   docs/data_contract.md and renders with the helpers in charts.js. All data-derived
   text goes in with textContent. Design notes: docs/design/DECISIONS.md. */
(function () {
  "use strict";
  const A = window.Atlas, h = A.h;
  const $ = (id) => document.getElementById(id);
  const fail = (err) => { console.error(err); const m = document.querySelector("main"); A.empty(m, { title: "Could not load the data files", text: [err.message + ". Serve this folder over HTTP, for example: python -m http.server -d site/dist"] }); };
  const fillSelect = (sel, options, value) => { sel.replaceChildren(); options.forEach((o) => { const opt = h("option", null, o.label, sel); opt.value = o.value; }); if (value != null) sel.value = value; };
  const link = (parent, text, href) => { const a = h("a", null, text, parent); a.href = href; return a; };
  const titleCase = (s) => (s || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  const param = (k) => new URLSearchParams(location.search).get(k);
  const n = (v) => (v == null ? "–" : Number(v).toLocaleString("en-US"));
  const plural = (v, one, many) => `${n(v)} ${v === 1 ? one : many || one + "s"}`;
  const FUNCTION = { cmc_manufacturing: "CMC and manufacturing", engineering_it: "Engineering and IT", data_computational: "Data and computational", medical_affairs: "Medical affairs", clinical_development: "Clinical development", safety_pv: "Safety and pharmacovigilance", other: "Other or unclassified" };
  const FUNCTION_SHORT = { cmc_manufacturing: "Manufacturing", engineering_it: "Engineering, IT", data_computational: "Data", medical_affairs: "Medical affairs", clinical_development: "Clinical dev.", safety_pv: "Safety", other: "Other", commercial: "Commercial", corporate: "Corporate", research: "Research", quality: "Quality", regulatory: "Regulatory" };
  const fn = (f) => FUNCTION[f] || titleCase(f);
  const ROUTE = { jsonld: "Career-site sitemap with JSON-LD", phenom: "Phenom career site", successfactors: "SuccessFactors career site", eightfold: "Eightfold job API", greenhouse: "Greenhouse job-board API", workday: "Workday API", smartrecruiters: "SmartRecruiters API", lever: "Lever API", icims: "iCIMS career site" };
  const route = (r) => ROUTE[r] || titleCase(r);
  const stat = (parent, value, key, scope) => { const t = h("div", "stat", null, parent); h("div", "v", value, t); h("div", "k", key, t); if (scope) h("div", "s", scope, t); };
  /* what each time-based view needs, in the words of the methodology */
  const NEEDS = {
    flow: (d) => ({ title: "Nothing to count yet", text: [`The record has ${plural(d, "crawl day")}. New postings can be counted from the second crawl day, and closures from the third complete crawl.`] }),
    duration: (d) => ({ title: "Not enough history to estimate durations", text: [`The record has ${plural(d, "crawl day")}. A posting counts as closed only after it is absent from two complete crawls in a row, and a group needs at least 20 postings and one observed closure.`, "Durations need roughly 8 to 12 weeks of daily crawls before a median means much."] }),
  };

  function overview() {
    Promise.all(["meta", "companies", "crawl_health", "explorer"].map((f) => A.getJSON(`data/${f}.json`))).then(([meta, companies, health, explorer]) => {
      const c = meta.counts, d = c.crawl_days, bySlug = Object.fromEntries(companies.map((x) => [x.company, x]));
      const latest = Object.fromEntries((health.latest || []).map((r) => [r.company, r]));

      /* coverage ledger: one square per registry company, grouped by the route in use */
      const reg = (health.registry || []).slice().sort((a, b) => a.rank - b.rank), host = $("coverage-units");
      if (reg.length) {
        const groups = new Map();
        reg.forEach((r) => { const key = r.coverage === "ok" ? "ok:" + (r.route || "unknown") : r.coverage; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(r); });
        const order = [...groups.keys()].sort((a, b) => (a.startsWith("ok:") ? 0 : 1) - (b.startsWith("ok:") ? 0 : 1) || groups.get(b).length - groups.get(a).length);
        let i = 0;
        order.forEach((key) => {
          const rows = groups.get(key), covered = key.startsWith("ok:"), row = h("div", "unit-row", null, host);
          const name = h("div", "name", covered ? route(key.slice(3)) : key === "untested" ? "Route found, not yet tested" : "No permitted route", row);
          h("small", null, covered ? "verified and permitted" : key === "untested" ? "not crawled" : "gated, disallowed or not found", name);
          h("div", "n", String(rows.length), row);
          const cells = h("div", "cells", null, row);
          rows.forEach((r) => {
            const has = bySlug[r.company], partial = !covered && has;
            const cell = has ? link(cells, "", `company.html?c=${encodeURIComponent(r.company)}`) : h("span", null, null, cells);
            cell.className = "unit" + (covered ? "" : partial ? " part" : " none");
            cell.style.setProperty("--i", i++);
            const what = covered ? `covered by ${route(r.route)}` : partial ? "partial data from one crawl; the route is recorded as gated" : "no permitted route";
            cell.setAttribute("aria-label", `${r.name}, registry rank ${r.rank}: ${what}`);
            const show = (evt) => A.showTip(evt, (t) => { h("div", "t", r.name, t); h("div", null, `Registry rank ${r.rank}. ${titleCase(what)}.`, t); if (has) h("div", "k", `${n(has.open_postings)} open postings`, t); (r.routes || []).forEach((x) => h("div", "k", `${route(x.ats)}: ${x.status}`, t)); if (!(r.routes || []).length) h("div", "k", "No route found", t); });
            cell.addEventListener("pointermove", show); cell.addEventListener("pointerleave", A.hideTip);
            if (has) { cell.addEventListener("focus", () => { const b = cell.getBoundingClientRect(); show({ clientX: b.right, clientY: b.bottom }); }); cell.addEventListener("blur", A.hideTip); }
          });
        });
        host.classList.add("play");
        const extra = companies.filter((x) => { const r = reg.find((y) => y.company === x.company); return r && r.coverage !== "ok"; });
        const p = h("p", "cap", "A filled square is a company with a verified route; a ring is a company the crawler cannot read. Each covered square opens that company's profile, and the registry table below lists every route and its status.", host.parentElement);
        p.style.marginTop = "0.6rem";
        if (extra.length) h("p", "cap", `${extra.map((x) => x.name).join(", ")} ${extra.length === 1 ? "is" : "are"} half-filled: one crawl returned part of the listing before the host began refusing requests, so ${extra.length === 1 ? "it has" : "they have"} data but no permitted route.`, host.parentElement);
      } else A.empty(host, { title: "Registry coverage is unavailable for this build", text: ["The registry file was not found when the site was built."] });

      /* headline counts: figure, what it counts, how to read it */
      const tiles = $("tiles"), rd = companies.reduce((a, x) => a + (x.rd_open || 0), 0), share = c.postings_tracked ? c.postings_with_description / c.postings_tracked : null;
      stat(tiles, n(c.postings_open), "open postings", `Present on the latest crawl of ${plural(c.companies_with_data, "company", "companies")}. ${n(c.postings_closed)} closed since tracking began.`);
      stat(tiles, n(c.postings_with_description), "with the description analysed", `${A.pct(share)} of tracked postings. The rest are known by title and location only until their detail page is fetched.`);
      stat(tiles, n(rd), "tagged as R&D roles", "Research, clinical development and related functions, by rule from the job title. The rules are machine-made and lightly validated.");
      stat(tiles, n(d), d === 1 ? "crawl day" : "crawl days", d < 56 ? "Through " + A.niceDate(meta.data_through) + ". Durations and trends stay empty until weeks of daily crawls exist." : "Through " + A.niceDate(meta.data_through) + ".");

      /* hiring now: pooled function counts and modality shares need each company's detail file */
      Promise.all(companies.map((x) => A.getJSON(`data/company/${x.company}.json`).catch(() => null))).then((details) => {
        const byCo = {}; details.forEach((x) => { if (x) byCo[x.company] = x; });
        const fTot = {}, mTot = {}, mLab = {}; let open = 0;
        companies.forEach((x) => { open += x.open_postings; const dd = byCo[x.company]; if (!dd) return; dd.function_mix.forEach((r) => { fTot[r.function] = (fTot[r.function] || 0) + r.postings; }); dd.concepts.filter((r) => r.facet === "modality").forEach((r) => { mTot[r.concept_id] = (mTot[r.concept_id] || 0) + r.postings; mLab[r.concept_id] = r.label; }); });
        const fOrder = Object.keys(fTot).sort((a, b) => (a === "other") - (b === "other") || fTot[b] - fTot[a]);
        A.barChart($("ov-function"), { labelHeader: "Function", valueHeader: "Open postings", labelWidth: "12rem", items: fOrder.map((f) => ({ label: fn(f), value: fTot[f], note: A.pct(fTot[f] / (open || 1)) + " of open postings" })) });
        A.barChart($("ov-modality"), { labelHeader: "Modality", valueHeader: "Share of open postings", valueFormat: A.pct, labelWidth: "12rem", items: Object.keys(mTot).sort((a, b) => mTot[b] - mTot[a]).slice(0, 12).map((m) => ({ label: mLab[m], value: mTot[m] / (open || 1), note: `${n(mTot[m])} open postings` })) });
        /* small multiples: same functions, same order, same scale in every panel */
        const sm = $("ov-sm"), more = $("ov-sm-more"), shown = fOrder.slice(0, 8), ranked = companies.slice().sort((a, b) => b.open_postings - a.open_postings);
        const scale = Math.max(0.01, ...ranked.map((x) => Math.max(0, ...((byCo[x.company] || {}).function_mix || []).map((r) => r.postings / (x.open_postings || 1)))));
        const draw = (limit) => {
          sm.replaceChildren();
          ranked.slice(0, limit).forEach((x) => {
            const dd = byCo[x.company]; if (!dd) return;
            const panel = h("div", "sm-panel", null, sm), hh = h("h3", null, null, panel), a = link(hh, x.name, `company.html?c=${encodeURIComponent(x.company)}`); a.title = x.name;
            h("div", "n", `${n(x.open_postings)} open postings`, panel);
            const mix = Object.fromEntries(dd.function_mix.map((r) => [r.function, r.postings]));
            shown.forEach((f) => { const v = (mix[f] || 0) / (x.open_postings || 1), row = h("div", "hbar", null, panel); h("span", "hl", FUNCTION_SHORT[f] || titleCase(f), row); const tr = h("span", "ht", null, row), bar = h("i", null, null, tr); bar.style.setProperty("--f", (v / scale).toFixed(4)); h("span", "hv", A.pct(v), tr);
              row.addEventListener("pointermove", (evt) => A.showTip(evt, (t) => { h("div", "t", `${x.name}: ${fn(f)}`, t); const r = h("div", "row", null, t); h("span", "k", "Share of open postings", r); h("b", null, A.pct(v), r); h("div", "k", `${n(mix[f] || 0)} of ${n(x.open_postings)} postings`, t); })); row.addEventListener("pointerleave", A.hideTip); });
            if ((x.top_modalities || []).length) h("p", "mods", "Most mentioned modalities: " + x.top_modalities.join(", ").toLowerCase(), panel);
          });
          more.replaceChildren();
          if (ranked.length > limit) { const b = h("button", "btn", `Show all ${ranked.length} companies`, more); b.type = "button"; b.addEventListener("click", () => draw(ranked.length)); }
        };
        draw(window.innerWidth < 640 ? 6 : 12);
      }).catch(fail);

      A.dataTable($("companies"), { sortKey: "open_postings", pageSize: 20, noun: "companies", stickyFirst: true, search: { keys: ["name", "top_site"], label: "Find a company", placeholder: "Company or site" }, rows: companies, columns: [
        { key: "name", label: "Company", cls: "name", w: "16rem", render: (td, r) => link(td, r.name, `company.html?c=${encodeURIComponent(r.company)}`) },
        { key: "open_postings", label: "Open", num: true, format: n }, { key: "rd_open", label: "R&D open", num: true, format: n },
        { key: "with_description", label: "Description analysed", num: true, format: n },
        { key: "new_28d", label: "New, 28 days", num: true, format: n }, { key: "closed_total", label: "Closed", num: true, format: n },
        { key: "median_days", label: "Median days open", num: true, format: A.fmtNum },
        { key: "hhi", label: "Site concentration", num: true, format: (v) => v.toFixed(2) }, { key: "top_site", label: "Largest hub", w: "12rem" },
        { label: "Most mentioned modalities", w: "20rem", render: (td, r) => { td.textContent = (r.top_modalities || []).join(", ") || "–"; } },
      ] });
      A.dataTable($("coverage"), { pageSize: 25, sortKey: "rank", sortDir: 1, noun: "companies", stack: true, search: { keys: ["name", "coverage", "route"], label: "Find a company or route", placeholder: "Company, route or status" }, rows: health.registry || [], empty: "Registry coverage is unavailable for this build.", columns: [
        { key: "rank", label: "Rank", num: true, w: "4rem", stackLabel: true }, { key: "name", label: "Company", cls: "name", render: (td, r) => { if (bySlug[r.company]) link(td, r.name, `company.html?c=${encodeURIComponent(r.company)}`); else td.textContent = r.name; } },
        { key: "coverage", label: "Coverage", render: (td, r) => A.badge(td, r.coverage, r.coverage === "ok" ? "Covered" : titleCase(r.coverage)) },
        { key: "route", label: "Route in use", format: route },
        { label: "Open postings", num: true, render: (td, r) => { td.textContent = bySlug[r.company] ? n(bySlug[r.company].open_postings) : "–"; } },
        { label: "Every known route", render: (td, r) => { td.textContent = (r.routes || []).map((x) => `${route(x.ats)}: ${x.status}`).join("; ") || "None found"; } },
      ] });
      A.dataTable($("health"), { sortKey: "name", sortDir: 1, pageSize: 20, noun: "companies", stack: true, search: { keys: ["name", "ats", "status"], label: "Find a company", placeholder: "Company, route or status" }, rows: health.latest || [], empty: "No crawl has been recorded.", columns: [
        { key: "name", label: "Company", cls: "name", w: "16rem" }, { key: "ats", label: "Route", format: route }, { key: "crawl_date", label: "Last crawl", format: A.niceDate, cls: "nowrap" },
        { key: "status", label: "Status", render: (td, r) => A.badge(td, r.status, titleCase(r.status)) },
        { key: "fetched", label: "Fetched", num: true, format: n }, { key: "reported_total", label: "Reported total", num: true, format: n },
        { key: "details_pending", label: "Descriptions pending", num: true, format: n }, { key: "requests", label: "Requests", num: true, format: n },
        { label: "Complete days of all", num: true, render: (td, r) => { const dd = r.days_by_status || {}, ok = dd.complete || 0, all = Object.values(dd).reduce((a, b) => a + b, 0); td.textContent = `${ok} of ${all}`; } },
      ] });
      void latest;
      const alerts = (explorer.alerts || []).filter((a) => a.alert), ah = $("alerts");
      if (alerts.length) A.dataTable(ah, { rows: alerts, columns: alertColumns(explorer) });
      else A.empty(ah, { title: (explorer.alerts || []).length ? "No alerts" : "No shift tests yet", text: [(explorer.alerts || []).length ? "Tests ran and nothing cleared the alert thresholds." : `The record has ${plural(d, "crawl day")}. A test compares a recent window of new postings with a baseline window and needs at least 20 new postings in each, so there is nothing to compare yet.`] });
    }).catch(fail);
  }
  function alertColumns(explorer) {
    const names = Object.fromEntries((explorer.companies || []).map((c) => [c.company, c.name]));
    return [
      { key: "company", label: "Company", cls: "name", format: (v) => names[v] || v }, { key: "facet", label: "Facet", format: titleCase },
      { key: "concept_id", label: "Concept", render: (td, r) => { td.textContent = explorer.labels[`${r.facet}:${r.concept_id}`] || r.concept_id; } },
      { key: "direction", label: "Direction", format: titleCase }, { key: "share_baseline", label: "Baseline share", num: true, format: A.pct },
      { key: "share_recent", label: "Recent share", num: true, format: A.pct }, { key: "rate_ratio", label: "Rate ratio", num: true, format: (v) => v.toFixed(2) },
      { key: "k_recent", label: "Recent mentions", num: true, format: n }, { key: "q_value", label: "q", num: true, format: (v) => (v < 0.001 ? "<0.001" : v.toFixed(3)) },
    ];
  }

  function company() {
    Promise.all([A.getJSON("data/companies.json"), A.getJSON("data/crawl_health.json"), A.getJSON("data/meta.json")]).then(([companies, health, meta]) => {
      const sel = $("co-select");
      companies.sort((a, b) => a.name.localeCompare(b.name));
      if (!companies.length) { A.empty(document.querySelector("main"), { title: "No company has data in this build" }); return; }
      const want = param("c");
      fillSelect(sel, companies.map((c) => ({ value: c.company, label: c.name })), companies.some((c) => c.company === want) ? want : companies[0].company);
      const draw = () => {
        const summary = companies.find((c) => c.company === sel.value);
        if (!summary) return;
        history.replaceState(null, "", `company.html?c=${encodeURIComponent(sel.value)}`);
        A.getJSON(`data/company/${sel.value}.json`).then((d) => drawCompany(summary, d, (health.latest || []).find((r) => r.company === sel.value), (health.registry || []).find((r) => r.company === sel.value), meta)).catch(fail);
      };
      sel.addEventListener("change", draw);
      draw();
    }).catch(fail);
  }
  function drawCompany(s, d, crawl, reg, meta) {
    const days = meta.counts.crawl_days;
    document.title = `${s.name} · Pharma Talent Atlas`;
    $("co-title").textContent = s.name;
    $("co-lede").textContent = `${n(s.open_postings)} open postings on ${A.niceDate(s.last_crawl)}. Tracked since ${A.niceDate(s.first_crawl)}.`;
    const tiles = $("co-tiles"); tiles.replaceChildren();
    stat(tiles, n(s.open_postings), "open postings", `${n(s.rd_open)} of them tagged as R&D roles.`);
    stat(tiles, `${n(s.with_description)}`, "description analysed", `${A.pct(s.open_postings ? s.with_description / s.open_postings : null)} of open postings.`);
    stat(tiles, n(s.new_28d), "new in the last 28 days", days < 2 ? "Countable from the second crawl day." : "First seen after the first crawl; reposts excluded.");
    stat(tiles, s.median_days == null ? "–" : A.fmtNum(s.median_days), "median days open", s.median_days == null ? "No estimate yet: it needs observed closures." : "Kaplan–Meier estimate; a closure is not a hire.");
    const facts = $("co-facts"); facts.replaceChildren();
    const fact = (k, build) => { const row = h("div", null, null, facts); h("dt", null, k, row); build(h("dd", null, null, row)); };
    if (reg) fact("Registry rank", (dd) => { dd.textContent = String(reg.rank); });
    if (crawl) {
      fact("Route in use", (dd) => { dd.textContent = route(crawl.ats); });
      fact("Latest crawl", (dd) => { A.badge(dd, crawl.status, `${titleCase(crawl.status)}, ${A.niceDate(crawl.crawl_date)}`); });
      fact("Fetched", (dd) => { dd.textContent = `${n(crawl.fetched)} of ${n(crawl.reported_total)} reported; ${n(crawl.details_pending)} descriptions pending`; });
    }
    if (reg && reg.coverage !== "ok") fact("Coverage", (dd) => { dd.textContent = "No permitted route. The data here comes from a crawl that was cut short and is partial."; });
    const total = s.open_postings || 1;
    A.barChart($("co-function"), { labelHeader: "Function", valueHeader: "Open postings", labelWidth: "12rem", items: d.function_mix.map((r) => ({ label: fn(r.function), value: r.postings, note: A.pct(r.postings / total) + " of open postings" })) });
    A.barChart($("co-seniority"), { labelHeader: "Seniority", valueHeader: "Open postings", labelWidth: "8rem", items: d.seniority_mix.map((r) => ({ label: titleCase(r.seniority), value: r.postings, note: A.pct(r.postings / total) + " of open postings" })) });
    const concept = (facet, k) => d.concepts.filter((r) => r.facet === facet).sort((a, b) => b.postings - a.postings).slice(0, k).map((r) => ({ label: r.label, value: r.share, note: `${n(r.postings)} open postings` }));
    const noText = { title: "No tagged postings", text: ["No open posting of this company mentions a concept from this list, or its descriptions have not been fetched yet."] };
    A.barChart($("co-modality"), { valueFormat: A.pct, labelHeader: "Modality", valueHeader: "Share of open postings", items: concept("modality", 12), empty: noText });
    A.barChart($("co-skill"), { valueFormat: A.pct, labelHeader: "Skill", valueHeader: "Share of open postings", items: concept("skill", 15), empty: noText });
    A.barChart($("co-ta"), { valueFormat: A.pct, labelHeader: "Therapeutic area", valueHeader: "Share of open postings", items: concept("therapeutic_area", 10), empty: noText });
    const hs = d.hub_summary || {};
    $("co-hub-sub").textContent = hs.hhi != null ? `${n(hs.n_sites)} sites. Concentration index (HHI) ${hs.hhi.toFixed(2)}, which is what about ${Number(hs.effective_sites).toFixed(1)} equally sized sites would give. Multi-location postings are split evenly.` : "No location data for this company.";
    A.barChart($("co-hubs"), { valueFormat: A.pct, labelHeader: "Site", valueHeader: "Share of postings", labelWidth: "12rem", items: d.hubs.map((r) => ({ label: r.site, value: r.share, note: `${A.fmtNum(r.postings)} postings` })), empty: { title: "No location data", text: ["This source does not give a usable location for its postings."] } });
    A.dataTable($("co-similar"), { rows: d.similar, empty: "Needs at least two companies with tagged postings.", columns: [
      { key: "rank", label: "Rank", num: true, w: "4rem" }, { key: "other_name", label: "Company", cls: "name", render: (td, r) => link(td, r.other_name, `company.html?c=${encodeURIComponent(r.other)}`) },
      { key: "similarity", label: "Cosine similarity", num: true, format: (v) => v.toFixed(3) }] });
    const stock = $("co-stock");
    if (d.stock_flow.length > 1) A.lineChart(stock, { x: "date", yLabel: "Open postings", yMin: 0, series: [{ name: "Open postings", points: d.stock_flow.map((r) => [r.date, r.stock]) }] });
    else { stock.replaceChildren(); A.ghost(stock, { height: 200, yTicks: ["0", "", "", ""], xTicks: [A.niceDate(s.first_crawl), "", "", "8 weeks on"], title: d.stock_flow.length ? `${n(d.stock_flow[0].stock)} open on ${A.niceDate(d.stock_flow[0].date)}` : "No crawl yet", text: ["One crawl day gives one point. The line starts with the second crawl."] }); }
    const weeks = {};
    d.velocity.forEach((r) => { const w = (weeks[r.week] = weeks[r.week] || { n: 0, c: 0 }); w.n += r.new_postings; w.c += r.closed_postings; });
    const wk = Object.keys(weeks).sort(), need = NEEDS.flow(days);
    A.lineChart($("co-flow"), { x: "date", xLabel: "Week starting", yLabel: "Postings", yMin: 0, ghost: { height: 200, yTicks: ["0", "", "", ""], xTicks: ["Week 1", "", "", "Week 8"], title: need.title, text: need.text }, series: [
      { name: "New", points: wk.map((w) => [w, weeks[w].n]) }, { name: "Closed", points: wk.map((w) => [w, weeks[w].c]) }] });
    const nd = NEEDS.duration(days);
    A.lineChart($("co-survival"), { x: "number", step: true, yMin: 0, yMax: 1, yFormat: A.pct, xLabel: "Days since posting", yLabel: "Still open",
      ghost: { height: 200, yTicks: ["0%", "25%", "50%", "75%", "100%"], xTicks: ["0", "30", "60", "90"], xLabel: "Days since posting", title: nd.title, text: nd.text },
      series: [{ name: "Still open", points: d.survival.length ? [[0, 1]].concat(d.survival.map((r) => [r.t, r.survival])) : [] }] });
    A.barChart($("co-terms"), { labelHeader: "Term", valueHeader: "z-score", labelWidth: "12rem", empty: { title: "No term statistics in this build", text: ["Term statistics need description text, which is read at crawl time and not stored in the repository. This build was made without it."] },
      items: d.terms.slice(0, 25).map((r) => ({ label: r.term, value: r.z, note: `${n(r.count_group)} uses here, ${n(r.count_rest)} elsewhere` })) });
    A.fitTables();
  }

  function explorer() {
    Promise.all([A.getJSON("data/explorer.json"), A.getJSON("data/meta.json")]).then(([ex, meta]) => {
      const facetSel = $("ex-facet"), coSel = $("ex-company"), days = meta.counts.crawl_days;
      fillSelect(coSel, [{ value: "(all)", label: "All companies" }].concat(ex.companies.map((c) => ({ value: c.company, label: c.name })).sort((a, b) => a.label.localeCompare(b.label))), "(all)");
      const need = NEEDS.flow(days);
      /* colour follows the entity: the series set and its order come from all companies pooled,
         so a function or concept keeps its colour whichever company is selected */
      const globalTop = (facet) => {
        const totals = {};
        if (facet === "function") ex.velocity.filter((r) => r.company === "(all)").forEach((r) => { totals[r.function] = (totals[r.function] || 0) + r.new_postings; });
        else ex.demand.filter((r) => r.facet === facet && r.company === "(all)").forEach((r) => { totals[r.concept_id] = (totals[r.concept_id] || 0) + r.mentions; });
        return Object.keys(totals).sort((a, b) => totals[b] - totals[a]).slice(0, A.MAX_SERIES);
      };
      const draw = () => {
        const facet = facetSel.value, co = coSel.value, top = globalTop(facet);
        let series = [], latest = [], lastWeek = null;
        if (facet === "function") {
          const rows = ex.velocity.filter((r) => r.company === co), all = [...new Set(rows.map((r) => r.function))];
          lastWeek = rows.map((r) => r.week).sort().pop();
          series = top.map((f, i) => ({ name: fn(f), colorIndex: i, points: rows.filter((r) => r.function === f).map((r) => [r.week, r.new_postings]) }));
          latest = all.map((f) => ({ label: fn(f), value: (rows.find((r) => r.function === f && r.week === lastWeek) || {}).new_postings || 0 })).sort((a, b) => b.value - a.value);
          $("ex-title").textContent = "New postings per week by function";
          $("ex-sub").textContent = `The ${top.length || 8} functions with the most new postings across all companies. A function keeps its colour whichever company is selected.`;
          A.barChart($("ex-bars"), { items: latest, labelWidth: "12rem", labelHeader: "Function", valueHeader: lastWeek ? `New postings, week of ${A.niceDate(lastWeek)}` : "New postings", empty: need });
        } else {
          const rows = ex.demand.filter((r) => r.facet === facet && r.company === co), all = [...new Set(rows.map((r) => r.concept_id))];
          lastWeek = rows.map((r) => r.period_start).sort().pop();
          const lab = (c) => ex.labels[`${facet}:${c}`] || c;
          series = top.map((c, i) => ({ name: lab(c), colorIndex: i, points: rows.filter((r) => r.concept_id === c).map((r) => [r.period_start, r.share]) }));
          latest = all.map((c) => { const r = rows.find((x) => x.concept_id === c && x.period_start === lastWeek); return { label: lab(c), value: r ? r.share : 0, note: r ? `${n(r.mentions)} of ${n(r.new_postings)} new postings` : "0 mentions" }; }).sort((a, b) => b.value - a.value);
          $("ex-title").textContent = `Share of new postings that mention each ${titleCase(facet).toLowerCase()}`;
          $("ex-sub").textContent = `The ${top.length || 8} most mentioned across all companies; a posting can mention several. A concept keeps its colour whichever company is selected.`;
          A.barChart($("ex-bars"), { items: latest, valueFormat: A.pct, labelWidth: "12rem", labelHeader: "Concept", valueHeader: lastWeek ? `Share, week of ${A.niceDate(lastWeek)}` : "Share", empty: need });
        }
        A.lineChart($("ex-chart"), { x: "date", xLabel: "Week starting", series, yFormat: facet === "function" ? A.fmtNum : A.pct, yMin: 0, yLabel: facet === "function" ? "New postings" : "Share",
          ghost: { yTicks: facet === "function" ? ["0", "", "", "", ""] : ["0%", "", "", "", ""], xTicks: ["Week 1", "Week 4", "Week 8", "Week 12"], xLabel: "Week starting", title: need.title, text: need.text.concat(["The controls above already work; this frame fills in as weeks accumulate."]) } });
      };
      facetSel.addEventListener("change", draw); coSel.addEventListener("change", draw);
      draw();
      A.redraws.push(draw);
      const ah = $("ex-alerts");
      if ((ex.alerts || []).length) A.dataTable(ah, { pageSize: 25, noun: "tests", stickyFirst: true, rows: ex.alerts, columns: alertColumns(ex).concat([{ key: "alert", label: "Alert", render: (td, r) => { if (r.alert) A.badge(td, "alert", "Alert"); else td.textContent = "–"; } }]) });
      else A.empty(ah, { title: "No shift tests yet", text: [`The record has ${plural(days, "crawl day")}. Each test compares a recent window of new postings with a baseline window and needs at least 20 new postings in each.`, "Full windows (the last 28 days against the 84 before) start after 16 weeks; until then the record is split into thirds."] });
    }).catch(fail);
  }

  function survival() {
    Promise.all([A.getJSON("data/survival.json"), A.getJSON("data/meta.json")]).then(([sv, meta]) => {
      const sel = $("sv-group"), days = meta.counts.crawl_days, nd = NEEDS.duration(days);
      const draw = () => {
        const g = sel.value, rows = sv.summary.filter((r) => r.group_type === g).sort((a, b) => b.n - a.n);
        const top = rows.slice(0, A.MAX_SERIES), gname = (r) => (g === "company" ? r.name : g === "function" ? fn(r.group) : titleCase(r.group));
        $("sv-sub").textContent = rows.length ? `The ${top.length} largest of ${rows.length} groups with at least 20 postings and one closure. Step curves start at 100% on day 0.` : "One step curve per group, starting at 100% on day 0.";
        A.lineChart($("sv-chart"), { x: "number", step: true, yMin: 0, yMax: 1, yFormat: A.pct, xLabel: "Days since posting", yLabel: "Still open",
          ghost: { height: 280, yTicks: ["0%", "25%", "50%", "75%", "100%"], xTicks: ["0", "30", "60", "90", "120"], xLabel: "Days since posting", title: nd.title, text: nd.text },
          series: top.map((r) => ({ name: gname(r), points: [[0, 1]].concat((sv.curves[`${g}:${r.group}`] || []).map((p) => [p.t, p.survival])) })) });
        const t = sv.tests[`logrank_${g}`], T = sv.tests;
        $("sv-test").textContent = (t ? `Log-rank test across ${t.groups} groups: chi-square ${t.statistic.toFixed(1)} on ${t.dof} degrees of freedom, p ${t.p_value < 0.001 ? "below 0.001" : "= " + t.p_value.toFixed(3)}. ` : "No log-rank test yet: it needs at least two groups with observed closures. ") +
          `${n(T.n_usable)} of ${n(T.n_postings)} postings are usable. ${n(T.n_excluded_unknown_origin)} are excluded because they were already open at the first crawl and their source gives no posting date.`;
        const host = $("sv-table");
        if (rows.length) A.dataTable(host, { rows, sortKey: "n", noun: "groups", stickyFirst: true, columns: [
          { key: "group", label: titleCase(g), cls: "name", render: (td, r) => { td.textContent = gname(r); } },
          { key: "n", label: "Postings", num: true, format: n }, { key: "events", label: "Closures", num: true, format: n }, { key: "left_truncated", label: "Entered late", num: true, format: n },
          { key: "q25_days", label: "25% closed by day", num: true }, { key: "median_days", label: "Median days", num: true },
          { key: "s30", label: "Open at 30 days", num: true, format: A.pct }, { key: "s60", label: "Open at 60 days", num: true, format: A.pct }, { key: "s90", label: "Open at 90 days", num: true, format: A.pct }] });
        else { host.replaceChildren(); A.empty(host, { title: "No group has an estimate yet", text: ["A row appears for each group once it has at least 20 postings and one observed closure."] }); }
      };
      sel.addEventListener("change", draw); draw();
      A.redraws.push(draw);
    }).catch(fail);
  }

  function terms() {
    A.getJSON("data/terms.json").then((tm) => {
      const typeSel = $("tm-type"), groupSel = $("tm-group");
      const label = (type, g) => (type === "company" ? tm.names[g] || g : fn(g));
      const noTerms = { title: "No term statistics in this build", text: ["Term statistics need description text, which is read at crawl time and is not stored in the repository. This build was made from the committed data without it.", "They also need at least two groups with five descriptions each."] };
      const fill = () => { const type = typeSel.value; const groups = Object.keys(tm.groups).filter((k) => k.startsWith(type + ":")).map((k) => k.slice(type.length + 1)); fillSelect(groupSel, groups.length ? groups.map((g) => ({ value: g, label: label(type, g) })).sort((a, b) => a.label.localeCompare(b.label)) : [{ value: "", label: "No groups in this build" }]); groupSel.disabled = !groups.length; };
      const draw = () => {
        const rows = tm.groups[`${typeSel.value}:${groupSel.value}`] || [];
        $("tm-title").textContent = groupSel.value ? `Top terms for ${label(typeSel.value, groupSel.value)}` : "Top terms";
        A.barChart($("tm-chart"), { labelHeader: "Term", valueHeader: "z-score", labelWidth: "12rem", empty: noTerms,
          items: rows.map((r) => ({ label: r.term, value: r.z, note: `${n(r.count_group)} uses in this group, ${n(r.count_rest)} elsewhere` })) });
      };
      typeSel.addEventListener("change", () => { fill(); draw(); }); groupSel.addEventListener("change", draw);
      fill(); draw();
      const th = $("tm-topics");
      if ((tm.topics || []).length) A.dataTable(th, { rows: tm.topics, sortKey: "share", columns: [
        { key: "topic", label: "Topic", num: true, w: "4rem" }, { key: "share", label: "Mean weight", num: true, format: A.pct }, { key: "terms", label: "Top terms" }] });
      else A.empty(th, { title: "Topic model not fitted", text: ["It needs at least 60 descriptions, and this build was made without description text."] });
      const ev = tm.classifier_eval || {}, rows = [];
      const gold = ev.gold_rules || {};
      if (gold.function) rows.push({ what: "Function family, rules against gold titles", n: gold.n, accuracy: gold.function.accuracy, macro_f1: gold.function.macro_f1 });
      if (gold.seniority) rows.push({ what: "Seniority, rules against gold titles", n: gold.n, accuracy: gold.seniority.accuracy, macro_f1: gold.seniority.macro_f1 });
      const cv = ev.silver_cv || {};
      if (cv.accuracy != null) rows.push({ what: `Text model against rule labels (${cv.cv})`, n: cv.n, accuracy: cv.accuracy, macro_f1: cv.macro_f1 });
      const eh = $("tm-eval");
      if (rows.length) A.dataTable(eh, { rows, columns: [{ key: "what", label: "Evaluation", cls: "name" }, { key: "n", label: "Items", num: true, format: n }, { key: "accuracy", label: "Accuracy", num: true, format: A.pct }, { key: "macro_f1", label: "Macro F1", num: true, format: (v) => v.toFixed(3) }] });
      else A.empty(eh, { title: "No evaluation in this build" });
      if (gold.function && gold.function.per_class) {
        const pc = Object.entries(gold.function.per_class).filter(([, v]) => v.support > 0).map(([k, v]) => ({ k, ...v }));
        const wrap = h("div", null, null, eh); wrap.style.marginTop = "1.25rem";
        h("p", "cap", "Function family by class, rules against gold titles. Classes with a handful of titles cannot support a reliable figure.", wrap).style.marginBottom = "0.6rem";
        A.dataTable(h("div", null, null, wrap), { rows: pc, sortKey: "support", columns: [{ key: "k", label: "Function", cls: "name", format: fn }, { key: "support", label: "Gold titles", num: true }, { key: "precision", label: "Precision", num: true, format: (v) => v.toFixed(2) }, { key: "recall", label: "Recall", num: true, format: (v) => v.toFixed(2) }, { key: "f1", label: "F1", num: true, format: (v) => v.toFixed(2) }] });
      }
    }).catch(fail);
  }

  function postings() {
    A.getJSON("data/postings.json").then((ps) => {
      const rows = ps.rows.map((r) => Object.fromEntries(ps.columns.map((c, i) => [c, r[i]])));
      rows.forEach((r) => { r.company_name = ps.names[r.company] || r.company; r._t = (r.title || "").toLowerCase() + " " + (r.modalities || "").toLowerCase(); r.place = [r.city, r.country].filter(Boolean).join(", "); });
      const companies = [...new Set(rows.map((r) => r.company))].map((c) => ({ value: c, label: ps.names[c] || c })).sort((a, b) => a.label.localeCompare(b.label));
      const functions = [...new Set(rows.map((r) => r.function).filter(Boolean))].sort().map((f) => ({ value: f, label: fn(f) }));
      fillSelect($("ps-company"), [{ value: "", label: "All companies" }].concat(companies), param("c") || "");
      fillSelect($("ps-function"), [{ value: "", label: "All functions" }].concat(functions), "");
      const safe = (u) => (/^https?:\/\//i.test(u || "") ? u : null);
      const table = A.dataTable($("ps-table"), { pageSize: 50, sortKey: "first_seen", noun: "postings", stack: "inline", rows: [], empty: "No posting matches these filters.", columns: [
        { key: "title", label: "Title", w: "28%", cls: "name", render: (td, r) => { const u = safe(r.apply_url); if (u) { const a = link(td, r.title || "Untitled", u); a.rel = "noopener noreferrer"; a.target = "_blank"; } else td.textContent = r.title || "Untitled"; } },
        { key: "company_name", label: "Company" }, { key: "function", label: "Function", format: fn }, { key: "seniority", label: "Seniority", format: titleCase },
        { key: "place", label: "Location", format: (v) => v || "–" }, { key: "first_seen", label: "First seen", format: A.niceDate, cls: "nowrap" }, { key: "last_seen", label: "Last seen", format: A.niceDate, cls: "nowrap" },
        { key: "status", label: "Status", format: titleCase }, { key: "modalities", label: "Modalities", format: (v) => v || "–" }] });
      const apply = () => {
        const q = $("ps-q").value.trim().toLowerCase(), c = $("ps-company").value, f = $("ps-function").value, s = $("ps-status").value;
        const out = rows.filter((r) => (!q || r._t.includes(q)) && (!c || r.company === c) && (!f || r.function === f) && (!s || r.status === s));
        table.redraw(out);
        const pc = $("ps-count"); pc.replaceChildren(); h("b", null, n(out.length), pc); pc.appendChild(document.createTextNode(` of ${n(rows.length)} postings match. Newest first; select a column heading to re-sort.`));
      };
      ["ps-q", "ps-company", "ps-function", "ps-status"].forEach((id) => $(id).addEventListener("input", apply));
      apply();
      if (ps.truncated) h("div", "caveat", `Showing the ${n(ps.rows.length)} most recent of ${n(ps.total)} postings; the full table is on the Downloads page.`, $("ps-table"));
    }).catch(fail);
  }

  function downloads() {
    A.getJSON("data/downloads.json").then((list) => {
      const size = (v) => (v >= 1048576 ? (v / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(v / 1024)) + " KB");
      A.dataTable($("dl-table"), { rows: list, stack: true, columns: [
        { key: "name", label: "Table", cls: "name", format: (v) => v.replace(/_/g, " ") }, { key: "rows", label: "Rows", num: true, format: n }, { key: "columns", label: "Columns", num: true },
        { label: "CSV", render: (td, r) => { link(td, "CSV", `downloads/${r.name}.csv`).setAttribute("download", ""); td.appendChild(document.createTextNode(`, ${size(r.csv_bytes)}`)); } },
        { label: "Parquet", render: (td, r) => { link(td, "Parquet", `downloads/${r.name}.parquet`).setAttribute("download", ""); td.appendChild(document.createTextNode(`, ${size(r.parquet_bytes)}`)); } }] });
    }).catch(fail);
  }

  /* methodology: a contents list in the gutter, built from the page's own headings */
  function methodology() {
    const toc = $("toc"), heads = document.querySelectorAll(".prose h2[id]");
    if (!toc || !heads.length) return;
    h("p", null, "On this page", toc).style.cssText = "font-weight:700;font-stretch:80%;font-size:1.15rem;padding-bottom:.4rem;border-bottom:2px solid var(--ink)";
    const ul = h("ul", null, null, toc);
    heads.forEach((hd) => { const a = link(h("li", null, null, ul), hd.textContent, "#" + hd.id); void a; });
    A.fitTables();
  }
  window.AtlasPages = { overview, company, explorer, survival, terms, postings, downloads, methodology };
})();
