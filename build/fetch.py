#!/usr/bin/env python3
"""One fetch job of the weekly workflow (.github/workflows/weekly.yml): the dated Geofabrik extracts of
one shard of the run's states.

    python3 build/fetch.py --level L --shard S --states JSON --osm-date YYMMDD --have DIR --out DIR
                           [--budget-s SECONDS]

The run's states (--states, a JSON list), sorted, are split into shards of at most config "fetch"
"shard_size" states: state i of the sorted list goes to shard i mod n, n = the number of shards. This
job takes the states of shard S in that order; a state's place among them is its slot (0 to 7).

1. A state of the shard that a fetched-*.json under --have (an earlier level's report) of the run's day
   (--osm-date) lists as fetched is done; a report of another day (left by an earlier attempt of the
   run that chose another day) does not count. When none is left, the report is written and the job
   ends.
2. Can this machine reach Geofabrik's host: one TCP connection attempt to each of its addresses (IPv4
   and IPv6) in turn, 10 s for all of them together; the first that connects ends the check. When none
   connects (Geofabrik refuses some of GitHub's machines), the log names each address tried with its
   error and seconds, the report says "refused" and the job ends: the next level tries the shard on
   another machine.
3. For each state left, one after another: <slug>-<YYMMDD>.osm.pbf.md5, <slug>.poly and
   <slug>-<YYMMDD>.osm.pbf (the extract last, so that a missing file costs no download) from
   <geofabrik_base>/<slug>/ into OUT/<slot>/, one request at a time, with a pause of 2 s before
   each request but the first and but one right after a 404. A 404 is an answer: the state
   is "absent" at once and the next state is tried (a later level asks again). Any other failure of
   a file: up to three tries, with pauses of 20 s and 60 s, the extract resumed where it broke off (a
   Range request) when the server said "Accept-Ranges: bytes"; then the state is under "errors". An
   extract that does not match its .md5 is an error at once (the next level downloads it again).
   After two states in a row end in errors, no further state is asked for.
4. A time budget (--budget-s, default config "fetch" "budget_s"): no state is started after it, and a
   download still running 10 minutes after it is given up. Such a state is left to the next level.
5. OUT/fetched-<L>-<S>.json is written at the start and rewritten after every state:
   {"level", "shard", "osm_date", "runner": {"arch": the machine's architecture, "name": RUNNER_NAME or
   null}, "refused", "fetched": {state: {"file", "md5", "bytes", "seconds",
   "bytes_per_s", "artifact": "extract-<state>"}}, "absent": [state], "errors": {state: why},
   "stopped": null, "budget" or "two errors in a row"}.
   As soon as a state is fetched and the report that names it is written, "s<slot>=<state>" goes to
   $GITHUB_OUTPUT: the workflow's upload step of that slot hands OUT/<slot>/ on as the artifact
   extract-<state>.

It exits 0 in all these cases (a refused machine is not a failed job); only a wrong command line or a
programming error fails it. It never asks for a folder listing or a "-latest" file, and every request
carries the build's User-Agent. Standard library only.
"""
from __future__ import annotations

import argparse
import http.client
import json
import math
import os
import platform
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weekly  # noqa: E402

SLOTS = 8                      # the workflow's upload steps per fetch job: outputs s0 .. s7
CONNECT_TIMEOUT_S = 10
REQUEST_TIMEOUT_S = 60         # per read or connect: a stalled transfer fails its try
PAUSE_S = 2                    # before each request but the first and but one right after a 404
RETRY_PAUSES_S = (20, 60)      # three tries of a file
GIVE_UP_AFTER_BUDGET_S = 600   # a download still running this long after the budget is given up
CHUNK = 1 << 20
FAMILIES = {socket.AF_INET: "IPv4", socket.AF_INET6: "IPv6"}

clock = time.monotonic         # the tests replace these two
sleep = time.sleep


class NotThere(Exception):
    """The server answered 404."""


class OutOfTime(Exception):
    """The budget ran out during a state's downloads."""


class FileFailed(Exception):
    """A file could not be fetched after its tries, or the extract does not match its .md5."""


# ------------------------------------------------------------------ shards and reports
def shard_count(n_states: int, size: int) -> int:
    return math.ceil(n_states / size)


def shard_states(states: list[str], shard: int, size: int) -> list[str]:
    """The states of one shard, in slot order: state i of the sorted list goes to shard i mod n."""
    ordered = sorted(states)
    return ordered[shard::shard_count(len(ordered), size)]


def shard_size() -> int:
    size = int(weekly.CONFIG["fetch"]["shard_size"])
    if not 1 <= size <= SLOTS:
        raise SystemExit(f'config "fetch" "shard_size" {size}: 1 to {SLOTS} (the workflow has {SLOTS} upload steps)')
    return size


def reports(have: Path, osm_date: str) -> dict[tuple[int, int], dict]:
    """The fetch jobs' reports (every fetched-*.json under the folder) of the day osm_date, by (level,
    shard). A report of another day does not count: an earlier attempt of the run chose another day."""
    out = {}
    if have.is_dir():
        for p in sorted(have.rglob("fetched-*.json")):
            rep = json.loads(p.read_text(encoding="utf-8"))
            if rep.get("osm_date") == osm_date:
                out[(int(rep["level"]), int(rep["shard"]))] = rep
    return out


def write_report(path: Path, rep: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def set_output(name: str, value: str) -> None:
    """One step output (name=value into $GITHUB_OUTPUT; printed when there is none)."""
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")
    else:
        print(f"output {name}={value}", flush=True)


# ------------------------------------------------------------------ requests
def connects(url: str) -> str | None:
    """None when a TCP connection to the url's host opens: one attempt per address of the host (IPv4 and
    IPv6), in the order the resolver gives them, 10 s for all of them together, the first that connects
    ending the check. Else the line that says what was tried: each address, its error and its seconds."""
    parts = urllib.parse.urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    where = f"{parts.hostname} port {port}"
    try:
        addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except OSError as e:
        return f"{where}: the name does not resolve ({type(e).__name__}: {e})"
    deadline = clock() + CONNECT_TIMEOUT_S
    tried, seen = [], set()
    for family, kind, proto, _, address in addresses:
        if address[0] in seen:
            continue
        seen.add(address[0])
        what = f"{FAMILIES.get(family, family)} {address[0]}"
        start = clock()
        if start >= deadline:
            tried.append(f"{what} not tried ({CONNECT_TIMEOUT_S} s used)")
            continue
        try:
            with socket.socket(family, kind, proto) as s:
                s.settimeout(deadline - start)
                s.connect(address)
            return None
        except OSError as e:
            tried.append(f"{what} {type(e).__name__}: {e.strerror or e} ({clock() - start:.1f} s)")
    return f"{where}: " + "; ".join(tried)


class Pacer:
    """One request at a time: a pause before each but the first and but one right after a 404."""

    def __init__(self):
        self.pause = False

    def before(self) -> None:
        if self.pause:
            sleep(PAUSE_S)
        self.pause = True

    def answered_404(self) -> None:
        self.pause = False


def one_try(url: str, part: Path, resume: bool, until: float, seen: dict) -> None:
    """One request for url into part, resumed from part's size when resume (and the server answers 206).
    Raises NotThere on a 404, OutOfTime past `until`, OSError or an HTTPException on anything else."""
    have = part.stat().st_size if resume and part.is_file() else 0
    headers = dict(weekly.UA)
    if have:
        headers["Range"] = f"bytes={have}-"
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=REQUEST_TIMEOUT_S)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            raise NotThere(url) from None
        if e.code == 416:   # the part kept is of no use: the next try starts from nothing
            part.unlink(missing_ok=True)
        raise
    with r:
        if r.headers.get("Accept-Ranges", "").strip().lower() == "bytes":
            seen["ranges"] = True
        if have and r.status == 206:
            m = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", r.headers.get("Content-Range", "").strip())
            if not m or int(m.group(1)) != have:
                part.unlink(missing_ok=True)
                raise OSError(f"the server resumed at {r.headers.get('Content-Range')!r}, not at byte {have}")
            total, mode = int(m.group(2)), "ab"
        else:
            n = r.headers.get("Content-Length", "")
            total, mode = (int(n) if n.isdigit() else None), "wb"
        with open(part, mode) as f:
            while True:
                if clock() >= until:
                    raise OutOfTime(url)
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
    size = part.stat().st_size
    if total is not None and size != total:
        raise OSError(f"the transfer ended at {size} of {total} bytes")


def fetch_file(url: str, dest: Path, pacer: Pacer, until: float, resume: bool = False) -> None:
    """url into dest, with up to three tries (resumed when `resume` and the server allows it). Raises
    NotThere on a 404, OutOfTime past `until`, FileFailed after the last try."""
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    seen = {"ranges": False}
    last: BaseException | None = None
    for attempt in range(len(RETRY_PAUSES_S) + 1):
        if attempt == 0:
            pacer.before()
        else:
            wait = RETRY_PAUSES_S[attempt - 1]
            if clock() + wait >= until:
                raise OutOfTime(url)
            print(f"   {dest.name}: try {attempt} failed ({weekly.error_text(last)}); again in {wait} s", flush=True)
            sleep(wait)
        try:
            one_try(url, part, resume and seen["ranges"], until, seen)
        except NotThere:
            pacer.answered_404()
            raise
        except (OSError, http.client.HTTPException) as e:
            last = e
            continue
        part.replace(dest)
        return
    part.unlink(missing_ok=True)
    raise FileFailed(f"{dest.name}: {weekly.error_text(last)[:300]} (after {len(RETRY_PAUSES_S) + 1} tries)")


def fetch_state(st: str, slug: str, osm_date: str, base: str, folder: Path, pacer: Pacer, until: float) -> dict:
    """The state's .md5, .poly and extract into folder (the extract last: a missing file costs no
    download); the fetched record. Raises NotThere, OutOfTime or FileFailed (the folder is then removed
    by the caller)."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    t0 = clock()
    name = f"{slug}-{osm_date}.osm.pbf"
    url = f"{base}/{slug}/{name}"
    md5p, pbf = folder / f"{name}.md5", folder / name
    fetch_file(f"{url}.md5", md5p, pacer, until)
    try:
        want = weekly.md5_of(md5p)
    except SystemExit as e:
        raise FileFailed(str(e)) from None
    fetch_file(f"{base}/{slug}/{slug}.poly", folder / f"{slug}.poly", pacer, until)
    fetch_file(url, pbf, pacer, until, resume=True)
    if weekly.md5_file(pbf) != want:
        raise FileFailed(f"{name} does not match its .md5")
    seconds = clock() - t0
    size = pbf.stat().st_size
    return {"file": name, "md5": want, "bytes": size, "seconds": round(seconds, 1),
            "bytes_per_s": round(size / max(seconds, 0.001)), "artifact": f"extract-{st}"}


# ------------------------------------------------------------------ the job
def run(level: int, shard: int, states: list[str], osm_date: str, have: Path, out: Path,
        budget_s: float) -> dict:
    """The fetch job; returns its report (also written to OUT/fetched-<level>-<shard>.json)."""
    t0 = clock()
    until = t0 + budget_s + GIVE_UP_AFTER_BUDGET_S
    table = weekly.state_table()
    mine = shard_states(states, shard, shard_size())
    base = weekly.CONFIG["geofabrik_base"].rstrip("/")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"fetched-{level}-{shard}.json"
    rep = {"level": level, "shard": shard, "osm_date": osm_date,
           "runner": {"arch": platform.machine(), "name": os.environ.get("RUNNER_NAME") or None},
           "refused": False, "fetched": {}, "absent": [], "errors": {}, "stopped": None}
    write_report(path, rep)
    done = set()
    for r in reports(have, osm_date).values():
        done |= set(r.get("fetched") or {})
    left = [st for st in mine if st not in done]
    print(f"== level {level}, shard {shard}: {', '.join(mine)}; fetched before: "
          f"{', '.join(st for st in mine if st in done) or 'none'}", flush=True)
    if not left:
        return rep
    why = connects(base)
    if why:
        rep["refused"] = True
        write_report(path, rep)
        print(f"::warning::this machine is refused by Geofabrik ({why}): the next level tries "
              f"{', '.join(left)} on another machine", flush=True)
        return rep
    pacer = Pacer()
    in_a_row = 0
    for st in left:
        if clock() - t0 >= budget_s:
            rep["stopped"] = "budget"
            break
        slot = mine.index(st)
        folder = out / str(slot)
        slug = table[st]["slug"]
        try:
            rec = fetch_state(st, slug, osm_date, base, folder, pacer, until)
        except NotThere as e:
            shutil.rmtree(folder, ignore_errors=True)
            rep["absent"].append(st)
            in_a_row = 0
            print(f"== {st}: not on Geofabrik ({e})", flush=True)
        except FileFailed as e:
            shutil.rmtree(folder, ignore_errors=True)
            rep["errors"][st] = str(e)
            in_a_row += 1
            print(f"== {st}: FAILED: {e}", flush=True)
        except OutOfTime:
            shutil.rmtree(folder, ignore_errors=True)
            rep["stopped"] = "budget"
            print(f"== {st}: given up, the time budget ran out during its downloads", flush=True)
            break
        else:
            rep["fetched"][st] = rec
            in_a_row = 0
            print(f"== {st}: {rec['file']}, {rec['bytes']} bytes in {rec['seconds']} s (slot {slot})", flush=True)
        write_report(path, rep)
        if st in rep["fetched"]:
            set_output(f"s{slot}", st)      # after the report that names it
        if in_a_row >= 2:
            rep["stopped"] = "two errors in a row"
            break
    write_report(path, rep)
    if rep["stopped"]:
        print(f"== stopped ({rep['stopped']}): the next level tries the rest", flush=True)
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--level", type=int, required=True)
    ap.add_argument("--shard", type=int, required=True)
    ap.add_argument("--states", required=True, help="the run's states, a JSON list")
    ap.add_argument("--osm-date", required=True, help="the day of the files, YYMMDD")
    ap.add_argument("--have", required=True, help="the earlier levels' reports (fetched-*.json; those of --osm-date count)")
    ap.add_argument("--out", required=True, help="OUT/<slot>/ and OUT/fetched-<level>-<shard>.json")
    ap.add_argument("--budget-s", type=float, help='no state started after this many seconds (config "fetch")')
    a = ap.parse_args(argv)
    try:
        states = json.loads(a.states)
    except ValueError:
        states = None
    table = weekly.state_table()
    if (not isinstance(states, list) or not states or len(set(states)) != len(states)
            or any(s not in table for s in states)):
        raise SystemExit(f"--states {a.states!r}: a JSON list of states of the state table, each once")
    if not re.fullmatch(r"\d{6}", a.osm_date):
        raise SystemExit(f"--osm-date {a.osm_date!r}: YYMMDD")
    n = shard_count(len(states), shard_size())
    if a.level < 1 or not 0 <= a.shard < n:
        raise SystemExit(f"--level {a.level} --shard {a.shard}: a level from 1 and a shard from 0 to {n - 1}")
    budget = a.budget_s if a.budget_s is not None else float(weekly.CONFIG["fetch"]["budget_s"])
    run(a.level, a.shard, states, a.osm_date, Path(a.have), Path(a.out), budget)
    return 0


if __name__ == "__main__":
    sys.exit(main())
