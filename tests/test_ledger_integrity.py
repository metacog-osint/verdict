"""Offline tests for the ledger's scoring math, its write paths and the resolution checks in tools/verdict.py.

Scoring: the Brier score and Murphy decomposition give the figures the formulas give, whatever the row order, and
only live, resolved forecasts are counted. Writes: what goes into the ledger comes out of it, line for line; a
refused write leaves every file as it was; a hand-edited resolutions file is caught by `check`.
Run as a plain script or with unittest.
"""
import copy
import json
import math
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import verdict  # noqa: E402
from test_verdict import ITEM  # noqa: E402  (a forecast item that passes the contract)

WHEN = "2026-11-01T12:00:00Z"
APPROVER = "Test Approver"


def numbers(obj):
    """Every number in a nested structure."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from numbers(v)


class Scoring(unittest.TestCase):
    def test_brier_matches_the_formula_and_the_decomposition_adds_up(self):
        # one probability per bin, so Murphy's identity BS = REL - RES + UNC holds exactly (up to 4-place rounding)
        rnd = random.Random(7)
        rows = [((b + 0.5) / verdict.BINS, rnd.randint(0, 1)) for b in range(verdict.BINS) for _ in range(5)]
        s = verdict._brier(rows)
        want = sum((p - o) ** 2 for p, o in rows) / len(rows)
        self.assertAlmostEqual(s["brier"], want, places=4)
        self.assertAlmostEqual(s["reliability"] - s["resolution"] + s["uncertainty"], s["brier"], delta=3e-4)
        base = sum(o for _, o in rows) / len(rows)
        self.assertAlmostEqual(s["base_rate"], base, places=4)
        self.assertAlmostEqual(s["uncertainty"], base * (1 - base), places=4)

    def test_perfect_and_worst_forecasts(self):
        best = verdict._brier([(1.0, 1), (0.0, 0)] * 3)
        self.assertEqual((best["brier"], best["reliability"]), (0.0, 0.0))
        self.assertAlmostEqual(best["resolution"], best["uncertainty"], places=4)
        worst = verdict._brier([(0.0, 1), (1.0, 0)] * 3)
        self.assertEqual(worst["brier"], 1.0)

    def test_probability_one_lands_in_the_top_bin(self):
        s = verdict._brier([(1.0, 1), (0.95, 1), (0.9, 0)])
        self.assertTrue(0 <= s["brier"] <= 1)
        self.assertAlmostEqual(s["reliability"], (((1.0 + 0.95 + 0.9) / 3) - 2 / 3) ** 2, places=4)

    def test_row_order_does_not_change_the_score(self):
        rows = [(0.1 * (i % 10), i % 3 == 0) for i in range(40)]
        rows = [(p, int(o)) for p, o in rows]
        shuffled = rows[:]
        random.Random(3).shuffle(shuffled)
        self.assertEqual(verdict._brier(rows), verdict._brier(shuffled))

    def test_cluster_weights_count_a_decision_once(self):
        rows = [(0.7, 1), (0.2, 0), (0.6, 0)]
        one = verdict._brier(rows)
        halves = verdict._brier([(p, o, 0.5, None) for p, o in rows] * 2)
        self.assertEqual(halves["n"], 6)
        self.assertEqual(halves["n_independent"], 3.0)
        for k in ("brier", "base_rate", "reliability", "resolution", "uncertainty"):
            self.assertEqual(halves[k], one[k], k)

    def test_output_holds_no_nan_or_infinity(self):
        cases = {"one row": [(0.5, 1)], "all yes": [(0.9, 1)] * 30, "all no at 0": [(0.0, 0)] * 30,
                 "perfect references": [(0.3, 1, 1.0, 1.0), (0.6, 0, 1.0, 0.0)] * 15}
        for name, rows in cases.items():
            with self.subTest(name):
                s = verdict._brier(rows)
                self.assertTrue(all(math.isfinite(x) for x in numbers(s)))
                json.dumps(s, allow_nan=False)
        self.assertIn("references scored perfectly", verdict._brier(cases["perfect references"])["reference_withheld"])

    def _ledger(self, tmp, forecasts, resolutions):
        (tmp / "ledger").mkdir(exist_ok=True)
        for rel, rows in ((verdict.FORECASTS, forecasts), (verdict.RESOLUTIONS, resolutions)):
            (tmp / rel).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def test_only_live_resolved_forecasts_are_scored(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        fc = [{"id": "a", "program": "verdict", "probability": 0.8},
              {"id": "b", "program": "verdict", "probability": 0.3},
              {"id": "b2", "program": "verdict", "probability": 0.4, "msg_type": "update", "supersedes": "b"},
              {"id": "c", "program": "verdict", "probability": 0.9, "msg_type": "cancel"},
              {"id": "d", "program": "vis", "probability": 0.2},
              {"id": "open", "program": "verdict", "probability": 0.5}]
        res = [{"id": i, "outcome": o} for i, o in (("a", 1), ("b", 0), ("b2", 0), ("c", 0), ("d", 1), ("ghost", 1))]
        self._ledger(tmp, fc, res)
        s = verdict.score(tmp)
        self.assertEqual((s["registered"], s["resolved"]), (6, 3), "a, b2 and d: not b, c, open or the unknown id")
        by = s["by_program"]
        self.assertEqual((by["verdict"]["n"], by["vis"]["n"], by["all"]["n"]), (2, 1, 3))
        self.assertAlmostEqual(by["verdict"]["brier"], ((0.8 - 1) ** 2 + 0.4 ** 2) / 2, places=4)
        self.assertAlmostEqual(by["all"]["brier"], ((0.8 - 1) ** 2 + 0.4 ** 2 + 0.8 ** 2) / 3, places=4)

    def test_an_empty_ledger_scores_to_nothing_without_failing(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        s = verdict.score(tmp)
        self.assertEqual((s["registered"], s["resolved"], s["by_program"]), (0, 0, {}))


class Writes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "doctrine", self.tmp / "doctrine")
        (self.tmp / "drafts").mkdir()
        self.drafts = self.tmp / "drafts" / "test.json"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def item(self, n: int, **change) -> dict:
        it = copy.deepcopy(ITEM)
        it.update({"id": f"verdict:test:{n}", **change})
        return it

    def write_drafts(self, *entries):
        self.drafts.write_text(json.dumps({"drafts": [{"approved": a, "item": it} for a, it in entries]}),
                               encoding="utf-8")

    def raw(self, rel) -> bytes | None:
        p = self.tmp / rel
        return p.read_bytes() if p.exists() else None

    def test_append_and_read_round_trip_line_for_line(self):
        path = self.tmp / "ledger" / "x.jsonl"
        recs = [{"id": f"r{i}", "text": "ümlaut — dash, \"quote\"\nnewline", "n": i} for i in range(5)]
        verdict.append_lines(path, recs[:2])
        verdict.append_lines(path, recs[2:])
        self.assertEqual(verdict.read_lines(path), recs)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(len(text.splitlines()), 5, "one record per line")
        self.assertTrue(text.endswith("\n"))
        self.assertNotIn("\r", text)

    def test_read_lines_skips_blank_lines_and_names_the_bad_line(self):
        path = self.tmp / "x.jsonl"
        path.write_text('{"id":"a"}\n\n   \n{"id":"b"}\n{"id":\n', encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            verdict.read_lines(path)
        self.assertIn("x.jsonl:5", str(cm.exception))
        path.write_text('{"id":"a"}\n\n{"id":"b"}\n', encoding="utf-8")
        self.assertEqual([r["id"] for r in verdict.read_lines(path)], ["a", "b"])

    @unittest.expectedFailure
    def test_append_to_a_file_without_a_final_newline_keeps_both_records(self):
        # Known bug: append_lines opens the file in "a" mode and writes straight after the last byte, so a ledger
        # file whose last line lost its newline gets the new record joined onto that line.
        path = self.tmp / "ledger" / "x.jsonl"
        path.parent.mkdir()
        path.write_text('{"id":"a"}', encoding="utf-8")
        verdict.append_lines(path, [{"id": "b"}])
        self.assertEqual([r["id"] for r in verdict.read_lines(path)], ["a", "b"])

    def test_register_writes_every_approved_draft_once_and_keeps_earlier_lines(self):
        self.write_drafts((APPROVER, self.item(1)), (APPROVER, self.item(2)))
        verdict.register(self.drafts, self.tmp, when=WHEN)
        before = self.raw(verdict.FORECASTS)
        self.write_drafts((APPROVER, self.item(3)), (None, self.item(4)), (APPROVER, self.item(5)))
        ids = verdict.register(self.drafts, self.tmp, when="2026-11-01T13:00:00Z")
        self.assertEqual(ids, ["verdict:test:3", "verdict:test:5"])
        after = self.raw(verdict.FORECASTS)
        self.assertTrue(after.startswith(before), "earlier lines are kept byte for byte")
        lines = verdict.read_lines(self.tmp / verdict.FORECASTS)
        self.assertEqual([f["id"] for f in lines], [f"verdict:test:{n}" for n in (1, 2, 3, 5)])
        doc = json.loads(self.drafts.read_text(encoding="utf-8"))
        self.assertEqual([d.get("registered_at") for d in doc["drafts"]],
                         ["2026-11-01T13:00:00Z", None, "2026-11-01T13:00:00Z"])
        self.assertEqual(verdict.check(self.tmp), [])

    def test_one_bad_draft_registers_nothing_and_changes_no_file(self):
        self.write_drafts((APPROVER, self.item(1)))
        verdict.register(self.drafts, self.tmp, when=WHEN)
        self.write_drafts((APPROVER, self.item(2)), (APPROVER, self.item(3, likelihood_term="almost_certain")))
        ledger, drafts = self.raw(verdict.FORECASTS), self.drafts.read_bytes()
        with self.assertRaises(SystemExit) as cm:
            verdict.register(self.drafts, self.tmp, when=WHEN)
        self.assertIn("verdict:test:3", str(cm.exception))
        self.assertEqual((self.raw(verdict.FORECASTS), self.drafts.read_bytes()), (ledger, drafts))

    def test_a_draft_already_in_the_ledger_is_refused(self):
        self.write_drafts((APPROVER, self.item(1)))
        verdict.register(self.drafts, self.tmp, when=WHEN)
        self.write_drafts((APPROVER, self.item(1)))
        ledger = self.raw(verdict.FORECASTS)
        with self.assertRaises(SystemExit) as cm:
            verdict.register(self.drafts, self.tmp, when=WHEN)
        self.assertIn("already in the ledger", str(cm.exception))
        self.assertEqual(self.raw(verdict.FORECASTS), ledger)

    @unittest.expectedFailure
    def test_the_same_id_twice_in_one_drafts_file_is_not_registered_twice(self):
        # Known bug: register checks each draft only against the ledger as read before the batch, so two approved
        # drafts with one id are both appended; `check` reports the duplicate only afterwards.
        self.write_drafts((APPROVER, self.item(1)), (APPROVER, self.item(1, probability=0.65)))
        try:
            verdict.register(self.drafts, self.tmp, when=WHEN)
        except SystemExit:
            pass  # refused: fine
        ids = [f["id"] for f in verdict.read_lines(self.tmp / verdict.FORECASTS)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_ingest_counts_add_up_and_skip_past_duplicate_and_incomplete_items(self):
        good = self.item(1)
        past = self.item(2, resolution={**ITEM["resolution"], "known_at": "2026-10-01T00:00:00Z"})
        no_id = self.item(3)
        no_id.pop("id")
        obs = self.item(4, kind="observation")
        feats = [{"type": "Feature", "geometry": None, "properties": p} for p in (good, copy.deepcopy(good), past,
                                                                                  no_id, obs)]
        r = verdict.ingest_feed(self.tmp, {"type": "FeatureCollection", "features": feats}, draft_path=self.drafts,
                                when=WHEN)
        self.assertEqual((r["ingested"], r["registered"], r["skipped"]), (["verdict:test:1"], [], 3))
        doc = json.loads(self.drafts.read_text(encoding="utf-8"))
        self.assertEqual([d["item"]["id"] for d in doc["drafts"]], ["verdict:test:1"])
        self.assertEqual(doc["drafts"][0]["item"]["status"], "draft")
        self.assertIsNone(self.raw(verdict.FORECASTS), "nothing registered without an approver")

    def _two_registered(self):
        self.write_drafts((APPROVER, self.item(1)), (APPROVER, self.item(2)))
        verdict.register(self.drafts, self.tmp, when=WHEN)

    def test_a_refused_cluster_leaves_the_clusters_file_as_it_was(self):
        self._two_registered()
        late = "2026-11-07T00:00:00Z"  # after both members became knowable
        with self.assertRaises(SystemExit):
            verdict.declare_cluster("verdict:cluster:x", ["verdict:test:1", "verdict:test:2"], "r", root=self.tmp,
                                    when=late)
        self.assertIsNone(self.raw(verdict.CLUSTERS), "a file the refused cluster created is removed")
        verdict.declare_cluster("verdict:cluster:ok", ["verdict:test:1", "verdict:test:2"], "r", root=self.tmp,
                                when="2026-11-02T00:00:00Z")
        held = self.raw(verdict.CLUSTERS)
        with self.assertRaises(SystemExit):
            verdict.declare_cluster("verdict:cluster:again", ["verdict:test:1", "verdict:test:2"], "r",
                                    root=self.tmp, when="2026-11-02T01:00:00Z")
        self.assertEqual(self.raw(verdict.CLUSTERS), held)

    def test_a_refused_resolution_writes_no_evidence_and_no_line(self):
        self._two_registered()
        with self.assertRaises(SystemExit):
            verdict.resolve("verdict:test:nope", 1, "https://example.org", root=self.tmp, when=WHEN)
        self.assertFalse((self.tmp / verdict.EVIDENCE_DIR).exists())
        self.assertIsNone(self.raw(verdict.RESOLUTIONS))

    def test_check_catches_hand_edited_resolutions(self):
        self._two_registered()
        ok = {"id": "verdict:test:1", "outcome": 1, "resolved_at": "2026-11-06T12:00:00Z",
              "evidence": {"url": "https://example.org", "accessed_at": "2026-11-06T12:00:00Z"}}
        cases = {
            "outcome not 0 or 1": ([{**ok, "outcome": 2}], "outcome must be 0 or 1"),
            "outcome a probability": ([{**ok, "outcome": 0.7}], "outcome must be 0 or 1"),
            "no evidence url": ([{**ok, "evidence": {}}], "evidence.url missing"),
            "unknown forecast": ([{**ok, "id": "verdict:test:ghost"}], "unknown forecast id"),
            "resolved twice": ([ok, {**ok, "outcome": 0}], "resolved twice"),
            "resolved before registration": ([{**ok, "resolved_at": "2026-10-01T00:00:00Z"}],
                                             "resolved before the forecast was registered"),
        }
        path = self.tmp / verdict.RESOLUTIONS
        for name, (lines, needle) in cases.items():
            with self.subTest(name):
                path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
                self.assertIn(needle, " ".join(verdict.check(self.tmp)))
        path.write_text(json.dumps(ok) + "\n", encoding="utf-8")
        self.assertEqual(verdict.check(self.tmp), [])

    def test_check_catches_duplicate_and_dangling_forecast_lines(self):
        self._two_registered()
        path = self.tmp / verdict.FORECASTS
        lines = path.read_text(encoding="utf-8").splitlines()
        first = json.loads(lines[0])
        dangling = {**json.loads(lines[1]), "id": "verdict:test:9", "msg_type": "update", "supersedes": "verdict:x"}
        path.write_text("\n".join(lines + [json.dumps(first), json.dumps(dangling)]) + "\n", encoding="utf-8")
        msgs = " ".join(verdict.check(self.tmp))
        self.assertIn("duplicate id 'verdict:test:1'", msgs)
        self.assertIn("supersedes unknown or later id", msgs)


if __name__ == "__main__":
    unittest.main()
