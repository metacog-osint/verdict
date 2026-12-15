"""The lane record: a chained, append-only log, evidence for every outcome, and counts only."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import lane_record as lr  # noqa: E402

LANE = lr.TRIAGE_LANE
WIRES = [{"publisher": "Reuters", "url": "https://example.org/a", "reported_at": "2026-11-28T00:00:00Z"},
         {"publisher": "AP", "url": "https://example.org/b", "reported_at": "2026-11-29T00:00:00Z"}]


def flag(key, country="CM", at="2026-11-25T04:00:00Z", ends="2026-12-09T04:00:00Z", lane=LANE, version="t 1", began=None):
    return {"type": "flag", "schema": lr.SCHEMA, "lane": lane, "program": "blackout", "method_version": version,
            "key": key, "reading": "open", "logged_at": at, "horizon_ends": ends,
            "subject": {"country": country, "data_as_of": began or at}}


def outcome(key, word, lane=LANE, version="t 1", basis="two-wire-services", evidence=None, at="2026-12-10T00:00:00Z"):
    return {"type": "outcome", "schema": lr.OUTCOME_SCHEMA, "lane": lane, "method_version": version, "key": key,
            "outcome": word, "basis": basis, "evidence": WIRES if evidence is None else evidence, "settled_at": at}


def chain(rows):
    out, prev = [], lr.GENESIS
    for r in rows:
        text = json.dumps(r | {"prev": prev}, separators=(",", ":"), sort_keys=True)
        out.append(text)
        prev = lr.line_hash(text)
    return "".join(x + "\n" for x in out)


def lanes_doc():
    rows = [{"id": LANE, "name": "Outages", "program": "blackout", "logged": True},
            {"id": "watchfloor", "name": "Attention", "program": "watchfloor", "logged": False},
            {"id": "vis", "name": "Vis", "program": "vis", "logged": False, "scored_elsewhere": {"by": "Verdict"}}]
    return {"schema": lr.REGISTER_SCHEMA, "generated_at": "2026-12-01T00:00:00Z", "lanes": rows}


class Lanes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "ledger").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)  # git leaves read-only files on Windows

    def put(self, flags, outcomes=()):
        (self.tmp / lr.LOG).write_text(chain(flags), encoding="utf-8", newline="\n")
        if outcomes:
            (self.tmp / lr.OUTCOMES).write_text(chain(outcomes), encoding="utf-8", newline="\n")

    def lane(self, lane=LANE):
        return next(x for x in lr.record(self.tmp)["lanes"] if x["id"] == lane)

    def bad(self, flags, outcomes, words):
        errs = lr.outcome_problems(chain(outcomes), flags)
        self.assertTrue(any(words in e for e in errs), errs)

    def test_a_flag_before_the_first_logged_day_is_refused(self):
        for lane in (LANE, "a-later-lane"):
            text = chain([flag("a", at="2026-11-24T23:00:00Z", lane=lane)])
            self.assertTrue(any("first logged day" in e for e in lr.problems(text)))
            with self.assertRaises(SystemExit):
                lr.sync(self.tmp, fetched=text)
        self.assertFalse((self.tmp / lr.LOG).exists())

    def test_a_flag_added_out_of_time_order_is_refused(self):
        text = chain([flag("a", at="2026-11-27T00:00:00Z"), flag("b", at="2026-11-26T00:00:00Z")])
        self.assertTrue(any("before the line above" in e for e in lr.problems(text)))

    def test_a_flag_logged_twice_in_one_segment_is_refused(self):
        self.assertTrue(any("twice" in e for e in lr.problems(chain([flag("a"), flag("a")]))))
        self.assertEqual(lr.problems(chain([flag("a"), flag("a", version="t 2")])), [])

    def test_a_changed_line_breaks_the_chain(self):
        text = chain([flag("a"), flag("b")]).replace('"open"', '"natural"', 1)
        self.assertTrue(any("chain" in e for e in lr.problems(text)))

    def test_sync_only_appends(self):
        self.assertEqual(lr.sync(self.tmp, fetched=chain([flag("a")])), 1)
        self.assertEqual(lr.sync(self.tmp, fetched=chain([flag("a"), flag("b")])), 1)
        for other in (chain([flag("c")]), chain([flag("a")]), ""):
            with self.assertRaises(SystemExit):
                lr.sync(self.tmp, fetched=other)

    def test_check_refuses_a_log_shorter_than_the_base(self):
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *a],  # noqa: E731
                                        cwd=self.tmp, check=True, capture_output=True)
        self.put([flag("a"), flag("b")])
        git("init", "-q")
        git("add", ".")
        git("commit", "-q", "-m", "x")
        self.assertEqual(lr.check(self.tmp, base="HEAD"), [])
        self.put([flag("a")])
        self.assertTrue(any("not appended" in e for e in lr.check(self.tmp, base="HEAD")))

    def test_past_its_horizon_and_unchecked_is_not_unconfirmed(self):
        self.put([flag("a"), flag("b", country="GA", at="2026-12-10T00:00:00Z", ends="2026-12-24T00:00:00Z")])
        g = lr.record(self.tmp)["lanes"][0]["segments"][0]
        self.assertEqual((g["not_checked"], g["waiting"], g["unconfirmed"], g["scored"]), (1, 1, 0, 0))

    def test_counts_by_outcome(self):
        flags = [flag("a", "CM"), flag("b", "GA"), flag("c", "HT")]
        self.put(flags, [outcome("a", "confirmed"), outcome("b", "withdrawn"), outcome("c", "unconfirmed")])
        g = self.lane()["segments"][0]
        self.assertEqual((g["confirmed"], g["withdrawn"], g["unconfirmed"], g["scored_independent"]), (1, 1, 1, 3))

    def test_one_place_within_three_days_counts_once(self):
        days = [flag("a", "IL", began="2026-12-08T00:00:00Z"), flag("b", "IL", began="2026-12-10T00:00:00Z"),
                flag("c", "IL", began="2026-12-12T12:00:00Z"), flag("d", "IL", began="2026-12-20T00:00:00Z"),
                flag("e", "TN", began="2026-12-08T00:00:00Z")]
        self.assertEqual(lr.independent(days), 3)

    def test_a_method_change_is_never_pooled(self):
        self.put([flag("a"), flag("b", version="t 2")])
        self.assertEqual([g["flagged"] for g in self.lane()["segments"]], [1, 1])

    def test_an_outcome_needs_its_evidence(self):
        flags = [flag("a")]
        self.assertEqual(lr.outcome_problems(chain([outcome("a", "confirmed")]), flags), [])
        self.bad(flags, [outcome("a", "confirmed", evidence=[])], "evidence")
        self.bad(flags, [outcome("a", "confirmed", evidence=WIRES[:1])], "2 separate publishers")
        self.bad(flags, [outcome("a", "confirmed", evidence=[WIRES[0], WIRES[0]])], "2 separate publishers")
        self.bad(flags, [outcome("a", "confirmed", basis="a hunch")], "basis")
        late = [w | {"reported_at": "2026-12-20T00:00:00Z"} for w in WIRES]
        self.bad(flags, [outcome("a", "confirmed", evidence=late)], "inside the horizon")
        self.bad(flags, [outcome("a", "unconfirmed", at="2026-12-01T00:00:00Z")], "before the horizon")
        self.bad(flags, [outcome("z", "confirmed")], "no such flag")
        self.bad(flags, [outcome("a", "confirmed"), outcome("a", "withdrawn")], "already has")

    def test_a_lane_without_an_agreed_second_source_takes_no_outcome(self):
        flags = [flag("a", lane="cop-three-signal")]
        self.bad(flags, [outcome("a", "confirmed", lane="cop-three-signal")], "no agreed second source")

    def test_every_lane_is_listed_and_vis_is_apart(self):
        self.put([flag("a")])
        lr.sync_register(self.tmp, lanes_doc(), None)
        rec = lr.record(self.tmp)
        self.assertEqual([x["id"] for x in rec["lanes"]], [LANE, "watchfloor"])
        self.assertEqual(rec["scored_apart"], ["vis"])
        self.assertEqual(rec["lanes"][1]["note"], lr.NO_CHECK)

    def test_another_document_is_not_taken_as_the_register(self):
        with self.assertRaises(SystemExit):
            lr.sync_register(self.tmp, {"schema": "x", "lanes": []}, None)
        self.assertFalse((self.tmp / lr.REGISTER).exists())

    def test_no_rate_or_skill_figure(self):
        self.put([flag("a")], [outcome("a", "confirmed")])
        g = self.lane()["segments"][0]
        self.assertFalse(g["enough_for_a_rate"])
        self.assertFalse([k for k in g if "share" in k or "skill" in k or k == "rate"])

    def test_the_published_direction_row_repeats_the_direction_record(self):
        rec = next(x for x in lr.record(ROOT)["lanes"] if x["id"] == lr.DIRECTION_LANE)
        words = lr.direction_record.record(ROOT)["rules"][-1]["words"].values()
        self.assertAlmostEqual(rec["segments"][-1]["confirmed"], sum(w["held"] for w in words), places=3)

    def test_the_files_on_hand_pass(self):
        self.assertEqual(lr.check(ROOT), [])

    def test_the_record_never_touches_the_forecast_ledger(self):
        source = (ROOT / "tools" / "lane_record.py").read_text(encoding="utf-8")
        self.assertNotIn("FORECASTS", source)
        self.assertNotIn("RESOLUTIONS", source)


if __name__ == "__main__":
    unittest.main()
