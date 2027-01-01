/* Verdict scorecard. Reads data/forecasts.json, data/scores.json and data/calendar.geojson (built from the ledger by
 * tools/build_site.py). Text goes in as text, never HTML. Times are shown through the shared TicTime module. */
(function () {
  "use strict";
  var SVGNS = "http://www.w3.org/2000/svg";
  var T = window.TicTime;
  var S = window.VerdictState;  // state.js

  function h(tag, attrs, kids) {
    var e = document.createElement(tag);
    for (var k in attrs || {}) { if (attrs[k] != null) e.setAttribute(k, attrs[k]); }
    (kids || []).forEach(function (c) { if (c != null) e.append(c instanceof Node ? c : document.createTextNode(String(c))); });
    return e;
  }
  function s(tag, attrs, kids) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs || {}) { e.setAttribute(k, attrs[k]); }
    (kids || []).forEach(function (c) { e.append(c instanceof Node ? c : document.createTextNode(String(c))); });
    return e;
  }
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  /* A calendar date ("2026-11-16") as "16 Nov 2026": the day the event is about, never shifted by time zone. */
  function day(d) {
    if (!d) return "—";
    var p = String(d).slice(0, 10).split("-");
    return Number(p[2]) + " " + MONTHS[Number(p[1]) - 1] + " " + p[0];
  }
  function when(iso) { return iso ? T.format(iso) : "—"; }
  function pct(p) { return Math.round(p * 100) + "%"; }
  function link(url, text) { return url ? h("a", { href: url, rel: "noopener" }, [text || url]) : text; }

  var tip = h("div", { "class": "tip", role: "tooltip", hidden: "" });
  document.body.append(tip);
  function showTip(ev, lines) {
    tip.replaceChildren.apply(tip, lines);
    tip.hidden = false;
    var x = Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 12);
    var y = ev.clientY + 16;
    if (y + tip.offsetHeight > window.innerHeight - 8) y = ev.clientY - tip.offsetHeight - 12;
    tip.style.left = Math.max(8, x) + "px";
    tip.style.top = Math.max(8, y) + "px";
  }
  function hideTip() { tip.hidden = true; }

  function utcToday() { return new Date().toISOString().slice(0, 10); }

  function tiles(rows, scores) {
    var box = document.getElementById("tiles");
    box.replaceChildren.apply(box, S.tiles(rows, scores, utcToday(), day).map(function (t) {
      return h("div", { "class": "tile" }, [h("div", { "class": "n" }, [t.n]), h("div", { "class": "l" }, [t.label])]);
    }));
  }

  /* A table that may be wider than its box. The box scrolls sideways, takes the keyboard, and says so while it does. */
  var fits = window.ResizeObserver ? new ResizeObserver(function (es) {
    es.forEach(function (e) { e.target.classList.toggle("scrolls", e.target.scrollWidth > e.target.clientWidth + 1); });
  }) : null;
  function scroller(table, label) {
    var box = h("div", { "class": "table-scroll", tabindex: "0", role: "region", "aria-label": label }, [table]);
    if (fits) fits.observe(box);
    return box;
  }

  function board(rows) {
    var box = document.getElementById("board");
    var axis = h("div", { "class": "axis", "aria-hidden": "true" }, [
      h("span", { "class": "axis-q" }, ["Question"]),
      h("span", { "class": "axis-scale" }, ["0%", "25%", "50%", "75%", "100%"].map(function (t) { return h("span", null, [t]); })),
      h("span", { "class": "axis-when" }, ["Event date"])]);
    var list = h("div", { role: "list", id: "board-list", "data-tic-fold": "" });  // tic-fold.js: a window about ten rows tall
    rows.forEach(function (r) {
      var svg = s("svg", { viewBox: "0 0 100 26", preserveAspectRatio: "none", role: "img",
        "aria-label": r.title + ": " + pct(r.probability) + (r.status === "resolved" ? (r.outcome ? ", happened" : ", did not happen") : r.status === "void" ? ", void, not scored" : ", open") });
      [0, 25, 50, 75, 100].forEach(function (x) {
        svg.append(s("line", { x1: x, x2: x, y1: 6, y2: 20, stroke: "var(--line)", "stroke-width": x === 50 ? 0.6 : 0.4,
          "vector-effect": "non-scaling-stroke" }));
      });
      svg.append(s("line", { x1: 0, x2: 100, y1: 13, y2: 13, stroke: "var(--line)", "stroke-width": 1, "vector-effect": "non-scaling-stroke" }));
      svg.append(s("line", { x1: 0, x2: r.probability * 100, y1: 13, y2: 13, stroke: "var(--mark)", "stroke-width": 2,
        "vector-effect": "non-scaling-stroke", opacity: 0.45 }));
      var row = h("div", { "class": "board-row", role: "listitem", tabindex: "0" }, [
        h("div", { "class": "board-q" }, [r.title]),
        h("div", { "class": "track" }, [svg]),
        h("div", { "class": "board-when" }, [r.status === "resolved" ? (r.outcome ? "✓ happened" : "✗ did not") : r.status === "void" ? "void"
          : S.awaiting(r, utcToday()) ? "awaiting result" : day(r.event_date)])]);
      // the dot is drawn in an overlay so it stays round however wide the track is
      var track = row.querySelector(".track");
      var dot = s("svg", { "class": "dot", width: 14, height: 26, "aria-hidden": "true",
        style: "left:calc(" + (r.probability * 100) + "% - 7px)" });
      dot.append(s("circle", { cx: 7, cy: 13, r: 5.5, fill: r.status === "resolved" ? "var(--mark)" : "var(--panel)",
        stroke: "var(--mark)", "stroke-width": 2 }));
      track.append(dot);
      var lines = [h("b", null, [r.title]),
        h("div", null, [pct(r.probability) + ": " + r.likelihood]),
        h("div", { "class": "muted" }, ["Confidence: " + (r.confidence || "—")]),
        h("div", null, ["Settles on: " + (r.rule || "—")]),
        r.check_after ? h("div", null, ["Checked only after " + when(r.check_after)]) : null,
        r.cluster ? h("div", { "class": "muted" }, ["Scored as one with " + (r.cluster.size - 1) + " linked questions"]) : null,
        h("div", { "class": "muted" }, ["Registered " + when(r.published_at)])].filter(Boolean);
      row.addEventListener("mousemove", function (ev) { showTip(ev, lines); });
      row.addEventListener("mouseleave", hideTip);
      row.addEventListener("focus", function () { var b = row.getBoundingClientRect(); showTip({ clientX: b.left + 20, clientY: b.bottom }, lines); });
      row.addEventListener("blur", hideTip);
      list.append(row);
    });
    box.replaceChildren(axis, list);
  }

  function calibration(rows, scores) {
    var box = document.getElementById("calibration");
    var done = rows.filter(function (r) { return r.status === "resolved"; });
    var W = 320, P = 30, PL = 52, S = W - PL - P;
    var svg = s("svg", { viewBox: "0 0 " + W + " " + W, role: "img",
      "aria-label": done.length ? "Calibration of " + done.length + " resolved forecasts" : "Calibration chart, empty until forecasts resolve" });
    function X(v) { return PL + v * S; }
    function Y(v) { return W - P - v * S; }
    [0, 0.25, 0.5, 0.75, 1].forEach(function (v) {
      svg.append(s("line", { x1: X(v), x2: X(v), y1: Y(0), y2: Y(1), stroke: "var(--soft)" }));
      svg.append(s("line", { x1: X(0), x2: X(1), y1: Y(v), y2: Y(v), stroke: "var(--soft)" }));
      svg.append(s("text", { x: X(v), y: W - P + 16, "text-anchor": "middle", "font-size": 11, fill: "var(--muted)" }, [Math.round(v * 100) + "%"]));
      svg.append(s("text", { x: PL - 6, y: Y(v) + 4, "text-anchor": "end", "font-size": 11, fill: "var(--muted)" }, [Math.round(v * 100) + "%"]));
    });
    svg.append(s("line", { x1: X(0), y1: Y(0), x2: X(1), y2: Y(1), stroke: "var(--diag)", "stroke-dasharray": "4 4" }));
    var mid = Y(0.5);
    svg.append(s("text", { x: X(0.5), y: W - 4, "text-anchor": "middle", "font-size": 11, fill: "var(--muted)" }, ["probability we gave"]));
    svg.append(s("text", { x: 10, y: mid, "text-anchor": "middle", "font-size": 11, fill: "var(--muted)",
      transform: "rotate(-90 10 " + mid + ")" }, ["how often it happened"]));
    if (done.length) {
      var bins = {};
      done.forEach(function (r) { var b = Math.min(9, Math.floor(r.probability * 10)); (bins[b] = bins[b] || []).push(r); });
      Object.keys(bins).forEach(function (b) {
        var g = bins[b];
        var mp = g.reduce(function (a, r) { return a + r.probability; }, 0) / g.length;
        var mo = g.reduce(function (a, r) { return a + r.outcome; }, 0) / g.length;
        svg.append(s("circle", { cx: X(mp), cy: Y(mo), r: 4 + Math.sqrt(g.length) * 2, fill: "var(--mark-soft)", stroke: "var(--mark)",
          "stroke-width": 2 }, [s("title", null, [g.length + " forecasts near " + pct(mp) + "; " + pct(mo) + " happened"])]));
      });
    }
    box.replaceChildren(svg);
    if (!done.length) box.append(h("p", { "class": "empty" }, ["Fills in as forecasts resolve (the first on 6 Nov 2026)."]));
    var sc = document.getElementById("scores");
    var progs = Object.keys(scores.by_program || {});
    if (!progs.length) { sc.replaceChildren(); return; }
    var tb = h("tbody");
    /* Skill is not given from a small sample (tools/verdict.py, MIN_SKILL_N): the cell reads "held" and each
     * reason the data gives (skill_withheld) is printed once under the table. */
    var why = [];
    function skillCell(v, held) {
      if (held && why.indexOf(held) < 0) why.push(held);
      return held ? "held" : v == null ? "—" : v.toFixed(2);
    }
    progs.forEach(function (p) {
      var x = scores.by_program[p];
      /* A declared cluster of linked questions counts once (skill_vs_base_rate, skill_vs_reference and Brier all
       * weigh each member 1/k), so the independent count is shown where it differs. */
      var n = x.n_independent != null && x.n_independent !== x.n ? x.n + " (" + x.n_independent + " independent)" : x.n;
      tb.append(h("tr", null, [h("td", null, [p]), h("td", null, [n]), h("td", null, [x.brier.toFixed(3)]),
        h("td", null, [skillCell(x.skill_vs_base_rate, x.skill_vs_base_rate == null && x.skill_withheld)]),
        h("td", null, [skillCell(x.skill_vs_reference, x.skill_vs_reference == null && x.reference_withheld)])]));
    });
    sc.replaceChildren.apply(sc, [scroller(h("table", { "class": "scores-table" }, [
      h("thead", null, [h("tr", null, [h("th", null, ["Program"]), h("th", null, ["Resolved"]), h("th", null, ["Brier"]),
        h("th", null, ["Skill vs base rate"]), h("th", null, ["Skill vs reference"])])]), tb]), "Scores by program")].concat(why.map(function (t) {
      return h("p", { "class": "scores-note" }, [t]);
    })));
  }

  function timeline(cal) {
    var box = document.getElementById("timeline");
    var evs = (cal.features || []).map(function (f) { return f.properties; });
    var ul = h("ol", { "class": "tl", id: "tl-list", "aria-labelledby": "ev-h", "data-tic-fold": "" });  // tic-fold.js: a window about ten rows tall
    var today = new Date().toISOString().slice(0, 10), next = null;
    evs.forEach(function (e) {
      var ev = e.event || {};
      var has = (ev.forecast_ids || []).length > 0;
      var li = h("li", { "class": "tl-item" + (has ? " has" : "") }, [
        h("span", { "class": "tl-dot", "aria-hidden": "true" }),
        h("span", { "class": "tl-date" }, [day(ev.date)]),
        h("span", { "class": "tl-title" }, [e.title.replace(/^(Scheduled|On) [0-9-]+: /, ""),
          has ? h("span", { "class": "chip" }, [ev.forecast_ids.length === 1 ? "1 forecast" : ev.forecast_ids.length + " forecasts"]) : null,
          ev.occurred ? h("span", { "class": "chip" }, ["happened"]) : null,
          ev.origin === "cordon" ? h("a", { "class": "chip", href: "https://cordon.theintelligence.company/" }, ["from Cordon"]) : null,
          ev.verified === false ? h("span", { "class": "chip conf" }, ["date unconfirmed"]) : null]),
        ]);
      ul.append(li);
      if (!next && String(ev.date || "").slice(0, 10) >= today) next = li;
    });
    box.replaceChildren(ul);
    // The calendar runs oldest first; open its window at the first event from today on (the earlier ones are a
    // scroll up). Two frames, so tic-fold.js has made the window first.
    if (next) requestAnimationFrame(function () { requestAnimationFrame(function () {
      var w = ul.parentElement;
      if (w && w.classList.contains("tic-fold-win")) {
        w.scrollTop += next.getBoundingClientRect().top - w.getBoundingClientRect().top - (parseFloat(getComputedStyle(w).borderTopWidth) || 0);
      }
    }); });
  }

  function list(rows) {
    var box = document.getElementById("list");
    box.replaceChildren.apply(box, rows.map(function (r) {
      var status = r.status === "resolved" ? (r.outcome ? "✓ happened" : "✗ did not happen") : S.awaiting(r, utcToday()) ? "open, awaiting result" : S.outcome(r) || r.status;
      var dl = h("dl", null, [
        h("dt", null, ["Bottom line"]), h("dd", null, [r.summary || "—"]),
        h("dt", null, ["Settles on"]), h("dd", null, [r.rule || "—"]),
        r.check_after ? h("dt", null, ["Earliest check"]) : null,
        r.check_after ? h("dd", null, [when(r.check_after) + ". The rule allows no check before this, so the question is not due and cannot be resolved until then."]) : null,
        r.cluster ? h("dt", null, ["Scored with"]) : null,
        r.cluster ? h("dd", null, ["One of " + r.cluster.size + " linked questions scored as one, each counting 1/" + r.cluster.size +
          " (declared " + when(r.cluster.declared_at) + ", before any could be known): " + (r.cluster.reason || "")]) : null,
        r.reference ? h("dt", null, ["Reference"]) : null,
        r.reference ? h("dd", null, [pct(r.reference.probability) + ", from " + (r.reference.basis || "—")]) : null,
        h("dt", null, ["Settling source"]), h("dd", null, [r.resolution_source || "—"]),
        h("dt", null, ["Void if"]), h("dd", null, [r.void_if || "—"]),
        h("dt", null, ["Alternatives considered"]), h("dd", null, [h("ul", null, r.alternatives.map(function (a) {
          return h("li", null, [a.hypothesis + " (tell apart by " + a.tell_apart + ")"]); }))]),
        h("dt", null, ["Sources"]), h("dd", null, [h("ul", null, r.sources.map(function (x) {
          return h("li", null, [link(x.url, x.publisher), x.descriptor ? ": " + x.descriptor : ""]); }))]),
        h("dt", null, ["To raise confidence"]), h("dd", null, [r.raise_by.join("; ") || "—"]),
        h("dt", null, ["Registered"]), h("dd", null, [when(r.published_at) + (r.approved_by ? ", number approved by " + r.approved_by : "") +
          (r.suggested ? ". The AI suggested " + pct(r.suggested.probability) + " before approval" : "") + "."])]);
      if (r.status === "resolved") {
        dl.append(h("dt", null, ["Resolved"]), h("dd", null, [when(r.resolved_at) + ": " + status + ", Brier " + r.brier.toFixed(3) + " ",
          link(r.evidence, "evidence")]));
      }
      if (r.status === "void") {
        dl.append(h("dt", null, ["Voided"]), h("dd", null, [when(r.resolved_at) + ": its void condition was met, so it is not scored. " +
          (r.void_reason || "") + " ", link(r.evidence, "evidence")]));
      }
      return h("details", { "class": "item" }, [
        h("summary", null, [h("span", { "class": "p" }, [pct(r.probability)]), h("span", null, [r.title]),
          h("span", { "class": "chip" }, [r.likelihood]), h("span", { "class": "chip conf" }, [(r.confidence || "—") + " confidence"]),
          h("span", { "class": "chip" }, [status])]),
        h("div", { "class": "item-body" }, [dl])]);
    }));
  }

  /* COP's direction words (tools/direction_record.py): counts per word with the plain reference beside them. Skill
   * reads "held" until a word has enough independent calls. Kept apart from the forecasts and the Brier score. */
  function directionRecord(d) {
    var box = document.getElementById("direction-record");
    if (!d) { box.replaceChildren(h("p", { "class": "empty" }, ["The direction record could not be loaded."])); return; }
    var rule = (d.rules || [])[(d.rules || []).length - 1];
    var any = rule && Object.keys(rule.words).some(function (w) { return rule.words[w].scored > 0; });
    if (!rule) {
      box.replaceChildren(h("p", { "class": "empty" }, ["No word has been locked yet. Locking starts on " + day(d.first_week) + "."]));
      return;
    }
    if (!any) {
      box.replaceChildren(h("p", { "class": "empty" }, [d.weeks.locked + (d.weeks.locked === 1 ? " week" : " weeks") +
        " locked. No word has been scored yet" + (d.next_score ? "; the next score is due " + day(d.next_score) + "." : ".")]));
      return;
    }
    function num(x) { return String(x); }
    var why = [], notes = [];
    var tb = h("tbody");
    ["rising", "edging_up", "easing", "edging_down"].forEach(function (w) {
      var x = rule.words[w], r = x.reference;
      if (x.skill_withheld && x.scored > 0 && why.indexOf(x.skill_withheld) < 0) why.push(x.skill_withheld);
      tb.append(h("tr", null, [h("th", { scope: "row" }, [x.label]), h("td", null, [num(x.scored)]), h("td", null, [num(x.held)]),
        h("td", { title: r.basis }, [r.share == null ? "—" : pct(r.share) + " (" + r.n + " place-weeks)"]),
        h("td", null, [num(x.faded)]), h("td", null, [num(x.reversed)]),
        h("td", null, [x.skill != null ? x.skill.toFixed(2) : x.scored > 0 ? "held" : "—"])]));
      if (x.scored > 0) {
        notes.push(x.label + ": press alone " + x.press_only.held + " of " + x.press_only.scored + " held; with another layer " +
          x.with_other_layers.held + " of " + x.with_other_layers.scored + ". Layers: " + Object.keys(x.layers).join(", ") +
          (x.void ? ". Void: " + x.void : "") + (x.pending ? ". Waiting: " + x.pending : "") + ".");
      }
    });
    var table = h("table", { "class": "scores-table" }, [h("thead", null, [h("tr", null, ["Word", "Scored", "Held", "No word",
      "Faded", "Reversed", "Skill"].map(function (t) { return h("th", { scope: "col" }, [t]); }))]), tb]);
    box.replaceChildren.apply(box, [scroller(table, "Direction words")].concat(notes.concat(why).map(function (t) {
      return h("p", { "class": "scores-note" }, [t]);
    })));
  }

  /* Each lane's counts (tools/lane_record.py), one row per method version, in COP's order. Counts only. */
  function laneRecord(d) {
    var box = document.getElementById("lane-record");
    if (!d || !d.lanes || !d.lanes.length) {
      box.replaceChildren(h("p", { "class": "empty" }, [d ? "No lane has been logged yet." : "The lane records could not be loaded."]));
      return;
    }
    function share(x) { return (x * 100).toFixed(1) + "%"; }
    function cell(x) { return h("td", null, [x == null ? "—" : String(x)]); }
    var notes = [], tb = h("tbody");
    d.lanes.forEach(function (l) {
      var segs = l.segments.length ? l.segments : [null];
      segs.forEach(function (g) {
        var x = g || {}, scored = l.outside_check && g;
        tb.append(h("tr", null, [
          h("th", { scope: "row" }, [l.name, g ? h("span", { "class": "lane-sub" }, [g.method_version + ", since " + day(g.since)]) : null]),
          cell(x.flagged), cell(scored ? x.confirmed : null), cell(scored ? x.withdrawn : null), cell(scored ? x.unconfirmed : null),
          cell(x.waiting), cell(x.not_checked),
          h("td", null, [l.note || (x.enough_for_a_rate ? "30 or more scored" : x.scored_independent + " of " + d.min_scored_for_rate)])]));
      });
      if (l.id === "cop-direction" && l.segments.length) {
        var v = l.segments.reduce(function (a, g) { return a + (g.void || 0); }, 0);
        notes.push("Direction words: confirmed means the word held the next week, unconfirmed means it faded or reversed" +
          (v ? ", and " + v + " void because a layer that had moved could not be compared the next week" : "") + ". They are checked against the same layers' " +
          "later numbers, not an outside source. Places sharing one press series count once when scored.");
      }
      if (l.replay) notes.push(l.name + ". " + l.replay.text);
      if (l.background) {
        notes.push("Background, every country-day whether or not it had an outage: on " + l.background.country_days.toLocaleString("en-GB") +
          " country-days in COP's archive (" + l.background.days + " days, " + l.background.countries + " countries), triage would have read " +
          Object.keys(l.background.would_read).map(function (k) { return k + " on " + share(l.background.would_read[k]); }).join(", ") + ".");
      }
    });
    var table = h("table", { "class": "scores-table", id: "lane-table", "data-tic-fold": "" }, [h("thead", null, [h("tr", null,
      ["Lane", "Flagged", "Confirmed", "Withdrawn", "Unconfirmed", "Waiting", "Not checked yet", "Scored, independent"].map(function (t) {
        return h("th", { scope: "col" }, [t]); }))]), tb]);
    notes = ["Waiting: the lane's time for a second source to report has not ended. Not checked yet: it has ended and nobody " +
      "has looked, so the item is not counted as unconfirmed. A method change starts a new row, and rows are never added together.",
      d.counts_only + " " + d.independent_rule].concat(notes);
    box.replaceChildren.apply(box, [scroller(table, "Lane records")].concat(notes.map(function (t) {
      return h("p", { "class": "scores-note" }, [t]);
    })));
  }

  /* Vis's forecasts against METARs (tools/vis_record.py): Brier, base rate and skill by hazard and level, with lead
   * days and reliability folded below. Skill shows only where a row meets Vis's readable rule. */
  var VIS_UNITS = { wind: " km/h", vis: " m", heat: " °C", cold: " °C" };
  var VIS_DIR = { wind: "≥ ", vis: "≤ ", heat: "≥ ", cold: "≤ " };
  function visRecord(v) {
    var box = document.getElementById("vis-record");
    if (!v) { box.replaceChildren(h("p", { "class": "empty" }, ["The Vis record could not be loaded."])); return; }
    var x = v.latest;
    if (!x) { box.replaceChildren(h("p", { "class": "empty" }, ["Vis's forecasts have not been scored yet."])); return; }
    function n(k) { return Number(k).toLocaleString("en-GB"); }
    /* Figures are shown to the places the data holds (Brier 4, skill 3), so none is rounded twice. */
    function f4(k) { return k == null ? "—" : k.toFixed(4); }
    function pc(k, places) { return (k * 100).toFixed(places) + "%"; }
    function thr(c) { return c.threshold == null ? "—" : VIS_DIR[c.hazard] + n(c.threshold) + VIS_UNITS[c.hazard]; }
    function name(c) { return (v.hazards[c.hazard] || c.hazard) + ", " + (c.level === "red" ? "Red" : "Amber"); }
    function skill(c) { return c.readable ? (c.skill == null ? "—" : c.skill.toFixed(3)) : c.n ? "too few to read" : "—"; }
    function row(c, first) {
      return h("tr", null, [h("th", { scope: "row" }, [first]), h("td", null, [thr(c)]), h("td", null, [n(c.n)]),
        h("td", null, [n(c.events) + (c.events ? " at " + c.points_with_events + (c.points_with_events === 1 ? " point" : " points") : "")]),
        h("td", null, [f4(c.brier)]), h("td", null, [c.base_rate == null ? "—" : pc(c.base_rate, 2)]), h("td", null, [skill(c)])]);
    }
    function table(head, rows, label) {
      return scroller(h("table", { "class": "scores-table" }, [h("thead", null, [h("tr", null,
        head.map(function (t) { return h("th", { scope: "col" }, [t]); }))]), h("tbody", null, rows)]), label);
    }
    var head = ["Hazard", "Threshold", "Forecasts", "Events", "Brier", "Base rate", "Skill"];
    var all = x.cells.filter(function (c) { return c.lead_days === "all"; });
    var leadRows = x.cells.filter(function (c) { return c.lead_days !== "all"; }).map(function (c) {
      return row(c, name(c) + ", day " + c.lead_days); });
    var rel = x.cells.filter(function (c) { return c.reliability && c.events > 0; }).map(function (c) {
      return h("p", { "class": "scores-note" }, [name(c) + (c.lead_days === "all" ? ", all lead days: " : ", day " + c.lead_days + ": ") +
        c.reliability.map(function (b) { return b.band + ", " + n(b.n) + " forecasts, mean " + pc(b.mean_p, 1) + ", observed " +
          pc(b.observed, 1); }).join("; ") + "."]);
    });
    /* The readable rows again, by station and day (method verdict-vis/2; older lines do not carry it). */
    var byDay = all.filter(function (c) { return c.station_days; });
    function sk(k) { return k == null ? "—" : k.toFixed(3); }
    var dayTable = byDay.length ? [
      table(["Hazard", "Station-days", "With the event", "Skill, each station-day once", "Skill with one station left out", "Skill against each station's own rate"],
        byDay.map(function (c) {
          var d = c.station_days;
          return h("tr", null, [h("th", { scope: "row" }, [name(c)]), h("td", null, [n(d.n)]),
            h("td", null, [n(d.events) + " at " + d.stations_with_events + (d.stations_with_events === 1 ? " station" : " stations")]),
            h("td", null, [sk(d.skill)]), h("td", null, [d.skill_range ? sk(d.skill_range[0]) + " to " + sk(d.skill_range[1]) : "—"]),
            h("td", null, [sk(d.skill_vs_station_rate)])]);
        }), "Vis scores by station and day"),
      h("p", { "class": "scores-note" }, ["Many forecasts are made for the same station and day, so one foggy day counts many times in the first table. " +
        "This table counts each station-day once, then gives the lowest and highest skill when one station is left out. " +
        "The last column compares the forecasts with always forecasting each station's own rate."])] : [];
    var none = x.stations_without_reports || [];
    var pub = x.vis_published || {};
    var made = v.comparisons || { made: 0, last: null };
    var agree = !pub.read ? "Vis's own figures could not be read at this scoring, so they were not compared."
      : pub.same_store === false ? (pub.counted_by === "hazard"
        ? "Vis's own figures covered a different number of forecasts for these hazards at this scoring, so they were not compared."
        : "Vis's own figures were not compared at this scoring. The check set Verdict's total beside a Vis total that also counts its low ceiling and thunderstorm trials.")
      : pub.agrees ? "Verdict's figures match Vis's own, published " + when(pub.generated_at) + "."
      : "Verdict's figures differ from Vis's own: " + pub.differences.join("; ") + ".";
    agree += " The two have been compared at " + made.made + " of " + v.syncs + " scorings" +
      (made.last ? ", most recently on " + day(made.last) : "") + ".";
    var fog = all.filter(function (c) { return c.hazard === "vis" && c.level === "red" && c.skill != null; })[0];
    var FOG_NOTE = "https://github.com/metacog-osint/vis/blob/main/research/visibility-fog.md";
    var plain = !fog ? null : h("p", null, ["For visibility below " + n(fog.threshold) + " m, Vis's skill is " + fog.skill.toFixed(3) + ". " +
      (fog.skill < 0 ? "A skill below zero means these forecasts scored worse than always forecasting the usual rate. " : "A skill above zero means these forecasts scored better than always forecasting the usual rate. ") +
      "Vis's own checks found in December 2026 that its visibility forecasts miss fog and smog, and Verdict scored them again with separate code. ",
      link(FOG_NOTE, "Vis's note on why"), "."]);
    box.replaceChildren.apply(box, [
      h("p", null, ["Days " + day(x.first_day) + " to " + day(x.last_day) + " (UTC): " + n(x.resolved) + " of " + n(x.counted) +
        " forecasts resolved, one per model run. " + none.length + " of " + x.stations + " stations sent no reports" +
        (none.length ? " (" + none.join(", ") + "); their forecasts stay unresolved and are never filled in" : "") +
        ". Scored " + when(v.as_of) + "."]),
      plain || "",
      table(head, all.map(function (c) { return row(c, name(c)); }), "Vis scores by hazard"),
      h("p", { "class": "scores-note" }, ["Brier: 0 is perfect. Skill: against always forecasting the sample's own frequency " +
        "(above 0 is better, below 0 worse). A row is read only with " + v.readable_when + ", so one station cannot decide it."])].concat(dayTable, [
      h("p", { "class": "scores-note" }, [agree]),
      h("details", null, [h("summary", null, ["By lead day"]), table(head, leadRows, "Vis scores by lead day")]),
      h("details", null, [h("summary", null, ["Reliability, rows with events"])].concat(rel.length ? rel :
        [h("p", { "class": "scores-note" }, ["No event has been observed yet."])])),
      h("details", null, [h("summary", null, ["Why forecasts are unresolved"]), h("ul", null, x.unresolved_by_reason.map(function (u) {
        return h("li", null, [(v.hazards[u.hazard] || u.hazard) + ": " + u.why + ", " + n(u.n)]); }))])]));
  }

  function render(data) {
    directionRecord(data.d);
    laneRecord(data.l);
    visRecord(data.v);
    tiles(data.f.forecasts, data.s);
    board(data.f.forecasts);
    calibration(data.f.forecasts, data.s);
    timeline(data.c);
    list(data.f.forecasts);
    var asof = document.getElementById("asof");
    asof.setAttribute("datetime", data.f.ledger_updated || data.f.as_of);
    var read = document.getElementById("read");
    if (read) read.setAttribute("datetime", new Date().toISOString());
    T.renderAll(document);
  }

  T.mountSettings(document.getElementById("time-settings"));
  function optional(u) {
    return fetch(u, { cache: "no-cache" }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
  }
  var directionData = optional("data/direction.json"), visData = optional("data/vis.json"),
    laneData = optional("data/lanes.json");
  Promise.all(["data/forecasts.json", "data/scores.json", "data/calendar.geojson"].map(function (u) {
    return fetch(u, { cache: "no-cache" }).then(function (r) { if (!r.ok) throw new Error(u + " " + r.status); return r.json(); });
  }).concat([directionData, visData, laneData])).then(function (d) {
    var data = { f: d[0], s: d[1], c: d[2], d: d[3], v: d[4], l: d[5] };
    render(data);
    T.onChange(function () { render(data); });
  }).catch(function (e) {
    document.getElementById("board").replaceChildren(h("p", { "class": "empty" }, ["The ledger could not be loaded (" + e.message + ")."]));
  });
})();
