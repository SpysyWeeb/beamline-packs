"""The test routes of the weekly check: a fixed set of trips planned on one pack's own routing part.

    .venv/routing/bin/python build/check_routes.py <pack folder> <state> [--out FILE] [--write-reference]
    .venv/routing/bin/python build/check_routes.py <pack folder> <state> --generated-from SEARCH_DB [--out FILE]

The pack's routing part is installed the way the app installs it (packbuilder/routing/packs.py: every
tile checked against the routing index's SHA-256 and the engine's Valhalla version) into a temporary
device folder; then every trip of build/route_checks.json for that state is planned with the plain
Fastest request of packbuilder/routing/route_lib.py. A trip passes when Valhalla finds a route, both
ends lie within max_end_gap_m of a road and the length is within the tolerance of the reference
(build/config.json "route_check"). --write-reference stores this pack's lengths as the references.

--generated-from adds five trips any state has, beside its own trips: from the most important place of
the search part SEARCH_DB to each of the next five (kind 1 = place, but no county and no ZIP area, by
importance, then by id). A state whose towns are not all joined by road names the six places instead,
in build/route_checks.json "generated_places" (the start first): each is the most important of those
places with exactly that name, and a name the search part does not have fails the check, its trips
with a line naming it. One trip passes when Valhalla finds a route, both ends lie within max_end_gap_m
of a road, the route with its two end gaps is at least the straight line between the two places (the
route runs between the ends snapped to roads) and the route is at most 3 times that line; the state
passes with at least 4 of the 5, and fails when the search part has fewer than six such places. The
report (--out) lists them under "generated"; the summary's "generated" names the trips that failed
and why ("failed").
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "packbuilder" / "routing"))
import packs as P  # noqa: E402
import route_lib as R  # noqa: E402

CONFIG = json.loads((REPO / "build" / "config.json").read_text(encoding="utf-8"))["route_check"]
GENERATED_TRIPS, GENERATED_NEED = 5, 4          # at least 4 of the 5 generated trips must pass
GENERATED_MAX_RATIO = 3.0                        # route length over the straight line, at most
# entry.type of places left out of the generated trips: a county's or a ZIP area's point can lie far from a road
GENERATED_SKIP_TYPES = ("county", "zip")


def generated_places(db: Path) -> list[tuple[str, float, float]]:
    """(name, lat, lon) of the search part's most important places that are not a county or a ZIP area, at
    most six, ties settled by id: the first is the start of every generated trip, the others its ends."""
    con = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT name, lat, lon FROM entry WHERE kind = 1 AND IFNULL(type, '') NOT IN (?, ?) "
                           "ORDER BY importance DESC, id LIMIT ?", (*GENERATED_SKIP_TYPES, GENERATED_TRIPS + 1)).fetchall()
    finally:
        con.close()
    return [(str(n), float(lat), float(lon)) for n, lat, lon in rows]


def generated_names(spec: dict, state: str) -> list[str] | None:
    """The six places a state names for its generated trips (route_checks.json "generated_places", the start
    first), or None when it names none. SystemExit when its entry is not six names."""
    names = spec.get("generated_places", {}).get(state)
    if names is None:
        return None
    if not (isinstance(names, list) and len(names) == GENERATED_TRIPS + 1
            and all(isinstance(n, str) and n for n in names)):
        raise SystemExit(f'route checks: "generated_places" of {state} must be a list of {GENERATED_TRIPS + 1} names')
    return names


def named_places(db: Path, names: list[str]) -> list[tuple[str, float | None, float | None]]:
    """(name, lat, lon) of each name, in the order given: the search part's most important place of exactly
    that name among those generated_places takes (no county, no ZIP area), ties settled by id; (name, None,
    None) for a name it does not have."""
    con = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = [con.execute("SELECT lat, lon FROM entry WHERE kind = 1 AND IFNULL(type, '') NOT IN (?, ?) AND name = ? "
                            "ORDER BY importance DESC, id LIMIT 1", (*GENERATED_SKIP_TYPES, n)).fetchone() for n in names]
    finally:
        con.close()
    return [(n, float(r[0]), float(r[1])) if r else (n, None, None) for n, r in zip(names, rows)]


def straight_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, h)))


def generated_trip_ok(routed: bool, length_km: float | None, line_km: float, end_gap_m: list | None,
                      max_end_gap_m: float) -> tuple[bool, str]:
    """(passed, why not) of one generated trip from its numbers: routed by Valhalla, both end gaps reported
    and within max_end_gap_m of a road, length + both gaps at least the straight line line_km, length at most
    GENERATED_MAX_RATIO times it."""
    if not routed:
        return False, "no route"
    if line_km <= 0:
        return False, "both places at the same point"
    if not (isinstance(end_gap_m, (list, tuple)) and len(end_gap_m) == 2
            and all(isinstance(g, (int, float)) and not isinstance(g, bool) and math.isfinite(g) for g in end_gap_m)):
        return False, f"no end gaps reported ({end_gap_m!r})"
    if max(end_gap_m) > max_end_gap_m:
        return False, f"an end {max(end_gap_m)} m from a road (at most {max_end_gap_m:g} m)"
    length_m, line_m = length_km * 1000, line_km * 1000
    if length_m + end_gap_m[0] + end_gap_m[1] < line_m:
        return False, (f"{length_m:.0f} m and end gaps of {end_gap_m[0]} and {end_gap_m[1]} m are shorter than "
                       f"the straight line, {line_m:.0f} m")
    if length_m > GENERATED_MAX_RATIO * line_m:
        return False, f"{length_m / line_m:.2f} times the straight line (at most {GENERATED_MAX_RATIO:g})"
    return True, ""


def generated_verdict(passed: list[bool], missing: list[str] = ()) -> tuple[bool, str]:
    """(the state passes, why not) from the results of its generated trips: at least GENERATED_NEED of
    GENERATED_TRIPS; fewer trips (a search part with fewer than six places) fail, and so does a state that
    names its places when the search part does not have one of them (missing)."""
    if missing:
        return False, f"not in the search part: {', '.join(missing)}"
    if len(passed) < GENERATED_TRIPS:
        return False, (f"only {len(passed)} generated trips: the search part has fewer than {GENERATED_TRIPS + 1} places"
                       " (counties and ZIP areas left out)")
    n = sum(bool(p) for p in passed)
    if n < GENERATED_NEED:
        return False, f"{n} of {len(passed)} generated trips passed, at least {GENERATED_NEED} must"
    return True, ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pack", type=Path)
    ap.add_argument("state")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--checks", type=Path, default=REPO / CONFIG["file"])
    ap.add_argument("--write-reference", action="store_true")
    ap.add_argument("--generated-from", type=Path, metavar="SEARCH_DB",
                    help="also plan five trips between the most important places of this search part "
                         "(or the places route_checks.json names for the state)")
    a = ap.parse_args()
    spec = json.loads(a.checks.read_text(encoding="utf-8"))
    trips = spec["states"].get(a.state, [])
    names = generated_names(spec, a.state)
    places = []
    if a.generated_from:
        try:
            places = named_places(a.generated_from, names) if names else generated_places(a.generated_from)
        except sqlite3.Error as e:
            sys.exit(f"{a.generated_from}: its places cannot be read ({e})")
    missing = [n for n, lat, _ in places if lat is None]
    index = json.loads((a.pack / "routing.json").read_text(encoding="utf-8"))
    work = Path(tempfile.mkdtemp(prefix="routes-", dir=REPO / "data"))
    results, generated, ok = [], [], True
    try:
        pdir = work / "pack"
        pdir.mkdir()
        shutil.copyfile(a.pack / "routing.json", pdir / "manifest.json")
        try:
            os.link(a.pack / "routing.tar", pdir / index["tar"])
        except OSError:
            shutil.copyfile(a.pack / "routing.tar", pdir / index["tar"])
        inst = P.install(a.state, device=work / "device", layout="tar", pack_dir=pdir)
        actor = R.actor(P.engine_config(work / "device"))
        for t in trips:
            s = R.summarize(R.route(actor, R.request([R.loc(t["from"]), R.loc(t["to"])])))
            r = {"id": t["id"], "what": t["what"], "ok": False}
            if s["ok"]:
                km, gaps = s["length_km"], s["endpoint_gap_m"] or [0, 0]
                r.update(length_km=km, time_s=s["time_s"], end_gap_m=gaps)
                ref = t.get("ref_km")
                within = ref is None or abs(km - ref) <= CONFIG["tolerance"] * ref
                r["ok"] = within and max(gaps) <= CONFIG["max_end_gap_m"]
                if ref is not None:
                    r["ref_km"] = ref
            else:
                r["error"] = str(s["error"])[:200]
            ok &= r["ok"] or a.write_reference
            results.append(r)
            print(f"{'ok  ' if r['ok'] else 'FAIL'} {t['id']:6} {r.get('length_km', '-'):>8} km "
                  f"(ref {t.get('ref_km', '-')}) {t['what']}", flush=True)
        for i, (name, lat, lon) in enumerate(places[1:], 1):
            start = places[0]
            r = {"id": f"g{i}", "from": start[0], "to": name}
            absent = [n for n in (start[0], name) if n in missing]
            if absent:   # a named place the search part does not have: no trip to plan
                r.update(ok=False, why=f"not in the search part: {', '.join(absent)}")
                generated.append(r)
                print(f"FAIL {r['id']:6} {'-':>8} km {start[0]} -> {name}: {r['why']}", flush=True)
                continue
            line = straight_km(start[1:], (lat, lon))
            s = R.summarize(R.route(actor, R.request([R.loc({"lat": start[1], "lon": start[2]}),
                                                      R.loc({"lat": lat, "lon": lon})])))
            r["straight_km"] = round(line, 3)
            if s["ok"]:
                r.update(length_km=s["length_km"], time_s=s["time_s"], end_gap_m=s["endpoint_gap_m"])
                if line > 0:
                    r["ratio"] = round(s["length_km"] / line, 3)
            else:
                r["error"] = str(s["error"])[:200]
            r["ok"], why = generated_trip_ok(s["ok"], s.get("length_km"), line, s.get("endpoint_gap_m"),
                                             CONFIG["max_end_gap_m"])
            if why:
                r["why"] = why
            generated.append(r)
            print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['id']:6} {r.get('length_km', '-'):>8} km "
                  f"(straight {line:.1f} km) {start[0]} -> {name}{': ' + why if why else ''}", flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not trips:
        ok = True
    gen = None
    if a.generated_from:
        gen_ok, why = generated_verdict([r["ok"] for r in generated], missing)
        gen = {"ok": gen_ok, "trips": len(generated), "passed": sum(r["ok"] for r in generated),
               "need": GENERATED_NEED, **({"why": why} if why else {}),
               "failed": [f"{r['from']} -> {r['to']}: {r['why']}" for r in generated if not r["ok"]]}
        ok = ok and gen_ok
    summary = {"ok": bool(ok), "trips": len(trips), "passed": sum(r["ok"] for r in results),
               "graph_build": index.get("graph_build"), "tiles": inst.get("tiles_in_packs") if trips else None}
    if gen is not None:
        summary["generated"] = gen
    if a.write_reference:
        for t, r in zip(trips, results):
            if "length_km" in r:
                t["ref_km"] = r["length_km"]
        a.checks.write_text(json.dumps(spec, indent=1) + "\n", encoding="utf-8")
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        report = {"summary": summary, "trips": results, **({"generated": generated} if gen is not None else {})}
        a.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(summary))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
