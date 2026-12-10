"""Step 1: download inputs (Census tables and shapes, TIGER ADDRFEAT, optionally the NAD).

    python packbuilder/addresses/step_download.py [--force] [--skip-nad] [--only nad]

Files land in data/addresses/download/. Each file's size and SHA-256 are written
to packbuilder/addresses/sources.lock.json; when a lock entry exists, a
re-download that does not match it fails loudly (upstream changed the file).
A download is kept only when it has the length the server announced and, if its name ends in .zip,
is a readable zip (every member's CRC); otherwise it is asked for again past the server's cache (with a
query string the cache has not stored). A .zip left in the download folder by an earlier run that fails
that test is deleted and fetched again.
The NAD text file (8.5 GB) is fetched with up to 4 parallel HTTP range
requests into part files, so an interrupted download resumes.

What this run fetched from the Census server (files and bytes really downloaded, the seconds from
the first request to the last answer, retries = tries after the first, failed = files that failed
every try) is written to <data>/reports/downloads.json by every run of the step (--only too), also
when the step fails or is skipped as done (then all counts are 0); a failed write only prints a warning:
    {"format": "beamline-address-downloads/1",
     "census": {"files": N, "bytes": N, "seconds": X, "retries": N, "failed": N}}
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from common import (DL, HERE, MAX_THREADS, REPORTS, SOURCES, STATE_INFO, USER_AGENT, Step, dl_file, file_mb, rel,
                    sha256_file)

LOCK = HERE / "sources.lock.json"
UA = USER_AGENT
DOWNLOADS = REPORTS / "downloads.json"
# The pauses (s) between the tries of a small download, one fewer than the tries: a quick retry for a passing
# fault, then minutes for a server that is alive but slow (the cache in front of it gives up after about 100 s).
WAITS = (5, 15, 30, 60, 60)


class CensusCounts:
    """This run's downloads from the Census server (several download threads add to it)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.files = self.bytes = self.retries = self.failed = 0
        self._first = self._last = None

    def add(self, url: str, start: float, tries: int, size: int | None) -> None:
        """One file: the time of its first try, the tries made and its size (None: every try failed)."""
        host = urllib.parse.urlsplit(url).hostname or ""
        if not (host == "census.gov" or host.endswith(".census.gov")):
            return
        with self._lock:
            self.retries += tries - 1
            if size is None:
                self.failed += 1
            else:
                self.files += 1
                self.bytes += size
            self._first = start if self._first is None else min(self._first, start)
            self._last = max(self._last or start, time.time())

    def write(self, path: Path) -> None:
        seconds = round(self._last - self._first, 1) if self._first is not None else 0
        census = {"files": self.files, "bytes": self.bytes, "seconds": seconds, "retries": self.retries,
                  "failed": self.failed}
        path.write_text(json.dumps({"format": "beamline-address-downloads/1", "census": census}, indent=1) + "\n",
                        encoding="utf-8")


def load_lock() -> dict:
    if LOCK.exists():
        return json.loads(LOCK.read_text(encoding="utf-8"))
    return {}


def save_lock(lock: dict) -> None:
    LOCK.write_text(json.dumps(dict(sorted(lock.items())), indent=2) + "\n", encoding="utf-8")


def http_size(url: str) -> int:
    req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        cr = r.headers.get("Content-Range")
        if cr and "/" in cr:
            return int(cr.split("/")[-1])
        return int(r.headers.get("Content-Length", "0"))


def zip_fault(path: Path) -> str | None:
    """Why a file named *.zip is not a readable zip (None: it is one, every member's CRC checked)."""
    if not zipfile.is_zipfile(path):
        with open(path, "rb") as f:
            head = "".join(chr(b) if 32 <= b < 127 else "." for b in f.read(60))
        return f'not a zip file, it starts with "{head}"'
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
    except Exception as e:  # a damaged zip fails in several ways (BadZipFile, zlib.error, EOFError)
        return f"damaged zip file ({e})"
    return None if bad is None else f"damaged zip file (member {bad!r} fails its CRC check)"


def fetch_simple(url: str, dest: Path, retries: int = len(WAITS) + 1, counts: CensusCounts | None = None) -> None:
    tmp = dest.with_name(dest.name + ".part")
    start = time.time()
    last = None
    past_cache = False
    for attempt in range(retries):
        # A cache in front of the server can keep an error page for one address and give it to everyone for
        # hours; after a wrong answer, the address with a query string the cache has not stored reaches the server.
        ask = f"{url}{'&' if '?' in url else '?'}retry={attempt}" if past_cache else url
        fault = None
        try:
            req = urllib.request.Request(ask, headers=UA)
            with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
                announced = r.headers.get("Content-Length")
            # http.client ends a body cut short without an error, and an error page can come with status 200
            got = tmp.stat().st_size
            if announced is not None and got != int(announced):
                fault = f"{got} bytes arrived but the server announced {announced}"
            elif dest.name.endswith(".zip"):
                fault = zip_fault(tmp)
            if fault:
                raise ValueError(fault)
            tmp.replace(dest)
        except Exception as e:  # network hiccups, a cut-off or wrong file: retry
            last = e
            tmp.unlink(missing_ok=True)
            past_cache = past_cache or bool(fault)
            note = "; asking again past the server's cache" if fault and attempt + 1 < retries else ""
            print(f"  retry {attempt + 1} for {dest.name}: {e}{note}", flush=True)
            if attempt + 1 < retries:
                time.sleep(WAITS[min(attempt, len(WAITS) - 1)])
            continue
        if counts is not None:
            counts.add(url, start, attempt + 1, dest.stat().st_size)
        return
    if counts is not None:
        counts.add(url, start, retries, None)
    raise RuntimeError(f"failed to download {url}: {last}")


def fetch_ranged(url: str, dest: Path, parallel: int, chunk_mb: int = 256) -> None:
    """Resumable parallel range download into dest.parts/NNNNN files, then concatenate."""
    total = http_size(url)
    parts_dir = dest.with_name(dest.name + ".parts")
    parts_dir.mkdir(exist_ok=True)
    chunk = chunk_mb << 20
    ranges = [(i, s, min(s + chunk, total) - 1) for i, s in enumerate(range(0, total, chunk))]
    print(f"  {dest.name}: {total / 1e9:.2f} GB in {len(ranges)} chunks, {parallel} connections", flush=True)

    def get(rng):
        i, s, e = rng
        p = parts_dir / f"{i:05d}"
        want = e - s + 1
        if p.exists() and p.stat().st_size == want:
            return 0
        for attempt in range(8):
            try:
                have = p.stat().st_size if p.exists() else 0
                if have > want:
                    p.unlink()
                    have = 0
                req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={s + have}-{e}"})
                with urllib.request.urlopen(req, timeout=300) as r, open(p, "ab") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                if p.stat().st_size == want:
                    return want - have
            except Exception as ex:
                print(f"  chunk {i} retry {attempt + 1}: {ex}", flush=True)
                time.sleep(10 * (attempt + 1))
        raise RuntimeError(f"chunk {i} failed")

    t0 = time.time()
    done = 0
    with cf.ThreadPoolExecutor(max_workers=min(parallel, MAX_THREADS)) as ex:
        for n, got in enumerate(ex.map(get, ranges), 1):
            done += got
            if n % 4 == 0 or n == len(ranges):
                el = time.time() - t0
                print(f"  {n}/{len(ranges)} chunks, {done / 1e6:.0f} MB new in {el:.0f} s"
                      f" ({done / 1e6 / max(el, 1):.2f} MB/s)", flush=True)
    tmp = dest.with_name(dest.name + ".part")
    with open(tmp, "wb") as out:
        for i, _, _ in ranges:
            with open(parts_dir / f"{i:05d}", "rb") as f:
                shutil.copyfileobj(f, out, 1 << 22)
    if tmp.stat().st_size != total:
        raise RuntimeError(f"size mismatch {tmp.stat().st_size} != {total}")
    tmp.replace(dest)
    shutil.rmtree(parts_dir)


def jobs(skip_nad: bool, only: str | None, info: dict = STATE_INFO):
    """(lock key, URL, destination, parallel requests) of every file of the state (common.state_info)."""
    out = []
    for key, f in info["files"].items():
        if key == "nad_txt" and skip_nad:
            continue
        name = "nad_r24_TXT.zip" if key == "nad_txt" else f["url"].split("/")[-1]
        out.append((key, f["url"], dl_file(name), f.get("parallel", 1)))
    for c in info["county_fips3"]:
        county5 = info["fips"] + c
        url = SOURCES["tiger_addrfeat_url"].format(county5=county5)
        out.append((f"addrfeat_{county5}", url, dl_file("addrfeat/" + url.split("/")[-1]), 1))
    if only:
        out = [j for j in out if j[0].startswith(only)]
    return out


def missing(dest: Path) -> bool:
    """Whether a small file must be fetched: it is not on disk, or it is a .zip in this run's download
    folder that is not a readable zip (cut short or an error page, from an earlier run), which is then
    deleted. A file of BEAMLINE_ADDR_INPUTS is only read: kept as it is."""
    if not dest.exists():
        return True
    fault = zip_fault(dest) if dest.name.endswith(".zip") and dest.is_relative_to(DL) else None
    if fault:
        print(f"  {dest.name}: {fault}; deleted, fetching it again", flush=True)
        dest.unlink()
    return bool(fault)


def download(st: Step, counts: CensusCounts) -> None:
    """The step: every file of the state not yet on disk, then the lock entries and the metrics."""
    with st:
        lock = load_lock()
        (DL / "addrfeat").mkdir(parents=True, exist_ok=True)
        todo = jobs(st.args.skip_nad, st.args.only)
        t0 = time.time()
        small = [j for j in todo if j[3] == 1 and missing(j[2])]

        def run_small(j):
            key, url, dest, _ = j
            fetch_simple(url, dest, counts=counts)
            return key

        with cf.ThreadPoolExecutor(max_workers=MAX_THREADS) as ex:
            for key in ex.map(run_small, small):
                pass
        for key, url, dest, par in todo:
            if par > 1 and not dest.exists():
                fetch_ranged(url, dest, par)
        dl_s = time.time() - t0

        sizes = {}
        lock = load_lock()  # re-read: another download run may have updated it meanwhile
        for key, url, dest, _ in todo:
            entry = {"url": url, "file": rel(dest), "bytes": dest.stat().st_size}
            if key in lock and lock[key].get("sha256") and lock[key]["bytes"] == entry["bytes"] \
                    and not st.args.force:
                entry["sha256"] = lock[key]["sha256"]
            else:
                entry["sha256"] = sha256_file(dest)
            if key in lock and lock[key]["sha256"] != entry["sha256"]:
                raise SystemExit(f"{key}: SHA-256 differs from sources.lock.json; upstream changed. "
                                 f"Delete the lock entry to accept the new file.")
            lock[key] = entry
            sizes[key] = entry["bytes"]
        save_lock(lock)
        tiger = sum(v for k, v in sizes.items() if k.startswith("addrfeat_"))
        st.info.update({
            "download_wall_s": round(dl_s, 1),
            "files": len(sizes),
            "state": SOURCES["state"]["usps"],
            "tiger_addrfeat_mb": round(tiger / 1e6, 1),
            "tiger_addrfeat_files": sum(1 for k in sizes if k.startswith("addrfeat_")),
            "nad_txt_mb": round(sizes.get("nad_txt", 0) / 1e6, 1),
            "other_mb": {k: round(v / 1e6, 2) for k, v in sizes.items()
                         if not k.startswith("addrfeat_") and k != "nad_txt"},
        })


def main():
    st = Step("download", extra_args=[(("--skip-nad",), {"action": "store_true"}),
                                      (("--only",), {"default": None})])
    if st.args.only:  # separate bookkeeping, e.g. --only nad
        st.name = f"download_{st.args.only}"
        st.metrics_path = st.metrics_path.with_name(st.name + ".json")
    counts = CensusCounts()
    try:
        download(st, counts)
    finally:
        try:  # the step's own result or error stands, whatever happens to this report
            counts.write(DOWNLOADS)
        except OSError as e:
            print(f"[download] warning: {rel(DOWNLOADS)} not written: {e}", flush=True)


if __name__ == "__main__":
    main()
