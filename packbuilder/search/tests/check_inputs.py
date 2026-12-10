"""Input robustness checks for the query engine (standard library only).

    python packbuilder/search/tests/check_inputs.py [--db data/search/pa-search.sqlite]
    python packbuilder/search/tests/check_inputs.py --db DB --derive

Checks, each printed as PASS/FAIL (exit code 1 if any fails):
  * bad positions (inf, nan, out of range, text) never raise and are ignored
    (position_ignored = true);
  * a position far outside the pack (London, 0/0) is flagged out_of_coverage, and a
    pure category query there returns nothing but brand matches (a chain named like the
    category, as 'walmart' there), never junk name matches;
  * a position just outside the pack (--near; Cleveland for PA) still finds the pack's gas
    stations, flagged; one inside it (--inside; Erie for PA) is not flagged. Found means that
    fuel found by its category makes up most of the first five results, a gas station among
    them (stations): a place named like the word ('Gas City') may come first, as every station
    is far away there; a line that fails lists the first five results;
  * --derive takes both from the pack instead: inside = its most important place (the place
    packbuilder/comma/search_code.py asks for), near = the four mid-points of the sides of its
    meta bbox moved NEAR_KM outward (near_candidates); every candidate must be flagged, and at
    least one must find the pack's gas stations;
  * the database opens from a path containing '#', '%' and spaces (hard link in a
    temporary folder next to the database);
  * hostile query strings (FTS5 syntax, quotes, SQL, NUL, very long input) never raise.
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SEARCH = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(SEARCH, "..", ".."))
sys.path.insert(0, SEARCH)
import query  # noqa: E402

FAILS = []
NEAR_KM = 75.0                                   # --derive: how far outside the meta bbox the candidates lie
KM_PER_DEGREE = 6371.0088 * math.pi / 180        # one degree of latitude, on the radius of query.haversine_km


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILS.append(name)


def near_candidates(west: float, south: float, east: float, north: float, km: float = NEAR_KM) -> list[tuple]:
    """The mid-points of the four sides of the box moved km outward, as (side, lat, lon): west and east at
    the box's middle latitude (the longitude step widened by 1 / cos of that latitude), south and north at
    its middle longitude. Longitudes are brought back into -180..180."""
    lat_step = km / KM_PER_DEGREE
    mid_lat, mid_lon = (south + north) / 2, (west + east) / 2
    lon_step = lat_step / math.cos(math.radians(mid_lat))

    def wrap(lon: float) -> float:
        return (lon + 180.0) % 360.0 - 180.0

    return [("west", mid_lat, wrap(west - lon_step)), ("east", mid_lat, wrap(east + lon_step)),
            ("south", south - lat_step, mid_lon), ("north", north + lat_step, mid_lon)]


def derived_points(db: str) -> tuple[tuple | None, list[tuple]]:
    """(the pack's most important place as (name, lat, lon), or None; the near_candidates of its meta
    bbox, or [] without a usable bbox), read from the search file itself."""
    con = sqlite3.connect(query.ro_uri(db), uri=True)
    try:
        top = con.execute("SELECT name, lat, lon FROM entry WHERE kind = 1 ORDER BY importance DESC LIMIT 1").fetchone()
        row = con.execute("SELECT value FROM meta WHERE key = 'bbox'").fetchone()
    finally:
        con.close()
    box = query.parse_bbox(row[0] if row else None)          # minlat, maxlat, minlon, maxlon
    return (tuple(top) if top else None), (near_candidates(box[2], box[0], box[3], box[1]) if box else [])


def stations(r: dict) -> bool:
    """The pack's fuel found by its category makes up most of the first five results, a gas station among
    them (a truck stop sells fuel too). The rest may be name matches: a place of the pack whose name starts
    with the typed word ('Gas City' for 'gas') can come first when every station is far away."""
    top = r["results"][:5]
    fuel = [x for x in top if x.get("how") == "category"]
    return 2 * len(fuel) > len(top) and any(x["category"] == "Gas station" for x in fuel)


def first_station(r: dict) -> str:
    """The first result found by its category as 'title km', for a line that passes."""
    x = next((x for x in r["results"] if x.get("how") == "category"), None)
    return f"{x['title']} {x['distance_km']} km" if x else "none"


def first_five(r: dict) -> str:
    """The first five results as 'title (how, category, km)', for a line that fails."""
    return ", ".join(f"{x['title']} ({x.get('how')}, {x['category']}, {x['distance_km']} km)"
                     for x in r["results"][:5]) or "no results"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(REPO, "data", "search", "pa-search.sqlite"))
    # docs/next-round.md item 48: any state's pack; the weekly build passes state_info.<st>.search_points
    ap.add_argument("--inside", help="lat,lon inside the pack (default Erie, PA)")
    ap.add_argument("--near", help="lat,lon just outside it (default Cleveland, OH)")
    ap.add_argument("--derive", action="store_true",
                    help="take the inside point and four near candidates from the pack itself (instead of --inside, --near)")
    args = ap.parse_args()
    if args.derive and (args.inside is not None or args.near is not None):
        ap.error("--derive takes both points from the pack: leave out --inside and --near")
    if args.inside is None:
        args.inside = "42.1292,-80.0851"
    if args.near is None:
        args.near = "41.4993,-81.6944"
    if args.derive:
        top, near_all = derived_points(args.db)
        if top is None or not near_all:
            check("--derive: the pack's most important place and its meta bbox", False,
                  "; ".join(w for w, bad in (("no place", top is None), ("no usable meta bbox", not near_all)) if bad))
            print(f"\n{len(FAILS)} failed")
            sys.exit(1)
        inside, args.inside = (top[1], top[2]), f"{top[1]:.4f},{top[2]:.4f} {top[0]}"
    else:
        inside = tuple(float(v) for v in args.inside.split(","))
        near_all = [("near", *(float(v) for v in args.near.split(",")))]
    eng = query.SearchEngine(args.db)

    for lat, lon in [(float("inf"), 0.0), (float("nan"), 0.0), (0.0, float("-inf")), (95.0, 10.0), (40.0, 200.0),
                     ("abc", "def"), (None, -80.0), ([1], {2: 3})]:
        try:
            r = eng.search("gas", lat, lon)
            ok = r["position_ignored"] is True or (lat is None and r["position_ignored"] is False)
            ok = ok and all(x["distance_km"] is None for x in r["results"])
            check(f"bad position {lat!r},{lon!r}", ok, f"{len(r['results'])} results, no distances")
        except Exception as e:  # noqa: BLE001
            check(f"bad position {lat!r},{lon!r}", False, f"{type(e).__name__}: {e}")

    for q in ("gas", "rest stop", "hospital"):
        for name, (lat, lon) in (("London", (51.5074, -0.1278)), ("0,0", (0.0, 0.0))):
            r = eng.search(q, lat, lon)
            check(f"'{q}' at {name}: flagged, no junk",
                  r["out_of_coverage"] is True and all(x.get("how") == "brand" for x in r["results"]),
                  f"out_of_coverage={r['out_of_coverage']}, {len(r['results'])} results"
                  + "".join(f"; {x['title']} ({x.get('how')})" for x in r["results"][:3]))
    r = eng.search("walmart", 51.5074, -0.1278)
    check("'walmart' at London: brand still found, flagged", r["out_of_coverage"] is True and bool(r["results"])
          and r["results"][0]["title"].lower().startswith("walmart"), r["results"][0]["title"] if r["results"] else "")
    if args.derive:
        found, seen = [], []
        for side, lat, lon in near_all:
            r = eng.search("gas", lat, lon)
            check(f"'gas' {NEAR_KM:g} km outside the {side} side ({lat:.4f},{lon:.4f}): flagged",
                  r["out_of_coverage"] is True, f"out_of_coverage={r['out_of_coverage']}")
            if r["out_of_coverage"] is True and stations(r):
                found.append(f"{side}: {first_station(r)}")
            seen.append(f"{side}: {first_five(r)}")
        check(f"'gas' just outside, {len(near_all)} candidates: the pack's stations at one at least", bool(found),
              "; ".join(found or seen))
    else:
        r = eng.search("gas", *near_all[0][1:])
        ok = r["out_of_coverage"] is True and stations(r)
        check(f"'gas' just outside ({args.near}): the pack's stations, flagged", ok,
              first_station(r) if ok else f"out_of_coverage={r['out_of_coverage']}; {first_five(r)}")
    r = eng.search("gas", *inside)
    check(f"'gas' inside ({args.inside}): not flagged", r["out_of_coverage"] is False and bool(r["results"]))

    tmp = tempfile.mkdtemp(prefix="search uri #% test ", dir=os.path.dirname(os.path.abspath(args.db)))
    odd = os.path.join(tmp, "pack #1 100% copy.sqlite")
    try:
        try:
            os.link(args.db, odd)
        except OSError:
            shutil.copyfile(args.db, odd)
        e2 = query.SearchEngine(odd)
        r = e2.search("gas", *inside)
        check("database path with '#', '%' and spaces", bool(r["results"]), odd.replace(REPO, "<repo>"))
        e2.db.close()
    except Exception as e:  # noqa: BLE001
        check("database path with '#', '%' and spaces", False, f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    hostile = ['"', "'", '"walmart', "wal*", "*", "(", ")", "NEAR(a b)", "a AND OR b", "names: walmart",
               "x'; DROP TABLE entry; --", "\x00", "walmart\x00erie", "🙂 gas", "東京", "Москва", "a" * 500,
               "gas " * 300, "16801", "-", "&", "7-11", "%", "_", "\\", "^walmart", "{names}: pizza"]
    bad = []
    for q in hostile:
        try:
            eng.search(q, 40.44, -79.99)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{q[:20]!r}: {type(e).__name__}")
    check(f"{len(hostile)} hostile query strings", not bad, "; ".join(bad))
    print(f"\n{len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
