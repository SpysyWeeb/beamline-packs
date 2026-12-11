#!/usr/bin/env python3
"""The weekly build of Beamline's state packs: one entry point for the workflow and for a local run.

    python3 build/weekly.py setup [--mapd-from DIR]  the Python environments and the map tools (idempotent)
    python3 build/weekly.py run   --store DIR | --store-release TAG   [--previous-catalog FILE]
                                  [--allow-smaller] [--keep-work] [--extracts-from DIR] [--routing-from DIR]
                                  [--created-utc T] [--shared-inputs DIR]
    python3 build/weekly.py gather  --results DIR --packs DIR --planned JSON [--routing-report FILE]
                                    [--missing FILE]   (--github | --local DIR)
    python3 build/weekly.py publish (--github | --local DIR)   (--store DIR | --store-release TAG)
                                    [--inputs DIR] [--shared-inputs DIR]
    python3 build/weekly.py seed-local DIR --before DIR   a folder of releases for a dry publish
    python3 build/weekly.py compare-catalog OLD NEW       exit 1 when two catalogs differ in shape
    python3 build/weekly.py routing --extracts-from DIR --states pa,oh,... --out DIR [--store DIR | --store-release TAG]
    python3 build/weekly.py inputs  --store DIR | --store-release TAG   --out DIR
    python3 build/weekly.py cleanup-drafts            delete the draft pack releases no published catalog names
    python3 build/weekly.py comma-status              exit 1 when the last run's comma side failed

run      Restores the slower-changing inputs from the store, fetches this week's Geofabrik extract of
         every state of build/config.json "states" (checked against its MD5; when the latest extract
         cannot be downloaded or never matches its .md5, the newest dated extract of the same folder
         that matches its own .md5 and whose map date is at most config "extract_fallback"
         "max_age_days" old, said in the log and in run.json "extracts"), refreshes an input whose
         publisher has a newer file (config "inputs"), builds the map, routing, search and house-number
         parts, assembles each state's pack (format 3), checks it (read_pack.py --verify, the search
         tests, the test routes, not much smaller than the published pack) and writes the catalog site
         (packbuilder/catalog/build_catalog.py --check) into data/out/site. Nothing is published.
         The comma side, kept apart: the pack's three comma-only parts (packbuilder/comma:
         search-code.tar, the frozen release of the search code with this week's ranking.json and
         abbreviations.json; roads.tar; mapd.tar; into data/out/comma/us-<state>), their check (the
         search code answering known queries from this week's search file in a separate Python,
         Mapd's own admission) and comma.json (packbuilder/comma/catalog.py --check). Every comma step
         (Mapd's setup included) has a time limit, config "comma" "step_time_limit_s" (30 minutes):
         past it the step's whole process group is killed and the step counts as failed. Its result
         is run.json "comma" (ok, or the stage that failed and why; comma.json's size and SHA-256). A
         failure there never stops the phone's side: the later comma steps are skipped, comma.json
         is not left in the site, and run ends normally with a plain message.
gather   Reads only: the planned states' results (DIR/result-<state>/result.json, written by run), their
         release folders (DIR/pack-<state>/<build>/, or one site holding every build, such as a local
         run's data/out/site), the routing report, the states that were not fetched, and the published
         catalog.json and comma.json (saved as data/out/before/). Each planned state is to be published,
         is published already, or keeps its published pack, and why: not fetched, left out of the routing
         graph or its cut failed, no result, its job failed at a stage, a check failed, a first publish
         without the first publish's checks, a newer build published already, a file that is not the one
         its catalog entry gives. Its decision: data/out/gather.json. Any input may be absent: each absence
         is said in its notes. "Nothing is published yet" only when the release list shows no catalog.json
         and no public pack release; a read that fails, a catalog that cannot be read, or catalog.json or
         comma.json missing beside published packs stops gather before anything is decided.
publish  What gather decided, in phases: every file checked again; a complete draft release per state
         (created, every file uploaded and its size, and SHA-256 where GitHub gives it, read back; a failed
         state is tried once more after a pause, then keeps its published pack; a build published already
         has its release checked, and made anew when it is a draft or gone); catalog.json and comma.json
         merged from the published ones and this run's entries and checked (every other entry must be the
         one published, its release public, none older or missing; else nothing is published and the
         drafts are deleted); the published catalogs read again (changed since gather: nothing is switched);
         the drafts made public, then catalog.json uploaded, then comma.json (each only when it changed; a
         failed upload is read back: applied counts as uploaded, nothing changed sets the drafts back,
         anything else is tried again in rounds; a file left absent gets the one published before back,
         else what to do is reported); pack releases older than the newest config "keep_builds" of each
         state deleted, never one that catalog.json or comma.json names, and a left-over of a failed
         attempt that no catalog names; then the published
         states' inputs saved to the store (--inputs DIR/inputs-<state>/ and --shared-inputs DIR, the
         jobs' folders, only the items this code names for each; each one not given: this machine's
         data/). A state's comma side is published only when its result says it passed and every comma
         file is the one its comma.json entry gives; otherwise comma.json keeps that state's published
         entry (or none); comma.json is published whenever catalog.json is. --github: the GitHub CLI with
         the workflow's GITHUB_TOKEN (in GitHub Actions only from refs/heads/main); a gh command that can
         safely be repeated is tried up to four times on a rate limit, a server error or a network
         failure, and publish waits for the token's next hour (at most 65 minutes) when the requests left
         are fewer than a state's draft or the switch may take (at least 150). The pauses after failures
         of one command come out of 45 minutes (publish: 45 more from the switch on, and 15 more with one
         more token hour to set releases back after a failed switch), the waits for the token's hour are
         two at most: an outage ends the job by itself, red, with its report. A release
         list as long as its limit (1000) may be cut short: nothing is decided on it.
         --local DIR: the same into a folder laid out like GitHub Releases (DIR/<tag>/ holding hard links
         of the files, DIR/catalog/catalog.json and comma.json). Its report: data/out/publish-report.json
         and .md (the .md also added to GITHUB_STEP_SUMMARY), and the catalogs as published after it in
         data/out/after/. Exit 1 when a planned state kept its published pack or anything was not published.
seed-local DIR  A folder for a dry publish --local: the catalogs in --before (data/out/before) copied to
         DIR/catalog/ and an empty release folder for every build they name. DIR: empty or absent, in data/.
compare-catalog OLD NEW  Two catalog.json (or two comma.json) compared in shape, without the values that
         change every week (versions, days, road builds, sizes, hashes, serials, each only where it has its
         kind; entries matched by id, parts by name; a lower serial counts): one line and exit 0 when the
         same, else each difference on a line of its own and exit 1; exit 2 when a file cannot be read.

A local build: run, then gather --results data/out/results --packs data/out/site --planned '["pa"]'
--local DIR, then publish --local DIR --store DIR (also for several states: list them all in --planned).

A run of one state (the workflow's job per state) takes what other jobs of the same workflow run made:
  --extracts-from DIR   the state's extract from DIR/extract-<state>/ (one .osm.pbf, its .md5 and the
                        state's .poly) instead of Geofabrik; the MD5 is checked, the header's day is the
                        snapshot.
  --routing-from DIR    the state's routing pack from DIR/<state>/ instead of building the routing part;
                        DIR/routing-report.json, the routing build's report, must say its cut is "ok". A
                        missing folder or report, or another cut, fails the run. The routing builder's
                        config step (step routing-config) then writes the build config the route check's
                        engine config starts from, which the routing job does not hand over.
  --created-utc T       the packs' creation time (YYYY-MM-DDThh:mm:ssZ) instead of this run's start, so every
                        pack of one workflow run has the same version.
  --shared-inputs DIR   the shared inputs the inputs command refreshed (DIR/shared-inputs.json) are put over
                        the ones restored from the store, and the shared inputs are not refreshed here (the
                        state's own ones still are). A missing folder or file: the store's copies are used.
run always writes data/out/results/result-<state>/result.json for every state (also when it failed: the
stage and the error), and data/out/result.json too for a run of one state; in a job of one state
(--extracts-from or --routing-from) that passed, the state's inputs that differ from the store's go
under data/out/inputs-out/.
setup --mapd-from DIR copies Mapd's program and its record (mapd, mapd.json) from DIR first; Mapd's
setup then builds it only when the copy is missing or not built from the pinned source.

routing  The joint routing graph of the given states, cut into one routing pack per state: each state's
         extract from DIR/extract-<state>/ (MD5 checked); every extract must carry one map time (the
         time most of them carry; among equally common ones the latest), a state with another one or
         without a usable extract is left out; packbuilder/routing/build.py step by step under a
         deadline (and in a memory group when config "routing" "memory_max" is set); each cut state's
         pack moved to OUT/<shard>/<state>/ (shard = the state's place in --states mod config
         "routing" "shards"), with routing-report.json beside it and in data/out/. Exit 0 when at least
         one state was cut.
inputs   The shared (not per-state) inputs: restored from the store, refreshed by the rule of run, and the
         ones that differ from the store's packed into OUT with OUT/shared-inputs.json (always written:
         what was refreshed and kept, and whether Mapd's program, copied to OUT/mapd-tool/, was built).

The store holds the slower-changing inputs between runs: --store DIR (a folder) or --store-release
TAG (the assets of that GitHub release). Everything this script writes is under data/ (git-ignored).
Linux only (Ubuntu 24.04, like GitHub's ubuntu-24.04 runner); standard library only.
"""
from __future__ import annotations

import argparse
import fnmatch
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CONFIG = json.loads((REPO / "build" / "config.json").read_text(encoding="utf-8"))
# The state table (packbuilder/states/states.json): the first of these that exists. REPO is the packs
# repository's root there, and the folder packs-repo/ of the app repository, whose root is one level up.
STATES_TABLE = (REPO / "packbuilder" / "states" / "states.json",
                REPO.parent / "packbuilder" / "states" / "states.json")
DATA = REPO / "data"
OUT = DATA / "out"
LOGS = OUT / "logs"
RUN_JSON = OUT / "run.json"
VENV = REPO / ".venv"
COMMA = OUT / "comma"                        # the comma-only parts of each pack: data/out/comma/us-<state>/
COMMA_DATA = DATA / "comma"
MAPD_TOOL = COMMA_DATA / "mapd-tool"         # Mapd's program, built by setup from StarPilot's pinned source
COMMA_SETUP = COMMA_DATA / "setup.json"      # setup's record of Mapd's build (run clears data/out, not this)
COMMA_FORMAT = "beamline-comma-catalog/1"
UA = {"User-Agent": "beamline-packs-build"}
PACK_TAG = re.compile(r"(us-[a-z]{2})-([0-9]{12})")   # always with fullmatch


# ------------------------------------------------------------------ small helpers
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_file(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(REPO).as_posix()
    except ValueError:
        return Path(p).name


def tree_bytes(p: Path) -> int:
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def py(builder: str) -> str:
    return str(VENV / builder / "bin" / "python")


def state_table_file() -> Path:
    """The state table's file: the first of STATES_TABLE that exists."""
    for p in STATES_TABLE:
        if Path(p).is_file():
            return Path(p)
    raise SystemExit("the state table packbuilder/states/states.json was not found")


def state_table() -> dict:
    """The states of the state table: {key (the postal code in lower case): its entry (usps, fips, name,
    slug = Geofabrik's folder and file name, iso, osm_relation, counties, bbox, mid_lat)}."""
    return json.loads(state_table_file().read_text(encoding="utf-8"))["states"]


def state_info(st: str) -> dict:
    """What the build uses of a state: its name and Geofabrik name from the state table, its address steps
    and search cases from config "state_info" where the state has its own (else the config's defaults),
    and its typed search points where it has them."""
    entry, own = state_table()[st], CONFIG["state_info"].get(st, {})
    info = {"name": entry["name"], "geofabrik": entry["slug"],
            "addresses_steps": list(own.get("addresses_steps", CONFIG["addresses_steps_default"])),
            "search_cases": list(own.get("search_cases", CONFIG["search_cases_default"]))}
    if own.get("search_points"):
        info["search_points"] = own["search_points"]
    return info


def chosen_states() -> list[str]:
    """The states of this run as given, not checked: config "states", or a run of chosen states (the
    workflow's "states" input, e.g. "ca" for the California trial, beamline docs/next-round.md item 48)."""
    only = os.environ.get("BEAMLINE_STATES", "").strip()
    return [s.strip() for s in only.split(",") if s.strip()] if only else list(CONFIG["states"])


def states() -> list[str]:
    """chosen_states(), each of them a state of the state table."""
    st = chosen_states()
    table = state_table()
    bad = [s for s in st if s not in table]
    if not st or bad:
        raise SystemExit(f"config states {st}: unknown {bad}")
    return list(st)


def load_run() -> dict:
    return json.loads(RUN_JSON.read_text(encoding="utf-8")) if RUN_JSON.exists() else {}


def save_run(run: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = RUN_JSON.with_suffix(".tmp")
    tmp.write_text(json.dumps(run, indent=1) + "\n", encoding="utf-8")
    tmp.replace(RUN_JSON)


# ------------------------------------------------------------------ measured steps
PROC, CGROUPS = "/proc", "/sys/fs/cgroup"   # where Sampler reads (a test gives folders of its own)
GROUP_UNIT = "beamline-routing"            # a memory group's unit: <this>-<weekly's pid>-<step> (in_memory_group)


class Sampler:
    """A process tree's resident memory every 0.5 s (Linux /proc/<pid>/status), summed over its processes,
    and its peaks: VmRSS ("peak_rss_mb" of the step's record), which counts the file-backed pages each
    process maps (a builder's big temporary files, once per process that maps them), so it may exceed what
    the machine has; and RssAnon ("peak_anon_mb"), the private share of it (0 where the line is absent).
    When the tree runs in a memory group of this run (in_memory_group), also the peak of the group's own
    "anon" (its memory.stat; "group_anon_peak_mb", None when it cannot be read). And the lowest free disk."""

    def __init__(self, pid: int):
        self.pid, self.peak_rss, self.peak_anon, self.min_free = pid, 0, 0, shutil.disk_usage(REPO).free
        self.group_stat, self.group_anon_peak = None, None
        self.stop = threading.Event()
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def tree(self) -> list[int]:
        kids: dict[int, list[int]] = {}
        try:
            entries = os.listdir(PROC)
        except OSError:  # no /proc (a test on another system): nothing to measure
            return [self.pid]
        for d in entries:
            if d.isdigit():
                try:
                    with open(f"{PROC}/{d}/stat") as f:
                        ppid = int(f.read().rsplit(")", 1)[1].split()[1])
                    kids.setdefault(ppid, []).append(int(d))
                except (OSError, ValueError, IndexError):
                    pass
        out, todo = [], [self.pid]
        while todo:
            p = todo.pop()
            out.append(p)
            todo += kids.get(p, [])
        return out

    def loop(self) -> None:
        while True:
            self.sample()
            if self.stop.wait(0.5):
                break

    def sample(self) -> None:
        rss = anon = 0
        tree = self.tree()
        for p in tree:
            try:
                with open(f"{PROC}/{p}/status") as f:
                    for line in f:
                        k, _, v = line.partition(":")
                        if k == "VmRSS":
                            rss += int(v.split()[0]) * 1024
                        elif k == "RssAnon":
                            anon += int(v.split()[0]) * 1024
            except (OSError, ValueError, IndexError):
                pass
        self.peak_rss = max(self.peak_rss, rss)
        self.peak_anon = max(self.peak_anon, anon)
        self.group_anon(tree)
        self.min_free = min(self.min_free, shutil.disk_usage(REPO).free)

    def group_anon(self, tree: list[int]) -> None:
        """The anon of the memory group of this run that a process of the tree runs in, kept at its peak;
        nothing when there is none or it cannot be read."""
        if self.group_stat is None:
            for p in tree:
                try:
                    with open(f"{PROC}/{p}/cgroup") as f:
                        path = next((line[3:].strip() for line in f if line.startswith("0::")), "")
                except OSError:
                    continue
                if path.rsplit("/", 1)[-1].startswith(f"{GROUP_UNIT}-{os.getpid()}-"):
                    self.group_stat = Path(CGROUPS + path) / "memory.stat"
                    break
        if self.group_stat is None:
            return
        try:
            for line in self.group_stat.read_text().splitlines():
                k, _, v = line.partition(" ")
                if k == "anon":
                    self.group_anon_peak = max(self.group_anon_peak or 0, int(v))
        except (OSError, ValueError):
            pass

    def done(self) -> None:
        self.stop.set()
        self.th.join()


TIMED_OUT = 124   # a step's exit code when it ran past its time limit (as coreutils' timeout gives)


def kill_group(proc: subprocess.Popen) -> None:
    """The step's whole process group (its own session: step's start_new_session), so nothing it started
    (git, go, a compiler) is left running; only the process itself where there are no process groups."""
    if hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    else:
        proc.kill()


def step(run: dict, name: str, cmd: list, env: dict | None = None, check: bool = True,
         time_limit_s: float | None = None, kill=None) -> int:
    """Run one build step: output to data/out/logs/<name>.log, wall time, peak memory (Sampler: its
    "peak_rss_mb", "peak_anon_mb" and in a memory group "group_anon_peak_mb") and disk recorded.
    With time_limit_s the step runs in a process group of its own; past the limit the whole group is
    killed and the step counts as failed (exit TIMED_OUT, "timed_out" in run.json, a line in its log).
    kill(proc), when given, stops the step instead of kill_group (a step in a memory group of its own)."""
    stop = kill or kill_group
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / f"{name}.log"
    free0 = shutil.disk_usage(REPO).free
    t0 = time.time()
    timed_out = False
    print(f"== {name}" + (f" (time limit {time_limit_s:g} s)" if time_limit_s else ""), flush=True)
    with open(log, "w", encoding="utf-8", errors="replace") as lf:
        lf.write("$ " + " ".join(rel(Path(c)) if os.path.isabs(str(c)) else str(c) for c in cmd) + "\n")
        lf.flush()
        proc = subprocess.Popen([str(c) for c in cmd], stdout=lf, stderr=subprocess.STDOUT, cwd=REPO,
                                env={**os.environ, **(env or {})}, start_new_session=time_limit_s is not None)
        s = Sampler(proc.pid)
        try:
            rc = proc.wait(timeout=time_limit_s)
        except subprocess.TimeoutExpired:
            stop(proc)
            proc.wait()
            rc, timed_out = TIMED_OUT, True
            lf.write(f"\n== {name} ran past its time limit of {time_limit_s:g} s: its processes were killed\n")
        except BaseException:  # interrupted: a step in a session of its own gets no signal of the terminal
            if time_limit_s is not None:
                stop(proc)
                proc.wait()
            raise
        finally:
            s.done()
    rec = {"wall_s": round(time.time() - t0, 1), "peak_rss_mb": round(s.peak_rss / 2**20),
           "peak_anon_mb": round(s.peak_anon / 2**20), "disk_peak_extra_mb": round(max(0, free0 - s.min_free) / 2**20),
           "data_mb_after": round(tree_bytes(DATA) / 2**20), "returncode": rc}
    if s.group_anon_peak is not None:
        rec["group_anon_peak_mb"] = round(s.group_anon_peak / 2**20)
    if timed_out:
        rec["timed_out"] = True
        rec["time_limit_s"] = time_limit_s
    run.setdefault("steps", {})[name] = rec
    save_run(run)
    print(f"   {rec['wall_s']} s, peak {rec['peak_rss_mb']} MiB ({rec['peak_anon_mb']} MiB of it private), "
          f"data/ {rec['data_mb_after']} MiB, exit {rc}"
          + (f" (KILLED: past its time limit of {time_limit_s:g} s)" if timed_out else ""), flush=True)
    if rc != 0 and check:
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
        print("\n".join("   | " + t for t in tail))
        raise SystemExit(f"step {name} failed (exit {rc}); log {rel(log)}")
    return rc


# ------------------------------------------------------------------ the store of slower-changing inputs
REQUESTS = {"count": 0, "rate_limit": []}   # this command's gh commands (every try) and the token's reads


class Store:
    """Assets by name plus one index, inputs.json. A folder, or a GitHub release's assets (gh CLI, through
    gh() and its retries). Only a release that is positively not there reads as empty: any other failing
    read raises, so the index is never rewritten from nothing."""

    INDEX = "inputs.json"

    def __init__(self, folder: str | None = None, release: str | None = None):
        if bool(folder) == bool(release):
            raise SystemExit("give --store DIR or --store-release TAG")
        self.folder = Path(folder).expanduser().resolve() if folder else None
        self.release = release
        self.tmp = DATA / "store-tmp"

    def names(self) -> set[str]:
        if self.folder:
            return {p.name for p in self.folder.iterdir()} if self.folder.exists() else set()
        args = ("release", "view", self.release, "--json", "assets")
        try:
            v = gh_json(*args)
        except ReleaseError as e:
            if e.not_found:
                return set()  # no such release yet: the first run
            raise
        have = v.get("assets") if isinstance(v, dict) else None
        if not (isinstance(have, list) and all(isinstance(a, dict) and isinstance(a.get("name"), str) for a in have)):
            raise ReleaseError(args, "gh gave no readable answer")
        return {a["name"] for a in have}

    def get(self, name: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self.folder:
            shutil.copyfile(self.folder / name, dest)
            return
        self.tmp.mkdir(parents=True, exist_ok=True)
        gh("release", "download", self.release, "--pattern", name, "--dir", str(self.tmp), "--clobber")
        (self.tmp / name).replace(dest)

    def index(self) -> dict:
        """The store's index ({"assets": {name: record object}}); SystemExit when what it holds is not one."""
        if self.INDEX not in self.names():
            return {"format": "beamline-inputs/1", "assets": {}}
        p = self.tmp / ("index-" + self.INDEX)
        self.get(self.INDEX, p)
        idx = read_json_or_none(p)
        if not (isinstance(idx, dict) and isinstance(idx.get("assets"), dict)
                and all(isinstance(r, dict) for r in idx["assets"].values())):
            raise SystemExit("the store's index cannot be read as an index")
        return idx

    def put(self, name: str, src: Path) -> None:
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)
            link_or_copy(src, self.folder / (name + ".part"))
            (self.folder / (name + ".part")).replace(self.folder / name)
            return
        try:
            gh("release", "view", self.release)
        except ReleaseError as e:
            if not e.not_found:
                raise
            gh("release", "create", self.release, "--prerelease", "--title", "Build inputs", "--notes", INPUTS_NOTES)
        self.tmp.mkdir(parents=True, exist_ok=True)
        staged = self.tmp / name
        if staged.resolve() != src.resolve():
            link_or_copy(src, staged)
        gh("release", "upload", self.release, str(staged), "--clobber")


def link_or_copy(src: Path, dest: Path) -> None:
    """dest as a hard link of src (a copy only where a link is refused), replacing what was there."""
    dest.unlink(missing_ok=True)
    try:
        os.link(src, dest)
    except OSError:
        shutil.copyfile(src, dest)


INPUTS_NOTES = ("The slower-changing inputs of the weekly build, kept between runs so that a run does not "
                "download them from their publishers again (README, 'Inputs'). Not a pack: the app never "
                "reads this release. Sources and licences: ATTRIBUTION.md.")


def items(sts: list[str] | None = None) -> list[dict]:
    """The config's input items, per-state ones expanded for every state of the build (or of sts)."""
    out = []
    for it in CONFIG["inputs"]["items"]:
        if it.get("per_state"):
            for st in states() if sts is None else sts:
                if it.get("only_if_step") and it["only_if_step"] not in state_info(st)["addresses_steps"]:
                    continue
                d = json.loads(json.dumps(it).replace("{state}", st))
                d["state"] = st
                out.append(d)
        else:
            out.append(dict(it))
    return out


def shared_items() -> list[dict]:
    """The config's input items that are not per state (the same for every state of a run)."""
    return [dict(it) for it in CONFIG["inputs"]["items"] if not it.get("per_state")]


def item_files(it: dict) -> list[Path]:
    """The files an item covers (sorted), relative paths under its folder for a dir item."""
    base = REPO / it["path"]
    if it["kind"] == "file":
        return [base] if base.is_file() else []
    if not base.is_dir():
        return []
    files = sorted(p for p in base.rglob("*") if p.is_file())
    if it.get("include"):
        files = [p for p in files if any(fnmatch.fnmatchcase(p.relative_to(base).as_posix(), pat)
                                         for pat in it["include"])]
    return files


def item_identity(it: dict) -> tuple[str, int] | None:
    """SHA-256 over the item's files (name, size, SHA-256 of each) and their total size; None if empty."""
    files = item_files(it)
    if not files:
        return None
    base = REPO / it["path"]
    h, total = hashlib.sha256(), 0
    for p in files:
        name = p.name if it["kind"] == "file" else p.relative_to(base).as_posix()
        n = p.stat().st_size
        total += n
        h.update(f"{name}\t{n}\t{sha256_file(p)}\n".encode())
    return h.hexdigest(), total


def pack_item(it: dict, dest: Path) -> None:
    """A dir item as one tar (gzip when the item says so), deterministic: sorted, no owners, mtime 0."""
    base = REPO / it["path"]
    mode = "w:gz" if it.get("compress") else "w"
    with tarfile.open(dest, mode, format=tarfile.USTAR_FORMAT) as t:
        for p in item_files(it):
            ti = tarfile.TarInfo(p.relative_to(base).as_posix())
            ti.size, ti.mtime, ti.mode, ti.uid, ti.gid, ti.uname, ti.gname = p.stat().st_size, 0, 0o644, 0, 0, "", ""
            with open(p, "rb") as f:
                t.addfile(ti, f)


def unpack_item(it: dict, src: Path) -> None:
    base = REPO / it["path"]
    base.mkdir(parents=True, exist_ok=True)
    with tarfile.open(src, "r:*") as t:
        for m in t.getmembers():
            target = (base / m.name).resolve()
            if not m.isfile() or not str(target).startswith(str(base.resolve()) + os.sep):
                raise SystemExit(f"input {it['name']}: unsafe entry {m.name!r}")
        t.extractall(base, filter="data")


def restore_inputs(run: dict, store: Store, its: list[dict] | None = None) -> dict:
    """Every input item (of its, default all) the store holds and data/ lacks is restored. Returns the
    store's index."""
    its = items() if its is None else its
    idx = store.index()
    names = store.names()
    restored = []
    for it in its:
        if item_identity(it) is not None or it["name"] not in names or it["name"] not in idx["assets"]:
            continue
        if it["kind"] == "file":
            store.get(it["name"], REPO / it["path"])
        else:
            tmp = DATA / "store-tmp" / it["name"]
            store.get(it["name"], tmp)
            unpack_item(it, tmp)
            tmp.unlink()
        restored.append(it["name"])
    run["inputs_restored"] = restored
    print(f"== inputs restored from the store: {len(restored)} of {len(its)} items", flush=True)
    return idx


def head_last_modified(url: str) -> str:
    req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.headers.get("Last-Modified", "")


def refresh_inputs(run: dict, idx: dict, its: list[dict] | None = None) -> None:
    """Upstream items: fetched again when the publisher has a newer file and the kept one is old enough.
    max_age items: fetched again when older than max_age_days (the kept copy stays if that fails).
    Of its (default all items)."""
    manifest_p = REPO / "data/map/work/data/sources/manifest.json"
    manifest = json.loads(manifest_p.read_text(encoding="utf-8")) if manifest_p.exists() else {}
    refreshed, kept = [], []
    for it in (items() if its is None else its):
        pol = it["policy"]
        if pol == "upstream" and it["name"] in manifest and (REPO / it["path"]).exists():
            rec = manifest[it["name"]]
            age = (now_utc() - datetime.strptime(rec["downloaded_utc"], "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc)).days
            try:
                lm = head_last_modified(rec["url"])
            except OSError as e:
                kept.append(f"{it['name']} (publisher not reached: {type(e).__name__})")
                continue
            if lm and lm != rec.get("last_modified") and age >= it.get("min_age_days", 0):
                rc = step(run, f"refresh-{it['name']}", [py("map"), "packbuilder/map/fetch_sources.py", "--only",
                                                          it["name"], "--force"], check=False)
                (refreshed if rc == 0 else kept).append(it["name"])
        elif pol == "max_age" and it["name"] in idx["assets"] and item_identity(it) is not None:
            got = idx["assets"][it["name"]].get("fetched_utc", "1970-01-01T00:00:00Z")
            age = (now_utc() - datetime.strptime(got, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).days
            if age >= it["max_age_days"]:
                base = REPO / it["path"]
                backup = DATA / "store-tmp" / ("old-" + it["name"])
                pack_item(it, backup)
                for p in item_files(it):
                    p.unlink()
                st = it["state"]
                rc = step(run, f"refresh-{it['name']}", [py("addresses"), "packbuilder/addresses/run.py", "--only",
                                                          it["only_if_step"]], env=addr_env(st), check=False)
                if rc == 0:
                    refreshed.append(it["name"])
                else:
                    unpack_item(it, backup)
                    kept.append(f"{it['name']} (refresh failed, the kept copy is used)")
                backup.unlink(missing_ok=True)
                _ = base
    run["inputs_refreshed"], run["inputs_kept_on_failure"] = refreshed, kept
    print(f"== inputs refreshed: {refreshed or 'none'}; kept: {kept or 'none'}", flush=True)


def sources_manifest() -> dict:
    """The map sources' download record (fetch_sources.py): where each upstream item came from."""
    p = REPO / "data/map/work/data/sources/manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def input_record(it: dict, ident: tuple[str, int], asset: Path, manifest: dict) -> dict:
    """The store index's record of an item saved as the file asset."""
    rec = {"path": it["path"], "kind": it["kind"], "identity": ident[0], "bytes": ident[1],
           "asset_bytes": asset.stat().st_size, "saved_utc": iso(now_utc()), "fetched_utc": iso(now_utc())}
    if it["name"] in manifest:
        rec.update(url=manifest[it["name"]].get("url"), last_modified=manifest[it["name"]].get("last_modified"),
                   fetched_utc=manifest[it["name"]].get("downloaded_utc", rec["fetched_utc"]))
    return rec


def export_inputs(its: list[dict], idx: dict, dest: Path) -> dict:
    """Each item of its whose content differs from the store's index (or that it lacks) as the store's
    asset in dest (a dir item packed), for publish to put into the store (put_inputs).
    Returns {name: the index record it gets}."""
    manifest = sources_manifest()
    out = {}
    for it in its:
        ident = item_identity(it)
        if ident is None or idx["assets"].get(it["name"], {}).get("identity") == ident[0]:
            continue
        dest.mkdir(parents=True, exist_ok=True)
        asset = dest / it["name"]
        if it["kind"] == "file":
            shutil.copyfile(REPO / it["path"], asset)
        else:
            pack_item(it, asset)
        out[it["name"]] = input_record(it, ident, asset, manifest)
    return out


def use_shared_inputs(run: dict, folder: Path) -> None:
    """The shared inputs the inputs command refreshed (folder/shared-inputs.json "assets") put over the
    ones restored from the store, each checked against its record. A missing folder or file, or a record
    of an inputs command that failed ("ok": false), means the store's copies are used."""
    rec_p = folder / "shared-inputs.json"
    rec = json.loads(rec_p.read_text(encoding="utf-8")) if rec_p.is_file() else None
    note = (f"no {rec_p.name} in {rel(folder)}" if rec is None
            else f"the inputs job failed ({rec.get('error')})" if rec.get("ok") is not True else None)
    if note:
        run["shared_inputs"] = {"used": [], "note": f"{note}: the store's copies are used"}
        print(f"== shared inputs: {run['shared_inputs']['note']}", flush=True)
        return
    shared = {it["name"]: it for it in shared_items()}
    used = []
    for name, r in sorted((rec.get("assets") or {}).items()):
        it, src = shared.get(name), folder / name
        if it is None or not src.is_file():
            raise SystemExit(f"shared inputs: {name} is {'not a shared input' if it is None else 'missing'} in {rel(folder)}")
        if it["kind"] == "file":
            (REPO / it["path"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, REPO / it["path"])
        else:
            for p in item_files(it):
                p.unlink()
            unpack_item(it, src)
        ident = item_identity(it)
        if ident is None or ident[0] != r.get("identity"):
            raise SystemExit(f"shared inputs: {name} from {rel(folder)} is not the item its record describes")
        used.append(name)
    run["shared_inputs"] = {"used": used, "refreshed": rec.get("refreshed", []), "mapd": rec.get("mapd")}
    print(f"== shared inputs from the inputs job: {used or 'none refreshed'}", flush=True)


def source_problem(folder: Path, assets, allowed: set[str]) -> str | None:
    """Why a folder of packed inputs (assets: {asset name: its index record}) may not go into the store: a
    name this code does not define for that folder (allowed), a record that is not an object, a file that
    is not directly in the folder at the size its record gives. None when every one is right."""
    if not isinstance(assets, dict):
        return "its list of assets is not an object"
    for name, rec in sorted(assets.items()):
        f = folder / name if isinstance(name, str) else None
        if name not in allowed:
            return f"{name!r} is not an input of this folder"
        if not isinstance(rec, dict):
            return f"{name}: its record is not an object"
        if not (f.parent == folder and f.is_file() and not f.is_symlink() and f.stat().st_size == rec.get("asset_bytes")):
            return f"{name}: not a file of the folder at the size its record gives"
    return None


def put_inputs(store: Store, sources: list[tuple[Path, dict, set[str]]],
               idx: dict | None = None) -> tuple[list[str], list[str]]:
    """The packed inputs of sources (a folder, {asset name: its index record} as export_inputs, a state
    job's inputs-out.json or the inputs job's shared-inputs.json give them, and the asset names this code
    defines for that folder) put into the store, then its index rewritten once. A folder with anything
    else in it (source_problem) is refused whole. Returns (the names saved, the problems)."""
    saved, problems, ok = [], [], []
    for folder, assets, allowed in sources:
        why = source_problem(folder, assets, allowed)
        if why:
            problems.append(f"{rel(folder)} refused, nothing of it is stored: {why}")
        elif assets:
            ok.append((folder, assets))
    if not ok:
        return saved, problems
    idx = store.index() if idx is None else idx
    for folder, assets in ok:
        for name, rec in sorted(assets.items()):
            store.put(name, folder / name)
            idx["assets"][name] = rec
            saved.append(name)
    p = DATA / "store-tmp" / Store.INDEX
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    store.put(Store.INDEX, p)
    return saved, problems


# ------------------------------------------------------------------ setup
def java_major() -> int:
    """The major version of the `java` on PATH (the one Maven and the map build run); 0 when there is none."""
    try:
        out = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr
    except OSError:
        return 0
    m = re.search(r'version "(\d+)', out)
    return int(m.group(1)) if m else 0


def cmd_setup(a) -> None:
    if java_major() < 21:
        raise SystemExit(f"Java 21 or newer is needed on PATH (found {java_major() or 'none'}; JAVA_HOME="
                         f"{os.environ.get('JAVA_HOME', '')}): build/setup_ubuntu.sh installs one")
    run = load_run()
    VENV.mkdir(exist_ok=True)
    py312 = shutil.which("python3.12") or sys.executable
    step(run, "setup-routing-env", [py312, "tools/fetch_routing_env.py"])
    for b in ("map", "search", "addresses"):
        if not (VENV / b / "bin" / "python").exists():
            step(run, f"setup-venv-{b}", [py312, "-m", "venv", str(VENV / b)])
        step(run, f"setup-pip-{b}", [py(b), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r",
                                     f"packbuilder/{b}/requirements.txt"])
    step(run, "setup-maven", [py312, "tools/fetch_map_tools.py", "maven"])
    step(run, "setup-profile-jar", [py("map"), "packbuilder/map/build_profile.py"])
    if getattr(a, "mapd_from", None):
        take_mapd(Path(a.mapd_from).expanduser().resolve())
    setup_comma(run)


MAPD_FILES = ("mapd", "mapd.json")   # Mapd's program and its record of what it was built from (mapd.py setup)


def take_mapd(folder: Path) -> None:
    """Mapd's program and record built by another job of the same workflow run, into the Mapd tool folder
    (made executable again: an artifact does not keep file modes). mapd.py setup then keeps it when it was
    built from the pinned source, and builds it itself otherwise."""
    if not all((folder / n).is_file() for n in MAPD_FILES):
        print(f"== Mapd: {rel(folder)} holds no {' and '.join(MAPD_FILES)}: Mapd is built here", flush=True)
        return
    MAPD_TOOL.mkdir(parents=True, exist_ok=True)
    for n in MAPD_FILES:
        shutil.copyfile(folder / n, MAPD_TOOL / n)
    os.chmod(MAPD_TOOL / "mapd", 0o755)
    print(f"== Mapd: the program built in this workflow run's inputs job is used ({rel(folder)})", flush=True)


def share_mapd(dest: Path) -> dict:
    """Mapd's program and record into dest when this machine's setup built it; what happened."""
    try:
        why = comma_setup_problem()
        if why is None and not (MAPD_TOOL / "mapd.json").is_file():
            why = "Mapd's record mapd.json is missing from data/comma/mapd-tool"
        if why:
            return {"ok": False, "why": why}
        dest.mkdir(parents=True, exist_ok=True)
        for n in MAPD_FILES:
            shutil.copyfile(MAPD_TOOL / n, dest / n)
    except (OSError, ValueError) as e:
        return {"ok": False, "why": error_text(e)}
    return {"ok": True, "files": [f"{dest.name}/{n}" for n in MAPD_FILES]}


def setup_comma(run: dict) -> bool:
    """Mapd's generator (the comma's speed-limit map): Go and StarPilot's source at the commit
    packbuilder/comma/pins.json pins (a C compiler, pkg-config and zlib's developer files:
    setup_ubuntu.sh). A failure here never stops the setup: it is recorded in data/comma/setup.json
    (with the step's log beside it, as run clears data/out), and run then leaves the comma side out.
    Like every comma step it has the comma time limit (a stalled fetch is killed and counts as failed)."""
    rec = {"utc": iso(now_utc()), "ok": False}
    try:
        why = comma_step(run, "setup-mapd", [py("map"), "packbuilder/comma/mapd.py", "setup", "--dest", str(MAPD_TOOL)])
        rec["ok"] = why is None and (MAPD_TOOL / "mapd").is_file()
        if not rec["ok"]:
            rec["error"] = f"packbuilder/comma/mapd.py setup: {why or 'it built no mapd program'}"
    except (Exception, SystemExit) as e:  # noqa: BLE001 - nothing on the comma side may stop the phone's packs
        rec["error"] = f"{type(e).__name__}: {e}"
    COMMA_DATA.mkdir(parents=True, exist_ok=True)
    log = LOGS / "setup-mapd.log"
    if not rec["ok"] and log.is_file():
        shutil.copyfile(log, COMMA_DATA / "setup-mapd.log")
        rec["log"] = "data/comma/setup-mapd.log"
    tmp = COMMA_SETUP.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    tmp.replace(COMMA_SETUP)
    if not rec["ok"]:
        if log.is_file():  # the log itself is not among a failed run's kept files unless the build got that far
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            print("   the end of setup-mapd.log:", flush=True)
            for line in tail:
                print("   | " + line[:300], flush=True)
        print(f"== COMMA SIDE: the setup of Mapd's generator failed ({rec['error']}). The phone's packs are built "
              f"and published as usual; this week's comma files and comma.json are not (the published comma.json "
              f"stays), and the run ends as failed after publishing.", flush=True)
    return rec["ok"]


# ------------------------------------------------------------------ the comma side, kept apart from the phone's
# Every comma step (Mapd's setup, the three parts, their check, comma.json) runs through comma_stage:
# its failure is recorded in run.json "comma" and the later comma steps are skipped, while the phone's
# packs and catalog.json are built, checked and published exactly as if there were no comma side.
# publish then leaves the published comma.json as it is and ends as failed (after publishing).
def comma_state(run: dict) -> dict:
    return run.setdefault("comma", {"ok": None})


def comma_time_limit() -> int:
    """The time limit of every comma step (config "comma" "step_time_limit_s"; 30 minutes): a stalled git
    fetch or Go module download must not use up the job's time and so hold back the phone's packs."""
    return int(CONFIG.get("comma", {}).get("step_time_limit_s", 1800))


def comma_step(run: dict, name: str, cmd: list) -> str | None:
    """One comma command through step() under the comma time limit: None when it passed, else why not
    (its exit, or that it ran past the limit and was killed with everything it started)."""
    limit = comma_time_limit()
    rc = step(run, name, cmd, check=False, time_limit_s=limit)
    if rc == 0:
        return None
    if (run.get("steps", {}).get(name) or {}).get("timed_out"):
        return f"{name} ran past its time limit of {limit} s and was stopped; log data/out/logs/{name}.log"
    return f"{name} failed (exit {rc}); log data/out/logs/{name}.log"


def comma_fail(run: dict, stage: str, why: str) -> None:
    c = comma_state(run)
    c["ok"] = False
    c.setdefault("failed", {"stage": stage, "why": why})
    save_run(run)
    print(f"== COMMA SIDE FAILED ({stage}): {why}\n   The phone's packs and catalog.json go on as if there were no "
          f"comma side; this week's comma.json is not published (the published one stays) and the run ends as "
          f"failed after publishing.", flush=True)


def comma_stage(run: dict, stage: str, fn) -> bool:
    """One comma step: fn() returns None when it passed, else why not. Skipped once the comma side has
    failed; no error of it ever reaches the phone's side. True when it ran and passed."""
    c = comma_state(run)
    if c.get("ok") is False:
        c.setdefault("skipped", []).append(stage)
        save_run(run)
        print(f"== comma {stage}: skipped (the comma side failed: {(c.get('failed') or {}).get('stage', '?')})",
              flush=True)
        return False
    try:
        why = fn()
    except (Exception, SystemExit) as e:  # noqa: BLE001 - nothing on the comma side may stop the phone's packs
        why = f"{type(e).__name__}: {e}"
    if why:
        comma_fail(run, stage, str(why))
        # A failed comma step leaves nothing behind that the phone's steps after it must share the disk
        # with (Mapd's work folder is gigabytes; a hosted runner has little room). The logs stay.
        try:
            remove(COMMA_DATA / "work", COMMA)
        except OSError as e:
            print(f"== comma {stage}: could not clear the comma work folders ({e})", flush=True)
        return False
    return True


def comma_setup_problem() -> str | None:
    """Why Mapd's generator is not ready (setup's record, data/comma/setup.json); None when it is."""
    if not COMMA_SETUP.is_file():
        return "Mapd's generator was not set up (weekly.py setup records it in data/comma/setup.json)"
    rec = json.loads(COMMA_SETUP.read_text(encoding="utf-8"))
    if not rec.get("ok"):
        saved = COMMA_DATA / "setup-mapd.log"
        if saved.is_file():  # into this run's logs, which a failed workflow run keeps
            LOGS.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(saved, LOGS / "setup-mapd.log")
        return f"the setup of Mapd's generator failed: {rec.get('error', 'no reason recorded')}"
    if not (MAPD_TOOL / "mapd").is_file():
        return "Mapd's program is missing from data/comma/mapd-tool"
    return None


# ------------------------------------------------------------------ the OSM extracts
def osm_timestamp(pbf: Path) -> str:
    code = ("import osmium,sys; r=osmium.io.Reader(sys.argv[1], osmium.osm.osm_entity_bits.NOTHING); "
            "print(r.header().get('osmosis_replication_timestamp')); r.close()")
    out = subprocess.run([py("search"), "-c", code, str(pbf)], capture_output=True, text=True, check=True).stdout
    ts = out.strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}T", ts):
        raise SystemExit(f"{pbf.name}: no replication timestamp in its header ({ts!r})")
    return ts


_REACH_LAST: dict[str, float] = {}   # host -> when reach() last looked at it (time.monotonic())


def reach(url: str, every_s: float = 20.0) -> str | None:
    """What each address of the url's host answers to a plain connection, for the log after a request
    failed without an HTTP answer (2026-11-24: Geofabrik "[Errno 101] Network is unreachable" on every
    try). urllib reports only the last address it tried, so an IPv6 address a machine without IPv6
    cannot reach hides why IPv4 failed; here every address gets its own line part. Only the server's
    own (public) addresses are named, nothing about this machine. None when the host was looked at
    less than [every_s] ago (one look per round of tries, not one per request)."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    now = time.monotonic()
    if now - _REACH_LAST.get(host, -1e9) < every_s:
        return None
    _REACH_LAST[host] = now
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        return f"{host}: the name lookup failed ({type(e).__name__}: {e})"
    seen: set[str] = set()
    out = []
    for fam, kind, proto, _, addr in infos:
        if addr[0] in seen:
            continue
        seen.add(addr[0])
        t0 = time.monotonic()
        try:
            with socket.socket(fam, kind, proto) as s:
                s.settimeout(15)
                s.connect(addr)
            res = "connects"
        except OSError as e:
            res = f"{type(e).__name__} [Errno {e.errno}] {e.strerror}" if e.errno else f"{type(e).__name__}: {e}"
        out.append(f"{'IPv6' if fam == socket.AF_INET6 else 'IPv4'} {addr[0]} {res} ({time.monotonic() - t0:.1f} s)")
    return f"{host} port {port}: " + ("; ".join(out) or "no address")


def log_reach(url: str, e: OSError) -> None:
    """After a failed request: the per-address look of reach() when the server gave no HTTP answer."""
    if getattr(e, "code", None) is None:
        r = reach(url)
        if r:
            print(f"     addresses: {r}", flush=True)


def download(url: str, dest: Path, tries: int = 5) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, \
                    open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            tmp.replace(dest)
            return
        except OSError as e:
            print(f"   {dest.name}: attempt {attempt} failed ({type(e).__name__}: {e}); retrying", flush=True)
            log_reach(url, e)
            time.sleep(10 * attempt)
    raise SystemExit(f"download failed: {url}")


GEOFABRIK_PAUSES_S = (30, 90, 240)   # between the tries to find a state's folder


def url_exists(url: str) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA, method="HEAD"), timeout=60):
            return True
    except OSError as e:
        if getattr(e, "code", None) != 404:  # "not there" is an answer; anything else is worth a line in the log
            print(f"   {url}: {type(e).__name__}: {e}", flush=True)
            log_reach(url, e)
        return False


def fetch_text(url: str) -> str:
    """A small text page (a folder listing): at most 4 MiB."""
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read(4 << 20).decode("utf-8", "replace")


def dated_extracts(folder: str, name: str) -> list[str]:
    """The dated extracts "<name>-YYMMDD.osm.pbf" Geofabrik's listing of the folder links to, newest
    first (the listing's own links are only read for their file names; every download is made from
    the folder's address). [] when the listing cannot be read."""
    try:
        page = fetch_text(folder + "/")
    except OSError as e:
        print(f"   {folder}/: the listing cannot be read ({type(e).__name__}: {e})", flush=True)
        log_reach(folder + "/", e)
        return []
    rule = re.compile(rf"^{re.escape(name)}-(\d{{6}})\.osm\.pbf$")
    found = set()
    for href in re.findall(r"""href\s*=\s*["']([^"'<>]+)["']""", page):
        last = href.split("?", 1)[0].split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        if rule.match(last):
            found.add(last)
    return sorted(found, key=lambda f: f[len(name) + 1:len(name) + 7], reverse=True)


def geofabrik_dir(name: str) -> str:
    """The folder of a state's files. Geofabrik moved the US states into one folder each
    (north-america/us/<state>/...; the flat north-america/us/<state>-latest... links answer 404 since
    November 2026); the flat layout is tried second in case it comes back. A folder without the
    latest extract's .md5 is still taken when its listing has dated extracts (fetch_extracts' fallback)."""
    base = CONFIG["geofabrik_base"]
    folders = (f"{base}/{name}", base)
    # Neither answer may only mean that the server did not answer for a moment (it happened): asked again
    # after each pause of GEOFABRIK_PAUSES_S before the run gives up.
    for pause in (*GEOFABRIK_PAUSES_S, None):
        for d in folders:
            if url_exists(f"{d}/{name}-latest.osm.pbf.md5"):
                return d
        for d in folders:
            if dated_extracts(d, name):
                print(f"   Geofabrik: no {name}-latest.osm.pbf.md5 under {d}/, but dated extracts are listed there",
                      flush=True)
                return d
        if pause is not None:
            print(f"   Geofabrik: no answer for {name} under {base}/; asking again in {pause} s", flush=True)
            time.sleep(pause)
    raise SystemExit(f"Geofabrik: no {name}-latest.osm.pbf.md5 and no dated extract under {base}/{name}/ or {base}/")


def md5_of(md5_path: Path) -> str:
    """The MD5 a Geofabrik .md5 file gives ("<32 hex>  <file name>")."""
    words = md5_path.read_text(encoding="utf-8", errors="replace").split()
    if not words or not re.fullmatch(r"[0-9a-fA-F]{32}", words[0]):
        raise SystemExit(f"{md5_path.name} holds no MD5")
    return words[0].lower()


def fetch_checked(url: str, dest: Path, tries: int = 3) -> str:
    """url's file into dest, matching its own url.md5 (fetched again when it differs: the file may
    have changed upstream). Returns the MD5; SystemExit when it cannot be downloaded or never matches."""
    md5p = dest.with_name(dest.name + ".md5")
    for _ in range(tries):
        download(url + ".md5", md5p)
        want = md5_of(md5p)
        if not (dest.exists() and md5_file(dest) == want):
            download(url, dest)
        if md5_file(dest) == want:
            return want
        print(f"   {dest.name}: MD5 differs from its .md5 (the file changed upstream?); again", flush=True)
    raise SystemExit(f"{url.rsplit('/', 1)[-1]}: its MD5 still differs from its .md5 after {tries} tries")


def header_time(ts: str) -> datetime:
    return datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def fetch_dated(osm: Path, base: str, name: str) -> tuple[Path, str, str, list[str]]:
    """The fallback when the latest extract cannot be used: the newest dated extract of the folder that
    downloads, matches its own .md5 and whose map date (its header) is at most config
    "extract_fallback" "max_age_days" old (default 10). Returns (file, md5, header time, what was
    tried before it); SystemExit naming every file tried when none qualifies."""
    limit = float(CONFIG.get("extract_fallback", {}).get("max_age_days", 10))
    now = now_utc()
    tried = []
    for fname in dated_extracts(base, name):
        named = datetime.strptime(fname[len(name) + 1:len(name) + 7], "%y%m%d").replace(tzinfo=timezone.utc)
        if (now - named).total_seconds() > (limit + 1) * 86400:  # by its name already too old: so are the rest
            tried.append(f"{fname} and older (named more than {limit:g} days ago)")
            break
        dest = osm / fname
        try:
            md5 = fetch_checked(f"{base}/{fname}", dest)
            ts = osm_timestamp(dest)
        except SystemExit as e:
            tried.append(f"{fname} ({e})")
            remove(dest, dest.with_name(dest.name + ".part"))
            continue
        age = (now - header_time(ts)).total_seconds() / 86400
        if age > limit:
            tried.append(f"{fname} (map date {ts}, {age:.1f} days old, over the limit of {limit:g})")
            remove(dest)
            continue
        return dest, md5, ts, tried
    raise SystemExit(f"{name}: no dated extract of {base}/ qualifies either (tried: {'; '.join(tried) or 'none listed'})")


def fetch_from_geofabrik(osm: Path, name: str) -> tuple[Path, str, dict]:
    """One state's extract and .poly from Geofabrik: the latest, else the newest dated one that qualifies.
    Returns (file, md5, what run.json records about its source); SystemExit when Geofabrik gives neither."""
    base = geofabrik_dir(name)
    latest = osm / f"{name}-latest.osm.pbf"
    try:
        md5 = fetch_checked(f"{base}/{name}-latest.osm.pbf", latest)
        try:
            osm_timestamp(latest)  # a file that matches its .md5 but has no readable map date is no use either
        except subprocess.CalledProcessError as e:
            raise SystemExit(f"{latest.name}: its header cannot be read ({e})") from None
        path, rec = latest, {"source": "latest", "source_file": latest.name}
    except SystemExit as e:
        reason = str(e)
        print(f"== {name}: the latest extract cannot be used ({reason}); looking for the newest dated extract "
              f"of {base}/", flush=True)
        remove(latest, latest.with_name(latest.name + ".part"), latest.with_name(latest.name + ".md5"))
        try:
            path, md5, ts, tried = fetch_dated(osm, base, name)
        except SystemExit as e2:
            raise SystemExit(f"{name}: the latest extract cannot be used ({reason}), and {e2}") from None
        rec = {"source": "dated", "source_file": path.name, "fallback_reason": reason}
        if tried:
            rec["fallback_skipped"] = tried
        print(f"== {name}: USING {path.name} (map date {ts}) instead of {latest.name}, because: {reason}"
              + (f"; skipped first: {'; '.join(tried)}" if tried else ""), flush=True)
    download(f"{base}/{name}.poly", osm / f"{name}.poly")
    return path, md5, rec


def kept_names(names: set[str], name: str) -> list[str]:
    """The extracts of a state the store keeps ("extract-<name>-YYMMDD.osm.pbf"), newest first."""
    rule = re.compile(rf"^extract-{re.escape(name)}-(\d{{6}})\.osm\.pbf$")
    return sorted((n for n in names if rule.match(n)), reverse=True)


def kept_extract(store: Store | None, osm: Path, name: str) -> tuple[Path, str, str]:
    """The newest extract of the state the store keeps (earlier publishes kept one per state), with its
    .md5 and the state's .poly: it must match that .md5 and its map date (its header) must be at most
    config "extract_fallback" "max_age_days" old. Returns (file, md5, header time)."""
    if store is None:
        raise SystemExit(f"{name}: there is no store to look in")
    limit = float(CONFIG.get("extract_fallback", {}).get("max_age_days", 10))
    names = store.names()
    poly = f"extract-{name}.poly"
    tried = []
    for asset in kept_names(names, name):
        if asset + ".md5" not in names or poly not in names:
            tried.append(f"{asset} (its .md5 or {poly} is not kept)")
            continue
        dest = osm / asset[len("extract-"):]
        md5p = dest.with_name(dest.name + ".md5")
        store.get(asset + ".md5", md5p)
        md5 = md5_of(md5p)
        if not (dest.exists() and md5_file(dest) == md5):
            store.get(asset, dest)
        try:
            if md5_file(dest) != md5:
                raise SystemExit("its MD5 differs from its .md5")
            ts = osm_timestamp(dest)
        except (SystemExit, subprocess.CalledProcessError) as e:
            tried.append(f"{asset} ({e})")
            remove(dest, md5p)
            continue
        age = (now_utc() - header_time(ts)).total_seconds() / 86400
        if age > limit:
            tried.append(f"{asset} (map date {ts}, {age:.1f} days old, over the limit of {limit:g})")
            remove(dest, md5p)
            continue
        store.get(poly, osm / f"{name}.poly")
        return dest, md5, ts
    raise SystemExit(f"{name}: the store keeps no usable extract (tried: {'; '.join(tried) or 'none kept'})")


def fetch_extracts(run: dict, store: Store | None = None) -> str:
    """This week's Geofabrik extract of every state (MD5 checked) and its .poly. When the latest extract
    cannot be downloaded (after download's retries) or never matches its .md5, the newest dated extract
    of the same folder that qualifies is used instead (fetch_dated); when Geofabrik gives nothing usable
    at all, the extract the store keeps, if it keeps one (kept_extract). Which one, and why,
    is said plainly in the log and in run.json ("extracts" of the state: "source", "source_file",
    "fallback_reason"). Returns the snapshot YYMMDD (the date of the extracts' replication timestamp,
    from each file's header); every state must share it."""
    osm = DATA / "osm"
    t0 = time.time()
    got = {}
    for st in states():
        name = state_info(st)["geofabrik"]
        try:
            path, md5, rec = fetch_from_geofabrik(osm, name)
        except SystemExit as e:
            # Geofabrik gave nothing usable (in November 2026 its server could not be reached from GitHub's
            # runners for hours): the extract the store keeps, if any, under the same
            # age limit. A run from the same extract builds the same map with this week's builders.
            reason = str(e)
            print(f"== {name}: nothing usable from Geofabrik ({reason}); looking in the store", flush=True)
            try:
                path, md5, ts = kept_extract(store, osm, name)
            except SystemExit as e2:
                raise SystemExit(f"{reason}; and {e2}") from None
            rec = {"source": "store", "source_file": "extract-" + path.name, "fallback_reason": reason}
            print(f"== {name}: USING the extract kept in the store, {path.name} (map date {ts}), because: {reason}",
                  flush=True)
        ts = osm_timestamp(path)
        got[st] = (name, ts, md5, path, rec)
    days = {v[1][:10] for v in got.values()}
    if len(days) != 1:
        raise SystemExit(f"the extracts are of different days {sorted(days)}: Geofabrik is updating; run again later")
    day = days.pop()
    snap = day[2:4] + day[5:7] + day[8:10]
    for st, (name, ts, md5, path, rec) in got.items():
        dated = osm / f"{name}-{snap}.osm.pbf"
        if path.resolve() != dated.resolve():  # a fallback file may already have the snapshot's name
            dated.unlink(missing_ok=True)
            os.replace(path, dated)
            path.with_name(path.name + ".md5").unlink(missing_ok=True)
        (osm / f"{name}-{snap}.osm.pbf.md5").write_text(f"{md5}  {dated.name}\n")
        run.setdefault("extracts", {})[st] = {"file": dated.name, "md5": md5, "bytes": dated.stat().st_size,
                                              "replication_timestamp": ts, **rec}
    run["snapshot"], run["osm_snapshot"] = snap, day
    run.setdefault("steps", {})["fetch-extracts"] = {"wall_s": round(time.time() - t0, 1)}
    save_run(run)
    used = ", ".join(f"{v[0]} {v[1]} ({v[4]['source_file']})" for v in got.values())
    print(f"== extracts: {used} -> snapshot {snap}", flush=True)
    return snap


def handed_extract(folder: Path, st: str) -> tuple[Path, str, Path]:
    """A state's extract handed over by the workflow's fetch job: folder/extract-<st>/ holds one .osm.pbf,
    its .md5 (<file>.md5) and <slug>.poly. Returns (the .osm.pbf, its MD5, the .poly) once the file
    matches its .md5; SystemExit saying what is missing or wrong."""
    d = folder / f"extract-{st}"
    if not d.is_dir():
        raise SystemExit(f"{st}: there is no folder extract-{st} in {rel(folder)}")
    pbfs = sorted(d.glob("*.osm.pbf"))
    if len(pbfs) != 1:
        raise SystemExit(f"{st}: extract-{st} holds {len(pbfs)} .osm.pbf files, not one")
    pbf = pbfs[0]
    md5p, poly = pbf.with_name(pbf.name + ".md5"), d / f"{state_table()[st]['slug']}.poly"
    missing = [p.name for p in (md5p, poly) if not p.is_file()]
    if missing:
        raise SystemExit(f"{st}: extract-{st} has no {' and no '.join(missing)}")
    md5 = md5_of(md5p)
    if md5_file(pbf) != md5:
        raise SystemExit(f"{st}: {pbf.name} does not match its .md5")
    return pbf, md5, poly


def place_extract(st: str, pbf: Path, md5: str, poly: Path, snap: str) -> Path:
    """A handed-over extract moved to the name the builders read, data/osm/<slug>-<snap>.osm.pbf, with
    its .md5 and the state's .poly beside it."""
    osm, slug = DATA / "osm", state_table()[st]["slug"]
    osm.mkdir(parents=True, exist_ok=True)
    dest = osm / f"{slug}-{snap}.osm.pbf"
    remove(dest, osm / f"{slug}.poly")
    shutil.move(str(pbf), str(dest))
    shutil.move(str(poly), str(osm / f"{slug}.poly"))
    (osm / f"{dest.name}.md5").write_text(f"{md5}  {dest.name}\n", encoding="utf-8")
    return dest


def take_extracts(run: dict, folder: Path) -> str:
    """fetch_extracts for the extracts the workflow's fetch job handed over (handed_extract): the
    snapshot is the day of the header's map time, which every state must share. Returns the snapshot."""
    t0 = time.time()
    got = {}
    for st in states():
        pbf, md5, poly = handed_extract(folder, st)
        got[st] = (pbf, md5, poly, osm_timestamp(pbf))
    days = {v[3][:10] for v in got.values()}
    if len(days) != 1:
        raise SystemExit(f"the extracts are of different days {sorted(days)}")
    day = days.pop()
    snap = day[2:4] + day[5:7] + day[8:10]
    for st, (pbf, md5, poly, ts) in got.items():
        dest = place_extract(st, pbf, md5, poly, snap)
        run.setdefault("extracts", {})[st] = {"file": dest.name, "md5": md5, "bytes": dest.stat().st_size,
                                              "replication_timestamp": ts, "source": "fetch-job",
                                              "source_file": pbf.name}
    run["snapshot"], run["osm_snapshot"] = snap, day
    run.setdefault("steps", {})["take-extracts"] = {"wall_s": round(time.time() - t0, 1)}
    save_run(run)
    print(f"== extracts from {rel(folder)}: {', '.join(f'{st} {v[3]}' for st, v in got.items())} -> snapshot {snap}",
          flush=True)
    return snap


def take_routing_packs(run: dict, folder: Path) -> None:
    """Each state's routing pack cut by the workflow's routing job, folder/<st>/, moved to where the pack
    assembly reads it (data/routing/packs/<st>/). That build's report, folder/routing-report.json, must say
    the state's cut is "ok" (no pack of another build): else the run fails before anything is moved."""
    report = folder / "routing-report.json"
    rep = read_json_or_none(report)
    if not isinstance(rep, dict):
        raise SystemExit(f"the routing job's folder {rel(folder)} has no routing-report.json that can be read")
    cuts = rep.get("states") if isinstance(rep.get("states"), dict) else {}
    for st in states():
        c = cuts.get(st)
        why = ("its routing report does not name it (left out of the routing build)" if not isinstance(c, dict)
               else f"its cut is {c.get('cut')!r} in its routing report ({c.get('error')})" if c.get("cut") != "ok"
               else f"no {st}/manifest.json in {rel(folder)}" if not (folder / st / "manifest.json").is_file() else None)
        if why:
            raise SystemExit(f"this run has no routing pack for {st}: {why}")
    for st in states():
        dest = DATA / "routing" / "packs" / st
        remove(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder / st), str(dest))
    run["routing_pack"] = {"source": "routing-job", "folder": rel(folder), "report": repo_arg(report)}
    save_run(run)


def routing_report_of(run: dict) -> Path | None:
    """The routing build's report this run has: the routing job's (take_routing_packs), else the routing
    builder's own when this run built the routing part; None when there is none."""
    if "routing_pack" in run:
        p = REPO / run["routing_pack"]["report"]
        return p if p.is_file() else None
    p = DATA / "routing" / "packs" / "report.json"
    return p if p.is_file() else None


GRAPH_NAME = re.compile(r"[a-z0-9-]+")   # a graph name the routing builder gives: "pa-oh", "us51"


def routing_work_files(snap: str, graph_states: list[str]) -> list[Path]:
    """The routing build's work files: its tiles, their tar and the graph's input. The graph's name is the
    one the routing builder's report gives when it is a plain name (GRAPH_NAME), else the states joined by
    "-" (no report, or a name that could point elsewhere)."""
    rep = read_json_or_none(DATA / "routing" / "packs" / "report.json")
    name = rep.get("graph_name") if isinstance(rep, dict) else None
    if not (isinstance(name, str) and GRAPH_NAME.fullmatch(name)):
        name = "-".join(graph_states)
    return [DATA / "routing/build/valhalla_tiles", DATA / "routing/build/valhalla_tiles.tar",
            DATA / f"routing/osm/{name}-{snap}.osm.pbf"]


# ------------------------------------------------------------------ build
def base_env(run: dict) -> dict:
    return {"BEAMLINE_SNAPSHOT": run["snapshot"], "BEAMLINE_THREADS": str(CONFIG["threads"]),
            "BEAMLINE_JAVA_HEAP": CONFIG["java_heap"], "BEAMLINE_ROUTING_STATES": ",".join(states()),
            "PYTHONUTF8": "1"}


def addr_env(st: str, run: dict | None = None) -> dict:
    env = {"BEAMLINE_ADDR_STATE": st, "BEAMLINE_ADDR_DATA": f"data/addresses-{st}", "PYTHONUTF8": "1"}
    if run is not None:
        env.update(base_env(run))
    return env


def remove(*paths: Path) -> None:
    for p in paths:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()


def build_parts(run: dict, keep_work: bool) -> dict:
    env = base_env(run)
    snap = run["snapshot"]
    parts = {}
    step(run, "map-sources", [py("map"), "packbuilder/map/fetch_sources.py"], env)
    for st in states():
        step(run, f"map-{st}", [py("map"), "packbuilder/map/build_pack.py", st], env)
        if not keep_work:
            remove(DATA / "map/work/tmp", DATA / f"map/work/raw-v2/{st}-{snap}-z14.pmtiles")
    if "routing_pack" not in run:  # else the workflow's routing job built it (take_routing_packs)
        remove(DATA / "routing" / "packs" / "report.json")   # an earlier build's report is never read as this one's
        step(run, "routing", [py("routing"), "packbuilder/routing/build.py", "all"], env)
        if not keep_work:
            remove(*routing_work_files(snap, states()))
    for st in states():
        step(run, f"search-{st}", [py("search"), "-I", "packbuilder/search/build.py", "--state", st,
                                   "--out-dir", "data/search", "--work-dir", "data/search/work"], env)
        if not keep_work:
            remove(DATA / f"search/work/{st}-extract.pkl")
        steps_ = state_info(st)["addresses_steps"]
        # osm, tiger and build are this week's work: the address steps skip a step whose metrics file
        # exists, so an earlier run's (left in a reused local folder) would
        # be taken as done. The kept inputs (download, nad, extra) come with their own metrics.
        for m in ("osm", "tiger", "build"):
            remove(DATA / f"addresses-{st}" / "metrics" / f"{m}.json")
        step(run, f"addresses-{st}", [py("addresses"), "packbuilder/addresses/run.py", "--only", *steps_],
             addr_env(st, run))
        if not keep_work:
            remove(DATA / f"addresses-{st}/work/osm_{st}.sqlite", DATA / f"addresses-{st}/work/tiger_{st}.sqlite",
                   DATA / f"addresses-{st}/{st}-addresses.sqlite")
        parts[st] = {"map": f"data/map/packs-v2/{st}-{snap}-z14.pmtiles", "routing": f"data/routing/packs/{st}",
                     "search": f"data/search/{st}-search.sqlite",
                     "addresses": f"data/addresses-{st}/{st}-addresses-slim.sqlite"}
    return parts


def assemble(run: dict, parts: dict, keep_work: bool) -> None:
    # the workflow run's time (run --created-utc) when given, so that its packs share one version
    created = datetime.strptime(run.get("created_utc") or run["started_utc"], "%Y-%m-%dT%H:%M:%SZ")
    created = created.replace(second=0)
    remove(OUT / "packs")
    for st, p in parts.items():
        step(run, f"assemble-{st}", [sys.executable, "packbuilder/pack/assemble.py", st, "--map", p["map"],
                                     "--routing", p["routing"], "--search", p["search"], "--addresses",
                                     p["addresses"], "--out", "data/out/packs", "--no-archive",
                                     "--created-utc", iso(created)])
        man = json.loads((OUT / "packs" / f"us-{st}" / "manifest.json").read_text(encoding="utf-8"))
        run.setdefault("packs", {})[st] = {
            "pack_id": man["pack_id"], "pack_version": man["pack_version"], "osm_snapshot": man["osm_snapshot"],
            "graph_build": man["parts"]["routing"]["graph_build"],
            "parts": {k: v["bytes"] for k, v in man["parts"].items()},
            "total_bytes": sum(v["bytes"] for v in man["parts"].values())}
        save_run(run)
        if not keep_work:  # the pack folder holds copies; the builders' outputs are not needed any more
            remove(REPO / p["map"], REPO / p["search"], REPO / p["addresses"])
            for f in (REPO / p["routing"]).glob("*.tar"):
                f.unlink()


def build_comma(run: dict, keep_work: bool) -> str | None:
    """The three comma-only parts of every state's pack (packbuilder/comma,
    docs/comma-pack-format.md): search-code.tar from the frozen release of the search code
    (packbuilder/comma/search-release, pinned) with packbuilder/search's ranking.json and
    abbreviations.json, roads.tar from the pack's map, mapd.tar from the state's extract with Mapd's own
    generator. Each step under the comma time limit. Returns None when every step passed, else why not
    (the first failed step; the steps after it are not run)."""
    remove(COMMA)
    for st in states():
        pack = OUT / "packs" / f"us-{st}"
        out = COMMA / f"us-{st}"
        out.mkdir(parents=True, exist_ok=True)
        man = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
        mtime = str(int(datetime.strptime(man["created_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                        .timestamp()))
        extract = DATA / "osm" / f"{state_info(st)['geofabrik']}-{run['snapshot']}.osm.pbf"
        todo = [
            (f"comma-search-code-{st}", [sys.executable, "packbuilder/comma/search_code.py", "--out",
                                         str(out / "search-code.tar"), "--manifest", str(pack / "manifest.json"),
                                         "--mtime", mtime]),
            (f"comma-roads-{st}", [py("map"), "packbuilder/comma/roads.py", "--map", str(pack / "map.pmtiles"),
                                   "--out", str(out / "roads.tar"), "--mtime", mtime, "--workers",
                                   str(CONFIG["threads"]), "--report", str(OUT / "checks" / f"roads-{st}.json")]),
            # Mapd's admission is the comma check's (check.py --mapd), not run twice
            (f"comma-mapd-{st}", [py("map"), "packbuilder/comma/mapd.py", "build", "--extract", str(extract),
                                  "--manifest", str(pack / "manifest.json"), "--mapd", str(MAPD_TOOL / "mapd"),
                                  "--out", str(out / "mapd.tar"), "--work", str(COMMA_DATA / "work"),
                                  "--no-admit"] + ([] if keep_work else ["--clean"])),
        ]
        for name, cmd in todo:
            why = comma_step(run, name, cmd)
            if why:
                return why
        comma_state(run).setdefault("parts", {})[st] = {f.name: f.stat().st_size for f in sorted(out.glob("*.tar"))}
        save_run(run)
    return None


# ------------------------------------------------------------------ checks
def search_summary(path: Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    n = sum(v["n"] for v in d["summary"].values())
    top5 = sum(v["top5"] for v in d["summary"].values())
    gaps = sum(v["gap"] for v in d["summary"].values())
    return {"cases": n, "top5": round(top5 / n, 4) if n else 0.0, "gaps": gaps,
            "top5_excl_gaps": round(top5 / (n - gaps), 4) if n > gaps else 0.0}


def previous_catalog(a) -> dict | None:
    if a.previous_catalog:
        p = Path(a.previous_catalog).expanduser()
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    if a.store_release:  # on GitHub: the published catalog, if there is one
        # Only "there is no catalog yet" skips the size comparison; any other failure (network,
        # sign-in) stops the run, so an error never turns the safeguard off.
        data = published_files(GitHubReleases(), ("catalog.json",))["catalog.json"]
        return json.loads(data.decode("utf-8")) if data is not None else None
    return None


def check_comma(run: dict) -> str | None:
    """The comma parts of every state's pack: each present, by the contract's rules, the search code the
    pinned release and answering known queries from this week's search file in a separate Python, every
    road tile through StarPilot decoder's checks, mapd.tar admitted by Mapd itself
    (packbuilder/comma/check.py), under the comma time limit. Returns None when every state passed, else
    why not. Kept apart from the phone's checks (checks())."""
    bad = []
    for st in states():
        why = comma_step(run, f"check-comma-{st}", [sys.executable, "packbuilder/comma/check.py", "--pack",
                                                    str(OUT / "packs" / f"us-{st}"), "--parts", str(COMMA / f"us-{st}"),
                                                    "--mapd", str(MAPD_TOOL / "mapd"), "--json",
                                                    str(OUT / "checks" / f"comma-{st}.json")])
        comma_state(run).setdefault("checks", {})[st] = why is None
        save_run(run)
        if why:
            bad.append(f"{st} ({why})" if "time limit" in why else st)
    if bad:
        return (f"the comma parts of {', '.join(bad)} failed their check (data/out/checks/comma-<state>.json, "
                f"log data/out/logs/check-comma-<state>.log)")
    return None


def state_check(run: dict, st: str, pack: Path, report: Path | None, first: bool) -> dict:
    """build/check_state.py: the pack against the state table (search counties and top place, house
    numbers per county, map bounds and zooms, routing levels and graph build, the search box). Fails when
    it wrote no report, or one not in its form; for a state's first publish, a skipped check counts as
    failed too. Its paths are given relative to the repository (its report echoes them)."""
    out = OUT / "checks" / f"state-{st}.json"
    out.unlink(missing_ok=True)
    rc = step(run, f"check-state-{st}", [sys.executable, "build/check_state.py", "--table", repo_arg(state_table_file()),
                                         "--state", st, "--pack", repo_arg(pack),
                                         "--search-db", repo_arg(pack / "search.sqlite"),
                                         "--addresses-db", repo_arg(pack / "addresses.sqlite")]
              + (["--routing-report", repo_arg(report)] if report else []) + ["--out", repo_arg(out)], check=False)
    try:
        rep = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"ok": False, "why": f"check_state.py (exit {rc}) left no report that can be read ({type(e).__name__})"}
    if not (isinstance(rep, dict) and all(isinstance(rep.get(k, []), list) for k in ("failed", "skipped", "checks"))
            and all(isinstance(c, dict) for c in rep.get("checks", []))):
        return {"ok": False, "why": f"check_state.py (exit {rc}) wrote a report not in its form (an object with "
                                    f"lists failed, skipped and checks of objects)"}
    res = {"ok": rep.get("ok") is True, "failed": rep.get("failed", []), "skipped": rep.get("skipped", [])}
    for c in rep.get("checks", []):
        if c.get("name") == "routing_levels" and isinstance(c.get("numbers"), dict) and "tiles_by_level" in c["numbers"]:
            res["routing_tiles_by_level"] = c["numbers"]["tiles_by_level"]
    if first and res["skipped"]:
        res.update(ok=False, why=f"the state's first publish needs every check, and {', '.join(res['skipped'])} "
                                 f"was skipped")
    return res


def checks(run: dict, a) -> None:
    results = {}
    ok = True
    prev = previous_catalog(a)
    report = routing_report_of(run)
    for st in states():
        pack = OUT / "packs" / f"us-{st}"
        info = state_info(st)
        entry = next((p for p in (prev or {}).get("packs", []) if p.get("id") == f"us-{st}"), None)
        # a state with no published entry: every check of the state is required (none may be skipped)
        r = {"first_publish": entry is None}
        r["read_pack_verify"] = step(run, f"check-read-pack-{st}", [sys.executable, "tools/read_pack.py", str(pack),
                                                                    "--verify"], check=False) == 0
        for cases in info["search_cases"]:
            out = OUT / "checks" / f"search-{st}-{cases}"
            out.parent.mkdir(parents=True, exist_ok=True)
            step(run, f"check-search-{st}-{cases}", [sys.executable, "packbuilder/search/tests/run_tests.py",
                                                     "--db", str(pack / "search.sqlite"), "--addresses",
                                                     str(pack / "addresses.sqlite"), "--cases", cases,
                                                     "--json", str(out)], check=False)
            s = search_summary(out) if out.exists() else {"error": "no result"}
            lim = CONFIG["search_check"][cases]
            s["ok"] = s.get("top5", 0) >= lim["min_top5"] and s.get("top5_excl_gaps", 0) >= lim["min_top5_excl_gaps"]
            r[f"search {cases}"] = s
        # the search inputs: the state's typed points where config.json has them, else points derived from
        # the pack itself; for a state with typed points the derived form runs too, as a report only
        pts = info.get("search_points", {})
        inputs_cmd = [sys.executable, "packbuilder/search/tests/check_inputs.py", "--db", str(pack / "search.sqlite")]
        where = [a for k in ("inside", "near") if k in pts for a in (f"--{k}", ",".join(str(v) for v in pts[k]))]
        r["search_inputs"] = step(run, f"check-search-inputs-{st}", inputs_cmd + (where or ["--derive"]),
                                  check=False) == 0
        if where:
            r["search_inputs_derived"] = {"ok": step(run, f"check-search-inputs-derived-{st}", inputs_cmd + ["--derive"],
                                                     check=False) == 0, "decides": False}
        out = OUT / "checks" / f"routes-{st}.json"
        step(run, f"check-routes-{st}", [py("routing"), "build/check_routes.py", str(pack), st, "--generated-from",
                                         str(pack / "search.sqlite"), "--out", str(out)], check=False)
        r["routes"] = json.loads(out.read_text(encoding="utf-8"))["summary"] if out.exists() else {"ok": False}
        if r["first_publish"] and "generated" not in r["routes"]:
            r["routes"] = {**r["routes"], "ok": False, "why": "the state's first publish needs the generated trips"}
        r["state"] = state_check(run, st, pack, report, r["first_publish"])
        # not much smaller than the published pack of this state
        shrink = {"ok": True, "note": "no published catalog: skipped"}
        if entry:
            new = run["packs"][st]["parts"]
            old = {p["name"]: p["bytes"] for p in entry["parts"]}
            lim = CONFIG["shrink_check"]
            ratios = {k: round(new.get(k, 0) / v, 4) for k, v in old.items() if v}
            total = round(sum(new.values()) / max(1, sum(old.values())), 4)
            low = {k: v for k, v in ratios.items() if v < lim["min_part_ratio"]}
            shrink = {"ok": total >= lim["min_total_ratio"] and not low, "against": entry["pack_version"],
                      "total_ratio": total, "part_ratios": ratios}
            if a.allow_smaller and not shrink["ok"]:
                shrink.update(ok=True, note="smaller than the published pack, allowed by --allow-smaller")
        r["not_much_smaller"] = shrink
        # the phone's checks only: the comma parts are checked apart (check_comma), and their failure
        # never holds back the phone's pack
        st_ok = (r["read_pack_verify"] and r["search_inputs"] and r["routes"].get("ok") and r["state"]["ok"]
                 and shrink["ok"] and all(v["ok"] for k, v in r.items() if k.startswith("search ")))
        r["ok"] = bool(st_ok)
        ok &= r["ok"]
        results[st] = r
    run["checks"] = results
    run["checks_passed"] = bool(ok)
    save_run(run)
    print(json.dumps(results, indent=1))
    if not ok:
        raise SystemExit("a check failed: nothing will be published")


def build_site(run: dict) -> None:
    """The phone's catalog site (catalog.json and the release folders); comma.json is build_comma_catalog's."""
    site = OUT / "site"
    remove(site)
    args = [sys.executable, "packbuilder/catalog/build_catalog.py", "--out", str(site), "--check"]
    for st in states():
        args += ["--pack", str(OUT / "packs" / f"us-{st}")]
    step(run, "catalog", args)
    data = (site / "catalog" / "catalog.json").read_bytes()
    cat = json.loads(data.decode("utf-8"))
    # the run's record of the very file it checked
    run["catalog"] = {"catalog_json": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
                      "serial": cat["serial"], "packs": [
        {"id": p["id"], "pack_version": p["pack_version"], "osm_snapshot": p["osm_snapshot"],
         "transfer_bytes": sum(q["transfer"]["bytes"] for q in p["parts"]) + p["manifest"]["bytes"],
         "files": [p["manifest"]["path"]] + [q["transfer"]["path"] for q in p["parts"]]} for p in cat["packs"]]}
    save_run(run)


def build_comma_catalog(run: dict) -> str | None:
    """comma.json beside catalog.json (which it never changes): the comma parts' transfer files go into
    each pack's release folder; every file it names is checked again (catalog.py --check), then once
    more here the way publish checks it (comma_problem). On success the comma side is recorded as passed
    in run.json with comma.json's size and SHA-256, which publish requires; on failure comma.json is
    removed from the site, so it can never be published. Returns None when it passed, else why not."""
    site = OUT / "site"
    path = site / "catalog" / "comma.json"
    why = comma_step(run, "comma-catalog", [sys.executable, "packbuilder/comma/catalog.py", "--site", str(site),
                                            "--parts", str(COMMA), "--check"])
    if why:
        why = f"packbuilder/comma/catalog.py --check: {why}"
    if why is None:
        if not path.is_file():
            why = "packbuilder/comma/catalog.py wrote no comma.json"
        else:
            cat = json.loads((site / "catalog" / "catalog.json").read_text(encoding="utf-8"))
            why = comma_problem(cat, path.read_bytes())
    if why:
        path.unlink(missing_ok=True)
        return why
    data = path.read_bytes()
    comma = json.loads(data.decode("utf-8"))
    c = comma_state(run)
    c["comma_json"] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "serial": comma["serial"]}
    c["catalog"] = {"serial": comma["serial"], "packs": [
        {"id": p["id"], "pack_version": p["pack_version"],
         "files": [q["transfer"]["path"] for q in p["parts"]]} for p in comma["packs"]]}
    c["ok"] = True
    save_run(run)
    return None


def write_summary(run: dict) -> None:
    lines = [f"## Weekly pack build {run.get('started_utc', '')}", ""]
    lines.append(f"OSM snapshot {run.get('osm_snapshot', '?')}; states {', '.join(states())}; "
                 f"checks {'passed' if run.get('checks_passed') else 'FAILED or not run'}.")
    comma = run.get("comma") or {}
    if comma.get("ok") is True:
        lines.append("Comma side (comma files and comma.json): passed.")
    elif comma.get("ok") is False:
        f = comma.get("failed") or {}
        lines.append(f"**Comma side FAILED** ({f.get('stage', '?')}): {f.get('why', '')}. The phone's packs and "
                     f"catalog.json are published without it; the state's entry of the published comma.json stays as it was.")
    for st, e in run.get("extracts", {}).items():
        if e.get("source") == "dated":
            lines.append(f"Extract of {st}: **{e['source_file']}** (map date {e.get('replication_timestamp')}) was "
                         f"used instead of the latest, because: {e.get('fallback_reason')}.")
    lines += ["", "| Step | Wall (s) | Peak memory (MiB) | Extra disk at peak (MiB) |", "|---|---:|---:|---:|"]
    for k, v in run.get("steps", {}).items():
        lines.append(f"| {k} | {v.get('wall_s', '')} | {v.get('peak_rss_mb', '')} | {v.get('disk_peak_extra_mb', '')} |")
    for st, p in run.get("packs", {}).items():
        lines += ["", f"**{p['pack_id']}-{p['pack_version']}** ({p['osm_snapshot']}, routing {p['graph_build']}): "
                  + ", ".join(f"{k} {v / 1e6:.1f} MB" for k, v in p["parts"].items())]
        cparts = comma.get("parts", {}).get(st)
        if cparts:
            lines.append("Comma parts: " + ", ".join(f"{k} {v / 1e6:.1f} MB" for k, v in cparts.items()) + ".")
        chk = run.get("checks", {}).get(st, {}).get("not_much_smaller", {})
        if chk.get("total_ratio"):
            lines.append(f"Size against the published build {chk['against']}: x{chk['total_ratio']} "
                         f"(parts {chk['part_ratios']}).")
    text = "\n".join(lines) + "\n"
    (OUT / "summary.md").write_text(text, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)


RESULT_FORMAT = "beamline-state-result/1"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def folder_option(a, name: str) -> Path | None:
    v = getattr(a, name, None)
    return Path(v).expanduser().resolve() if v else None


def error_text(e: BaseException) -> str:
    """An exception as one line for a report that is uploaded: paths in it relative to the repository."""
    if isinstance(e, SystemExit) and isinstance(e.code, str):
        text = e.code
    else:
        text = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
    for root in sorted({str(REPO), str(Path(REPO).resolve())}, key=len, reverse=True):
        text = text.replace(root + os.sep, "").replace(root, ".")
    return text


def repo_arg(p: Path) -> str:
    """p relative to the repository's root, the folder every step runs in: for a command whose output, or
    a record that, is uploaded (no absolute path of the machine)."""
    return Path(os.path.relpath(Path(p).resolve(), Path(REPO).resolve())).as_posix()


def read_json_or_none(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):   # RecursionError: nested too deep to read
        return None


def read_json_or_none_bytes(data: bytes):
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def site_entry(path: Path, st: str) -> dict | None:
    """The state's entry of a catalog the run wrote (catalog.json or comma.json); None when there is none."""
    cat = read_json_or_none(path)
    packs = cat.get("packs") if isinstance(cat, dict) else None
    return next((p for p in packs or [] if isinstance(p, dict) and p.get("id") == f"us-{st}"), None)


def write_result(run: dict, idx: dict | None, failure: tuple[str, str] | None, export: bool) -> None:
    """The result (beamline-state-result/1) of every state of the run, whatever its end, as
    data/out/results/result-<state>/result.json (what gather reads), and for a run of one state also as
    data/out/result.json: whether it passed, else the stage that failed and why, its checks, pack and
    catalog entries, sizes, steps and the address downloads' counts. With export (a job of one state, whose
    inputs publish cannot pack) and when it passed, its per-state inputs that differ from the store's index
    go to data/out/inputs-out/ (with inputs-out.json, their index records). Never raises."""
    try:
        sts = list(run.get("states") or [])
        ok = failure is None and run.get("checks_passed") is True
        inputs_out, inputs_error = [], None
        if ok and export and idx is not None and len(sts) == 1:
            try:
                dest = OUT / "inputs-out"
                assets = export_inputs([it for it in items() if it.get("per_state")], idx, dest)
                if assets:
                    (dest / "inputs-out.json").write_text(json.dumps({"format": "beamline-inputs-out/1", "assets": assets},
                                                                     indent=1, sort_keys=True) + "\n", encoding="utf-8")
                inputs_out = sorted(assets)
            except (OSError, SystemExit, tarfile.TarError) as e:   # the pack is good; the store copy is not worth it
                inputs_error = error_text(e)
        comma = run.get("comma") or {}
        site = OUT / "site" / "catalog"
        for st in sts:
            pack = (run.get("packs") or {}).get(st) or {}
            transfer = next((p.get("transfer_bytes") for p in (run.get("catalog") or {}).get("packs", [])
                             if p.get("id") == f"us-{st}"), None)
            result = {
                "format": RESULT_FORMAT, "state": st, "pack_id": f"us-{st}", "pack_version": pack.get("pack_version"),
                "ok": ok, "failed_stage": failure[0] if failure else None, "error": failure[1] if failure else None,
                "checks": run.get("checks") or {},
                "first_publish": ((run.get("checks") or {}).get(st) or {}).get("first_publish"),
                "graph_build": pack.get("graph_build"), "osm_snapshot": run.get("osm_snapshot"),
                "catalog_entry": site_entry(site / "catalog.json", st),
                "comma_ok": comma.get("ok") is True,
                "comma_entry": site_entry(site / "comma.json", st) if comma.get("ok") is True else None,
                "sizes": {"parts": pack.get("parts"), "total_bytes": pack.get("total_bytes"), "transfer_bytes": transfer,
                          "comma_parts": (comma.get("parts") or {}).get(st)},
                "steps": [{"name": k, "wall_s": v.get("wall_s"), "peak_mib": v.get("peak_rss_mb")}
                          for k, v in (run.get("steps") or {}).items()],
                "inputs_out": inputs_out,
                "downloads": read_json_or_none(DATA / f"addresses-{st}" / "reports" / "downloads.json")}
            if inputs_error:
                result["inputs_out_error"] = inputs_error
            text = json.dumps(result, indent=1) + "\n"
            paths = [OUT / "results" / f"result-{st}" / "result.json"] if re.fullmatch(r"[a-z]{2}", str(st)) else []
            for path in paths + ([OUT / "result.json"] if len(sts) == 1 else []):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.with_name(path.name + ".tmp").write_text(text, encoding="utf-8")
                path.with_name(path.name + ".tmp").replace(path)
    except Exception as e:  # noqa: BLE001 - the run's own end must not be hidden by its report
        print(f"== the run's result.json could not be written ({type(e).__name__}: {e})", flush=True)


def cmd_run(a) -> None:
    extracts_from, routing_from, shared_from = (folder_option(a, k) for k in
                                                ("extracts_from", "routing_from", "shared_inputs"))
    created = getattr(a, "created_utc", None)
    # a job of one state of the workflow: its own per-state inputs go out with its result (write_result)
    job_of_one_state = extracts_from is not None or routing_from is not None
    store = Store(a.store, a.store_release)
    remove(OUT)
    started = now_utc()
    run = {"format": "beamline-weekly-run/1", "started_utc": iso(started), "states": chosen_states(),
           "checks_passed": False, "comma": {"ok": None}}
    # the stage a failure is reported under in result.json: options, inputs, extracts, routing, build,
    # assemble, checks, catalog
    stage, idx, failure = "options", None, None
    try:
        if created:
            try:
                datetime.strptime(created, TIME_FORMAT)
            except ValueError:
                raise SystemExit(f"--created-utc {created!r}: expected YYYY-MM-DDThh:mm:ssZ") from None
            run["created_utc"] = created
        run["states"] = states()
        save_run(run)
        stage = "inputs"
        idx = restore_inputs(run, store)
        if shared_from is not None:
            use_shared_inputs(run, shared_from)
        stage = "extracts"
        if extracts_from is None:
            fetch_extracts(run, store)
        else:
            take_extracts(run, extracts_from)
        if routing_from is not None:
            stage = "routing"
            take_routing_packs(run, routing_from)
            # The routing job hands over its packs, not its build config (data/routing/build/valhalla.json),
            # which the route check's engine config starts from (packbuilder/routing/packs.py runtime_config):
            # the builder's config step writes it here, before any build time is spent.
            step(run, "routing-config", [py("routing"), "packbuilder/routing/build.py", "config"], base_env(run))
        stage = "inputs"
        if shared_from is None:
            refresh_inputs(run, idx)
        else:  # the shared inputs were refreshed once for the whole workflow run (the inputs command)
            refresh_inputs(run, idx, [it for it in items() if it.get("per_state")])
        stage = "build"
        parts = build_parts(run, a.keep_work)
        stage = "assemble"
        assemble(run, parts, a.keep_work)
        # the comma side: each stage isolated (comma_stage), none of them can stop the phone's packs
        # (stages: "setup" of Mapd's generator, "parts", their "check", "catalog" = comma.json)
        comma_stage(run, "setup", comma_setup_problem)
        comma_stage(run, "parts", lambda: build_comma(run, a.keep_work))
        stage = "checks"
        try:
            checks(run, a)
            comma_stage(run, "check", lambda: check_comma(run))
            stage = "catalog"
            build_site(run)
            comma_stage(run, "catalog", lambda: build_comma_catalog(run))
        finally:
            run["finished_utc"] = iso(now_utc())
            run["wall_s"] = round(time.time() - started.timestamp())
            run["data_mb_end"] = round(tree_bytes(DATA) / 2**20)
            save_run(run)
            write_summary(run)
        print(f"== done in {run['wall_s']} s; site data/out/site", flush=True)
        if run["comma"].get("ok") is not True:
            f = run["comma"].get("failed") or {}
            print(f"== THE COMMA SIDE FAILED ({f.get('stage', '?')}): {f.get('why', 'not run')}. The phone's packs "
                  f"passed and are published as usual; publish leaves the published comma.json as it is and ends as "
                  f"failed after publishing.", flush=True)
    except BaseException as e:
        failure = (stage, error_text(e))
        raise
    finally:
        write_result(run, idx, failure, job_of_one_state)


# ------------------------------------------------------------------ the workflow's routing job and inputs job
ROUTING_STEPS = ("inputs", "timezones", "config", "boundaries", "admins", "tiles", "packs", "pairs")
ROUTING_DEADLINE_S = 300 * 60   # the routing command's own limit; the routing job's is 345 minutes
ROUTING_REPORT_FORMAT = "beamline-routing-report/1"
# What a step in a memory group gets of this environment (sudo starts from a clean one), its own variables
# on top: nothing else, so no token reaches a command line.
GROUP_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONUNBUFFERED")
GROUP_START_S = 60   # a step that ends sooner without its group's numbers never had its group started
# Runs inside the step's memory group: the step in folder $2, then its exit code, the group's peaks and
# its count of processes the kernel stopped for memory into the file $1 (the group ends with its last process).
GROUP_WRAPPER = r"""
cg=/sys/fs/cgroup$(sed -n 's/^0:://p' /proc/self/cgroup)
end=$1
cd "$2" || exit 125
shift 2
"$@"
rc=$?
{
  printf 'returncode %s\n' "$rc"
  for f in memory.peak memory.swap.peak; do printf '%s %s\n' "$f" "$(cat "$cg/$f" 2>/dev/null)"; done
  grep -E '^oom_kill ' "$cg/memory.events" 2>/dev/null
} > "$end"
exit "$rc"
"""


def one_map_time(times: dict[str, str]) -> str:
    """The map time most extracts carry; among equally common ones the latest."""
    count = Counter(times.values())
    return max(count, key=lambda t: (count[t], header_time(t)))


def in_memory_group(name: str, cmd: list, env: dict, memory_max: str,
                    oom_continue: bool = True) -> tuple[list, object, Path]:
    """(the command that runs cmd in a memory group of its own with MemoryMax=memory_max, the kill for
    step(), the file the group's numbers are written to). The kernel stops the step, not the machine,
    when its memory runs out; with oom_continue the rest of the group goes on (OOMPolicy=continue) and
    writes the numbers (an older or stricter systemd may refuse that property on a scope)."""
    unit = f"{GROUP_UNIT}-{os.getpid()}-{name}"
    end = LOGS / f"routing-{name}.group"
    end.parent.mkdir(parents=True, exist_ok=True)
    end.unlink(missing_ok=True)
    kept = {k: os.environ[k] for k in GROUP_ENV if k in os.environ}
    full = ["sudo", "-n", "systemd-run", "--scope", f"--unit={unit}", f"--uid={os.getuid()}", f"--gid={os.getgid()}",
            "-p", f"MemoryMax={memory_max}", *(["-p", "OOMPolicy=continue"] if oom_continue else []),
            "sh", "-c", GROUP_WRAPPER, "sh", str(end),
            str(REPO), "env", *(f"{k}={v}" for k, v in {**kept, **env}.items()), *(str(c) for c in cmd)]

    def kill(proc: subprocess.Popen) -> None:
        stop_scope(unit)
        kill_group(proc)
    return full, kill, end


def stop_scope(unit: str) -> None:
    """Every process of a memory group (in_memory_group) killed through its scope."""
    try:
        subprocess.run(["sudo", "-n", "systemctl", "kill", "--signal=SIGKILL", f"{unit}.scope"],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def group_numbers(end: Path) -> dict:
    """What GROUP_WRAPPER wrote: the group's peak memory and swap (MiB) and its oom_kill count."""
    out = {}
    try:
        lines = end.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    names = {"memory.peak": "group_peak_mb", "memory.swap.peak": "group_swap_peak_mb", "oom_kill": "oom_kill"}
    for line in lines:
        k, _, v = line.partition(" ")
        if k in names and v.strip().isdigit():
            n = int(v)
            out[names[k]] = n if k == "oom_kill" else round(n / 2**20)
    return out


def emptied_out(value: str, *reads: Path | None, what: str = "--out", then: str = "it is emptied first") -> Path:
    """The --out folder of routing and inputs, which is emptied first, or the folder seed-local fills: a
    folder of its own inside data/, neither data/osm nor a folder the command reads (reads) nor one holding
    them. SystemExit otherwise, before anything is touched."""
    out, data = Path(value).expanduser().resolve(), DATA.resolve()
    kept = [data / "osm", *(Path(p).resolve() for p in reads if p)]
    if data not in out.parents or any(out == k or out in k.parents for k in kept):
        raise SystemExit(f"{what} {value}: give a folder of its own inside data/ (not data/ itself, data/osm, the "
                         f"extracts, the store or what it reads): {then}")
    return out


def builder_states(b: dict) -> dict:
    """The routing builder's report's "states"; an entry that is not an object counts as a failed cut."""
    sts = b.get("states") if isinstance(b.get("states"), dict) else {}
    return {st: e if isinstance(e, dict) else {"cut": "failed", "error": "its entry of the routing builder's report "
                                                                          "is not an object"} for st, e in sts.items()}


def cmd_routing(a) -> None:
    """The workflow's routing job: one routing graph of the given states, cut into one pack per state."""
    t0 = time.time()
    deadline = t0 + ROUTING_DEADLINE_S
    given = [s.strip() for s in a.states.split(",") if s.strip()]
    rcfg = CONFIG["routing"]
    src = Path(a.extracts_from).expanduser().resolve()
    store = Store(a.store, a.store_release or (None if a.store else "inputs"))
    out = emptied_out(a.out, src, store.folder)
    report_path, builder_report = OUT / "routing-report.json", DATA / "routing" / "packs" / "report.json"
    remove(out, report_path, builder_report)   # an earlier build's report is never read as this one's
    run = {"format": "beamline-routing-run/1", "started_utc": iso(now_utc()), "states": given}
    rep = {"format": ROUTING_REPORT_FORMAT, "ok": False, "stopped": None, "error": None,
           "started_utc": run["started_utc"], "states_given": given, "states_built": [], "left_out": {},
           "map_time": None, "snapshot": None, "graph_name": None, "graph_build": None, "states": {},
           "failed_cuts": {}, "shards": {}, "shared_tiles": [], "pair_check": [], "steps": {},
           "min_free_disk_mb": None, "threads": rcfg["threads"], "memory_max": rcfg.get("memory_max"),
           "memory_group": "with OOMPolicy" if rcfg.get("memory_max") else None,
           "deadline_s": ROUTING_DEADLINE_S}
    try:
        table = state_table()
        bad = [s for s in given if s not in table]
        if not given or bad or len(set(given)) != len(given):
            raise SystemExit(f"--states {a.states!r}: give each state of the state table once ({bad or 'repeated'})")
        # the extracts: each MD5 checked; one map time for the whole graph (a merge of extracts of
        # different times would keep both versions of an object that changed in between)
        found = {}
        for st in given:
            try:
                pbf, md5, poly = handed_extract(src, st)
                found[st] = (pbf, md5, poly, osm_timestamp(pbf))
            except (SystemExit, subprocess.CalledProcessError) as e:
                rep["left_out"][st] = error_text(e)
        if found:
            rep["map_time"] = one_map_time({st: v[3] for st, v in found.items()})
            for st, v in found.items():
                if v[3] != rep["map_time"]:
                    rep["left_out"][st] = f"its map time {v[3]} is not the run's {rep['map_time']}"
        built = [st for st in given if st not in rep["left_out"]]
        rep["states_built"] = built
        for st, why in rep["left_out"].items():
            print(f"== routing: {st} is left out of the build: {why}", flush=True)
        if not built:
            raise SystemExit("no state has a usable extract of one map time: no routing graph is built")
        day = rep["map_time"][:10]
        snap = rep["snapshot"] = day[2:4] + day[5:7] + day[8:10]
        for st in built:
            place_extract(st, *found[st][:3], snap)
        restore_inputs(run, store, [it for it in shared_items() if it["path"].startswith("data/routing/")])
        env = {"BEAMLINE_ROUTING_STATES": ",".join(built), "BEAMLINE_SNAPSHOT": snap,
               "BEAMLINE_THREADS": str(rcfg["threads"]), "BEAMLINE_ROUTING_MAP_TIME": rep["map_time"],
               "PYTHONUTF8": "1"}
        for name in ROUTING_STEPS:
            left = deadline - time.time()
            if left <= 0:
                rep["stopped"] = "deadline"
                raise SystemExit(f"the routing build's deadline of {ROUTING_DEADLINE_S // 60} minutes passed before "
                                 f"its step {name}")
            builder = [py("routing"), "packbuilder/routing/build.py", name]
            while True:
                cmd, kill, end = builder, None, None
                if rcfg.get("memory_max"):
                    cmd, kill, end = in_memory_group(name, builder, env, rcfg["memory_max"],
                                                     rep["memory_group"] == "with OOMPolicy")
                free0 = shutil.disk_usage(REPO).free
                rc = step(run, f"routing-{name}", cmd, env, check=False, time_limit_s=deadline - time.time(), kill=kill)
                rec = dict(run["steps"][f"routing-{name}"])
                # a group that did not start (no numbers, at once): once more without OOMPolicy, never without a group
                if not (end and rc and not end.is_file() and not rec.get("timed_out")
                        and rec.get("wall_s", 0) < GROUP_START_S and rep["memory_group"] == "with OOMPolicy"):
                    break
                print(f"== routing: the memory group of step {name} did not start with OOMPolicy=continue; trying "
                      f"once more without it (the first log: data/out/logs/routing-{name}.first.log)", flush=True)
                if (LOGS / f"routing-{name}.log").is_file():
                    (LOGS / f"routing-{name}.log").replace(LOGS / f"routing-{name}.first.log")
                rep["memory_group"] = "without OOMPolicy"
            rec["min_free_disk_mb"] = round((free0 - rec.get("disk_peak_extra_mb", 0) * 2**20) / 2**20)
            if end is not None:
                rec.update(group_numbers(end), memory_group=rep["memory_group"])
            rep["steps"][name] = rec
            if name == "pairs" and rc != 0:   # the pair check is a report that gates nothing: the cut packs stand
                print(f"== routing: the pair check failed (exit {rc}); log data/out/logs/routing-pairs.log", flush=True)
                continue
            if rec.get("timed_out"):
                rep["stopped"] = "deadline"
                raise SystemExit(f"the routing build's deadline of {ROUTING_DEADLINE_S // 60} minutes passed in its "
                                 f"step {name}: it was stopped")
            if rc != 0:
                group = ""
                if end is not None and not end.is_file() and rec.get("wall_s", 0) < GROUP_START_S:
                    group = ": its memory group did not start (sudo systemd-run)"
                elif end is not None and not end.is_file():   # it ran: the group ended with its last process
                    group = ": it ended without its memory group's numbers" + (
                        "; without OOMPolicy=continue a step that runs out of memory is ended whole, so running out "
                        "of memory is the likely reason" if rep["memory_group"] == "without OOMPolicy" else "")
                raise SystemExit(f"the routing build's step {name} failed (exit {rc}"
                                 + (", stopped for memory" if rec.get("oom_kill") else "")
                                 + f"){group}; log data/out/logs/routing-{name}.log")
            if name == "inputs" and len(built) > 1:
                # the builder has merged them into the graph's input; no later step reads them
                for st in built:
                    pbf = DATA / "osm" / f"{table[st]['slug']}-{snap}.osm.pbf"
                    remove(pbf, pbf.with_name(pbf.name + ".md5"))
        b = read_json_or_none(builder_report)
        if not isinstance(b, dict):
            raise SystemExit("the routing builder left no report that can be read (data/routing/packs/report.json)")
        shards = int(rcfg["shards"])
        cuts = builder_states(b)
        for st in built:
            s = cuts.get(st) or {"cut": "failed", "error": "not in the routing builder's report"}
            folder = DATA / "routing" / "packs" / st
            if s.get("cut") != "ok" or not (folder / "manifest.json").is_file():
                rep["failed_cuts"][st] = s.get("error") or "no pack folder"
                continue
            k = str(given.index(st) % shards)
            (out / k).mkdir(parents=True, exist_ok=True)
            shutil.move(str(folder), str(out / k / st))
            rep["shards"].setdefault(k, []).append(st)
        if not rep["shards"]:
            raise SystemExit("the routing build cut no state's pack")
        remove(*routing_work_files(snap, built))
        rep["ok"] = True
    except BaseException as e:
        rep["error"] = error_text(e)
        raise
    finally:
        b = read_json_or_none(builder_report) if builder_report.is_file() else None
        if isinstance(b, dict):
            rep["graph_name"], rep["graph_build"] = b.get("graph_name"), b.get("graph_build")
            # pair_check is absent with one state and until the pairs step has run
            rep["shared_tiles"], rep["pair_check"] = b.get("shared_tiles") or [], b.get("pair_check") or []
            shard_of = {st: int(k) for k, v in rep["shards"].items() for st in v}
            rep["states"] = {st: {**s, **({"rshard": shard_of[st]} if st in shard_of else {})}
                             for st, s in builder_states(b).items()}
            for st, s in rep["states"].items():
                if s.get("cut") != "ok" and st not in rep["failed_cuts"]:
                    rep["failed_cuts"][st] = s.get("error") or "failed"
        frees = [s["min_free_disk_mb"] for s in rep["steps"].values() if "min_free_disk_mb" in s]
        rep["min_free_disk_mb"] = min(frees) if frees else None
        rep["finished_utc"], rep["wall_s"] = iso(now_utc()), round(time.time() - t0, 1)
        text = json.dumps(rep, indent=1) + "\n"
        OUT.mkdir(parents=True, exist_ok=True)
        report_path.write_text(text, encoding="utf-8")
        for k in rep["shards"]:   # beside the packs, for the state jobs (run --routing-from)
            (out / k / "routing-report.json").write_text(text, encoding="utf-8")
        print(f"== routing report data/out/routing-report.json: graph {rep['graph_build']}, cut "
              f"{sorted(s for v in rep['shards'].values() for s in v)}, failed {sorted(rep['failed_cuts'])}, "
              f"left out {sorted(rep['left_out'])}" + (f"; STOPPED: {rep['stopped']}" if rep["stopped"] else ""),
              flush=True)


def cmd_inputs(a) -> None:
    """The workflow's inputs job: the shared inputs restored, refreshed and the changed ones packed into
    --out for the state jobs, with shared-inputs.json always written; Mapd's program and record beside them."""
    store = Store(a.store, a.store_release)
    out = emptied_out(a.out, store.folder)
    remove(out)
    out.mkdir(parents=True)
    run = {"format": "beamline-inputs-run/1", "started_utc": iso(now_utc())}
    rec = {"format": "beamline-shared-inputs/1", "created_utc": run["started_utc"], "ok": False, "error": None,
           "restored": [], "refreshed": [], "kept": [], "assets": {}, "mapd": share_mapd(out / "mapd-tool")}
    try:
        its = shared_items()
        idx = restore_inputs(run, store, its)
        refresh_inputs(run, idx, its)
        rec["assets"] = export_inputs(its, idx, out)
        rec["ok"] = True
    except BaseException as e:
        rec["error"] = error_text(e)
        raise
    finally:
        rec["restored"] = run.get("inputs_restored", [])
        rec["refreshed"] = run.get("inputs_refreshed", [])
        rec["kept"] = run.get("inputs_kept_on_failure", [])
        (out / "shared-inputs.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"== shared inputs: refreshed {rec['refreshed'] or 'none'}, packed {sorted(rec['assets']) or 'none'}, "
              f"Mapd {'ok' if rec['mapd']['ok'] else 'NOT built: ' + rec['mapd']['why']}", flush=True)


# ------------------------------------------------------------------ publish: gather, the releases, the catalogs
LICENCE_NOTES = """Map data © OpenStreetMap contributors, available under the Open Database License (ODbL 1.0): \
https://www.openstreetmap.org/copyright. House numbers also from the U.S. Census Bureau TIGER/Line files and the \
USDOT National Address Database (public domain), and the City of Scranton GIS (PDDL 1.0). See ATTRIBUTION.md in \
this repository."""
CATALOG_NOTES = ("catalog.json: the list of the newest pack of every state, read by the app (format beamline-catalog/1, "
                 "README); comma.json: the same packs for a comma device (format beamline-comma-catalog/1, README). "
                 + LICENCE_NOTES)
# The house-number sources a pack can credit (its entry's "credit"), as the release notes name them.
PUBLIC_DOMAIN_SOURCES = (("U.S. Census Bureau TIGER/Line", "the U.S. Census Bureau TIGER/Line files"),
                         ("USDOT National Address Database", "the USDOT National Address Database"))
OTHER_SOURCES = (("City of Scranton GIS", "the City of Scranton GIS (PDDL 1.0)"),)
GATHER_FORMAT = "beamline-gather/1"
PUBLISH_REPORT_FORMAT = "beamline-publish-report/1"
# The catalog writers' own code (standard library only), in the two layouts of the state table.
CATALOG_CODE = (REPO / "packbuilder" / "comma" / "catalog.py", REPO.parent / "packbuilder" / "comma" / "catalog.py")
GH_PAUSES_S = (15, 60, 240)   # between the tries of a gh command that is safe to repeat
RATE_FLOOR = 150              # requests left under which publish waits for the token's next hour
REQUESTS_PER_CALL = 4         # GitHub requests one gh command may make (the token's room is counted in these)
DRAFT_CALLS = 10              # gh commands of one state's draft, made twice at most
SWITCH_CALLS = 7              # gh commands of the switch besides one per draft: the catalogs read again, two uploads
HOUR_WAIT_MAX_S = 65 * 60     # the longest wait for the token's next hour
TOKEN_HOURS_MAX = 2           # waits for the token's next hour in one command; a third is not made
WAIT_BUDGET_S = 45 * 60       # the pauses after failures of one command (publish: again from the switch on)
SET_BACK_BUDGET_S = 15 * 60   # the pauses of setting releases back after a failed switch, and one more token hour
RELEASE_LIST_LIMIT = 1000     # rows of `gh release list`; a list as long as that may be cut short
UPLOAD_ROUNDS_S = (60, 300, 600)   # a catalog upload that left the published file unknown: tried again after these
STATE_RETRY_PAUSE_S = 60      # before a state whose draft failed is tried once more
RELEASE_NOTES = "RELEASE-NOTES.md"   # a release folder's notes, not one of its files


def credits(entry: dict) -> list[str]:
    """The credits a catalog entry gives, its own and its parts', each item once, in their order."""
    out = []
    for text in [entry.get("credit")] + [p.get("credit") for p in entry.get("parts") or [] if isinstance(p, dict)]:
        for item in str(text or "").split(";"):
            if item.strip() and item.strip() not in out:
                out.append(item.strip())
    return out


def licence_notes(entry: dict) -> str:
    """LICENCE_NOTES for one pack: the house-number sources it does not credit left out (Pennsylvania's,
    which has them all, is LICENCE_NOTES itself); a source these notes do not know is named as it is."""
    have = credits(entry)
    known = {name for name, _ in PUBLIC_DOMAIN_SOURCES + OTHER_SOURCES} | {"© OpenStreetMap contributors"}
    public = [words for name, words in PUBLIC_DOMAIN_SOURCES if name in have]
    groups = ([" and ".join(public) + " (public domain)"] if public else []) + \
        [words for name, words in OTHER_SOURCES if name in have] + [c for c in have if c not in known]
    house = f" House numbers also from {', and '.join(groups)}." if groups else ""
    return ("Map data © OpenStreetMap contributors, available under the Open Database License (ODbL 1.0): "
            f"https://www.openstreetmap.org/copyright.{house} See ATTRIBUTION.md in this repository.")


def release_notes(entry: dict, with_comma: bool = True) -> str:
    sizes = ", ".join(f"{p['name']} {p['bytes'] / 1e6:.1f} MB" for p in entry["parts"])
    comma = ("The comma parts (search-code.tar, roads.tar, mapd.tar) are read through comma.json of the same "
             "release." if with_comma else "This build has no comma parts (its comma side failed).")
    return (f"{entry['name']} pack {entry['pack_version']}, OpenStreetMap data of {entry['osm_snapshot']}.\n\n"
            f"Parts as installed: {sizes}. The app reads them through the catalog (release 'catalog'); "
            f"file formats: README. {comma}\n\n{licence_notes(entry)}\n")


def catalog_code():
    """packbuilder/comma/catalog.py, the comma catalog's writer (its serial rule, engines and reader), with the
    phone catalog's writer and reader as .bc and .cf: standard library only, so publish needs no setup."""
    mod = sys.modules.get("beamline_comma_catalog")
    if mod is None:
        path = next((p for p in CATALOG_CODE if p.is_file()), None)
        if path is None:
            raise SystemExit("the catalog code packbuilder/comma/catalog.py was not found")
        spec = importlib.util.spec_from_file_location("beamline_comma_catalog", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["beamline_comma_catalog"] = mod
    return mod


# ------------------------------------------------------------------ gh, its retries and the token's hour
class ReleaseError(SystemExit):
    """A release operation that failed (a gh command, or its stand-in on a folder), with what it said."""

    def __init__(self, words, said: str):
        self.words, self.said = [str(w) for w in words], (said or "").strip()
        super().__init__(f"gh {' '.join(self.words[:3])} failed: {self.said[:300]}")

    @property
    def not_found(self) -> bool:
        """gh's own words for a release that is not there; a bare "HTTP 404" or "Not Found" is a failure."""
        return "release not found" in self.said.lower()


def failure_class(said: str) -> str | None:
    """"rate limit", "server" or "network" for a failure that another try may cure; None for any other."""
    s = (said or "").lower()
    if "rate limit" in s or "http 429" in s or "abuse detection" in s:
        return "rate limit"
    if re.search(r"http 5[0-9][0-9]\b|bad gateway|service unavailable|gateway time-?out|internal server error", s):
        return "server"
    if re.search(r"timeout|timed out|connection (reset|refused|closed)|\beof\b|tls handshake|no such host|"
                 r"network is unreachable|dial tcp|name resolution|error connecting to|could not resolve host|"
                 r"goaway|stream error|broken pipe|i/o timeout|context deadline exceeded", s):
        return "network"
    return None


def safe_to_repeat(args) -> bool:
    """Whether a gh command leaves the same state however often it runs: a read (view, list, download, the
    token's rate limit), upload --clobber, edit --draft=..., delete. Not a create (GitHubReleases.create_draft
    repeats one only after a view shows the tag is not there), nor an upload that may not overwrite."""
    a = [str(x) for x in args]
    if a[:2] == ["api", "rate_limit"]:
        return True
    if a[:1] != ["release"] or len(a) < 2:
        return False
    return (a[1] in ("view", "list", "download", "delete") or (a[1] == "upload" and "--clobber" in a)
            or (a[1] == "edit" and len(a) > 3 and all(x.startswith("--draft=") for x in a[3:])))


def wait(seconds: float, why: str) -> None:
    """Every pause of gh() and publish (a retry's, the token's next hour): the one place a test replaces."""
    print(f"== waiting {round(seconds)} s: {why}", flush=True)
    time.sleep(seconds)


WAITS = {}   # this command's waits: what is left of its budget, and what it waited


def reset_waits(budget_only: bool = False) -> None:
    """A command's waits start anew; with budget_only (publish's switch) only its budget of pauses."""
    WAITS["left_s"] = WAIT_BUDGET_S
    if not budget_only:
        WAITS.update(after_failures_s=0, token_hours=0, hours_max=TOKEN_HOURS_MAX, refused=0)


def pause_after_failure(seconds: float, why: str) -> bool:
    """A pause after a failure, drawn on the command's budget (WAIT_BUDGET_S). False, with no pause, when it
    does not fit in what is left: the failure then stands, with no further try."""
    if seconds > WAITS["left_s"]:
        WAITS["refused"] += 1
        print(f"== not waiting {round(seconds)} s ({why}): the waits of this run are used up", flush=True)
        return False
    WAITS["left_s"] -= seconds
    WAITS["after_failures_s"] += seconds
    wait(seconds, why)
    return True


def token_hour(seconds: float, why: str) -> bool:
    """A wait for the token's next hour (at most HOUR_WAIT_MAX_S), counted apart: TOKEN_HOURS_MAX in one
    command (one more for set_back); False, with no wait, for one more."""
    if WAITS["token_hours"] >= WAITS["hours_max"]:
        print(f"== not waiting for the token's next hour ({why}): {WAITS['token_hours']} waits were made", flush=True)
        return False
    WAITS["token_hours"] += 1
    wait(seconds, why)
    return True


def used_up_since(refused: int) -> str:
    """The words for a failure that a pause the budget refused left as it was (refused: the count before)."""
    return "; the waits of this run are used up" if WAITS["refused"] > refused else ""


reset_waits()


def gh(*args: str, capture: bool = False) -> str:
    """One gh command. One that is safe to repeat (safe_to_repeat) is tried up to four times when GitHub
    answers with a server error or a rate limit, or the network fails: pauses of GH_PAUSES_S while they fit
    in the command's budget (pause_after_failure), and for a rate limit the token's next hour when its
    requests are used up (token_hour). A repeated delete that finds nothing has done its work. Every try
    is counted (REQUESTS). ReleaseError when it failed."""
    for i in range(len(GH_PAUSES_S) + 1):
        REQUESTS["count"] += 1
        r = subprocess.run(["gh", *args], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout if capture else ""
        e = ReleaseError(args, r.stderr)
        if i and e.not_found and tuple(args[:2]) == ("release", "delete"):
            return ""                                   # the try before did delete it
        why = failure_class(e.said)
        if why is None or not safe_to_repeat(args) or i == len(GH_PAUSES_S):
            raise e
        what = f"gh {' '.join(map(str, args[:3]))}: {why} ({e.said[:120]})"
        if why == "rate limit" and tuple(args[:2]) != ("api", "rate_limit"):
            room, left = token_room()
            if room is not None and room["remaining"] == 0 and left is not None:
                if token_hour(max(GH_PAUSES_S[i], left), what):
                    continue
                raise e
        if not pause_after_failure(GH_PAUSES_S[i], what):
            raise e
    raise AssertionError("not reached")


def gh_json(*args: str):
    """A gh command's answer read as JSON; ReleaseError when it cannot be (an empty or garbled answer)."""
    out = gh(*args, capture=True)
    try:
        return json.loads(out)
    except (ValueError, RecursionError):
        raise ReleaseError(args, "gh gave no readable answer") from None


def token_room() -> tuple[dict | None, float | None]:
    """The token's requests left this hour (gh api rate_limit, which costs none of them), recorded in
    REQUESTS for the report, and the seconds to wait for its next hour: None when that is not known (no
    reset given, one in the past), at most HOUR_WAIT_MAX_S. (None, None) when the read fails: never raises."""
    try:
        core = gh_json("api", "rate_limit")["resources"]["core"]
        room = {"remaining": int(core["remaining"]), "limit": int(core["limit"]), "reset_utc": None,
                "read_utc": iso(now_utc())}
    except (SystemExit, ValueError, KeyError, TypeError, AttributeError) as e:
        REQUESTS["rate_limit"].append({"error": error_text(e)[:200], "read_utc": iso(now_utc())})
        return None, None
    left = None
    try:
        reset = datetime.fromtimestamp(int(core["reset"]), timezone.utc)
        room["reset_utc"] = iso(reset)
        s = (reset - now_utc()).total_seconds()
        left = min(s + 5, HOUR_WAIT_MAX_S) if s > 0 else None
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    REQUESTS["rate_limit"].append(room)
    return room, left


def wait_for_room(need: int, why: str) -> None:
    """Waits for the token's next hour when fewer than need requests are left (token_hour); goes on when the
    room or the hour is not known, or the command made its waits for the hour (a refused request is then
    tried again by gh())."""
    room, left = token_room()
    if room is not None and room["remaining"] < need and left is not None:
        token_hour(left, f"{room['remaining']} requests left, {need} wanted for {why}; the token's next hour "
                         f"starts {room['reset_utc']}")


def main_branch_only(what: str) -> None:
    """A second guard beside the workflow's own: in GitHub Actions, what writes releases runs only on main."""
    ref = os.environ.get("GITHUB_REF", "")
    if os.environ.get("GITHUB_ACTIONS") and ref != "refs/heads/main":
        raise SystemExit(f"{what} writes releases only from refs/heads/main, and this run is on {ref or 'no ref'}: "
                         f"nothing is changed")


# ------------------------------------------------------------------ the releases: on GitHub, or folders
def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def digest_hex(v) -> str | None:
    """The SHA-256 of gh's asset "digest" ("sha256:<hex>"); None when gh gives none."""
    return v[7:] if isinstance(v, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", v) else None


class GitHubReleases:
    """This repository's releases on GitHub; each method is one gh command (gh(), with its retries)."""

    kind = "github"

    def releases(self) -> dict[str, bool]:
        """{tag: whether it is a draft} of every release. A list as long as its limit may be cut short:
        SystemExit, nothing is decided on it."""
        args = ("release", "list", "--limit", str(RELEASE_LIST_LIMIT), "--json", "tagName,isDraft")
        rows = gh_json(*args)
        if not (isinstance(rows, list) and all(isinstance(r, dict) and isinstance(r.get("tagName"), str)
                                               and isinstance(r.get("isDraft"), bool) for r in rows)):
            raise ReleaseError(args, "gh gave no readable answer")
        if len(rows) >= RELEASE_LIST_LIMIT:
            raise SystemExit(f"the release list has {len(rows)} rows, the limit of this command: it may be cut "
                             f"short; nothing is decided")
        return {r["tagName"]: r["isDraft"] for r in rows}

    def assets(self, tag: str) -> dict[str, tuple[int, str | None]] | None:
        """{file name: (size, SHA-256 when gh gives its digest)} of a release; None when there is no such release."""
        args = ("release", "view", tag, "--json", "assets")
        try:
            v = gh_json(*args)
        except ReleaseError as e:
            if e.not_found:
                return None
            raise
        have = v.get("assets") if isinstance(v, dict) else None
        if not (isinstance(have, list) and all(isinstance(x, dict) and isinstance(x.get("name"), str)
                                               and is_int(x.get("size")) for x in have)):
            raise ReleaseError(args, "gh gave no readable answer")
        return {x["name"]: (x["size"], digest_hex(x.get("digest"))) for x in have}

    def read(self, tag: str, name: str) -> bytes:
        tmp = DATA / "store-tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        (tmp / name).unlink(missing_ok=True)
        gh("release", "download", tag, "--pattern", name, "--dir", str(tmp), "--clobber")
        return (tmp / name).read_bytes()

    def create_draft(self, tag: str, title: str, notes: str) -> None:
        """A draft release. A create that failed is repeated only after a view shows the tag is not there:
        one whose answer was lost after it made the draft is not made twice."""
        p = OUT / f"notes-{tag}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(notes, encoding="utf-8")
        for i in range(len(GH_PAUSES_S) + 1):
            try:
                gh("release", "create", tag, "--draft", "--title", title, "--notes-file", str(p), "--target",
                   os.environ.get("GITHUB_SHA", "main"))
                return
            except ReleaseError as e:
                why = failure_class(e.said)
                if why is None or i == len(GH_PAUSES_S):
                    raise
                if self.assets(tag) is not None:
                    return
                if not pause_after_failure(GH_PAUSES_S[i], f"gh release create {tag}: {why} ({e.said[:120]})"):
                    raise

    def create_catalog(self) -> None:
        gh("release", "create", "catalog", "--title", "Catalog", "--notes", CATALOG_NOTES, "--target",
           os.environ.get("GITHUB_SHA", "main"))

    def upload(self, tag: str, files: list[Path], clobber: bool = False) -> None:
        gh("release", "upload", tag, *map(str, files), *(["--clobber"] if clobber else []))

    def set_draft(self, tag: str, draft: bool) -> None:
        gh("release", "edit", tag, f"--draft={'true' if draft else 'false'}")

    def delete(self, tag: str, cleanup_tag: bool = False) -> None:
        gh("release", "delete", tag, "--yes", *(["--cleanup-tag"] if cleanup_tag else []))

    def room(self, need: int, why: str) -> None:
        wait_for_room(need, why)


class FolderReleases:
    """Releases as folders, for a local or a dry publish: DIR/<tag>/ a published release, DIR/.<tag>.draft/
    a draft, its notes in RELEASE-NOTES.md, DIR/catalog/ the catalog release. A file is a hard link to the
    pack's own (a copy only where a link is refused). Each method stands for the gh command of
    GitHubReleases and is counted as one request; no digest is given (as gh gives none for some assets)."""

    kind = "local"

    def __init__(self, root: Path):
        self.root = root

    def _folder(self, tag: str) -> Path | None:
        REQUESTS["count"] += 1
        return next((p for p in (self.root / tag, self.root / f".{tag}.draft") if p.is_dir()), None)

    def _must(self, verb: str, tag: str) -> Path:
        d = self._folder(tag)
        if d is None:
            raise ReleaseError(["release", verb, tag], "release not found")
        return d

    def releases(self) -> dict[str, bool]:
        REQUESTS["count"] += 1
        out = {}
        for p in sorted(self.root.iterdir()) if self.root.is_dir() else []:
            m = re.fullmatch(r"\.(.+)\.draft", p.name)
            if p.is_dir() and (m or not p.name.startswith(".")):
                out[m.group(1) if m else p.name] = bool(m)
        return out

    def assets(self, tag: str) -> dict[str, tuple[int, str | None]] | None:
        d = self._folder(tag)
        return None if d is None else {f.name: (f.stat().st_size, None) for f in d.iterdir()
                                       if f.is_file() and f.name != RELEASE_NOTES and not f.name.endswith(".part")}

    def read(self, tag: str, name: str) -> bytes:
        f = self._must("download", tag) / name
        if not f.is_file():
            raise ReleaseError(["release", "download", tag], "no assets match the file pattern")
        return f.read_bytes()

    def create_draft(self, tag: str, title: str, notes: str) -> None:
        if self._folder(tag) is not None:
            raise ReleaseError(["release", "create", tag], "a release with this tag exists already")
        d = self.root / f".{tag}.draft"
        d.mkdir(parents=True)
        (d / RELEASE_NOTES).write_text(notes, encoding="utf-8")

    def create_catalog(self) -> None:
        REQUESTS["count"] += 1
        (self.root / "catalog").mkdir(parents=True, exist_ok=True)

    def upload(self, tag: str, files: list[Path], clobber: bool = False) -> None:
        d = self._must("upload", tag)
        for f in map(Path, files):
            if (d / f.name).exists() and not clobber:
                raise ReleaseError(["release", "upload", tag], f"{f.name} exists already")
            link_or_copy(f, d / (f.name + ".part"))
            (d / (f.name + ".part")).replace(d / f.name)

    def set_draft(self, tag: str, draft: bool) -> None:
        self._must("edit", tag).rename(self.root / (f".{tag}.draft" if draft else tag))

    def delete(self, tag: str, cleanup_tag: bool = False) -> None:
        shutil.rmtree(self._must("delete", tag))

    def room(self, need: int, why: str) -> None:
        pass


def releases_of(a) -> GitHubReleases | FolderReleases:
    return GitHubReleases() if a.github else FolderReleases(Path(a.local).expanduser().resolve())


CATALOGS = ("catalog.json", "comma.json")


def published_files(rel, names, rels: dict | None = None) -> dict[str, bytes | None]:
    """Files of the "catalog" release as published now. None only on positive evidence: the release list
    (rels, when given) has no catalog release, or the catalog release's asset list has no such file
    (without rels: gh says "release not found"). Any failing read raises."""
    have = None
    if rels is None or "catalog" in rels:
        have = rel.assets("catalog")
        if have is None and rels is not None:
            raise ReleaseError(["release", "view", "catalog"], "the catalog release is listed but cannot be viewed")
    return {n: rel.read("catalog", n) if have is not None and n in have else None for n in names}


def read_published(rel) -> tuple[dict[str, bool], dict[str, bytes | None], dict[str, dict]]:
    """The releases ({tag: draft}) and the published catalog.json and comma.json (their bytes, and read),
    where "nothing is published yet" rests on positive evidence only. SystemExit with the reason, before
    anything is decided, when a read fails, a catalog cannot be read, catalog.json is absent while pack
    releases are public, or comma.json is absent beside catalog.json."""
    try:
        rels = rel.releases()                    # a list cut short says so itself (SystemExit)
        got = published_files(rel, CATALOGS, rels)
    except (ReleaseError, OSError, ValueError, KeyError, TypeError) as e:
        raise SystemExit(f"the published releases could not be read ({error_text(e)}): nothing is decided; "
                         f"run the job again") from None
    public = sorted(t for t, draft in rels.items() if not draft and PACK_TAG.fullmatch(t))
    put_back = ("the last publish's report keeps the catalogs it published (data/out/after/) and those it found "
                "(data/out/before/): upload the right one to the release 'catalog', then run the job again")
    if got["catalog.json"] is None and public:
        raise SystemExit(f"no catalog.json is published, but {len(public)} pack release(s) are ({', '.join(public[:4])}"
                         f"{', ...' if len(public) > 4 else ''}): nothing is decided. To put it back: {put_back}. "
                         f"If no catalog was ever published in this repository, delete those releases, then run the "
                         f"job again")
    if got["catalog.json"] is not None and got["comma.json"] is None:
        raise SystemExit(f"catalog.json is published but comma.json is not: nothing is decided. To put it back: "
                         f"{put_back}")
    cats = {}
    for name, data in got.items():
        cat = read_json_or_none_bytes(data) if data is not None else None
        if data is not None and not (isinstance(cat, dict) and isinstance(cat.get("packs"), list)):
            raise SystemExit(f"the published {name} cannot be read as a catalog: nothing is decided")
        if cat is not None:
            cats[name] = cat
    return rels, got, cats


# ------------------------------------------------------------------ the gates of a file and of comma.json
RELEASE_FILE_PATH = re.compile(r"\.\./(us-[a-z]{2}-[0-9]{12})/[A-Za-z0-9][A-Za-z0-9._-]*")   # ../<build>/<file>, fullmatch
SERIAL_AHEAD_MAX_S = 2 * 86400   # a comma refuses a comma.json serial more than two days ahead of its clock


def serial_problem(serial) -> str | None:
    """Why a comma.json serial may not be published (docs/comma-pack-format.md 2), None when it may: it
    must be the 14 digits YYYYMMDDhhmmss of a real UTC time, at most two days ahead of this clock."""
    s = str(serial) if isinstance(serial, int) and not isinstance(serial, bool) else ""
    if not re.fullmatch(r"[1-9][0-9]{13}", s):
        return f"its serial {serial!r} is not 14 digits YYYYMMDDhhmmss"
    try:
        t = datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]), int(s[8:10]), int(s[10:12]), int(s[12:14]),
                     tzinfo=timezone.utc)
    except ValueError:
        return f"its serial {serial} is not a real UTC time"
    if (t - now_utc()).total_seconds() > SERIAL_AHEAD_MAX_S:
        return f"its serial {serial} is more than two days ahead of this clock ({iso(now_utc())})"
    return None


def site_file_problem(p: str, size, sha: str, tag: str, site: Path | None = None) -> str | None:
    """Why the file a catalog names (../<tag>/<file>, its size and SHA-256) may not be published from a site
    (default data/out/site; a pack folder handed over); None when it is there, inside its own build's
    release folder, with that size and SHA-256."""
    m = RELEASE_FILE_PATH.fullmatch(p) if isinstance(p, str) else None
    if not m or m.group(1) != tag:
        return f"{p!r} for {tag} is outside its release"
    site = OUT / "site" if site is None else site
    f = site / p[3:]
    if not f.is_file():
        return f"{p[3:]} is missing from {rel(site)}"
    if f.stat().st_size != size or sha256_file(f) != sha:
        return f"{p[3:]}: its size or SHA-256 is not the one the catalog gives"
    return None


def named_files(entry: dict) -> list:
    """The files an entry of catalog.json or comma.json names: its manifest (catalog.json's) and its parts'."""
    return ([entry["manifest"]] if isinstance(entry.get("manifest"), dict) else []) + \
        [p.get("transfer") if isinstance(p, dict) else None for p in entry.get("parts") or []]


def files_problem(site: Path, tag: str, entry) -> str | None:
    """Why the files an entry names may not be published from site (site_file_problem); None when they may."""
    if not isinstance(entry, dict) or not isinstance(entry.get("parts"), list) or not entry["parts"]:
        return "its entry names no parts"
    for t in named_files(entry):
        t = t if isinstance(t, dict) else {}
        why = site_file_problem(t.get("path"), t.get("bytes"), t.get("sha256"), tag, site)
        if why:
            return why
    return None


def comma_problem(cat: dict, data: bytes, before: dict | None = None, ours: set | None = None,
                  file_problem=None) -> str | None:
    """Why this comma.json (its bytes) may not be published beside catalog.json (cat); None when it may: its
    format, its serial (serial_problem), and for each pack id of catalog.json one of three cases: when the
    id is one of ours (this run published it and its comma side passed; default: every id of cat), the
    entry of the very build catalog.json names, each file of it with the size and SHA-256 it gives
    (file_problem, default site_file_problem on data/out/site); otherwise the entry the comma.json published
    before has for the id (it names an earlier build), or no entry. Nothing else passes."""
    try:
        comma = json.loads(data.decode("utf-8"))
    except ValueError as e:
        return f"comma.json is not JSON ({e})"
    if not (isinstance(comma, dict) and comma.get("format") == COMMA_FORMAT and isinstance(comma.get("packs"), list)
            and isinstance(comma.get("serial"), int)):
        return f"comma.json is not {COMMA_FORMAT}"
    why = serial_problem(comma["serial"])
    if why:
        return f"comma.json: {why}"
    want = {e["id"]: f"{e['id']}-{e['pack_version']}" for e in cat["packs"]}
    ours = set(want) if ours is None else set(ours)
    old = {e.get("id"): e for e in (before or {}).get("packs", []) if isinstance(e, dict)}
    seen = set()
    for e in comma["packs"]:
        if not (isinstance(e, dict) and isinstance(e.get("parts"), list) and e["parts"]):
            return "comma.json has a pack without parts"
        pid, tag = e.get("id"), f"{e.get('id')}-{e.get('pack_version')}"
        if pid not in want:
            return f"comma.json names {tag}, a pack catalog.json does not have"
        if pid in seen:
            return f"comma.json names {pid} twice"
        seen.add(pid)
        if pid not in ours:
            if e != old.get(pid):
                return f"comma.json's entry of {pid} is neither this run's nor the one published before"
            continue
        if tag != want[pid]:
            return f"comma.json names {tag}, catalog.json {want[pid]}"
        for q in e["parts"]:
            t = q.get("transfer") if isinstance(q, dict) else None
            t = t if isinstance(t, dict) else {}
            why = (file_problem or site_file_problem)(t.get("path"), t.get("bytes"), t.get("sha256"), tag)
            if why:
                return f"comma.json: {why}"
    missing = sorted(want[p] for p in (ours & set(want)) - seen)
    if missing:
        return f"comma.json has no entry for {', '.join(missing)}"
    return None


# ------------------------------------------------------------------ gather: what the state jobs left
def planned_states(text: str) -> list[str]:
    """--planned: a JSON list of states of the state table, each once; SystemExit naming the entry otherwise."""
    try:
        v = json.loads(text)
    except (ValueError, RecursionError):
        raise SystemExit(f"--planned {text[:80]!r}: not JSON; give a JSON list of states of the state table") from None
    if not (isinstance(v, list) and v):
        raise SystemExit(f"--planned {text[:80]!r}: give a JSON list of states of the state table, not empty")
    table = state_table()
    for i, st in enumerate(v):
        if not (isinstance(st, str) and st in table):
            raise SystemExit(f"--planned: {json.dumps(st)[:40]} is not a state of the state table")
        if st in v[:i]:
            raise SystemExit(f"--planned: {json.dumps(st)} is listed twice")
    return v


def optional_json(value: str | None, what: str, notes: list, kind=dict):
    """A file a job may not have left: its content, or None with the reason in notes."""
    if not value:
        notes.append(f"no {what} was given")
        return None
    p = Path(value).expanduser()
    if not p.is_file():
        notes.append(f"there is no {what} ({p.name} is absent)")
        return None
    v = read_json_or_none(p)
    if not isinstance(v, kind):
        notes.append(f"the {what} ({p.name}) cannot be read")
        return None
    return v


def result_problem(r: dict, st: str) -> str | None:
    """What of a state's result.json that gather reads is not of its kind (the state's checks, a check's
    "failed", a passed result's version); None when all is."""
    checks = r.get("checks")
    if checks is not None and not isinstance(checks, dict):
        return '"checks" is not an object'
    mine = (checks or {}).get(st)
    if mine is not None and not isinstance(mine, dict):
        return f'"checks.{st}" is not an object'
    for k, v in (mine or {}).items():
        if k == "state" and v is not None and not isinstance(v, dict):
            return f'"checks.{st}.state" is not an object'
        if isinstance(v, dict) and v.get("failed") is not None and not isinstance(v["failed"], list):
            return f'"checks.{st}.{k}.failed" is not a list'
    if r.get("ok") is True and not is_int(r.get("pack_version")):
        return '"pack_version" is not a whole number'
    return None


def failed_checks(c: dict) -> list[str]:
    """The checks of a state (its result's "checks") that did not pass, each with what it says."""
    out = []
    for k, v in c.items():
        if k in ("ok", "first_publish") or (isinstance(v, dict) and v.get("decides") is False):
            continue
        good = v if isinstance(v, bool) else (v.get("ok") is True if isinstance(v, dict) else True)
        if not good:
            said = (v.get("failed") and ", ".join(map(str, v["failed"])) or v.get("why")) if isinstance(v, dict) else None
            out.append(f"{k} ({said})" if said else k)
    return out


def gather_state(st: str, results: Path, packs: Path, earlier: dict | None, routing: dict | None,
                 missing: dict | None) -> tuple[dict | None, str | None]:
    """(the candidate, None), or (None, why the state keeps its published pack). A candidate: a result that
    passed whose release folder is among the packs handed over (packs/pack-<state>/, or packs itself for a
    local run's site) with every file its catalog entry names at the size and SHA-256 given; for a state
    with no published entry, only when its job ran the first publish's checks. A comma side that failed, or
    a comma file that does not match, holds back only the comma side."""
    if missing is not None and st in missing:
        return None, f"not fetched: {missing[st]}"
    for key, words in (("left_out", "left out of the routing graph"), ("failed_cuts", "its routing cut failed")):
        d = (routing or {}).get(key)
        if isinstance(d, dict) and st in d:
            return None, f"{words}: {d[st]}"
    r = read_json_or_none(results / f"result-{st}" / "result.json")
    if not isinstance(r, dict):
        return None, "no result: its job left no result.json that can be read"
    if r.get("format") != RESULT_FORMAT:
        return None, f"its result.json is not a state's result (format {json.dumps(r.get('format'))[:60]})"
    if r.get("state") != st:
        return None, f"its result.json is the result of another state ({json.dumps(r.get('state'))[:20]})"
    why = result_problem(r, st)
    if why:
        return None, f"its result.json cannot be read as a result ({why})"
    if r.get("ok") is not True:
        bad = failed_checks(((r.get("checks") or {}).get(st)) or {}) if r.get("failed_stage") == "checks" else []
        if bad:
            return None, f"check {'; '.join(bad)} failed"
        return None, f"its job failed at stage {r.get('failed_stage') or '?'}: {r.get('error') or 'no error given'}"
    e = r.get("catalog_entry")
    tag = f"us-{st}-{r.get('pack_version')}"
    if not (isinstance(e, dict) and e.get("id") == f"us-{st}" and e.get("pack_version") == r.get("pack_version")
            and PACK_TAG.fullmatch(tag)):          # r's version: a whole number (result_problem)
        return None, "its result names no catalog entry of its own build"
    if not isinstance(e.get("manifest"), dict):
        return None, "its catalog entry names no manifest"
    if earlier is None and r.get("first_publish") is not True:
        return None, ("its first publish needs every check, and its job checked it as an update of a published "
                      "pack")
    old = earlier.get("pack_version") if earlier is not None else None
    if is_int(old) and old > e["pack_version"]:
        return None, f"the published catalog already has a newer build ({old})"
    if earlier is not None and old == e["pack_version"] and earlier != e:
        return None, f"the published catalog names {tag} with other files"
    folder = packs / f"pack-{st}" if (packs / f"pack-{st}").is_dir() else packs
    if not (folder / tag).is_dir():
        return None, f"a file does not match: its release folder {tag}/ is not among the packs handed over"
    why = files_problem(folder, tag, e)
    if why:
        return None, f"a file does not match: {why}"
    ce, comma = r.get("comma_entry"), None
    if r.get("comma_ok") is not True or not isinstance(ce, dict):
        comma = "its comma side failed (its result)"
    elif (ce.get("id"), ce.get("pack_version")) != (e["id"], e["pack_version"]):
        comma = "its comma entry names another build"
    else:
        why = files_problem(folder, tag, ce)
        comma = f"a comma file does not match: {why}" if why else None
    c = {"state": st, "id": e["id"], "pack_version": e["pack_version"], "tag": tag, "folder": repo_arg(folder),
         "first_publish": earlier is None, "already": earlier == e, "catalog_entry": e,
         "comma_entry": ce if comma is None else None, "comma": comma}
    return {**c, "files": release_files(c),
            "routing_tiles_by_level": (((r.get("checks") or {}).get(st) or {}).get("state") or {}).get(
                "routing_tiles_by_level")}, None


def release_files(c: dict) -> list[dict]:
    """A candidate's release files ({path, bytes, sha256}) in upload order: catalog.json's manifest and parts,
    then, when its comma side is published, comma.json's parts the phone does not share."""
    out = []
    for t in named_files(c["catalog_entry"]) + (named_files(c["comma_entry"]) if c["comma"] is None else []):
        if t["path"] not in [f["path"] for f in out]:
            out.append({"path": t["path"], "bytes": t["bytes"], "sha256": t["sha256"]})
    return out


def file_record(data: bytes | None) -> dict | None:
    return None if data is None else {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                                      "serial": (json.loads(data) or {}).get("serial")}


def cmd_gather(a) -> None:
    """Reads only: the published catalog.json and comma.json (saved as data/out/before/), and per planned
    state whether it is published this time or keeps its published pack, and why; data/out/gather.json."""
    REQUESTS.update(count=0, rate_limit=[])
    reset_waits()
    planned = planned_states(a.planned)
    rel = releases_of(a)
    results, packs = (Path(x).expanduser().resolve() for x in (a.results, a.packs))
    before = OUT / "before"
    remove(before, OUT / "gather.json")
    _, got, cats = read_published(rel)
    notes = [f"no {name} is published yet" for name, data in got.items() if data is None]
    for name, data in got.items():
        if data is not None:
            before.mkdir(parents=True, exist_ok=True)
            (before / name).write_bytes(data)
    routing = optional_json(a.routing_report, "routing report", notes)
    missing = optional_json(a.missing, "list of the states that were not fetched", notes)
    for folder, what in ((results, "results"), (packs, "packs")):
        if not folder.is_dir():
            notes.append(f"no {what} were handed over ({folder.name}/ is absent)")
    earlier = {e.get("id"): e for e in (cats.get("catalog.json") or {}).get("packs", []) if isinstance(e, dict)}
    cands, kept = {}, {}
    for st in planned:
        c, why = gather_state(st, results, packs, earlier.get(f"us-{st}"), routing, missing)
        if why:
            kept[st] = why
        else:
            cands[st] = c
    g = {"format": GATHER_FORMAT, "created_utc": iso(now_utc()), "mode": rel.kind, "planned": planned,
         "before": {n: file_record(d) for n, d in got.items()}, "candidates": cands, "kept": kept,
         "already": sorted(st for st, c in cands.items() if c["already"]), "notes": notes,
         "requests": REQUESTS["count"]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "gather.json").write_text(json.dumps(g, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"== gather: {len(cands)} of {len(planned)} planned states to publish"
          + (f" ({len(g['already'])} published already: {', '.join(g['already'])})" if g["already"] else ""), flush=True)
    for st, why in kept.items():
        print(f"   {st} keeps its published pack: {why}", flush=True)
    for n in notes:
        print(f"   note: {n}", flush=True)


# ------------------------------------------------------------------ publish in phases
def merged_packs(before: dict | None, entries: list[dict]) -> list[dict]:
    """catalog.json's packs: the published ones, each of entries in place of the one of its id, in the
    order of build_catalog.py (state, id)."""
    by_id = {e["id"]: e for e in (before or {}).get("packs", []) if isinstance(e, dict) and "id" in e}
    by_id.update({e["id"]: e for e in entries})
    return sorted(by_id.values(), key=lambda e: (e.get("state", ""), e.get("id", "")))


def catalog_problem(packs: list[dict], before: dict | None, ours: set, public: set) -> str | None:
    """Why a merged catalog may not be published: an entry that is not this run's must be the very entry
    published before, with its release there and public; none published before may be missing, and none of
    this run's may be older than the one published before."""
    old = {e.get("id"): e for e in (before or {}).get("packs", []) if isinstance(e, dict)}
    ids = {e.get("id") for e in packs}
    for pid in old:
        if pid not in ids:
            return f"it lacks {pid}, which the published catalog has"
    for e in packs:
        o = old.get(e.get("id"))
        if e.get("id") in ours:
            v = o.get("pack_version") if o else None
            if is_int(v) and is_int(e.get("pack_version")) and e["pack_version"] < v:
                return f"its entry of {e['id']} ({e['pack_version']}) is older than the published one ({v})"
            continue
        if e != o:
            return f"its entry of {e.get('id')} is not this run's and differs from the published one"
        tag = f"{e.get('id')}-{e.get('pack_version')}"
        if tag not in public:
            return f"the release {tag} it names is not there as a published release"
    return None


def assets_problem(have: dict | None, want: list[tuple[str, int, str]], exact: bool = False) -> str | None:
    """Why a release's assets ({name: (size, digest or None)}) are not the files wanted ((name, size,
    SHA-256)): one missing, at another size, or with another digest where gh gives one; with exact also a
    file more, or a digest gh does not give. None when they are."""
    if have is None:
        return "is not there"
    for name, size, sha in want:
        if name not in have:
            return f"lacks {name}"
        got, digest = have[name]
        if got != size:
            return f"has {name} at {got} bytes, not {size}"
        if digest is not None and digest != sha:
            return f"has {name} with another SHA-256"
        if exact and digest is None:
            return f"gives no digest of {name}"
    more = sorted(set(have) - {n for n, _, _ in want}) if exact else []
    return f"has other files ({', '.join(more[:3])})" if more else None


def make_draft(rel, c: dict) -> str | None:
    """A complete draft of a candidate: created, its files uploaded and read back at their sizes (and SHA-256
    where gh gives a digest). On a failure the draft is deleted and, after a pause, tried once more. None
    when it is complete, else why not."""
    tag, e = c["tag"], c["catalog_entry"]
    want = [(f.name, size, sha) for f, size, sha in c["upload"]]
    why = None
    for attempt in (1, 2):
        try:
            rel.create_draft(tag, f"{e['name']} {e['pack_version']}", release_notes(e, c["comma"] is None))
            rel.upload(tag, [f for f, _, _ in c["upload"]])
            bad = assets_problem(rel.assets(tag), want)
            if bad:
                raise SystemExit(f"after its upload the release {bad}")
            return None
        except (SystemExit, OSError, ValueError, KeyError) as x:
            why = error_text(x)
            try:
                rel.delete(tag)
            except ReleaseError as d:
                if not d.not_found:
                    why += f"; its draft could not be deleted ({error_text(d)})"
            if attempt == 1 and not pause_after_failure(STATE_RETRY_PAUSE_S,
                                                        f"{tag}: the upload failed ({why}); trying once more"):
                break
    return why


def upload_checked(rel, path: Path, before: bytes | None) -> tuple[str, str, bytes | None]:
    """catalog.json or comma.json (path) uploaded to the catalog release. A failed upload may have been
    applied, or have deleted the old file and stopped (gh's --clobber deletes first), so the published file
    is read back: ("uploaded", "", new bytes) when it is the new one; ("unchanged", why, before) when it is
    the one before (or absent, as before); otherwise the upload is tried again after each pause of
    UPLOAD_ROUNDS_S that fits in the budget, and read back. When at the end the published file is absent
    while one was published before, that one is put back once (never over other bytes) and read back
    again, as above. Else ("unknown", what is published now, its bytes or None)."""
    new = path.read_bytes()
    try:
        rel.upload("catalog", [path], clobber=True)
        return "uploaded", "", new
    except (SystemExit, OSError) as e:
        failed = error_text(e)

    def read_back() -> tuple[str, bytes | None]:
        try:
            data = published_files(rel, (path.name,))[path.name]
        except (SystemExit, OSError) as e:
            return f"unknown: it cannot be read ({error_text(e)[:200]})", None
        return ("absent" if data is None else f"other bytes ({len(data)} bytes)"), data

    now, data = "", None
    for pause in (0,) + UPLOAD_ROUNDS_S:
        if pause:
            if not pause_after_failure(pause, f"{path.name}: its upload failed ({failed}) and the published one "
                                              f"is {now}; trying again"):
                break
            try:
                rel.upload("catalog", [path], clobber=True)
            except (SystemExit, OSError) as e:
                failed = error_text(e)
        now, data = read_back()
        if now.startswith("unknown"):
            continue
        if data == new:
            return "uploaded", "", new
        if data == before:
            return "unchanged", failed, before
    if now == "absent" and before is not None:     # the last resort: the file published before, put back
        back = path.parent / "put-back" / path.name
        back.parent.mkdir(parents=True, exist_ok=True)
        back.write_bytes(before)
        try:
            rel.upload("catalog", [back], clobber=True)
            put_back = "that worked"
        except (SystemExit, OSError) as e:
            put_back = f"that failed ({error_text(e)})"
        now, data = read_back()
        if data == new:                          # the first upload had landed after all
            return "uploaded", "", new
        if data == before:
            return "unchanged", f"{failed}; the {path.name} published before was put back", before
        now += f" at the last read, after a put-back of the {path.name} published before {put_back}"
    return "unknown", now, data


def inputs_of(a, published: list[str], idx: dict | None) -> tuple[list, list[str]]:
    """What goes into the store after a publish: the inputs of the published states (their jobs' --inputs
    DIR/inputs-<state>/, only that state's own items) and the shared inputs (--shared-inputs DIR, only the
    shared items), only when a state was published; for either option not given, this machine's own (a
    local build, or a run and publish in one job). Returns (sources for put_inputs, notes)."""
    sources, notes = [], []
    if not published:
        return sources, ["no state was published: the store receives nothing"]
    here = []
    if a.inputs:
        for st in published:
            folder = Path(a.inputs).expanduser().resolve() / f"inputs-{st}"
            rec = read_json_or_none(folder / "inputs-out.json")
            if rec is not None or (folder / "inputs-out.json").exists():
                sources.append((folder, rec.get("assets") if isinstance(rec, dict) else None,
                                {it["name"] for it in items([st]) if it.get("per_state")}))
    else:
        here += [it for it in items(published) if it.get("per_state")]
    if a.shared_inputs:
        folder = Path(a.shared_inputs).expanduser().resolve()
        rec = read_json_or_none(folder / "shared-inputs.json")
        if isinstance(rec, dict) and rec.get("ok") is True:
            sources.append((folder, rec.get("assets"), {it["name"] for it in shared_items()}))
        else:
            notes.append("the shared inputs are not saved: " + ("there is no shared-inputs.json" if rec is None
                                                                  else "the inputs job failed"))
    else:
        here += shared_items()
    if here:
        dest = DATA / "store-tmp" / "inputs-here"
        remove(dest)
        assets = export_inputs(here, idx, dest)
        sources.append((dest, assets, set(assets)))
    return sources, notes


def cell(text) -> str:
    """A value for one cell of a Markdown table: on one line, its | escaped."""
    return re.sub(r"\s*[\r\n]+\s*", " ", str(text)).replace("|", "\\|")


def report_md(rep: dict) -> str:
    local = rep["mode"] == "local"     # a dry or local publish: nothing went to GitHub, and it must not read so
    words = {"published": "written to the folder", "already published": "already in the folder",
             "repaired": "repaired in the folder"} if local else {}

    def serial(x):
        return (x or {}).get("serial", "none")
    lines = [f"## Publish into a folder: nothing was sent to GitHub ({rep['started_utc']})" if local
             else f"## Publish ({rep['mode']}) {rep['started_utc']}", ""]
    for name in CATALOGS:
        done = ("written" if local else "uploaded") if rep["uploaded"].get(name) else ("not written" if local else "not uploaded")
        lines.append(f"{name}: serial {serial(rep['before'].get(name))} before, {serial(rep['after'].get(name))} after ({done}).")
    if rep["stopped"]:
        lines.append(f"**Stopped: {cell(rep['stopped'])}**")
    if rep.get("set_back"):
        b = rep["set_back"]
        lines.append(f"Set back to drafts: {b['count']}. Left public, named by no catalog: {len(b['left_public'])}"
                     + (f" ({', '.join(b['left_public'])}; the next run handles them)" if b["left_public"] else "") + ".")
    lines += ["", "| State | Result | Why, or its comma side |", "|---|---|---|"]
    for st, s in rep["states"].items():
        comma = words.get(s.get("comma"), s.get("comma")) if s.get("comma") else ""
        lines.append(f"| {cell(st)} | {cell(words.get(s['result'], s['result']))} {cell(s.get('tag') or '')} | "
                     f"{cell(s.get('why') or 'comma: ' + comma)} |")
    for st, f in rep["first_publish"].items():
        lines.append(f"\nNew state {st}: " + ", ".join(f"{k} {v['bytes'] / 1e6:.1f} MB ({v['transfer_bytes'] / 1e6:.1f} MB "
                                                          f"to download)" for k, v in f["parts"].items())
                     + f"; routing tiles by level {f['routing_tiles_by_level']}.")
    lines.append("")
    for k, label in (("repaired", "Repaired releases"), ("leftover_tags", "Left-over releases"),
                     ("deleted", "Deleted releases"), ("inputs_saved", "Inputs saved to the store"), ("notes", "Notes")):
        if rep[k]:
            lines.append(f"{label}: {'; '.join(map(str, rep[k]))}.")
    reads = "; ".join(f"{r['remaining']} of {r['limit']} left at {r['read_utc']}" if "remaining" in r
                      else f"not read at {r['read_utc']} ({r['error']})" for r in rep["requests"]["rate_limit"])
    if local:
        lines.append(f"Commands: {rep['requests']['count']}.")
    else:
        lines.append(f"Requests: {rep['requests']['count']} commands (up to {REQUESTS_PER_CALL} requests each)"
                     + (f"; the token's rate limit: {reads}" if reads else "") + ".")
    w = rep.get("waits") or {}
    if w.get("budget_used_up"):
        lines.append(f"The waits after failures were used up ({WAIT_BUDGET_S // 60} minutes before the switch, "
                     f"{WAIT_BUDGET_S // 60} from it" + (f", {SET_BACK_BUDGET_S // 60} to set releases back"
                                                          if rep.get("set_back") else "")
                     + "): what failed after that was not tried again.")
    lines.append("Seconds: " + ", ".join(f"{k} {v}" for k, v in rep["seconds"].items()) + ".")
    if rep["failed"]:
        lines.append(f"\n**Ends as failed**: {cell('; '.join(rep['failed']))}.")
    return "\n".join(lines) + "\n"


class Stopped(Exception):
    """Publish stops with nothing published (its report says why)."""


def comma_catalog(cc, merge: Path, packs: list[dict], cat: dict, before: dict | None, ours: dict,
                  verified: dict) -> bytes | None:
    """comma.json's bytes beside the catalog.json of packs (cat): this run's comma entries (ours, by id) and
    the published ones (before) for the others; None when nothing changes. Raises (SystemExit with the
    reason, or the reader's refusal) when it may not be published."""
    old = {e.get("id"): e for e in (before or {}).get("packs", []) if isinstance(e, dict)}
    cpacks = [ours.get(e["id"]) or old[e["id"]] for e in packs if e["id"] in ours or e["id"] in old]
    body = {"licence": cc.cf.LICENCE, "engines": cc.engines(), "packs": cpacks}
    if before is not None and {k: before.get(k) for k in body} == body:
        return None
    t = cc.bc.build_time()
    serial = cc.next_serial(t, before.get("serial") if before else None)
    data = (json.dumps({"format": cc.FORMAT, "serial": serial, "generated_utc": iso(t), **body}, indent=1,
                       ensure_ascii=False) + "\n").encode("utf-8")
    cc.parse(data, cc.bc.site_url(merge))
    why = comma_problem(cat, data, before, set(ours), lambda p, size, sha, tag: None if verified.get(p) == (size, sha)
                        else f"{p} is not a file this publish checked")
    if why:
        raise SystemExit(why)
    return data


def cmd_publish(a) -> None:
    """What gather decided (data/out/gather.json), in phases that each start from the releases as they are:
    A every candidate's files checked again; B a complete draft per state (a published one checked, and
    made anew when it is a draft or gone); C the two catalogs merged and checked; D the published catalogs
    read again, the drafts made public, then catalog.json, then comma.json, each read back when its upload
    fails; E old builds pruned and the store updated. Then the report, and exit 1 when anything planned
    was not published."""
    if a.github:
        main_branch_only("publish --github")
    if a.local and a.store_release:
        raise SystemExit("publish --local writes into a folder only: give --store DIR (never the store release)")
    REQUESTS.update(count=0, rate_limit=[])
    reset_waits()
    g = read_json_or_none(OUT / "gather.json")
    if not (isinstance(g, dict) and g.get("format") == GATHER_FORMAT):
        raise SystemExit("data/out/gather.json is missing or not gather's (run build/weekly.py gather first): "
                         "nothing is published")
    if a.github and g.get("mode") != "github":
        raise SystemExit("data/out/gather.json was made from a folder (gather --local): publish --github needs "
                         "gather --github first; nothing is published")
    rel, store = releases_of(a), Store(a.store, a.store_release)
    if store.folder:
        store.folder.mkdir(parents=True, exist_ok=True)
    live = {n: (OUT / "before" / n).read_bytes() if (OUT / "before" / n).is_file() else None for n in CATALOGS}
    if {n: file_record(d) for n, d in live.items()} != g["before"]:
        raise SystemExit("data/out/before/ is not what gather read: nothing is published")
    before = dict(live)
    before_cat, before_comma = (read_json_or_none_bytes(d) if d else None for d in live.values())
    cc = catalog_code()
    merge, after = OUT / "merge", OUT / "after"
    remove(merge, after, OUT / "publish-report.json", OUT / "publish-report.md")
    rep = {"format": PUBLISH_REPORT_FORMAT, "mode": rel.kind, "started_utc": iso(now_utc()), "ok": False,
           "planned": g["planned"], "before": g["before"], "after": {}, "uploaded": {},
           "states": {st: {"result": "kept", "why": why} for st, why in g["kept"].items()}, "first_publish": {},
           "comma_not_published": None, "stopped": None, "set_back": None, "repaired": [], "leftover_tags": [],
           "deleted": [], "inputs_saved": [], "notes": list(g.get("notes") or []), "requests": REQUESTS, "waits": {},
           "seconds": {}, "failed": []}
    cands, uploaded, made_public, comma_known = dict(g["candidates"]), [], [], True
    switched = unknown = False
    dry = rel.kind == "local" and g.get("mode") == "github"   # into a seed-local folder: its releases are empty
    if dry and any(c["already"] for c in cands.values()):
        rep["notes"].append("a dry publish: the files of releases published already are not checked (the folder's "
                            "release folders are empty)")
    clock = [time.monotonic()]

    def lap(name):
        rep["seconds"][name] = round(time.monotonic() - clock[0], 1)
        clock[0] = time.monotonic()

    def keep(st, why):
        rep["states"][st] = {"result": "kept", "tag": cands.pop(st)["tag"], "why": why}

    def drop_drafts():
        for st in uploaded:
            try:
                rel.delete(cands[st]["tag"])
            except ReleaseError as e:
                rep["leftover_tags"].append(f"{cands[st]['tag']} (a draft: {error_text(e)})")

    try:
        # A: every candidate's files again, as gather found them
        verified = {}
        for st, c in list(cands.items()):
            folder = REPO / c["folder"]
            why = files_problem(folder, c["tag"], c["catalog_entry"])
            if why:
                keep(st, f"a file does not match: {why}")
                continue
            why = files_problem(folder, c["tag"], c["comma_entry"]) if c["comma"] is None else None
            if why:
                c["comma"], c["comma_entry"] = f"a comma file does not match: {why}", None
            c["upload"] = [(folder / f["path"][3:], f["bytes"], f["sha256"]) for f in release_files(c)]
            verified.update({f["path"]: (f["bytes"], f["sha256"]) for f in release_files(c)})
        lap("check")
        # B: a complete draft of every candidate that is not published already as it should be
        try:
            existing = rel.releases()
        except (SystemExit, OSError) as e:
            rep["stopped"] = f"the releases could not be read ({error_text(e)}): nothing is published"
            raise Stopped from None
        named = set().union(*(named_builds(x) for x in (before_cat, before_comma) if x))
        for st, c in list(cands.items()):
            tag, want = c["tag"], [(f.name, size, sha) for f, size, sha in c["upload"]]
            refused = WAITS["refused"]
            try:
                if c["already"] and existing.get(tag) is False:     # published: its files checked, nothing changed
                    if dry:
                        continue
                    try:
                        have = rel.assets(tag)
                    except (SystemExit, OSError) as e:
                        keep(st, f"its published release {tag} could not be read ({error_text(e)})"
                                 f"{used_up_since(refused)}")
                        continue
                    why = assets_problem(have, [(Path(t["path"]).name, t["bytes"], t["sha256"])
                                                for t in named_files(c["catalog_entry"])])
                    if why:
                        keep(st, f"the published release {tag} {why}; the catalog names it, so it is left as it is")
                    elif c["comma"] is None and assets_problem(have, want):
                        c["comma"], c["comma_entry"] = "the published release lacks its comma files", None
                    continue
                rel.room(max(RATE_FLOOR, REQUESTS_PER_CALL * DRAFT_CALLS), f"the draft of {tag}")
                if c["already"]:                  # the catalog names it, but it is a draft or gone: made anew
                    rep["repaired"].append(tag)
                elif existing.get(tag) is False:  # public, not published by a catalog's entry: left by an attempt that died
                    if tag in named:
                        keep(st, f"its release {tag} is public and a published catalog names it with other files; "
                                 f"it is left as it is")
                        continue
                    if assets_problem(rel.assets(tag), want, exact=True) is None:
                        rel.set_draft(tag, True)
                        uploaded.append(st)
                        continue
                    try:
                        rel.delete(tag, cleanup_tag=True)
                    except ReleaseError as e:
                        rep["leftover_tags"].append(f"{tag} (public, named by no catalog, other files: {error_text(e)})")
                        keep(st, f"a public release {tag} with other files exists and could not be deleted"
                                 f"{used_up_since(refused)}")
                        continue
                    rep["notes"].append(f"{tag}: a public release with other files, named by no catalog, was made anew")
                if existing.get(tag) is True:
                    rel.delete(tag)
                why = make_draft(rel, c)
                if why:
                    keep(st, f"upload failed: {why}{used_up_since(refused)}")
                    continue
            except (SystemExit, OSError) as e:
                keep(st, f"upload failed: {error_text(e)}{used_up_since(refused)}")
                continue
            uploaded.append(st)
        lap("drafts")
        # C: the two catalogs
        ours = [st for st, c in cands.items() if c["already"] or st in uploaded]
        packs = merged_packs(before_cat, [cands[st]["catalog_entry"] for st in ours])
        old = {e.get("id"): e for e in (before_cat or {}).get("packs", []) if isinstance(e, dict)}
        why = catalog_problem(packs, before_cat, {cands[st]["id"] for st in ours},
                              {t for t, draft in existing.items() if not draft})
        cat_path = comma_path = None
        if why is None and any(old.get(cands[st]["id"]) != cands[st]["catalog_entry"] for st in ours):
            cat_path = cc.bc.write_catalog(merge, packs, before_cat)
            try:
                _, _, unusable = cc.cf.parse(cat_path.read_bytes(), cc.bc.site_url(merge), 3, 3)
                why = f"the reader refuses {', '.join(str(u[0]) for u in unusable)}" if unusable else None
            except cc.cf.CatalogRefused as e:
                why = f"the reader refuses it ({e})"
        if why:
            rep["stopped"] = f"the new catalog.json: {why}"
            drop_drafts()
            raise Stopped
        cat = json.loads(cat_path.read_bytes()) if cat_path else before_cat
        comma_ours = {cands[st]["id"]: cands[st]["comma_entry"] for st in ours if cands[st]["comma"] is None}
        data = None
        if cat_path or before_comma is not None:       # comma.json is published whenever catalog.json is
            for attempt in (comma_ours, {}):             # without this run's comma sides when they are refused
                try:
                    data = comma_catalog(cc, merge, packs, cat, before_comma, attempt, verified)
                    break
                except (SystemExit, ValueError, KeyError, TypeError, OSError, cc.Refused) as e:
                    rep["comma_not_published"] = rep["comma_not_published"] or error_text(e)
                    if not (attempt and cat_path and before_comma is None):
                        break
        if data is not None:
            comma_path = merge / "catalog" / "comma.json"
            comma_path.parent.mkdir(parents=True, exist_ok=True)
            comma_path.write_bytes(data)
        lap("catalogs")
        # D: the published catalogs read again; the drafts made public, catalog.json, then comma.json
        reset_waits(budget_only=True)            # the switch never starts with its budget used up
        if uploaded or cat_path or comma_path:
            rel.room(max(RATE_FLOOR, 2 * REQUESTS_PER_CALL * (len(uploaded) + SWITCH_CALLS)), "the switch")
            try:
                rels_now = rel.releases()
                changed = published_files(rel, CATALOGS, rels_now) != before
            except (SystemExit, OSError) as e:
                rels_now, changed = {}, f"it could not be read again: {error_text(e)}"
            if changed:
                rep["stopped"] = ("the published catalog changed since this job read it; run the job again"
                                  + (f" ({changed})" if isinstance(changed, str) else ""))
                drop_drafts()
                raise Stopped
            try:
                for st in uploaded:
                    made_public.append(cands[st]["tag"])
                    rel.set_draft(cands[st]["tag"], False)
                if (cat_path or comma_path) and "catalog" not in rels_now:
                    rel.create_catalog()
            except (SystemExit, OSError) as e:
                rep["stopped"] = f"the switch failed ({error_text(e)}): no catalog names a new build"
                set_back(rel, [t for t in made_public if t not in named], rep)
                raise Stopped from None
            if cat_path:
                outcome, said, now = upload_checked(rel, cat_path, before["catalog.json"])
                if outcome == "unchanged":
                    rep["stopped"] = f"the upload of catalog.json failed ({said}): no catalog names a new build"
                    set_back(rel, [t for t in made_public if t not in named], rep)
                    raise Stopped
                live["catalog.json"] = now
                if outcome == "unknown":
                    unknown = True
                    rep["stopped"] = (f"catalog.json could not be uploaded, and the published catalog.json is now {said}; "
                                      f"the new releases stay public. Run the job again: data/out/before/ of this run "
                                      f"holds the catalog.json published before it (upload that one to the release "
                                      f"'catalog' first if the next run finds none published)")
                    raise Stopped
                rep["uploaded"]["catalog.json"] = True
            if comma_path:
                outcome, said, now = upload_checked(rel, comma_path, before["comma.json"])
                live["comma.json"] = now
                if outcome == "uploaded":
                    rep["uploaded"]["comma.json"] = True
                elif outcome == "unchanged":
                    rep["comma_not_published"] = f"its upload failed ({said})"
                else:
                    comma_known = False
                    rep["comma_not_published"] = (f"its upload failed, and the published comma.json is now {said}; no "
                                                  f"build is deleted. While no comma.json is published the next run "
                                                  f"stops: put it back by uploading data/out/before/comma.json of this "
                                                  f"job's report (the one published before it) to the release "
                                                  f"'catalog', then run the job again")
        switched = True
        lap("switch")
        # E: old builds pruned (never one a catalog names), then the store
        cat_live = read_json_or_none_bytes(live["catalog.json"]) if live["catalog.json"] else {"packs": []}
        protect = (read_json_or_none_bytes(live["comma.json"]) or {}).get("packs", []) if live["comma.json"] else []
        try:
            tags = [t for t, draft in rel.releases().items() if not draft]
            for t in prune(tags, int(CONFIG["keep_builds"]), cat_live, protect if comma_known else None):
                rel.delete(t, cleanup_tag=True)
                rep["deleted"].append(t)
        except (SystemExit, OSError) as e:
            rep["failed"].append(f"pruning stopped ({error_text(e)})")
        rep["leftover_tags"] = [t for t in rep["leftover_tags"] if t.split(" ")[0] not in rep["deleted"]]
        lap("prune")
        try:
            idx = store.index() if cands else None
            sources, notes = inputs_of(a, sorted(cands), idx)
            rep["inputs_saved"], problems = put_inputs(store, sources, idx)
            rep["notes"] += notes
            rep["failed"] += [f"the store: {p}" for p in problems]
        except (SystemExit, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError,
                tarfile.TarError) as e:
            rep["failed"].append(f"the store was not updated ({error_text(e)})")
        lap("store")
    except Stopped:
        pass
    finally:
        after.mkdir(parents=True, exist_ok=True)
        for name, data in live.items():
            if data is not None:
                (after / name).write_bytes(data)
            rep["after"][name] = file_record(data)
        remove(merge, DATA / "store-tmp" / "inputs-here")
        comma_live = (read_json_or_none_bytes(live["comma.json"]) or {}).get("packs", []) if live["comma.json"] else []
        for st, c in cands.items():
            if st in uploaded and unknown:
                rep["states"][st] = {"result": "public, catalog not confirmed", "tag": c["tag"], "why": rep["stopped"]}
                continue
            if not ((c["already"] and st not in uploaded) or (st in uploaded and switched)):
                rep["states"][st] = {"result": "kept", "tag": c["tag"], "why": rep["stopped"] or "publish did not end"}
                continue
            rep["states"][st] = {"result": ("repaired" if st in uploaded else "already published") if c["already"]
                                 else "published", "tag": c["tag"],
                                 "comma": "published" if c["comma_entry"] in comma_live
                                 else c["comma"] or rep["comma_not_published"] or "not published"}
            if c["first_publish"]:
                rep["first_publish"][st] = {"parts": {p["name"]: {"bytes": p["bytes"], "transfer_bytes": p["transfer"]["bytes"]}
                                                      for p in c["catalog_entry"]["parts"]},
                                            "routing_tiles_by_level": c.get("routing_tiles_by_level")}
        kept = [st for st, s in rep["states"].items() if s["result"] == "kept"]
        rep["waits"] = {"after_failures_s": round(WAITS["after_failures_s"]), "token_hours": WAITS["token_hours"],
                        "budget_used_up": WAITS["refused"] > 0}
        rep["failed"] = (([f"kept their published pack: {', '.join(kept)}"] if kept else [])
                         + [f"the comma side of {st} is not {'written' if rel.kind == 'local' else 'published'} "
                            f"({s['comma']})" for st, s in rep["states"].items()
                            if s.get("comma") not in (None, "published")]
                         + ([f"comma.json: {rep['comma_not_published']}"] if rep["comma_not_published"] else [])
                         + ([f"left-over releases: {', '.join(rep['leftover_tags'])}"] if rep["leftover_tags"] else [])
                         + ([rep["stopped"]] if rep["stopped"] else []) + rep["failed"])
        rep["ok"], rep["finished_utc"] = not rep["failed"], iso(now_utc())
        (OUT / "publish-report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        text = report_md(rep)
        (OUT / "publish-report.md").write_text(text, encoding="utf-8")
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(text)
        print(text, flush=True)
    if rep["failed"]:
        raise SystemExit(f"PUBLISH ENDS AS FAILED: {'; '.join(rep['failed'])}. Report: data/out/publish-report.md")


def set_back(rel, tags: list[str], rep: dict) -> None:
    """The releases made public in a switch that failed, back to drafts (cleanup-drafts removes them); the
    caller leaves out those the published catalogs name (a release repaired this run). Never on the
    switch's used-up waits: its pauses get a budget of their own (SET_BACK_BUDGET_S) and it may wait once
    more for the token's next hour. rep["set_back"]: how many were set back, and those left public (the
    next run handles them)."""
    WAITS["left_s"] = SET_BACK_BUDGET_S
    WAITS["hours_max"] = max(WAITS["hours_max"], WAITS["token_hours"] + 1)
    done, left = 0, []
    for tag in tags:
        try:
            rel.set_draft(tag, True)
            done += 1
        except ReleaseError as x:
            left.append(tag)
            rep["leftover_tags"].append(f"{tag} (public, named by no catalog: {error_text(x)})")
    rep["set_back"] = {"count": done, "left_public": left}


def prune(tags: list[str], keep: int, cat: dict, protect: list | None) -> list[str]:
    """The pack releases to delete: a left-over of a failed attempt (newer than the build catalog.json names
    for its pack id, and named by no catalog), then prune_list over catalog.json's builds and the protected
    comma.json's; nothing when the latter is not known (None)."""
    if protect is None:
        print("== no build is deleted this time: the published comma.json is not known, and nothing it "
              "names may be deleted", flush=True)
        return []
    both = {"packs": cat["packs"] + protect}
    named, newest = named_builds(both), {}
    for e in cat["packs"]:
        if isinstance(e, dict) and isinstance(e.get("pack_version"), int):
            newest[e.get("id")] = max(newest.get(e.get("id"), 0), e["pack_version"])
    left = [t for t in tags if (m := PACK_TAG.fullmatch(t)) and m.group(1) in newest
            and int(m.group(2)) > newest[m.group(1)] and t not in named]
    return sorted(left + prune_list([t for t in tags if t not in left], keep, both))


def named_builds(cat: dict) -> set[str]:
    """The pack builds a catalog (catalog.json or comma.json) names: each entry's id-version and the
    release folder of every file it names (../<tag>/<file>)."""
    out = set()
    for p in cat.get("packs", []):
        if not isinstance(p, dict):
            continue
        if "id" in p and "pack_version" in p:
            out.add(f"{p['id']}-{p['pack_version']}")
        for q in [p.get("manifest")] + list(p.get("parts") or []):
            t = q.get("transfer", q) if isinstance(q, dict) else None
            path = t.get("path") if isinstance(t, dict) else None
            m = re.match(r"^\.\./([^/]+)/", path) if isinstance(path, str) else None
            if m:
                out.add(m.group(1))
    return out


def prune_list(tags: list[str], keep: int, cat: dict) -> list[str]:
    """Pack release tags beyond the newest `keep` of each pack id; never one the catalog names."""
    named = named_builds(cat)
    by_id: dict[str, list[tuple[int, str]]] = {}
    for t in tags:
        m = PACK_TAG.fullmatch(t)
        if m:
            by_id.setdefault(m.group(1), []).append((int(m.group(2)), t))
    out = []
    for lst in by_id.values():
        lst.sort(reverse=True)
        out += [t for _, t in lst[keep:] if t not in named]
    return sorted(out)


# ------------------------------------------------------------------ the dry publish: seed-local, compare-catalog
def cmd_seed_local(a) -> None:
    """A folder ready for a dry publish (publish --local): the published catalogs gather saved (--before)
    in DIR/catalog/, and an empty release folder for every build either of them names."""
    dest = emptied_out(a.folder, Path(a.before), what="seed-local", then="it is filled for a dry publish")
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"seed-local {a.folder}: give an empty or absent folder")
    (dest / "catalog").mkdir(parents=True, exist_ok=True)
    builds = set()
    for name in ("catalog.json", "comma.json"):
        src = Path(a.before).expanduser() / name
        if not src.is_file():
            continue
        cat = read_json_or_none(src)
        if not (isinstance(cat, dict) and isinstance(cat.get("packs"), list)):
            raise SystemExit(f"seed-local: {src.name} in {a.before} cannot be read as a catalog")
        shutil.copyfile(src, dest / "catalog" / name)
        builds |= {t for t in named_builds(cat) if PACK_TAG.fullmatch(t)}
    for t in sorted(builds):
        (dest / t).mkdir()
    print(f"== {a.folder}: catalog/ and {len(builds)} empty release folders", flush=True)


# The values that change every week, each replaced by a mark of its kind only when it has that kind: at the
# top the catalog's serial and time; inside an entry of "packs" its version, days, road build, sizes and hashes.
# Nothing else (the engines' pinned sizes and hashes included) is left out of the comparison.
WEEKLY_TOP = {"serial": (lambda v: is_int(v) and re.fullmatch(r"[0-9]{14}", str(v)), "<serial>"),
              "generated_utc": (lambda v: isinstance(v, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:"
                                                                              r"[0-9]{2}:[0-9]{2}Z", v), "<time>")}
WEEKLY_IN_PACKS = {"pack_version": (lambda v: is_int(v) and re.fullmatch(r"[0-9]{12}", str(v)), "<version>"),
                   "osm_snapshot": (lambda v: isinstance(v, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v), "<day>"),
                   "source_date": (lambda v: isinstance(v, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v), "<day>"),
                   "graph_build": (lambda v: isinstance(v, str) and bool(v.strip()), "<build>"),
                   "bytes": (lambda v: is_int(v) and v >= 0, "<bytes>"),
                   "sha256": (lambda v: isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v), "<sha256>")}
KEYED_LISTS = {"packs": "id", "parts": "name"}   # matched by this key, their order compared on its own


def shape(v, key: str | None = None):
    """A value inside "packs" with its weekly values replaced by the mark of their kind, and the version
    digits inside a path; everything else, bounds included, as it is."""
    if key in WEEKLY_IN_PACKS and WEEKLY_IN_PACKS[key][0](v):
        return WEEKLY_IN_PACKS[key][1]
    if isinstance(v, dict):
        return {k: shape(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [shape(x) for x in v]
    return re.sub(r"\b(us-[a-z]{2})-[0-9]{12}\b", r"\1-<version>", v) if isinstance(v, str) else v


def shape_catalog(cat):
    """A catalog reduced to its shape: its serial and time, and inside "packs" the weekly values, marked."""
    if not isinstance(cat, dict):
        return cat
    return {k: WEEKLY_TOP[k][1] if k in WEEKLY_TOP and WEEKLY_TOP[k][0](x) else shape(x) if k == "packs" else x
            for k, x in cat.items()}


def keyed(lst: list, key: str) -> dict | None:
    """A list of objects by their key (each once), or None when it is not such a list."""
    names = [x.get(key) if isinstance(x, dict) else None for x in lst]
    if all(isinstance(n, str) for n in names) and len(set(names)) == len(names):
        return dict(zip(names, lst))
    return None


def shape_differences(old, new, where: str = "") -> list[str]:
    def show(v):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(old, dict) and isinstance(new, dict):
        out = [f"{where}.{k}: only in OLD" for k in old if k not in new]
        out += [f"{where}.{k}: only in NEW" for k in new if k not in old]
        for k in old:
            if k in new:
                out += shape_differences(old[k], new[k], f"{where}.{k}")
        return out
    if isinstance(old, list) and isinstance(new, list):
        key = KEYED_LISTS.get(where.rsplit(".", 1)[-1].split("[")[0])
        a, b = (keyed(old, key), keyed(new, key)) if key else (None, None)
        if a is not None and b is not None:
            out = [f"{where}: {k} only in OLD" for k in a if k not in b]
            out += [f"{where}: {k} only in NEW" for k in b if k not in a]
            both_a, both_b = [k for k in a if k in b], [k for k in b if k in a]
            if both_a != both_b:
                out.append(f"{where}: another order ({', '.join(both_a)} in OLD, {', '.join(both_b)} in NEW)")
            for k in both_a:
                out += shape_differences(a[k], b[k], f"{where}[{k}]")
            return out
        out = [] if len(old) == len(new) else [f"{where or '.'}: {len(old)} in OLD, {len(new)} in NEW"]
        for i, (x, y) in enumerate(zip(old, new)):
            out += shape_differences(x, y, f"{where}[{i}]")
        return out
    same = type(old) is type(new) and old == new        # 0 is not false, nor 1.0 one
    return [] if same else [f"{where or '.'}: {show(old)} in OLD, {show(new)} in NEW"]


def cmd_compare_catalog(a) -> None:
    """Exit 0 with one line on standard output when OLD and NEW (two catalog.json or two comma.json) have
    the same shape; otherwise each difference on a line of its own there and exit 1. A file that cannot be
    read: its line on standard error and exit 2."""
    cats = []
    try:
        for p in (a.old, a.new):
            cats.append(json.loads(Path(p).read_text(encoding="utf-8")))
        diffs = shape_differences(shape_catalog(cats[0]), shape_catalog(cats[1]))
    except (OSError, ValueError, RecursionError) as e:
        what = f"{a.old if len(cats) == 0 else a.new} cannot be read" if len(cats) < 2 else "the files are nested too deep"
        print(f"compare-catalog: {what} ({type(e).__name__})", file=sys.stderr)
        raise SystemExit(2) from None
    old_serial, new_serial = (c.get("serial") if isinstance(c, dict) else None for c in cats)
    if is_int(old_serial) and is_int(new_serial) and new_serial < old_serial:
        diffs.append(f".serial: {new_serial} in NEW is below {old_serial} in OLD")
    if not diffs:
        print(f"same shape: {Path(a.old).name} and {Path(a.new).name} differ at most in their weekly values (serial, "
              f"time, versions, days, road builds, sizes, hashes)")
        return
    print("\n".join(diffs))
    raise SystemExit(1)


def cmd_comma_status(_a) -> None:
    """Exit 1 with a plain message when the last run's comma side did not pass (a step of a state's job, so a
    failed comma side fails that job also when nothing is published)."""
    c = load_run().get("comma") or {}
    if c.get("ok") is True:
        print("the comma side of the last run passed")
        return
    f = c.get("failed") or {}
    raise SystemExit(f"THE COMMA SIDE FAILED ({f.get('stage', 'not run')}): {f.get('why', 'the run did not reach it')}. "
                     f"The phone's packs are not held back by it; the state's entry of the published comma.json "
                     f"stays as it was.")


def cmd_cleanup_drafts(_a) -> None:
    """Deletes the draft pack releases (left by a publish that failed) that neither the published catalog.json
    nor comma.json names; deletes nothing when they cannot be read (read_published)."""
    main_branch_only("cleanup-drafts")
    reset_waits()
    rel = GitHubReleases()
    try:
        rels, _, cats = read_published(rel)
    except SystemExit as e:
        raise SystemExit(f"cleanup-drafts deletes nothing: {e.code}") from None
    named = set().union(*(named_builds(c) for c in cats.values()))
    for tag, draft in rels.items():
        if draft and PACK_TAG.fullmatch(tag) and tag not in named:
            rel.delete(tag)
            print(f"deleted the draft {tag}")


def main() -> None:
    if sys.platform != "linux":
        raise SystemExit("the weekly build runs on Linux (Ubuntu 24.04)")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--mapd-from", metavar="DIR", help="Mapd's program and mapd.json built by the inputs job")
    r = sub.add_parser("run")
    p = sub.add_parser("publish")
    i = sub.add_parser("inputs")
    t = sub.add_parser("routing")
    for x in (r, p, i, t):
        g = x.add_mutually_exclusive_group(required=x is not t)   # routing: the release "inputs" when neither
        g.add_argument("--store", help="a folder holding the kept inputs")
        g.add_argument("--store-release", help="a GitHub release holding the kept inputs (e.g. inputs)")
    r.add_argument("--previous-catalog", help="the published catalog.json to compare sizes with (a file). Without "
                   "it (or, with --store-release, the published one) every state counts as a first publish: every "
                   "check is required, none may be skipped")
    r.add_argument("--allow-smaller", action="store_true", help="pass the 'not much smaller' check")
    r.add_argument("--keep-work", action="store_true", help="keep the builders' work files (more disk)")
    r.add_argument("--extracts-from", metavar="DIR", help="the extracts the fetch job handed over (DIR/extract-<state>/)")
    r.add_argument("--routing-from", metavar="DIR", help="the routing packs the routing job cut (DIR/<state>/)")
    r.add_argument("--created-utc", metavar="T", help="the packs' creation time, YYYY-MM-DDThh:mm:ssZ")
    r.add_argument("--shared-inputs", metavar="DIR", help="the shared inputs the inputs job refreshed")
    ga = sub.add_parser("gather")
    for x in (ga, p):
        g = x.add_mutually_exclusive_group(required=True)
        g.add_argument("--github", action="store_true", help="this repository's releases")
        g.add_argument("--local", metavar="DIR", help="a folder laid out like GitHub Releases")
    ga.add_argument("--results", metavar="DIR", required=True, help="DIR/result-<state>/result.json of the state jobs")
    ga.add_argument("--packs", metavar="DIR", required=True, help="DIR/pack-<state>/ (a state job's data/out/site each), "
                    "or one site holding every state's release folder (a local run's data/out/site)")
    ga.add_argument("--planned", metavar="JSON", required=True, help='the states planned this week, e.g. \'["pa","oh"]\'')
    ga.add_argument("--routing-report", metavar="FILE", help="the routing job's routing-report.json")
    ga.add_argument("--missing", metavar="FILE", help="{state: why} of the states that were not fetched")
    p.add_argument("--inputs", metavar="DIR", help="DIR/inputs-<state>/ (a state job's data/out/inputs-out each); "
                   "without it, the published states' inputs of this machine's data/")
    p.add_argument("--shared-inputs", metavar="DIR", help="the inputs job's folder; without it, this machine's")
    sl = sub.add_parser("seed-local")
    sl.add_argument("folder", metavar="DIR", help="an empty or absent folder inside data/")
    sl.add_argument("--before", metavar="DIR", required=True, help="the published catalogs gather saved (data/out/before)")
    cm = sub.add_parser("compare-catalog")
    cm.add_argument("old", metavar="OLD")
    cm.add_argument("new", metavar="NEW")
    i.add_argument("--out", required=True, help="the folder for shared-inputs.json and the refreshed inputs (inside data/; emptied first)")
    t.add_argument("--extracts-from", metavar="DIR", required=True, help="DIR/extract-<state>/ of every state")
    t.add_argument("--states", required=True, help="the states of the graph, comma-separated (their order sets the shards)")
    t.add_argument("--out", required=True, help="the folder for the cut packs, OUT/<shard>/<state>/ (inside data/; emptied first)")
    sub.add_parser("cleanup-drafts")
    sub.add_parser("comma-status")
    a = ap.parse_args()
    {"setup": cmd_setup, "run": cmd_run, "gather": cmd_gather, "publish": cmd_publish, "routing": cmd_routing,
     "inputs": cmd_inputs, "seed-local": cmd_seed_local, "compare-catalog": cmd_compare_catalog,
     "cleanup-drafts": cmd_cleanup_drafts, "comma-status": cmd_comma_status}[a.cmd](a)


if __name__ == "__main__":
    main()
