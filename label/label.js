/* Blind labeling page: one item at a time, keyboard first, autosave, export.
   The same engine is used by Pharma Event Radar and Pharma Talent Atlas; everything
   project-specific is in config.js (window.LABEL_CONFIG) and sheet.json.

   BLIND BY CONSTRUCTION: this script fetches exactly two files, sheet.json (item ids and
   display fields only) and human_eval.json (aggregate status line). It never requests
   the main site's data files, and the machine's labels are not published under label/.

   Written by Claude (an AI model) at Emma Zhao's direction, 2026-12-14. */
(function () {
  "use strict";
  var CFG = window.LABEL_CONFIG;
  var KEYS = "1234567890qwertyuiop";
  var $ = function (s) { return document.querySelector(s); };
  function h(tag, attrs, kids) {
    var el = document.createElement(tag), k;
    for (k in attrs || {}) {
      if (attrs[k] === null || attrs[k] === undefined || attrs[k] === false) continue;
      if (k === "text") el.textContent = attrs[k];
      else if (k === "on") for (var ev in attrs.on) el.addEventListener(ev, attrs.on[ev]);
      else el.setAttribute(k, attrs[k] === true ? "" : attrs[k]);
    }
    (kids || []).forEach(function (c) { if (c) el.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
    return el;
  }

  /* ---- storage: every access is wrapped; a blocked localStorage only costs the autosave ---- */
  var store = {
    ok: true,
    get: function (k) { try { return window.localStorage.getItem(k); } catch (e) { this.ok = false; return null; } },
    set: function (k, v) { try { window.localStorage.setItem(k, v); return true; } catch (e) { this.ok = false; return false; } },
    del: function (k) { try { window.localStorage.removeItem(k); } catch (e) { this.ok = false; } }
  };

  (function theme() {
    var root = document.documentElement, btn = $("#theme-toggle");
    if (!btn) return;
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    var dark = function () { return root.dataset.theme ? root.dataset.theme === "dark" : mq.matches; };
    var paint = function () { btn.textContent = dark() ? "Light mode" : "Dark mode"; };
    btn.addEventListener("click", function () {
      var next = dark() ? "light" : "dark"; root.dataset.theme = next; store.set(CFG.themeKey, next); paint();
    });
    paint();
  })();

  var sheet = null, items = [], S = null, pos = 0, draft = null, active = 0, sitting = 0, toastTimer = null, toTop = false;
  var storageKey = function () { return "label:" + CFG.project + ":" + sheet.sheet_id; };

  function blankState() { return { v: 1, sheet_id: sheet.sheet_id, labeler: "", pos: 0, answers: {} }; }
  function load() {
    var raw = store.get(storageKey()), st = null;
    if (raw) { try { st = JSON.parse(raw); } catch (e) { st = null; } }
    if (!st || st.sheet_id !== sheet.sheet_id || typeof st.answers !== "object" || !st.answers) st = blankState();
    return st;
  }
  function save() {
    S.pos = pos;
    var ok = store.set(storageKey(), JSON.stringify(S));
    $("#save-state").textContent = ok ? "Saved on this device" : "Autosave is blocked in this browser: export before you close the tab";
    $("#save-state").classList.toggle("warn", !ok);
  }
  var nDone = function () { return items.filter(function (it) { return S.answers[it.item_id]; }).length; };
  function firstOpen(from) {
    for (var i = 0; i < items.length; i++) { var j = (from + i) % items.length; if (!S.answers[items[j].item_id]) return j; }
    return -1;
  }

  /* ---- fields: config fields, with "entities" expanded to one question per linked entity ---- */
  function fieldsFor(item) {
    var out = [];
    CFG.fields.forEach(function (f) {
      if (f.kind !== "entities") { out.push(f); return; }
      (item.entities || []).forEach(function (e) {
        out.push({ id: f.id + ":" + e.id, group: f.id, key: e.id, kind: "single", label: f.label.replace("{name}", e.name),
                   hint: f.hint, options: f.options, entity: e });
      });
    });
    return out;
  }
  var flagged = function () { return !!(draft.flags && draft.flags[CFG.flags[0].id]); };
  function answered(f) {
    var v = draft.values[f.id];
    return f.kind === "multi" ? Array.isArray(v) : (v !== undefined && v !== null && v !== "");
  }
  function missing(fields) {
    if (flagged()) return [];  /* the first flag ("could not open the source") makes every question optional */
    return fields.filter(function (f) { return !answered(f); });
  }

  function open(i) {
    pos = i; active = 0;
    var it = items[pos], prev = S.answers[it.item_id];
    draft = prev ? JSON.parse(JSON.stringify(prev)) : { values: {}, flags: {}, note: "" };
    render();
    if (toTop) { toTop = false; var w = $("#work"); if (w.getBoundingClientRect().top < 0) w.scrollIntoView({ block: "start" }); }
  }

  function choose(fi, opt) {
    var fields = fieldsFor(items[pos]), f = fields[fi];
    if (!f) return;
    active = fi;
    if (f.kind === "multi") {
      var cur = Array.isArray(draft.values[f.id]) ? draft.values[f.id].slice() : [];
      if (opt.none) cur = (Array.isArray(draft.values[f.id]) && cur.length === 0) ? null : [];
      else { var at = cur.indexOf(opt.v); if (at >= 0) cur.splice(at, 1); else cur.push(opt.v); }
      if (cur === null || (!opt.none && cur.length === 0)) delete draft.values[f.id]; else draft.values[f.id] = cur;
    } else {
      draft.values[f.id] = opt.v;
      if (fi < fields.length - 1) active = fi + 1;
    }
    render();
  }

  function submit() {
    var fields = fieldsFor(items[pos]), miss = missing(fields);
    if (!S.labeler) { toast("Type a labeler nickname first (top of the page)."); $("#labeler").focus(); return; }
    if (miss.length) { active = fields.indexOf(miss[0]); render(); toast("Still open: " + miss.map(function (f) { return f.label; }).join("; ")); return; }
    var keep = { values: {}, flags: {}, note: (draft.note || "").trim().slice(0, 500), t: new Date().toISOString() };
    fields.forEach(function (f) { if (answered(f)) keep.values[f.id] = draft.values[f.id]; });
    CFG.flags.forEach(function (g) { if (draft.flags[g.id]) keep.flags[g.id] = true; });
    var isNew = !S.answers[items[pos].item_id];
    S.answers[items[pos].item_id] = keep;
    if (isNew) sitting++;
    var nxt = firstOpen(pos + 1);
    if (nxt < 0) { pos = items.length; save(); render(); return; }
    pos = nxt; save(); toTop = true;
    if (isNew && sitting > 0 && sitting % 30 === 0) toast(sitting + " labelled in this sitting. A good moment to export and take a break (已完成 " + sitting + " 条，可以先导出再休息).");
    open(pos);
  }
  function skip() { var nxt = firstOpen(pos + 1); if (nxt >= 0 && nxt !== pos) { save(); toTop = true; open(nxt); } else toast("No other open item."); }
  function back() {
    var i = Math.min(pos, items.length) - 1;
    if (i < 0) { toast("This is the first item."); return; }
    save(); open(i);
    toast("Back at item " + (i + 1) + ". Change it and press Enter, or press S to return to where you were.");
  }

  function toast(msg) {
    var t = $("#toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.hidden = true; }, 6000);
  }

  /* ---- export: a JSON file named with project, nickname and date ---- */
  function exportName() {
    var d = new Date(), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return "labels_" + CFG.short + "_" + (S.labeler || "anon") + "_" + d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + ".json";
  }
  function exportData() {
    var labels = [];
    items.forEach(function (it) {
      var a = S.answers[it.item_id]; if (!a) return;
      var row = { item_id: it.item_id, labeled_at: a.t, note: a.note || "" };
      CFG.flags.forEach(function (g) { row[g.id] = !!a.flags[g.id]; });
      Object.keys(a.values).forEach(function (k) {
        var c = k.indexOf(":");
        if (c < 0) row[k] = a.values[k];
        else { var grp = k.slice(0, c); row[grp] = row[grp] || {}; row[grp][k.slice(c + 1)] = a.values[k]; }
      });
      labels.push(row);
    });
    return { schema: "human-labels/1", project: CFG.project, sheet_id: sheet.sheet_id, labeler: S.labeler,
             exported_at: new Date().toISOString(), n_items_in_sheet: items.length, n_labeled: labels.length, labels: labels };
  }
  function doExport() {
    if (!S.labeler) { toast("Type a labeler nickname first."); $("#labeler").focus(); return; }
    if (!nDone()) { toast("Nothing to export yet."); return; }
    var blob = new Blob([JSON.stringify(exportData(), null, 1) + "\n"], { type: "application/json" });
    var url = URL.createObjectURL(blob), a = h("a", { href: url, download: exportName() });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    $("#after-export").hidden = false;
    $("#export-name").textContent = exportName();
    toast("Downloaded " + exportName() + ". Next step: see “导出之后” below.");
  }

  /* ---- rendering ---- */
  function link(url, text) {
    return /^https?:\/\//i.test(url || "") ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer", id: "src-link", text: text }) : null;
  }
  function renderItem(it) {
    var box = $("#item"); box.textContent = "";
    box.appendChild(h("p", { class: "kicker", text: "Item " + (pos + 1) + " of " + items.length + (S.answers[it.item_id] ? " · already labelled (editing)" : "") }));
    box.appendChild(h("h2", { class: "item-title", text: it.title || "(no title)" }));
    var dl = h("dl", { class: "facts" });
    CFG.display.forEach(function (d) {
      var v = it[d.key];
      if (v === undefined || v === null || v === "") return;
      dl.appendChild(h("dt", { text: d.label })); dl.appendChild(h("dd", { text: String(v) }));
    });
    box.appendChild(dl);
    if (CFG.summaryKey) {
      box.appendChild(h("p", { class: "sum-label", text: CFG.summaryLabel }));
      box.appendChild(h("p", { class: "item-summary", text: it[CFG.summaryKey] || CFG.summaryEmpty }));
    }
    if (CFG.itemNote) box.appendChild(h("p", { class: "item-note", text: CFG.itemNote }));
    if (it.entities && it.entities.length) {
      box.appendChild(h("p", { class: "sum-label", text: "Linked entities (found by the pipeline's name matcher)" }));
      box.appendChild(h("p", { class: "chips" }, it.entities.map(function (e) { return h("span", { class: "chip", text: e.name + " · " + e.type }); })));
    } else if (CFG.fields.some(function (f) { return f.kind === "entities"; })) {
      box.appendChild(h("p", { class: "item-note", text: "No linked entity: there is no polarity question for this item." }));
    }
    var a = link(it.url, CFG.linkLabel);
    box.appendChild(h("p", { class: "src" }, a ? [a, h("span", { class: "key", text: "L" })] : [h("span", { text: "No source link stored." })]));
  }
  function renderFields(it) {
    var box = $("#fields"); box.textContent = "";
    var fields = fieldsFor(it);
    if (active >= fields.length) active = fields.length - 1;
    fields.forEach(function (f, fi) {
      var v = draft.values[f.id];
      var sec = h("section", { class: "field" + (fi === active ? " active" : "") + (answered(f) ? " done" : ""), "aria-label": f.label });
      sec.appendChild(h("h3", {}, [h("span", { class: "fnum", text: String(fi + 1) }), f.label,
        f.kind === "multi" ? h("small", { text: " choose every one that applies" }) : null]));
      if (f.hint) sec.appendChild(h("p", { class: "fhint", text: f.hint }));
      var ol = h("ol", { class: "opts" + (f.options.length > 6 ? " long" : "") });
      f.options.forEach(function (o, oi) {
        var on = f.kind === "multi" ? (o.none ? (Array.isArray(v) && v.length === 0) : (Array.isArray(v) && v.indexOf(o.v) >= 0)) : v === o.v;
        ol.appendChild(h("li", {}, [h("button", {
          type: "button", class: "opt" + (on ? " on" : ""), "aria-pressed": on ? "true" : "false",
          on: { click: function () { choose(fi, o); } }
        }, [h("span", { class: "key", text: KEYS[oi].toUpperCase() }), h("span", { class: "olabel", text: o.label }),
            o.def ? h("span", { class: "odef", text: o.def }) : null])]));
      });
      sec.appendChild(ol);
      sec.addEventListener("click", function () { if (active !== fi) { active = fi; paintActive(); } });
      box.appendChild(sec);
    });
    var extra = h("section", { class: "field extras" });
    CFG.flags.forEach(function (g) {
      var id = "flag-" + g.id;
      extra.appendChild(h("p", { class: "flag" }, [h("input", { type: "checkbox", id: id, checked: !!draft.flags[g.id],
        on: { change: function (e) { draft.flags[g.id] = e.target.checked; paintSubmit(); } } }),
        h("label", { for: id }, [h("span", { class: "key", text: g.key.toUpperCase() }), g.label])]));
    });
    extra.appendChild(h("p", { class: "note-row" }, [h("label", { for: "note" }, [h("span", { class: "key", text: "N" }), "Note (optional; no names of people)"]),
      h("input", { type: "text", id: "note", maxlength: "500", value: draft.note || "", autocomplete: "off",
        on: { input: function (e) { draft.note = e.target.value; } } })]));
    box.appendChild(extra);
    paintSubmit();
  }
  function showActive() {  /* keep the question being answered on screen */
    var act = document.querySelector("#fields .field.active");
    if (act && act.scrollIntoView && active > 0) act.scrollIntoView({ block: "nearest" });
  }
  function paintActive() {
    var secs = document.querySelectorAll("#fields .field:not(.extras)");
    for (var i = 0; i < secs.length; i++) secs[i].classList.toggle("active", i === active);
    showActive();
  }
  function paintSubmit() {
    var miss = missing(fieldsFor(items[pos]));
    $("#submit").textContent = miss.length ? "Next question (Enter)" : "Submit and next (Enter)";
    $("#open-count").textContent = miss.length ? miss.length + " question" + (miss.length > 1 ? "s" : "") + " open" : "ready to submit";
  }
  function renderProgress() {
    var n = nDone(), pct = items.length ? Math.round(100 * n / items.length) : 0;
    $("#bar").style.width = pct + "%";
    $("#bar-wrap").setAttribute("aria-valuenow", String(n));
    $("#bar-wrap").setAttribute("aria-valuemax", String(items.length));
    $("#progress-text").textContent = n + " of " + items.length + " labelled (" + pct + "%)" + (sitting ? " · " + sitting + " in this sitting" : "");
    $("#export").disabled = n === 0;
  }
  function render() {
    renderProgress();
    var finished = pos >= items.length;
    $("#work").hidden = finished; $("#finished").hidden = !finished;
    if (finished) { $("#finished-n").textContent = String(nDone()); return; }
    renderItem(items[pos]); renderFields(items[pos]);
    showActive();
  }

  /* ---- keyboard ---- */
  document.addEventListener("keydown", function (e) {
    if (!sheet || e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target, typing = t && (t.tagName === "INPUT" && t.type !== "checkbox" || t.tagName === "TEXTAREA");
    if (typing) { if (e.key === "Enter" || e.key === "Escape") { t.blur(); e.preventDefault(); } return; }
    if (pos >= items.length) { if (e.key === "Backspace" || e.key.toLowerCase() === "z") { e.preventDefault(); back(); } return; }
    var fields = fieldsFor(items[pos]), k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (k === "Enter") {
      if (t && t.tagName === "BUTTON" && t.classList.contains("opt")) return;  /* Enter on a focused option presses it */
      if (t && (t.tagName === "BUTTON" || t.tagName === "A")) return;
      e.preventDefault(); submit(); return;
    }
    if (k === "Backspace" || k === "z") { e.preventDefault(); back(); return; }
    if (k === "ArrowDown") { e.preventDefault(); active = Math.min(active + 1, fields.length - 1); paintActive(); return; }
    if (k === "ArrowUp") { e.preventDefault(); active = Math.max(active - 1, 0); paintActive(); return; }
    if (k === "s") { skip(); return; }
    if (k === "n") { e.preventDefault(); $("#note").focus(); return; }
    if (k === "l") { var a = $("#src-link"); if (a) a.click(); return; }
    for (var i = 0; i < CFG.flags.length; i++) if (k === CFG.flags[i].key) {
      draft.flags[CFG.flags[i].id] = !draft.flags[CFG.flags[i].id]; renderFields(items[pos]); return;
    }
    var oi = KEYS.indexOf(k), f = fields[active];
    if (oi >= 0 && f && oi < f.options.length) { e.preventDefault(); choose(active, f.options[oi]); }
  });

  function boot() {
    $("#labeler").addEventListener("input", function (e) {
      var v = e.target.value.toLowerCase().replace(/[^a-z0-9_-]/g, "").slice(0, 16);
      if (v !== e.target.value) e.target.value = v;
      S.labeler = v; save();
    });
    $("#submit").addEventListener("click", submit);
    $("#back").addEventListener("click", back);
    $("#skip").addEventListener("click", skip);
    $("#export").addEventListener("click", doExport);
    $("#export2").addEventListener("click", doExport);
    $("#review").addEventListener("click", back);
    $("#reset").addEventListener("click", function () {
      if (!window.confirm("Erase every label saved on this device for this sheet? Export first if you want to keep them.\n确定清空本机保存的全部标注吗？")) return;
      store.del(storageKey()); S = blankState(); sitting = 0; $("#labeler").value = ""; $("#after-export").hidden = true; open(0); save();
    });
    fetch(CFG.sheet, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status); return r.json();
    }).then(function (data) {
      sheet = data; items = data.items || [];
      S = load();
      $("#labeler").value = S.labeler || "";
      $("#sheet-id").textContent = sheet.sheet_id + " · " + items.length + " items";
      $("#loading").hidden = true; $("#tool").hidden = false;
      var n = nDone(), start = firstOpen(Math.min(S.pos || 0, Math.max(items.length - 1, 0)));
      if (n) { var zh = document.querySelector("details.zh"); if (zh) zh.open = false; }  /* instructions fold away on a return visit */
      if (n) toast("Welcome back: " + n + " labels restored from this device (已恢复 " + n + " 条).");
      if (start < 0) { pos = items.length; render(); } else open(start);
      save();
    }).catch(function (err) {
      $("#loading").textContent = "Could not load the labeling sheet (" + err.message + "). Reload the page; if it keeps failing, tell the maintainer.";
    });
    fetch("human_eval.json", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (j) {
      if (j && j.display) $("#human-status").textContent = j.display;
    }).catch(function () { /* the status line is optional */ });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
