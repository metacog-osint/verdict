"""Offline tests for the calendar sync (verdict.sync_calendar) against odd upstream input.

Every event the calendar held, and every event the origin sent, must end up either in calendar/events.json or in
calendar/dropped.jsonl: a sync never loses one silently. Run as a plain script or with unittest.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import verdict  # noqa: E402
from tic_doctrine import registers  # noqa: E402  (verdict put the kit on sys.path)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "calendar"
TODAY = "2026-11-20"
# A registered forecast whose rule names CZIB-2026-05 and is about its 31 Jan 2027 expiry.
LINKED = {"id": "verdict:t:iraq", "resolution": {
    "rule": "Yes if EASA shows CZIB-2026-05 active after 31 Jan 2027", "known_at": "2027-01-31T00:00:00Z"}}


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class CalendarSyncInput(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "doctrine", self.tmp / "doctrine")
        (self.tmp / "calendar").mkdir()
        (self.tmp / "ledger").mkdir()
        shutil.copy(FIXTURES / "events_before.json", self.tmp / verdict.CALENDAR)
        (self.tmp / verdict.FORECASTS).write_text(json.dumps(LINKED) + "\n", encoding="utf-8")
        self.regs = registers.ids(self.tmp / "doctrine")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def events(self) -> dict:
        return {e["id"]: e for e in verdict.read_calendar(self.tmp)}

    def dropped(self) -> list[dict]:
        return verdict.read_lines(self.tmp / verdict.DROPPED)

    def raw(self, rel: Path) -> bytes | None:
        p = self.tmp / rel
        return p.read_bytes() if p.exists() else None

    def test_no_event_is_lost_between_the_calendar_and_the_dropped_file(self):
        before = set(self.events())
        incoming = load("cordon_incoming.json")
        sent = {e["id"] for e in incoming["events"]}
        r = verdict.sync_calendar(self.tmp, incoming, today=TODAY)
        after = set(self.events())
        dropped = {d["id"]: d["reason"] for d in self.dropped()}
        self.assertEqual((before | sent) - after - set(dropped), set(), "every event is kept or recorded as dropped")
        self.assertEqual(dropped, {"2026-11-10-easa-czib-2026-08": "first_seen_past",
                                   "2027-02-28-easa-czib-2026-06": "origin_stopped_sending"})
        self.assertEqual(set(r["dropped"]), before - after)
        self.assertEqual(r["added"], ["2026-11-18-cdc-malaria-yemen-removed", "2027-03-31-easa-czib-2026-07"])
        self.assertEqual(r["total"], len(after))
        self.assertEqual(len(after), len(before) + len(r["added"]) - len(r["dropped"]))
        # each dropped line carries the whole event, so it can be restored
        for d in self.dropped():
            self.assertEqual(d["event"]["id"], d["id"])
            self.assertTrue(d["event"].get("date") and d["event"].get("title"))

    def test_events_of_other_origins_and_hand_entered_events_are_untouched(self):
        old = self.events()
        verdict.sync_calendar(self.tmp, load("cordon_incoming.json"), today=TODAY)
        new = self.events()
        for eid in ("2026-12-01-xx-legislative", "2026-12-09-fomc-decision", "2026-11-16-easa-czib-2026-04"):
            with self.subTest(eid):
                self.assertEqual(new[eid], old[eid])

    def test_output_is_sorted_unique_valid_and_links_by_rule(self):
        verdict.sync_calendar(self.tmp, load("cordon_incoming.json"), today=TODAY)
        cal = verdict.read_calendar(self.tmp)
        self.assertEqual([(e["date"], e["id"]) for e in cal], sorted((e["date"], e["id"]) for e in cal))
        self.assertEqual(len({e["id"] for e in cal}), len(cal))
        self.assertEqual(verdict.calendar_problems(self.tmp, self.regs), [])
        ev = self.events()
        self.assertEqual(ev["2027-01-31-easa-czib-2026-05"]["forecast_ids"], ["verdict:t:iraq"])
        self.assertEqual(ev["2027-01-31-easa-czib-2026-05"]["added"], "2026-11-17", "first-seen day is kept")
        self.assertTrue(ev["2026-11-18-cdc-malaria-yemen-removed"]["occurred"])
        for eid in ("2026-11-18-cdc-malaria-yemen-removed", "2027-03-31-easa-czib-2026-07"):
            self.assertEqual((ev[eid]["origin"], ev[eid]["added"]), ("cordon", TODAY))

    def test_a_repeat_sync_of_the_same_input_changes_nothing(self):
        incoming = load("cordon_incoming.json")
        verdict.sync_calendar(self.tmp, incoming, today=TODAY)
        cal, drop = self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)
        r = verdict.sync_calendar(self.tmp, incoming, today=TODAY)
        self.assertEqual((r["added"], r["dropped"]), ([], []))
        self.assertEqual(self.raw(verdict.CALENDAR), cal)
        self.assertEqual(self.raw(verdict.DROPPED), drop)

    def test_fields_the_origin_should_not_set_are_not_taken_from_it(self):
        sneaky = {"id": "2027-04-30-easa-czib-2026-09", "date": "2027-04-30", "title": "Bulletin expires",
                  "kind": "bulletin_expiry", "countries": ["SA"], "ref": "CZIB-2026-09",
                  "source": {"publisher": "EASA", "url": "https://example.org"},
                  "forecast_ids": ["verdict:t:iraq"], "origin": "verdict", "added": "2020-01-01", "extra": 1}
        verdict.sync_calendar(self.tmp, {"source": "cordon", "events": [sneaky]}, today=TODAY)
        got = self.events()[sneaky["id"]]
        self.assertNotIn("forecast_ids", got, "only a rule that names the ref links a forecast")
        self.assertEqual((got["origin"], got["added"]), ("cordon", TODAY))
        self.assertNotIn("extra", got)

    def test_a_payload_that_names_no_source_does_not_replace_any_origins_events(self):
        old = self.events()
        r = verdict.sync_calendar(self.tmp, {"events": []}, today=TODAY)
        self.assertEqual((r["origin"], r["dropped"]), ("unknown", []))
        self.assertEqual(self.events(), old)
        self.assertEqual(self.dropped(), [])

    def test_a_malformed_event_stops_the_sync_before_anything_is_written(self):
        cal, drop = self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)
        incoming = load("cordon_incoming.json")
        incoming["events"].append({"id": "no-date", "title": "x", "kind": "deadline"})
        with self.assertRaises(Exception):
            verdict.sync_calendar(self.tmp, incoming, today=TODAY)
        self.assertEqual((self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)), (cal, drop))

    def test_bad_upstream_events_that_are_kept_are_reported_by_the_check(self):
        src = {"publisher": "P", "url": "https://example.org"}
        ev = {"id": "2026-12-20-x", "date": "2026-12-20", "title": "t", "kind": "rule_date", "source": src}
        cases = {
            "duplicate id": ([ev, {**ev, "title": "t again"}], "duplicate id"),
            "unknown kind": ([{**ev, "kind": "party"}], "kind must be one of"),
            "no title": ([{k: v for k, v in ev.items() if k != "title"}], "missing ['title']"),
            "a time in the date": ([{**ev, "date": "2026-12-20T00:00:00Z"}], "valid_until"),
        }
        for name, (events, needle) in cases.items():
            with self.subTest(name):
                shutil.copy(FIXTURES / "events_before.json", self.tmp / verdict.CALENDAR)
                verdict.sync_calendar(self.tmp, {"source": "headwind", "events": events}, today=TODAY)
                self.assertIn(needle, " ".join(verdict.calendar_problems(self.tmp, self.regs)))

    def test_a_date_not_written_yyyy_mm_dd_is_not_filed_as_already_past(self):
        # "20/12/2026" sorts before "2026-..." as a string; it must not be recorded as first_seen_past and left out.
        ev = {"id": "2026-12-20-x", "date": "20/12/2026", "title": "t", "kind": "rule_date",
              "source": {"publisher": "P", "url": "https://example.org"}}
        try:
            verdict.sync_calendar(self.tmp, {"source": "headwind", "events": [ev]}, today=TODAY)
        except (ValueError, KeyError, SystemExit):
            return  # refused loudly: fine
        self.assertNotIn(ev["id"], {d["id"] for d in self.dropped()})
        self.assertTrue(verdict.calendar_problems(self.tmp, self.regs), "a bad date must fail the check")


    def test_an_empty_list_from_an_origin_with_future_events_is_refused_and_changes_nothing(self):
        for origin in ("cordon", "headwind"):
            with self.subTest(origin):
                cal, drop = self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)
                with self.assertRaises(verdict.SyncRefused):
                    verdict.sync_calendar(self.tmp, {"source": origin, "events": []}, today=TODAY, expect=origin)
                self.assertEqual((self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)), (cal, drop))

    def test_a_payload_naming_another_program_is_refused_and_changes_nothing(self):
        cal, drop = self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)
        incoming = load("cordon_incoming.json")
        for named in ("headwind", None):
            with self.subTest(source=named):
                payload = {**incoming, "source": named} if named else {"events": incoming["events"]}
                with self.assertRaises(verdict.SyncRefused):
                    verdict.sync_calendar(self.tmp, payload, today=TODAY, expect="cordon")
                self.assertEqual((self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)), (cal, drop))

    def test_a_normal_sync_with_the_expected_source_still_merges(self):
        r = verdict.sync_calendar(self.tmp, load("cordon_incoming.json"), today=TODAY, expect="cordon")
        self.assertEqual(r["added"], ["2026-11-18-cdc-malaria-yemen-removed", "2027-03-31-easa-czib-2026-07"])
        self.assertEqual(r["dropped"], ["2027-02-28-easa-czib-2026-06"])

    def cli_sync(self, payload: dict, name: str = "cordon") -> tuple[int, str]:
        """Run `calendar --sync <name>` against this temp root, with <name> served from a local file."""
        src = self.tmp / "served.json"
        src.write_text(json.dumps(payload), encoding="utf-8")
        err = io.StringIO()
        with mock.patch.object(verdict, "ROOT", self.tmp), \
                mock.patch.dict(verdict.SYNC_SOURCES, {name: str(src)}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = verdict.main(["calendar", "--sync", name])
        return code, err.getvalue()

    def test_the_sync_command_checks_the_payload_names_the_program_asked_for(self):
        cal, drop = self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)
        code, err = self.cli_sync({**load("cordon_incoming.json"), "source": "headwind"}, name="cordon")
        self.assertEqual(code, 1)
        self.assertIn("refused", err)
        self.assertEqual((self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)), (cal, drop))
        code, err = self.cli_sync({"source": "cordon", "events": []}, name="cordon")
        self.assertEqual(code, 1)
        self.assertIn("sent no events", err)
        self.assertEqual((self.raw(verdict.CALENDAR), self.raw(verdict.DROPPED)), (cal, drop))
        code, _ = self.cli_sync(load("cordon_incoming.json"), name="cordon")
        self.assertIn("2027-03-31-easa-czib-2026-07", self.events())


if __name__ == "__main__":
    unittest.main()
