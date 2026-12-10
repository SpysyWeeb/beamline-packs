"""Shared paths, step bookkeeping and measurement helpers for the address track.

Every build step is a separate script so that its wall time and peak memory
can be measured on its own. A step writes data/addresses/metrics/<step>.json
when it finishes; re-running a finished step is skipped unless --force is given.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SOURCES = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
# The state table every builder reads (packbuilder/states/README.md): the 50 states and the District of
# Columbia, keyed by the postal code in lower case.
STATES_TABLE = REPO / "packbuilder" / "states" / "states.json"


def state_files(key: str, fips: str) -> dict:
    """The files a state downloads besides its ADDRFEAT files, in download order: lock key -> entry
    with its "url". The national county file, the state's county subdivisions (sources.json
    "tiger_cousub_url" with the state's FIPS code) and the files named for the state in "extra_files"."""
    files = {"county_cb": SOURCES["files"]["county_cb"],
             f"cousub_{key}": {"url": SOURCES["tiger_cousub_url"].format(fips=fips)}}
    for k in SOURCES["extra_files"].get(key, []):
        files[k] = SOURCES["files"][k]
    return files


def state_info(key: str) -> dict:
    """What the address builder needs of one state of the state table: name, usps, fips, osm (the
    Geofabrik name, the table's slug), county_fips3 (the table's counties), mid_lat and files."""
    states = json.loads(STATES_TABLE.read_text(encoding="utf-8"))["states"]
    if key not in states:
        raise SystemExit(f"BEAMLINE_ADDR_STATE={key}: not a key of packbuilder/states/states.json")
    s = states[key]
    return {"name": s["name"], "usps": s["usps"], "fips": s["fips"], "osm": s["slug"],
            "county_fips3": s["counties"], "mid_lat": s["mid_lat"], "files": state_files(key, s["fips"])}


# Which state and which folders (environment, so that run.py's step processes all see the same):
#   BEAMLINE_ADDR_STATE   a key of the state table (default "pa")
#   BEAMLINE_ADDR_DATA    the data folder this run writes (default data/addresses)
#   BEAMLINE_ADDR_INPUTS  a data folder only read: a download or work file that is not in the data
#                         folder is taken from there (a rebuild reading another run's inputs)
# Relative folders are relative to the repository root.
STATE_KEY = os.environ.get("BEAMLINE_ADDR_STATE", "pa")
STATE_INFO = state_info(STATE_KEY)
SOURCES["state"] = {k: STATE_INFO[k] for k in ("name", "usps", "fips")}
# Distances in degrees use a local equirectangular projection, x = lon * KX (geoassign.py, step_build.py,
# step_nad.py): KX is the cosine of the state's middle latitude (the table's mid_lat; 41 for Pennsylvania).
KX = math.cos(math.radians(STATE_INFO["mid_lat"]))
# BEAMLINE_SNAPSHOT (YYMMDD): the weekly build's extract date in the OSM file name
# (data/osm/<state>-<snapshot>.osm.pbf); without it 261114, the extract of the local builds.
SNAPSHOT = os.environ.get("BEAMLINE_SNAPSHOT") or "261114"
if not (len(SNAPSHOT) == 6 and SNAPSHOT.isdigit()):
    raise SystemExit(f"BEAMLINE_SNAPSHOT={SNAPSHOT!r}: expected YYMMDD")


def _folder(env: str, default: Path | None) -> Path | None:
    v = os.environ.get(env)
    if not v:
        return default
    p = Path(v)
    return p if p.is_absolute() else REPO / p


DATA = _folder("BEAMLINE_ADDR_DATA", REPO / "data" / "addresses")
INPUTS = _folder("BEAMLINE_ADDR_INPUTS", None)
DL = DATA / "download"
WORK = DATA / "work"
METRICS = DATA / "metrics"
REPORTS = DATA / "reports"
OSM_DIR = REPO / "data" / "osm"
OUT_DB = DATA / f"{STATE_KEY}-addresses.sqlite"


def work_file(name: str) -> Path:
    """A work file to read: in this run's work folder, else in BEAMLINE_ADDR_INPUTS's."""
    p = WORK / name
    if not p.exists() and INPUTS is not None and (INPUTS / "work" / name).exists():
        return INPUTS / "work" / name
    return p


def dl_file(name: str) -> Path:
    """A downloaded file to read: in this run's download folder, else in BEAMLINE_ADDR_INPUTS's."""
    p = DL / name
    if not p.exists() and INPUTS is not None and (INPUTS / "download" / name).exists():
        return INPUTS / "download" / name
    return p

# Web requests carry a generic User-Agent only (no project name, no address of this machine).
USER_AGENT = {"User-Agent": "Mozilla/5.0 (compatible; address-data-fetch/1.0)"}

# Cap for heavy jobs on the shared build machine.
MAX_THREADS = 4

for d in (DATA, DL, WORK, METRICS, REPORTS):
    d.mkdir(parents=True, exist_ok=True)

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def rel(p: Path) -> str:
    """Path relative to the repo root, with forward slashes (for reports)."""
    try:
        return Path(p).resolve().relative_to(REPO).as_posix()
    except ValueError:
        return Path(p).as_posix()


def peak_rss_mb() -> float:
    """Peak resident memory of this process in MB.

    Windows: psutil peak working set (PeakWorkingSetSize).
    Linux: ru_maxrss from getrusage (KB).
    """
    try:
        import psutil  # build-time only
        mi = psutil.Process().memory_info()
        if hasattr(mi, "peak_wset"):
            return mi.peak_wset / 1e6
    except ImportError:
        pass
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3
    except ImportError:
        return float("nan")


def sha256_file(p: Path, bufsize: int = 1 << 22) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(bufsize)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def md5_file(p: Path, bufsize: int = 1 << 22) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        while True:
            b = f.read(bufsize)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def osm_pbf(state: str = STATE_INFO["osm"]) -> Path:
    return OSM_DIR / f"{state}-{SNAPSHOT}.osm.pbf"


def wait_for_osm(state: str = STATE_INFO["osm"], poll_s: int = 60, max_wait_s: int = 4 * 3600) -> Path:
    """Shared OSM extract is downloaded by the orchestrator: wait until its MD5 matches."""
    pbf = osm_pbf(state)
    md5f = pbf.with_name(pbf.name + ".md5")
    t0 = time.time()
    while True:
        if pbf.exists() and md5f.exists():
            want = md5f.read_text().split()[0].strip().lower()
            got = md5_file(pbf)
            if got == want:
                return pbf
            print(f"[osm] {pbf.name}: md5 {got} != {want} (still downloading?)", flush=True)
        else:
            print(f"[osm] waiting for {pbf.name}", flush=True)
        if time.time() - t0 > max_wait_s:
            raise SystemExit(f"OSM extract {pbf} not ready after {max_wait_s}s")
        time.sleep(poll_s)


class Step:
    """Context manager: skip-if-done, timing and peak-memory metrics for a build step."""

    def __init__(self, name: str, argv=None, extra_args=None):
        ap = argparse.ArgumentParser(description=f"address track step: {name}")
        ap.add_argument("--force", action="store_true", help="re-run even if already done")
        for a in extra_args or []:
            ap.add_argument(*a[0], **a[1])
        self.args = ap.parse_args(argv)
        self.name = name
        self.metrics_path = METRICS / f"{name}.json"
        self.info: dict = {}

    @property
    def done(self) -> bool:
        return self.metrics_path.exists() and not self.args.force

    def __enter__(self):
        if self.done:
            print(f"[{self.name}] already done ({rel(self.metrics_path)}); use --force to re-run")
            raise SystemExit(0)
        self.t0 = time.time()
        self.c0 = time.process_time()
        print(f"[{self.name}] start", flush=True)
        return self

    def __exit__(self, et, ev, tb):
        if et is not None:
            return False
        rec = {
            "step": self.name,
            "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "wall_s": round(time.time() - self.t0, 1),
            "cpu_s": round(time.process_time() - self.c0, 1),
            "peak_rss_mb": round(peak_rss_mb(), 1),
            "peak_rss_how": "psutil peak_wset (Windows peak working set) of the step process",
            "note": "other heavy builds were running on the same machine at the same time",
        }
        rec.update(self.info)
        self.metrics_path.write_text(json.dumps(rec, indent=2), encoding="utf-8")
        print(f"[{self.name}] done in {rec['wall_s']} s, peak {rec['peak_rss_mb']} MB", flush=True)
        return False


def file_mb(p: Path) -> float:
    return round(Path(p).stat().st_size / 1e6, 2)
