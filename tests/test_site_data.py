"""Offline checks on the scorecard's data files (site/data/), as committed and as tools/build_site.py builds them.

The page reads these files directly, so each must be strict JSON (no NaN or Infinity), hold one row per ledger line,
keep probabilities, outcomes and Brier figures in range, and carry times that parse. The build must not depend on
the clock, and must still produce every file from an empty ledger. Run as a plain script or with unittest.
"""
import base64
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_site  # noqa: E402
import verdict  # noqa: E402

DATA = ROOT / "site" / "data"
DATA_FILES = ("forecasts.json", "scores.json", "direction.json", "lanes.json", "vis.json", "calendar.geojson", "feed.geojson")
STATUSES = {"open", "resolved", "void", "superseded", "cancelled"}


def strict(text: str):
    """json.loads that refuses NaN, Infinity and -Infinity, which browsers' JSON.parse cannot read."""
    def refuse(c):
        raise ValueError(f"non-standard JSON constant {c}")
    return json.loads(text, parse_constant=refuse)


def is_time(s) -> bool:
    try:
        verdict._t(s)
    except (TypeError, ValueError, AttributeError):
        return False
    return isinstance(s, str) and s.endswith("Z")


def is_aware_time(s) -> bool:
    """Any ISO 8601 time with a UTC offset (the side records copy their times from other programs' logs)."""
    try:
        return verdict._t(s).tzinfo is not None
    except (TypeError, ValueError, AttributeError):
        return False


def numbers(obj):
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


class CommittedData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = {name: strict((DATA / name).read_text(encoding="utf-8")) for name in DATA_FILES}
        cls.ledger = verdict.read_lines(ROOT / verdict.FORECASTS)
        cls.resolutions = {r["id"]: r for r in verdict.read_lines(ROOT / verdict.RESOLUTIONS)}

    def test_every_file_is_strict_json_with_finite_numbers(self):
        for name, doc in self.docs.items():
            with self.subTest(name):
                self.assertTrue(all(math.isfinite(x) for x in numbers(doc)))
                self.assertTrue((DATA / name).read_text(encoding="utf-8").endswith("\n"))

    def test_forecasts_hold_one_row_per_ledger_line(self):
        doc = self.docs["forecasts.json"]
        self.assertTrue(is_time(doc["as_of"]))
        # a calendar event added later than the last ledger line does not make the ledger newer
        newest = max([f["published_at"] for f in self.ledger] + [r["resolved_at"] for r in self.resolutions.values()] +
                     [c["declared_at"] for c in verdict.read_lines(ROOT / verdict.CLUSTERS)])
        self.assertEqual(doc["ledger_updated"], newest)
        rows = doc["forecasts"]
        self.assertEqual(sorted(r["id"] for r in rows), sorted(f["id"] for f in self.ledger))
        self.assertEqual(len({r["id"] for r in rows}), len(rows))

    def test_each_forecast_row_is_in_range_and_its_times_parse(self):
        as_of = verdict._t(self.docs["forecasts.json"]["as_of"])
        by_id = {f["id"]: f for f in self.ledger}
        for r in self.docs["forecasts.json"]["forecasts"]:
            with self.subTest(r["id"]):
                self.assertIn(r["status"], STATUSES)
                self.assertEqual(r["probability"], by_id[r["id"]]["probability"])
                self.assertTrue(0 <= r["probability"] <= 1)
                for k in ("published_at", "known_at", "resolve_by"):
                    self.assertTrue(is_time(r[k]), k)
                self.assertLessEqual(verdict._t(r["published_at"]), as_of)
                self.assertLess(verdict._t(r["published_at"]), verdict._t(r["known_at"]))
                if r["check_after"] is not None:
                    self.assertTrue(is_time(r["check_after"]))
                if r["reference"] is not None:
                    self.assertTrue(0 <= r["reference"]["probability"] <= 1)
                res = self.resolutions.get(r["id"])
                if r["status"] == "resolved":
                    self.assertIsNotNone(res)
                    self.assertIn(r["outcome"], (0, 1))
                    self.assertEqual(r["outcome"], res["outcome"])
                    self.assertEqual(r["brier"], round((r["probability"] - r["outcome"]) ** 2, 4))
                    self.assertTrue(is_time(r["resolved_at"]))
                    self.assertTrue(r["evidence"])
                elif r["status"] == "open":
                    self.assertIsNone(res)
                    self.assertEqual((r["outcome"], r["brier"], r["resolved_at"]), (None, None, None))

    def test_scores_agree_with_the_ledger_and_stay_in_range(self):
        s = self.docs["scores.json"]
        self.assertTrue(is_time(s["generated_at"]))
        self.assertEqual(s["registered"], len(self.ledger))
        rows = self.docs["forecasts.json"]["forecasts"]
        self.assertEqual(s["resolved"], sum(r["status"] == "resolved" for r in rows))
        self.assertEqual(s["skill_min_n"], verdict.MIN_SKILL_N)
        if s["resolved"]:
            self.assertEqual(s["by_program"]["all"]["n"], s["resolved"])
        for prog, row in s["by_program"].items():
            with self.subTest(prog):
                for k in ("brier", "brier_per_forecast", "base_rate", "reliability", "resolution", "uncertainty"):
                    self.assertTrue(0 <= row[k] <= 1, k)
                self.assertLessEqual(row["n_independent"], row["n"])
                self.assertLessEqual(row["n_with_reference"], row["n"])
                if row["n_independent"] < verdict.MIN_SKILL_N:
                    self.assertIsNone(row["skill_vs_base_rate"])
                    self.assertTrue(row["skill_withheld"])
                for k in ("skill_vs_base_rate", "skill_vs_reference"):
                    self.assertTrue(row[k] is None or row[k] <= 1, k)
        per_prog = sum(v["n"] for k, v in s["by_program"].items() if k != "all")
        self.assertEqual(per_prog, s["by_program"].get("all", {}).get("n", 0))

    def test_the_feeds_hold_every_forecast_and_every_event(self):
        feed, cal = self.docs["feed.geojson"], self.docs["calendar.geojson"]
        for name, doc in (("feed", feed), ("calendar", cal)):
            with self.subTest(name):
                self.assertEqual((doc["type"], doc["contract"]), ("FeatureCollection", "tic-feed/2"))
                self.assertTrue(is_time(doc["generated_at"]))
                for f in doc["features"]:
                    self.assertEqual(f["type"], "Feature")
                    self.assertIsNone(f["geometry"])
                    self.assertIn("id", f["properties"])
        self.assertEqual([f["properties"]["id"] for f in feed["features"]], [f["id"] for f in self.ledger])
        events = verdict.read_calendar(ROOT)
        self.assertEqual(sorted(f["properties"]["id"] for f in cal["features"]),
                         sorted(f"verdict:calendar:{e['id']}" for e in events))
        for f in cal["features"]:
            self.assertTrue(is_time(f["properties"]["valid_until"]), f["properties"]["id"])

    def test_the_side_records_carry_their_schema_and_times(self):
        for name, schema in (("direction.json", "tic-direction-record/1"), ("lanes.json", "tic-lane-record/1"), ("vis.json", "tic-vis-record/1")):
            with self.subTest(name):
                doc = self.docs[name]
                self.assertEqual(doc["schema"], schema)
                self.assertTrue(doc["as_of"] is None or is_aware_time(doc["as_of"]))


class ContentSecurityPolicy(unittest.TestCase):
    def test_every_page_carries_a_policy_that_fits_what_it_loads(self):
        pages = sorted((ROOT / "site").rglob("*.html"))
        self.assertTrue(pages)
        for page in pages:
            with self.subTest(page=page.name):
                text = page.read_text(encoding="utf-8")
                found = re.search(r'<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="([^"]+)">', text)
                self.assertIsNotNone(found)
                policy = dict(d.strip().split(" ", 1) for d in found[1].split(";"))
                inline = re.findall(r"<script>(.*?)</script>", text, re.S)
                hashes = "".join(f" 'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'"
                                 for s in inline)
                self.assertEqual(policy["default-src"], "'none'")
                self.assertEqual(policy["script-src"], "'self'" + hashes + " https://static.cloudflareinsights.com")
                self.assertEqual(policy["connect-src"], "'self' https://cop.theintelligence.company https://cloudflareinsights.com")
                self.assertEqual(policy["base-uri"], "'self'" if "createElement(\"base\")" in text else "'none'")
                self.assertEqual(policy["form-action"], "'none'")


class Build(unittest.TestCase):
    def test_the_build_does_not_depend_on_the_clock(self):
        a = build_site.build()
        real = verdict.now_utc
        verdict.now_utc = lambda: "2031-06-01T00:00:00Z"
        try:
            b = build_site.build()
        finally:
            verdict.now_utc = real
        self.assertEqual([k for k in a if a[k] != b.get(k)], [])

    def test_the_build_writes_strict_json_for_every_data_file(self):
        files = build_site.build()
        for name in DATA_FILES:
            with self.subTest(name):
                strict(files[f"data/{name}"])

    def test_an_empty_ledger_still_builds_every_data_file(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(ROOT / "doctrine", tmp / "doctrine")
        real = build_site.ROOT
        build_site.ROOT = tmp
        try:
            files = build_site.build()
        finally:
            build_site.ROOT = real
        for name in DATA_FILES:
            self.assertIn(f"data/{name}", files)
        docs = {name: strict(files[f"data/{name}"]) for name in DATA_FILES}
        self.assertEqual(docs["forecasts.json"]["forecasts"], [])
        self.assertEqual((docs["scores.json"]["registered"], docs["scores.json"]["by_program"]), (0, {}))
        self.assertEqual((docs["feed.geojson"]["features"], docs["calendar.geojson"]["features"]), ([], []))
        self.assertTrue(is_time(docs["forecasts.json"]["as_of"]))


if __name__ == "__main__":
    unittest.main()
