/* How a forecast stands, in words, for the scorecard and the call pages. No page access here, so
 * tests/test_page_state.py can run it on its own. Dates are the plain UTC dates in data/forecasts.json. */
(function () {
  "use strict";

  /* True for an open forecast whose event date is before today: its result is awaited. */
  function awaiting(f, today) {
    return f.status === "open" && !!f.event_date && String(f.event_date).slice(0, 10) < today;
  }

  /* What a settled forecast came to, or null while it is open. */
  function outcome(f) {
    if (f.status === "resolved") return f.outcome ? "happened" : "did not happen";
    if (f.status === "void") return "void, not scored";
    if (f.status === "superseded") return "replaced by a correction";
    if (f.status === "cancelled") return "withdrawn";
    return null;
  }

  /* The number boxes at the top of the scorecard, as {n, label}. `date` turns a calendar date into text. */
  function tiles(rows, scores, today, date) {
    function count(s) { return rows.filter(function (r) { return r.status === s; }).length; }
    var open = rows.filter(function (r) { return r.status === "open"; });
    var late = open.filter(function (r) { return awaiting(r, today); }).length;
    var next = open.filter(function (r) { return r.event_date && !awaiting(r, today); })
      .map(function (r) { return String(r.event_date).slice(0, 10); }).sort()[0];
    var voids = count("void"), replaced = count("superseded"), gone = count("cancelled");
    var rest = [voids ? voids + " void" : null, replaced ? replaced + " replaced" : null, gone ? gone + " withdrawn" : null].filter(Boolean);
    var all = (scores.by_program || {}).all;
    var sample = all ? all.n + " resolved" + (all.n_independent != null && all.n_independent !== all.n
      ? ", " + all.n_independent + " independent" : "") : "";
    return [
      { n: rows.length, label: rows.length === 1 ? "forecast registered" : "forecasts registered" },
      { n: open.length, label: late ? "open, " + late + " awaiting a result" : "open" },
      { n: scores.resolved || 0, label: "resolved" + (rest.length ? " (and " + rest.join(", ") + ")" : "") },
      { n: all ? all.brier.toFixed(3) : "\u2014", label: all ? "Brier score, 0 is perfect (" + sample + ")" : "Brier score: after the first resolutions" },
      next ? { n: date(next), label: "next event decided" }
        : late ? { n: "Awaiting result", label: "every open forecast is past its event date" }
        : { n: "None open", label: "no forecast is waiting on an event" }];
  }

  window.VerdictState = { awaiting: awaiting, outcome: outcome, tiles: tiles };
})();
