"""The words the scorecard and the call pages use for where a forecast stands (site_src/state.js), run in Node."""
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = """
const fs = require('fs'), vm = require('vm');
const c = vm.createContext({ window: {} });
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), c);
const S = c.window.VerdictState, a = JSON.parse(process.argv[2]);
console.log(JSON.stringify(a.rows ? S.tiles(a.rows, a.scores, a.today, d => 'on ' + d) : a.each.map(f => S.outcome(f))));
"""
TODAY = "2026-12-30"


def run(arg):
    r = subprocess.run(["node", "-e", JS, str(ROOT / "site_src" / "state.js"), json.dumps(arg)], capture_output=True,
                       text=True, encoding="utf-8", check=True)
    return json.loads(r.stdout)


def tiles(rows, scores=None):
    return run({"rows": rows, "scores": scores or {}, "today": TODAY})


def f(status, date="2026-12-01", outcome=None):
    return {"status": status, "event_date": date, "outcome": outcome}


class Tiles(unittest.TestCase):
    def test_the_next_date_is_never_past(self):
        t = tiles([f("open", "2026-11-25"), f("open", "2027-01-08"), f("open", "2027-02-01")])
        self.assertEqual(t[4], {"n": "on 2027-01-08", "label": "next event decided"})
        self.assertEqual(t[1], {"n": 3, "label": "open, 1 awaiting a result"})

    def test_an_event_today_is_still_ahead(self):
        self.assertEqual(tiles([f("open", TODAY)])[4]["n"], "on " + TODAY)

    def test_only_past_open_forecasts_read_awaiting_result(self):
        self.assertEqual(tiles([f("open", "2026-11-25")])[4]["n"], "Awaiting result")

    def test_nothing_open(self):
        t = tiles([f("resolved", outcome=1)], {"resolved": 1})
        self.assertEqual((t[1], t[4]["n"]), ({"n": 0, "label": "open"}, "None open"))

    def test_every_registered_forecast_is_accounted_for(self):
        t = tiles([f("resolved", outcome=1), f("void"), f("superseded"), f("cancelled")], {"resolved": 1})
        self.assertEqual(t[2], {"n": 1, "label": "resolved (and 1 void, 1 replaced, 1 withdrawn)"})

    def test_the_score_carries_its_sample(self):
        t = tiles([], {"resolved": 9, "by_program": {"all": {"brier": 0.0131, "n": 9, "n_independent": 4.0}}})
        self.assertEqual(t[3], {"n": "0.013", "label": "Brier score, 0 is perfect (9 resolved, 4 independent)"})

    def test_an_empty_ledger(self):
        self.assertEqual([x["n"] for x in tiles([])], [0, 0, 0, "\u2014", "None open"])


class Outcome(unittest.TestCase):
    def test_a_settled_forecast_is_told_in_words(self):
        got = run({"each": [f("resolved", outcome=1), f("resolved", outcome=0), f("void"), f("open")]})
        self.assertEqual(got, ["happened", "did not happen", "void, not scored", None])

    def test_every_page_that_uses_it_loads_it_first(self):
        for page, user in (("index.html", "app.js"), ("calls/index.html", "call.js"), ("calls/2026-11-23-gulf.html", "call.js")):
            order = re.findall(r'<script src="(?:\.\./)?([\w.-]+)"', (ROOT / "site_src" / page).read_text(encoding="utf-8"))
            self.assertLess(order.index("state.js"), order.index(user), page)


if __name__ == "__main__":
    unittest.main()
