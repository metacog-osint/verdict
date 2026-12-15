"""Verdict's record for each of COP's lanes. Standard library only.

    python tools/lane_record.py sync                # append COP's locked log to ledger/lane-log.jsonl, refresh lanes/register.json
    python tools/lane_record.py check [--base REF]  # chain intact, first logged day respected, append-only since REF
    python tools/lane_record.py score               # print the record

A lane is one kind of item from one program (COP's config/lanes.json). COP logs each item a lane flags before its
outcome can be known. This record counts, per lane, how many were flagged and how many a second source then confirmed,
how many the source withdrew and how many stayed unconfirmed when the lane's horizon ended. An outcome is a line in
ledger/lane-outcomes.jsonl with its evidence. A flag whose horizon has ended with no outcome line is shown as not
checked yet; it is never counted as unconfirmed, because nobody has looked.

A lane record is not a forecast and carries no probability. It stays out of the forecast ledger and the Brier score.
It holds counts only: no rate or skill figure before a lane has 30 independently scored items. A change of method starts
a new segment, and segments are never pooled. Direction words keep their own rule (tools/direction_record.py); their
row here only repeats its counts. Vis's forecasts are scored apart (tools/vis_record.py) and have no row.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import direction_record  # noqa: E402
import verdict  # noqa: E402

LOG = Path("ledger") / "lane-log.jsonl"
OUTCOMES = Path("ledger") / "lane-outcomes.jsonl"
REGISTER = Path("lanes") / "register.json"
# COP's site first; its lane-log branch holds the same bytes and answers while the site does not publish the file.
LOG_URLS = ("https://cop.theintelligence.company/data/lane-log.jsonl",
            "https://raw.githubusercontent.com/metacog-osint/cop/lane-log/lane-log.jsonl")
REGISTER_URL = "https://cop.theintelligence.company/data/lanes.json"
TRIAGE_URL = "https://cop.theintelligence.company/data/triage.json"
SCHEMA = "tic-lane-log/1"
OUTCOME_SCHEMA = "tic-lane-outcome/1"
REGISTER_SCHEMA = "cop-lane-records/1"
FIRST_DAY = "2026-11-25"  # the first day COP logged any lane
FIRST_DAYS = {"blackout-outage-triage": "2026-11-25", "cop-three-signal": "2026-11-25"}
GENESIS = "0" * 64
UA = "Verdict/1.0 (The Intelligence Company)"
RUN_GAP_DAYS = 3
TRIAGE_LANE, DIRECTION_LANE = "blackout-outage-triage", "cop-direction"
OUTCOME_WORDS = ("confirmed", "withdrawn", "unconfirmed")
# The second sources each lane accepts, and how many separate publishers each one needs. A lane that is not listed
# takes no outcome yet.
CONFIRMED_BY = {TRIAGE_LANE: {"provider-stated-cause": 1, "access-now": 1, "two-wire-services": 2}}
COUNTS_ONLY = (f"Counts only: no rate or skill figure for a lane until it has {verdict.MIN_SKILL_N} independently "
               "scored items.")
WHAT = ("A lane is one kind of item from one program. Its record counts what it flagged and, once a second source has "
        "been checked, how many were confirmed, withdrawn by their source, or left unconfirmed when the lane's horizon "
        "ended.")
NOT_A_FORECAST = ("A lane record describes how a measurement has behaved. It is not a warning or a forecast, gives no "
                  "likelihood to any item, and is kept apart from the Brier score.")
INDEPENDENT = (f"Flags on one place no more than {RUN_GAP_DAYS} days apart count as one independent item.")
NO_CHECK = "No outside check yet"


def line_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _time(iso) -> datetime:
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def problems(text: str) -> list[str]:
    """What is wrong with a log's text: a broken chain, an unknown schema, a flag from before its lane's first logged
    day or out of time order, or the same flag twice."""
    errs, prev, last, seen = [], GENESIS, "", set()
    for n, line in enumerate(text.splitlines(), 1):
        try:
            rec = json.loads(line)
        except ValueError:
            return errs + [f"line {n}: not JSON"]
        if not isinstance(rec, dict) or rec.get("prev") != prev:
            return errs + [f"line {n}: the chain breaks"]
        prev = line_hash(line)
        if rec.get("schema") != SCHEMA or rec.get("type") != "flag":
            errs.append(f"line {n}: unknown schema or type")
            continue
        missing = [k for k in ("lane", "method_version", "key", "logged_at", "horizon_ends") if not rec.get(k)]
        if missing:
            errs.append(f"line {n}: no {', '.join(missing)}")
            continue
        first = FIRST_DAYS.get(rec["lane"], FIRST_DAY)
        if rec["logged_at"][:10] < first:
            errs.append(f"line {n}: logged {rec['logged_at'][:10]}, before {rec['lane']}'s first logged day {first}")
        if rec["logged_at"] < last:
            errs.append(f"line {n}: logged before the line above it")
        last = max(last, rec["logged_at"])
        if rec["horizon_ends"] <= rec["logged_at"]:
            errs.append(f"line {n}: its horizon ended before it was logged")
        if flag_id(rec) in seen:
            errs.append(f"line {n}: {rec['key']} is flagged twice in one segment")
        seen.add(flag_id(rec))
    return errs


def flag_id(rec) -> tuple:
    return rec.get("lane"), rec.get("method_version"), rec.get("key")


def outcome_problems(text: str, flags: list[dict]) -> list[str]:
    """What is wrong with the outcomes file. An outcome names a logged flag, comes once, and carries its evidence."""
    errs, prev, seen = [], GENESIS, set()
    by_id = {flag_id(f): f for f in flags}
    for n, line in enumerate(text.splitlines(), 1):
        try:
            rec = json.loads(line)
        except ValueError:
            return errs + [f"outcome {n}: not JSON"]
        if not isinstance(rec, dict) or rec.get("prev") != prev:
            return errs + [f"outcome {n}: the chain breaks"]
        prev = line_hash(line)
        flag = by_id.get(flag_id(rec))
        if rec.get("schema") != OUTCOME_SCHEMA or rec.get("outcome") not in OUTCOME_WORDS:
            errs.append(f"outcome {n}: unknown schema or outcome")
            continue
        if flag is None:
            errs.append(f"outcome {n}: no such flag in the log")
            continue
        if flag_id(rec) in seen:
            errs.append(f"outcome {n}: {rec['key']} already has an outcome")
        seen.add(flag_id(rec))
        accepted = CONFIRMED_BY.get(rec["lane"])
        if not accepted:
            errs.append(f"outcome {n}: {rec['lane']} has no agreed second source")
            continue
        settled, evidence = rec.get("settled_at") or "", rec.get("evidence") or []
        if settled <= flag["logged_at"]:
            errs.append(f"outcome {n}: settled before the flag was logged")
        if not evidence or not all(e.get("publisher") and str(e.get("url", "")).startswith("https://") for e in evidence):
            errs.append(f"outcome {n}: each outcome needs evidence with a publisher and an https link")
        if rec["outcome"] == "unconfirmed" and settled < flag["horizon_ends"]:
            errs.append(f"outcome {n}: unconfirmed before the horizon ended")
        if rec["outcome"] == "confirmed":
            need = accepted.get(rec.get("basis"))
            if need is None:
                errs.append(f"outcome {n}: the basis must be one of {', '.join(accepted)}")
            elif len({str(e.get("publisher")).casefold() for e in evidence}) < need:
                errs.append(f"outcome {n}: {rec['basis']} needs {need} separate publishers")
            if any(not e.get("reported_at") or e["reported_at"] > flag["horizon_ends"] for e in evidence):
                errs.append(f"outcome {n}: the confirming report must be dated inside the horizon")
    return errs


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def read(root: Path = ROOT) -> tuple[list[dict], list[dict]]:
    """The flags and the outcomes on file. Stops on any problem: a changed record is never counted."""
    log, out = _text(root / LOG), _text(root / OUTCOMES)
    errs = problems(log)
    flags = [] if errs else [json.loads(x) for x in log.splitlines()]
    errs += [] if errs else outcome_problems(out, flags)
    if errs:
        raise SystemExit("lane log: " + "; ".join(errs))
    return flags, [json.loads(x) for x in out.splitlines()]


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def fetch_log() -> str:
    for n, url in enumerate(LOG_URLS, 1):
        try:
            return _get(url)
        except urllib.error.HTTPError as e:
            if e.code != 404 or n == len(LOG_URLS):
                raise
    return ""


def sync(root: Path = ROOT, fetched: str | None = None) -> int:
    """Take COP's log if it is valid and only adds to what is held. Returns the lines added."""
    fetched = fetch_log() if fetched is None else fetched
    path = root / LOG
    held = _text(path)
    errs = problems(fetched)
    if errs:
        raise SystemExit("lane log: refused: " + "; ".join(errs))
    if not fetched.startswith(held):
        raise SystemExit("lane log: refused: COP's copy does not begin with the lines already held")
    if fetched != held:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fetched, encoding="utf-8", newline="\n")
    return len(fetched.splitlines()) - len(held.splitlines())


def register_from(lanes_doc: dict, triage_doc: dict | None) -> dict:
    """The parts of COP's published lane list this record shows: names, second sources, replay and background."""
    if lanes_doc.get("schema") != REGISTER_SCHEMA or not lanes_doc.get("lanes"):
        raise SystemExit("lane register: refused: not COP's lane list")
    rates = (triage_doc or {}).get("base_rates") or {}
    background = None
    if rates.get("would_read") and rates.get("country_days"):
        background = {"country_days": rates["country_days"], "days": rates.get("counted_days"),
                      "countries": rates.get("countries"), "would_read": rates["would_read"],
                      "as_of": (rates.get("archive") or {}).get("last")}
    lanes = []
    for x in lanes_doc["lanes"]:
        rep = x.get("replay")
        lanes.append({k: x.get(k) for k in ("id", "name", "program", "horizon_days", "second_source", "logged")} | {
            "scored_elsewhere": bool(x.get("scored_elsewhere")),
            "replay": {k: rep.get(k) for k in ("source", "attribution", "run", "matched_shutdowns", "text")} if rep else None,
            "background": background if x.get("id") == TRIAGE_LANE else None})
    return {"schema": "tic-lane-register/1", "source": REGISTER_URL, "as_of": lanes_doc.get("generated_at"), "lanes": lanes}


def sync_register(root: Path = ROOT, lanes_doc: dict | None = None, triage_doc: dict | None = None) -> None:
    if lanes_doc is None:
        lanes_doc, triage_doc = json.loads(_get(REGISTER_URL)), json.loads(_get(TRIAGE_URL))
    path = root / REGISTER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(register_from(lanes_doc, triage_doc), indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8", newline="\n")


def check(root: Path = ROOT, base: str | None = None) -> list[str]:
    log, out = _text(root / LOG), _text(root / OUTCOMES)
    errs = problems(log)
    errs += [] if errs else outcome_problems(out, [json.loads(x) for x in log.splitlines()])
    for rel, text in ((LOG, log), (OUTCOMES, out)) if base else ():
        old = subprocess.run(["git", "show", f"{base}:{rel.as_posix()}"], cwd=root, capture_output=True)
        if old.returncode == 0 and not text.startswith(old.stdout.decode("utf-8").replace("\r\n", "\n")):
            errs.append(f"{rel.as_posix()} was changed, not appended to")
    return errs


def _place(flag) -> str:
    s = flag.get("subject") or {}
    return str(s.get("country") or s.get("area") or flag["key"])


def independent(flags: list[dict]) -> int:
    """How many separate items these flags are: flags on one place within RUN_GAP_DAYS of the one before are one run."""
    last, runs = {}, 0
    for f in sorted(flags, key=lambda x: (_place(x), _began(x))):
        place, at = _place(f), _began(f)
        if place not in last or at - last[place] > timedelta(days=RUN_GAP_DAYS):
            runs += 1
        last[place] = at
    return runs


def _began(flag) -> datetime:
    return _time((flag.get("subject") or {}).get("data_as_of") or flag["logged_at"])


def segment(version: str, flags: list[dict], outcomes: dict, now: str) -> dict:
    """One method version's counts. now is the newest time on file, so the record is the same until a file changes."""
    got = {w: 0 for w in OUTCOME_WORDS}
    scored, waiting, unchecked = [], 0, 0
    for f in flags:
        o = outcomes.get(flag_id(f))
        if o:
            got[o["outcome"]] += 1
            scored.append(f)
        elif f["horizon_ends"] > now:
            waiting += 1
        else:
            unchecked += 1
    n = independent(scored)
    return {"method_version": version, "since": flags[0]["logged_at"][:10], "last": flags[-1]["logged_at"][:10],
            "flagged": len(flags), "flagged_independent": independent(flags), **got, "waiting": waiting,
            "not_checked": unchecked, "scored": len(scored), "scored_independent": n,
            "enough_for_a_rate": n >= verdict.MIN_SKILL_N}


def direction_segments(root: Path) -> list[dict]:
    """The direction record's own counts in this table's columns. Held reads as confirmed; faded and reversed as
    unconfirmed. Nothing is scored again here."""
    out = []
    rec = direction_record.record(root)
    for rule in rec["rules"]:
        words = rule["words"].values()
        total = lambda k: round(sum(w[k] for w in words), 4)  # noqa: E731
        out.append({"method_version": f"direction rule {rule['rule']}", "since": rec["first_week"], "last": None,
                    "flagged": total("new_calls"), "flagged_independent": None, "confirmed": total("held"),
                    "withdrawn": None, "unconfirmed": round(total("faded") + total("reversed"), 4),
                    "waiting": total("pending"), "not_checked": None, "void": total("void"),
                    "scored": total("scored"), "scored_independent": total("scored"),
                    "enough_for_a_rate": total("scored") >= verdict.MIN_SKILL_N - 1e-9})
    return out


def record(root: Path = ROOT) -> dict:
    flags, outcome_lines = read(root)
    outcomes = {flag_id(o): o for o in outcome_lines}
    reg_path = root / REGISTER
    register = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.exists() else {"lanes": []}
    lanes = [x for x in register["lanes"] if not x.get("scored_elsewhere")]
    known = {x["id"] for x in register["lanes"]}
    for f in flags:  # a logged lane COP no longer lists keeps its record
        if f["lane"] not in known:
            known.add(f["lane"])
            lanes.append({"id": f["lane"], "name": f["lane"], "program": f.get("program"), "logged": True})
    stamps = [f["logged_at"] for f in flags] + [o["settled_at"] for o in outcome_lines]
    now = max([*stamps, register.get("as_of") or ""])
    rows = []
    for lane in lanes:
        if lane["id"] == DIRECTION_LANE:
            segments = direction_segments(root)
        else:
            by = {}
            for f in flags:
                if f["lane"] == lane["id"]:
                    by.setdefault(f["method_version"], []).append(f)
            segments = [segment(v, fs, outcomes, now) for v, fs in by.items()]
        checked = lane["id"] == DIRECTION_LANE or lane["id"] in CONFIRMED_BY
        rows.append({k: lane.get(k) for k in ("id", "name", "program", "horizon_days", "second_source", "replay",
                                              "background")} |
                    {"outside_check": checked, "note": None if checked else NO_CHECK, "segments": segments})
    return {"schema": "tic-lane-record/1", "as_of": now or None, "what": WHAT, "not_a_forecast": NOT_A_FORECAST,
            "counts_only": COUNTS_ONLY, "independent_rule": INDEPENDENT, "min_scored_for_rate": verdict.MIN_SKILL_N,
            "scored_apart": [x["id"] for x in register["lanes"] if x.get("scored_elsewhere")],
            "source": LOG_URLS[0], "lanes": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["sync", "check", "score"])
    ap.add_argument("--base")
    a = ap.parse_args(argv)
    if a.cmd == "sync":
        print(f"lane log: {sync()} lines added")
        sync_register()
    elif a.cmd == "check":
        errs = check(base=a.base)
        if errs:
            print("lane log: " + "; ".join(errs))
            return 1
        print("lane log: ok")
    else:
        print(json.dumps(record(), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
