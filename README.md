# Verdict

**Verdict is The Intelligence Company's public forecast record: every forecast registered here is logged before its
outcome can be known, with the rule that will settle it. When it resolves it is scored, and the misses stay in.**
Scorecard: https://verdict.theintelligence.company/

![Each forecast in the ledger with the probability given and whether the event happened](docs/forecasts.png)

On every push, CI checks that each ledger line is valid, that no earlier forecast was edited or removed, and that each
forecast was committed before its outcome could be known.

Verdict keeps a public, append-only ledger of probability forecasts, each with the rule that will settle it written
at the moment it is made. Git's commit history is the timestamp lock: a forecast in `ledger/forecasts.jsonl` was
public before its outcome could be known, and its question, probability, rule, dates and outcome are never edited or
removed.

## The ledger

| File | What it holds |
|---|---|
| `ledger/forecasts.jsonl` | One forecast per line, in feed contract v2 (`tic-feed/2`): the question, the probability and its ICD 203 term, confidence kept separate, the alternatives, the resolution rule and source, when the outcome becomes knowable (`resolution.known_at`), the earliest time the rule allows a check where it sets one (`resolution.check_after`), and the role that approved the number (`approved_by`). A forecast may also carry the number an AI system suggested before approval (`suggested`). From 15 Nov 2026 a forecast may also carry a `reference`: the probability a plain rule (a base rate, a market, no change) gave the question at registration, and where it came from. |
| `ledger/resolutions.jsonl` | One line per resolved forecast: the outcome (1 or 0), when, and the evidence link. A forecast whose registered `void_if` condition was met gets a void line instead (`"void": true`, no outcome, the reason and the evidence link); it is shown as void and never scored. |
| `ledger/evidence/<id>.json` | Written with each resolution made since 19 Nov 2026 UTC (`resolve`, `auto-resolve --apply`). The eight resolutions before that date have only the evidence link on their line, and so does a void, including the one of 7 Dec 2026. The file holds the evidence rows read, the source URL, the fetch time (UTC) and the SHA-256 of the fetched body. The body itself is kept only when `resolve --fetch --store-body` is used on a body of 64 KB or less. Create-only, never rewritten. `resolve` picks up what `auto-resolve` left in the git-ignored `drafts/resolutions_proposed.json`, so that file needs no committing. |
| `ledger/clusters.jsonl` | Forecasts that one decision settles together (EASA renewing its Middle East bulletins at once, say), declared before any of them could be known. A cluster counts once in the scores. Append-only, held to its commit like a forecast line. |
| `ledger/amendments.jsonl` | Registered lines whose role field (`approved_by`, `resolved_by`) or a note in brackets was reworded: the file, line, fields and the SHA-256 of the line as it now stands. CI refuses a change to any other part of a registered line. Append-only. |
| `ledger/direction-log.jsonl` | COP's locked Monday direction words and the numbers for the week after, copied from COP's `direction-log` branch. Hash-chained and append-only. Scored apart from the forecasts (`tools/direction_record.py`); a direction word is not a forecast and carries no probability. |
| `ledger/lane-log.jsonl` | What each of COP's lanes flagged, copied from COP's `lane-log` branch. A lane is one kind of item from one program, and each flag is logged before its outcome can be known. Hash-chained and append-only. Counted apart from the forecasts (`tools/lane_record.py`); a lane record carries no probability and no rate before 30 independently scored items. |
| `ledger/lane-outcomes.jsonl` | Written when the first lane flag is checked against its second source: confirmed, withdrawn or unconfirmed, with the evidence. Hash-chained and append-only. A flag past its horizon with no line here is shown as not checked yet, never as unconfirmed. |
| `lanes/register.json` | COP's published list of lanes: names, second sources, replay figures and background rates. Refreshed with each sync. |
| `drafts/` | Forecasts being prepared. A draft enters the ledger only once its probability is approved. |
| `calendar/events.json` | The event calendar: dated, resolvable events worth forecasting, each with the source of its date (`verified: false` where the date comes from secondary reporting). EASA bulletin expiries and State advisory changes arrive daily from [Cordon](https://cordon.theintelligence.company/) (`origin: cordon`), and Federal Register rule dates, FOMC and ECB decisions and FAO release dates from [Headwind](https://headwind.theintelligence.company/) (`origin: headwind`); an event that names one document (a bulletin or a Federal Register document number) is linked to the forecasts whose rules name it (`calendar-sync.yml`). An event is linked only when it is dated on or before the forecast's `known_at`, and a linked event is never dropped: a renewed bulletin's next expiry is a new event and does not move the forecast. |
| `calendar/dropped.jsonl` | Append-only. Events the sync did not keep: ones first seen already past, and future events the origin stopped sending that no forecast is linked to, each with the full event and the reason. |
| `site/` | The public scorecard page and its data, generated from the above by `tools/build_site.py` (edit `site_src/`, never `site/`). `site/data/feed.geojson` and `site/data/calendar.geojson` are feed contract v2 feeds for COP. |

A correction is a new line that supersedes the old one (`msg_type` update or cancel); scores use the latest live line
and still show the history.

## Commands

```
python tools/verdict.py check                       # every line valid and linted; with --base <ref>: append-only,
                                                    # and each new line published within an hour of its commit
python tools/verdict.py register drafts/2026-11.json  # approved drafts into the ledger, timestamped now (UTC)
python tools/verdict.py resolve <id> 1 --url <evidence>   # refused before the rule's check time
python tools/verdict.py void <id> --reason "..." --url <evidence>  # the rule's own void_if was met: no outcome,
                                                    # never scored; only for a forecast registered with a void_if
python tools/verdict.py score                       # Brier score, Murphy decomposition, by program
python tools/verdict.py cluster <id> --members <id> <id> --reason "..."  # before any member can be known
python tools/verdict.py due --markdown              # what to resolve now, and what is coming up
python tools/verdict.py calendar                    # check the event calendar
python tools/build_site.py                          # rebuild site/ after any ledger or calendar change
```

Standard-library Python only. CI runs the doctrine kit's checks, the tests, the append-only check and the site
check on every push. It also holds each new ledger line to its commit: `published_at` must be within an hour of the
commit that adds the line, and that commit must be earlier than `known_at`, so commit a registration within the
hour. A daily workflow (`due.yml`) opens one GitHub issue, labelled `verdict-due`, when forecasts are
ready to resolve, and closes it when nothing is due. A forecast whose rule names an earliest check time is not due,
and cannot be resolved, before that time.

## Scoring

The Brier score with its decomposition (reliability, resolution, uncertainty) and counts, by program. Each member of
a declared cluster of k linked questions weighs 1/k, so one decision counts once; the plain per-forecast Brier is
given beside it (`brier_per_forecast`). Skill is given once a program has 30 resolved forecasts, a cluster counting
once; with fewer, the base rate comes from the same few outcomes and the figure would mostly show which questions were
picked. Two skill figures: against the sample's own base rate, and against each question's own `reference`, over the
forecasts that carry one. As the record grows: reliability diagrams, POD, FAR, CSI and Peirce for threshold warnings,
and SEDI for rare events.

Forecasts follow ICD 203's likelihood terms and keep confidence separate from likelihood (aligned with the directive's
standards; it binds US intelligence agencies, not us). The method is in `doctrine/method.md`.

Code under the GNU AGPL-3.0 (`LICENSE`); shared and third-party files keep their own licences, listed in `NOTICE`. A project of The Intelligence Company.

## AI assistance

The Intelligence Company builds and maintains this repository with AI coding agents (Anthropic's Claude Code).
Automated tests run on each pull request.
