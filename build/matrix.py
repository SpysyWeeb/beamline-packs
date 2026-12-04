#!/usr/bin/env python3
"""The weekly workflow's two deciding steps (.github/workflows/weekly.yml). Standard library only.

    python3 build/matrix.py plan
    python3 build/matrix.py ready --states JSON --osm-date YYMMDD --have DIR

plan   What this run builds and whether it publishes. It reads the run's event and ref (GITHUB_EVENT_NAME,
       GITHUB_REF, set by the runner) and the dispatch inputs the workflow hands it in DISPATCH_PUBLISH,
       DISPATCH_STATES, DISPATCH_OSM_DATE and DISPATCH_STOP_AFTER (all empty on a scheduled run).
       publishing    "yes" only on refs/heads/main when the event is the schedule or the input "publish"
                     is true; else "no". When "publish" is ticked on another ref, the summary says
                     that nothing will be published.
       states        config "states", or the input "states" (keys of the state table, comma-separated),
                     as a JSON list. A publishing run builds exactly the configured list, on the day it
                     chooses itself, to its end: any other list, a given "osm_date" or "stop_after" fails
                     it.
       osm_date      the day (YYMMDD) of every state's dated Geofabrik file. A given input (only with
                     publish off) is checked for its form only: a real date, not after today (UTC) and
                     at most 7 days before it.
                     Otherwise the fetch jobs' connection check (fetch.py: one attempt per address of
                     Geofabrik's host, 10 s in all); when one connects, the days 1, 2 and 3 before
                     today are tried in that order, each by HEAD requests for
                     <slug>-<day>.osm.pbf.md5 of three states of the run (the first, the middle and the
                     last of the sorted list; a run of one or two states asks for those), one second
                     apart: the first day all of them have, the newest of them at least 20 minutes old,
                     is the run's day (at most 9 requests). When Geofabrik answers and no day qualifies,
                     plan fails and nothing is built. When it cannot be reached (no address connects,
                     or not one request answered with 200 or 404: only 403, 429, 5xx, time-outs or
                     nothing), the day is two days before today by the clock, said in the summary with
                     what was tried (each address, its error and seconds) or the answers that came.
       fetch_shards  [0, ..., n-1], n = the number of states over config "fetch" "shard_size", rounded up.
       created_utc   this moment with the seconds set to zero: the creation time of every pack of the run.
       stop_after    must be empty or "routing" (the run then ends after the routing job).
ready  After the fetch jobs: from the fetch jobs' reports of the run's day (fetched-*.json under --have
       whose osm_date is --osm-date; one of another day does not count), which of the run's states
       (--states, plan's JSON list) have an extract and which do not, and why. It refuses a config
       "routing" "shards" above the workflow's 8 routing upload steps.
       states        the fetched states, in the run's order (the routing job's --states, in this order)
       include       [{"state", "rshard"}] of those states, rshard = the state's place in "states" modulo
                     config "routing" "shards": the routing artifact routing-<rshard> holds its pack
       missing       {state: why, per fetch level, at most 300 characters}
Outputs go to $GITHUB_OUTPUT as name=value lines (printed when it is not set), a summary to
$GITHUB_STEP_SUMMARY. A refused plan exits 1 with the reason.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
from collections import Counter
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch  # noqa: E402
import weekly  # noqa: E402

MAIN = "refs/heads/main"
DAYS_BACK = (1, 2, 3)          # the days looked for, before today (UTC)
CLOCK_DAYS_BACK = 2            # the day when Geofabrik cannot be reached
FRESH_S = 20 * 60              # a day's files must all be at least this old (a day's burst has ended)
MAX_GIVEN_DAYS_BACK = 7        # Geofabrik keeps seven daily files per state
HEAD_PAUSE_S = 1
HEAD_TIMEOUT_S = 30
STOP_AFTER = ("", "routing")
ROUTING_UPLOADS = 8            # the workflow's routing upload steps: routing-0 .. routing-7
MAX_WHY = 300                  # characters of a missing state's reason (job outputs are small)

sleep = time.sleep             # the tests replace it


def compact(o) -> str:
    return json.dumps(o, separators=(",", ":"))


def yymmdd(d: date) -> str:
    return d.strftime("%y%m%d")


def summary(lines: list[str]) -> None:
    text = "\n".join(lines) + "\n"
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(text)
    print(text, end="", flush=True)


# ------------------------------------------------------------------ plan
def is_publishing(event: str, ref: str, publish_input: str) -> bool:
    return ref == MAIN and (event == "schedule" or publish_input.strip().lower() == "true")


def run_states(asked: str) -> list[str]:
    """The input's states (comma-separated) or config "states"; each a state of the table, once."""
    given = [s.strip() for s in asked.split(",") if s.strip()]
    states = given or list(weekly.CONFIG["states"])
    table = weekly.state_table()
    bad = [s for s in states if s not in table]
    twice = sorted({s for s in states if states.count(s) > 1})
    if not states or bad or twice:
        raise SystemExit("states: " + (f"not in the state table: {', '.join(bad)}" if bad else
                                       f"named twice: {', '.join(twice)}" if twice else "none"))
    return states


def check_publishing_run(states: list[str], stop_after: str, osm_date: str) -> None:
    """A publishing run builds exactly the configured states, on the day it chooses itself, to its end."""
    configured = list(weekly.CONFIG["states"])
    if states != configured or stop_after:
        why = f"stop_after is {stop_after!r}" if stop_after else f"the input names {', '.join(states)}"
        raise SystemExit(f"a publishing run builds the configured states ({', '.join(configured)}) and nothing "
                         f"else; run with publish off to build other states ({why})")
    if osm_date:
        raise SystemExit("a publishing run chooses its own OpenStreetMap day; osm_date is for runs with publish off")


def given_day(text: str, today: date) -> date:
    """A dispatch input osm_date, checked for its form only."""
    if not re.fullmatch(r"\d{6}", text):
        raise SystemExit(f"osm_date {text!r}: six digits, YYMMDD")
    try:
        d = datetime.strptime(text, "%y%m%d").date()
    except ValueError:
        raise SystemExit(f"osm_date {text!r}: not a real date (YYMMDD)") from None
    if d > today:
        raise SystemExit(f"osm_date {text}: after today ({today})")
    if (today - d).days > MAX_GIVEN_DAYS_BACK:
        raise SystemExit(f"osm_date {text}: more than {MAX_GIVEN_DAYS_BACK} days before today ({today}); "
                         f"Geofabrik keeps the last {MAX_GIVEN_DAYS_BACK} days")
    return d


def head(url: str) -> tuple[int | None, datetime | None, str]:
    """(the HTTP status, None when no answer came; its Last-Modified; a few words for the summary)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=weekly.UA, method="HEAD"),
                                    timeout=HEAD_TIMEOUT_S) as r:
            status, lm = r.status, r.headers.get("Last-Modified")
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, None, f"HTTP {e.code}"
    except (OSError, http.client.HTTPException) as e:
        return None, None, f"no answer ({type(e).__name__}: {e})"
    try:
        t = parsedate_to_datetime(lm) if lm else None
    except (TypeError, ValueError):
        t = None
    if t is not None and t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return status, t, f"HTTP {status}, Last-Modified {lm or 'none'}"


def looked_up_day(states: list[str], now: datetime) -> tuple[str, list[str]]:
    """The run's day by looking at Geofabrik (module docstring); with the lines for the summary."""
    base = weekly.CONFIG["geofabrik_base"].rstrip("/")
    table = weekly.state_table()
    ordered = sorted(states)
    asked = list(dict.fromkeys((ordered[0], ordered[len(ordered) // 2], ordered[-1])))
    today = now.date()
    clock_day = yymmdd(today - timedelta(days=CLOCK_DAYS_BACK))
    why = fetch.connects(base)
    if why:
        return clock_day, [f"- Geofabrik cannot be reached from this machine ({why}): the day is {clock_day}, "
                           f"{CLOCK_DAYS_BACK} days before today by the clock. A state whose file of that day "
                           f"is not there is named by the ready job."]
    lines, answers, first = [], [], True
    for back in DAYS_BACK:
        day = yymmdd(today - timedelta(days=back))
        good = True
        for st in asked:
            if not first:
                sleep(HEAD_PAUSE_S)
            first = False
            slug = table[st]["slug"]
            status, lm, words = head(f"{base}/{slug}/{slug}-{day}.osm.pbf.md5")
            answers.append("no answer" if status is None else f"HTTP {status}")
            lines.append(f"- {slug}-{day}.osm.pbf.md5: {words}")
            if status != 200 or lm is None or (now - lm).total_seconds() < FRESH_S:
                good = False
                break
        if good:
            lines.append(f"- the day is {day}: every file asked for is there and at least "
                         f"{FRESH_S // 60} minutes old")
            return day, lines
    if not {"HTTP 200", "HTTP 404"} & set(answers):
        came = ", ".join(f"{a} to {n} request{'s' if n > 1 else ''}" for a, n in Counter(answers).items())
        lines.append(f"- Geofabrik answered no request with 200 or 404 ({came}): this machine is taken as not "
                     f"able to reach it; the day is {clock_day}, {CLOCK_DAYS_BACK} days before today by the clock")
        return clock_day, lines
    summary(["## What this run builds", "", *lines])
    raise SystemExit(f"Geofabrik has no complete day among the last {len(DAYS_BACK)} for {', '.join(asked)} "
                     f"(each needs its .md5 there and at least {FRESH_S // 60} minutes old): nothing is built")


def plan(env: dict, now: datetime) -> tuple[dict, list[str]]:
    """The outputs of plan and the lines of its summary."""
    event, ref = env.get("GITHUB_EVENT_NAME", ""), env.get("GITHUB_REF", "")
    publishing = is_publishing(event, ref, env.get("DISPATCH_PUBLISH", ""))
    stop_after = env.get("DISPATCH_STOP_AFTER", "").strip()
    if stop_after not in STOP_AFTER:
        raise SystemExit(f"stop_after {stop_after!r}: empty or 'routing'")
    states = run_states(env.get("DISPATCH_STATES", ""))
    asked_day = env.get("DISPATCH_OSM_DATE", "").strip()
    if publishing:
        check_publishing_run(states, stop_after, asked_day)
    n = fetch.shard_count(len(states), fetch.shard_size())
    if asked_day:
        day = yymmdd(given_day(asked_day, now.date()))
        day_lines = [f"- the day {day} was given (osm_date); whether its files exist is left to the fetch jobs"]
    else:
        day, day_lines = looked_up_day(states, now)
    outputs = {"states": compact(states), "fetch_shards": compact(list(range(n))), "osm_date": day,
               "created_utc": weekly.iso(now.replace(second=0, microsecond=0)),
               "publishing": "yes" if publishing else "no"}
    ticked_off_main = env.get("DISPATCH_PUBLISH", "").strip().lower() == "true" and ref != MAIN
    lines = ["## What this run builds", "",
             f"- states ({len(states)}): {', '.join(states)}",
             f"- fetch shards: {n}, at most {fetch.shard_size()} states each",
             f"- the packs' creation time: {outputs['created_utc']}",
             f"- publishing: {outputs['publishing']} ({event or 'no event'} on {ref or 'no ref'})"
             + (f"; the run stops after {stop_after}" if stop_after else ""),
             *(["- nothing will be published: this is not the main branch"] if ticked_off_main else []),
             f"- OpenStreetMap day: {day}", *day_lines]
    return outputs, lines


# ------------------------------------------------------------------ ready
def why_missing(st: str, states: list[str], reps: dict) -> str:
    """What each fetch level's report says of a state that no level fetched."""
    size = fetch.shard_size()
    shard = sorted(states).index(st) % fetch.shard_count(len(states), size)
    levels = sorted({level for level, _ in reps})
    if not levels:
        return "no fetch job left a report of this day"
    words = []
    for level in levels:
        r = reps.get((level, shard))
        if r is None:
            w = "no report"
        elif r.get("refused"):
            w = "the machine was refused by Geofabrik"
        elif st in (r.get("absent") or []):
            w = "the file is not on Geofabrik (404)"
        elif st in (r.get("errors") or {}):
            w = f"error: {r['errors'][st]}"
        else:
            w = "not tried" + (f" ({r['stopped']})" if r.get("stopped") else "")
        words.append(f"level {level}: {w}")
    return "; ".join(words)


def ready(states: list[str], have: Path, osm_date: str) -> tuple[dict, list[str]]:
    """The outputs of ready and the lines of its summary."""
    shards = int(weekly.CONFIG["routing"]["shards"])
    if not 1 <= shards <= ROUTING_UPLOADS:
        raise SystemExit(f'config "routing" "shards" {shards}: 1 to {ROUTING_UPLOADS} (the workflow has '
                         f'{ROUTING_UPLOADS} routing upload steps)')
    reps = fetch.reports(have, osm_date)
    got = set()
    for r in reps.values():
        got |= set(r.get("fetched") or {})
    ok = [st for st in states if st in got]
    include = [{"state": st, "rshard": i % shards} for i, st in enumerate(ok)]
    missing = {st: why_missing(st, states, reps)[:MAX_WHY] for st in states if st not in got}
    lines = ["## Fetched extracts", "", f"{len(ok)} of {len(states)} states have an extract"
             + (f": {', '.join(ok)}." if ok else ".")]
    if missing:
        lines += ["", "Not fetched: these states keep last week's pack and are left out of this week's routing graph.",
                  "", "| State | Why |", "|---|---|"]
        lines += [f"| {st} | {why} |" for st, why in missing.items()]
    if not ok:
        lines += ["", "No state has an extract: the routing and state jobs do not run, and nothing changes."]
    return {"states": compact(ok), "include": compact(include), "missing": compact(missing)}, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    r = sub.add_parser("ready")
    r.add_argument("--states", required=True, help="the run's states (plan's JSON list)")
    r.add_argument("--osm-date", required=True, help="the run's day, YYMMDD (plan's osm_date)")
    r.add_argument("--have", required=True, help="the fetch jobs' reports (fetched-*.json)")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "plan":
            outputs, lines = plan(dict(os.environ), weekly.now_utc())
        else:
            states = json.loads(a.states)
            if not isinstance(states, list) or not states:
                raise SystemExit(f"--states {a.states!r}: a JSON list of states")
            if not re.fullmatch(r"\d{6}", a.osm_date):
                raise SystemExit(f"--osm-date {a.osm_date!r}: YYMMDD")
            outputs, lines = ready(states, Path(a.have), a.osm_date)
    except SystemExit as e:
        if isinstance(e.code, str):
            summary([f"**{a.cmd} refused:** {e.code}"])
        raise
    for k, v in outputs.items():
        fetch.set_output(k, v)
    summary(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
