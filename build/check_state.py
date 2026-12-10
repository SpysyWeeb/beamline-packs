"""The state against the Census table: one assembled pack checked against its entry of the state table.

    python3 build/check_state.py --table PATH --state ST --pack DIR --search-db FILE --addresses-db FILE
                                 --routing-report FILE --out FILE

Standard library and sqlite3 only. The table is packbuilder/states/states.json (it comes from the Census, not
from OpenStreetMap). What is read:
  - the table: the entry of ST, its fips, counties, bbox and counties_unorganized (where an entry has it);
  - DIR/manifest.json: bounds, parts.map (min_zoom, max_zoom, schema_extensions), parts.routing.graph_build;
  - DIR/routing.json, the routing index: the level of every tile;
  - --search-db: meta bbox, the place rows of type county (their OpenStreetMap relation, place.osm), the most
    important place (entry, kind 1), which is then asked for by its name with the search part's own query
    code (packbuilder/search/query.py);
  - --addresses-db: localities.county_fips of the streets that have a house number (addresses or ranges);
  - --routing-report: its graph_build (when the option is left out, that one comparison is skipped).
Checks, each passed, failed or skipped, with its reason and numbers:
  search_counties      the search part knows at least as many counties (distinct relations) as the table lists,
                       less the table's counties_unorganized; by count: the search part has the counties'
                       names and relations from OpenStreetMap and no Census code
  search_top_place     the most important place is found by its own name: among the first 3 results one
                       whose title holds the name, within 2 km of the place (the comma probe's rule,
                       packbuilder/comma/search_code.py judge())
  addresses_counties   every county of the table has at least one house number (a point or a range)
  map_bounds           the manifest's bounds (four numbers) lie inside the table's bbox, no side more than
                       0.011 degrees in
  map_zooms            the map part's max_zoom, lanes_minzoom and top_zoom are Pennsylvania's (MAP_ZOOMS); its
                       min_zoom is a whole number from 0 to 8, the zoom from which the app draws a state's own
                       tiles (STATE_MIN_ZOOM)
  routing_levels       the routing index has tiles at the levels 0, 1 and 2
  routing_graph_build  parts.routing.graph_build equals the routing report's, both non-empty
  search_bbox          the search part's meta bbox is a box, no side more than 2 degrees beyond the table's
                       bbox and none more than 0.5 degree inside it
A file or table entry that cannot be read fails the checks that need it. Writes the report to --out (JSON);
exit 1 when any check failed.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOUNDS_TOLERANCE = 0.011        # the table's bbox is the Census outline's box rounded outward to 0.01 degree
SEARCH_BOX_MARGIN = 2.0         # degrees the search part's meta bbox may reach beyond the table's bbox
# degrees the meta bbox may lie inside the table's bbox: a search box much smaller than the state flags
# positions inside the state as out of coverage (a first guess, about the search's 50 km coverage margin)
SEARCH_BOX_INSIDE = 0.5
PLACE_WITHIN_KM, PLACE_TOP, PLACE_LIMIT = 2.0, 3, 8   # the comma probe: within 2 km, among the first 3 of 8
ROUTING_LEVELS = (0, 1, 2)
# Pennsylvania's map part as published (manifest parts.map): max_zoom 14 is packbuilder/map/build_config.json
# variants.z14, its recommended_variant, which the weekly build uses; lanes_minzoom 14 is build_config.json
# lanes.minzoom; top_zoom 14 is the z14 variant's clamp (what the stock schema keeps for z15 is put into max_zoom).
# packbuilder/pack/assemble.py copies them into the manifest. Every state's map part must have these.
MAP_ZOOMS = {"max_zoom": 14, "lanes_minzoom": 14, "top_zoom": 14}
# The manifest's min_zoom is read from the finished map file, where it is the lowest zoom at which the file has a
# tile. The map is built from zoom 0 (build_pack.py's --minzoom default), but a state smaller than about a pixel at
# a zoom has no tile at that zoom, so a small state's map may start above 0. The app draws a state's own tiles only
# from state_min_zoom on (the app's assets/rules/map-compose.json; below it the whole-US overview map is drawn), so
# a pack's map must start no higher than that: min_zoom is a whole number from 0 to STATE_MIN_ZOOM.
STATE_MIN_ZOOM = 8
SIDES = ("west", "south", "east", "north")


# ------------------------------------------------------------------ the comparisons (pure)
def county_count(pack_counties: int, table_counties: list[str], unorganized: list[str] = ()) -> tuple[bool, dict]:
    """pack_counties: the distinct counties of the search part; a table entry without counties is broken."""
    if not isinstance(table_counties, list) or not table_counties:
        return False, {"error": f"the table lists no county ({table_counties!r})", "pack": pack_counties}
    less = set(table_counties) & set(unorganized)
    need = len(set(table_counties)) - len(less)
    return pack_counties >= need, {"pack": pack_counties, "table": len(table_counties), "unorganized": len(less),
                                   "need": need}


def address_counties(fips: str, table_counties: list[str], have: set[str]) -> tuple[bool, dict]:
    """have: the five-digit county codes with a house number in the house-number file."""
    want = {fips + c for c in table_counties}
    missing, extra = sorted(want - have), sorted(have - want)
    return not missing, {"table": len(want), "with_house_numbers": len(want & have), "missing": missing,
                         "not_in_table": extra}


def four_numbers(v) -> bool:
    """Exactly four finite numbers (not text, not booleans)."""
    return isinstance(v, list) and len(v) == 4 and all(
        isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v)


def bounds_inside(bounds, bbox: list[float], tol: float = BOUNDS_TOLERANCE) -> tuple[bool, dict]:
    """bounds and bbox as [west, south, east, north]: every side of bounds inside bbox, at most tol in."""
    if not four_numbers(bounds):
        return False, {"error": "bounds is not four numbers", "bounds": bounds}
    inward = [round(d, 9) for d in (bounds[0] - bbox[0], bounds[1] - bbox[1], bbox[2] - bounds[2], bbox[3] - bounds[3])]
    ok = all(0 <= d <= tol for d in inward)        # rounded: float noise must not move a side across a limit
    return ok, {"bounds": bounds, "bbox": bbox, "inward": dict(zip(SIDES, (round(d, 6) for d in inward)))}


def map_zooms(got: dict) -> tuple[bool, dict]:
    """got: the map part's min_zoom, max_zoom, lanes_minzoom and top_zoom. min_zoom a whole number (not a
    boolean) from 0 to STATE_MIN_ZOOM, the others those of MAP_ZOOMS."""
    low = got.get("min_zoom")
    ok = (isinstance(low, int) and not isinstance(low, bool) and 0 <= low <= STATE_MIN_ZOOM
          and all(got.get(k) == v for k, v in MAP_ZOOMS.items()))
    return ok, {"pack": got, "expected": {"min_zoom": f"0 to {STATE_MIN_ZOOM}", **MAP_ZOOMS}}


def search_box(meta_bbox: list[float], bbox: list[float], margin: float = SEARCH_BOX_MARGIN,
               inside: float = SEARCH_BOX_INSIDE) -> tuple[bool, dict]:
    """meta_bbox and bbox as [west, south, east, north]: meta_bbox a box (west < east, south < north), no side
    more than margin beyond bbox and none more than inside within it."""
    beyond = [round(d, 9) for d in (bbox[0] - meta_bbox[0], bbox[1] - meta_bbox[1], meta_bbox[2] - bbox[2],
                                    meta_bbox[3] - bbox[3])]
    is_box = meta_bbox[0] < meta_bbox[2] and meta_bbox[1] < meta_bbox[3]
    ok = is_box and all(-inside <= d <= margin for d in beyond)
    return ok, {"meta_bbox": meta_bbox, "bbox": bbox, "is_box": is_box,
                "beyond": dict(zip(SIDES, (round(d, 6) for d in beyond)))}


def tile_levels(index: dict) -> tuple[bool, dict]:
    counts = Counter(int(t["level"]) for t in index.get("tiles") or [])
    missing = [lv for lv in ROUTING_LEVELS if not counts[lv]]
    return not missing, {"tiles_by_level": {str(k): v for k, v in sorted(counts.items())}, "missing_levels": missing}


def same_graph_build(manifest_build, report_build) -> tuple[bool, dict]:
    """Both a non-empty string, and the same."""
    given = all(isinstance(v, str) and v.strip() for v in (manifest_build, report_build))
    return given and manifest_build == report_build, {"pack": manifest_build, "routing_report": report_build}


def km(a, b) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, h)))


def found_by_name(place: tuple[str, float, float], results: list[dict]) -> tuple[bool, dict]:
    """place (name, lat, lon); results as the search code returns them (title, lat, lon)."""
    name, at = place[0], (place[1], place[2])
    for r in results[:PLACE_TOP]:
        try:
            title, where = str(r.get("title") or ""), (float(r["lat"]), float(r["lon"]))
        except (KeyError, TypeError, ValueError):
            continue
        if name.lower() in title.lower() and km(where, at) <= PLACE_WITHIN_KM:
            return True, {"place": name, "found": title, "km": round(km(where, at), 3)}
    return False, {"place": name, "first_results": [r.get("title") for r in results[:PLACE_TOP]]}


def meta_box(text) -> list[float] | None:
    """The search part's meta bbox ("minlat,maxlat,minlon,maxlon") as [west, south, east, north]."""
    try:
        v = [float(x) for x in str(text).split(",")]
    except ValueError:
        return None
    if len(v) != 4 or not all(math.isfinite(x) for x in v):
        return None
    return [v[2], v[0], v[3], v[1]]


# ------------------------------------------------------------------ reading the files
def rows(path: Path, sql: str) -> list[tuple]:
    """The rows of one query on a sqlite file opened read-only."""
    if not Path(path).is_file():
        raise FileNotFoundError(f"{path} is missing")
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def json_object(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def state_entry(table: Path, state: str) -> dict:
    entry = (json_object(table).get("states") or {}).get(str(state).lower())
    if not isinstance(entry, dict):
        raise LookupError(f"{table} has no state {state}")
    return entry


def search_engine(db: Path):
    """The search part's own query code: packbuilder/ lies beside build/ in the packs repository and one
    folder further up where this file is kept under packs-repo/."""
    for root in (HERE.parent, HERE.parent.parent):
        folder = root / "packbuilder" / "search"
        if (folder / "query.py").is_file():
            sys.path.insert(0, str(folder))
            import query
            return query.SearchEngine(str(db))
    raise FileNotFoundError("packbuilder/search/query.py not found")


def run_check(results: list, name: str, fn, cannot: list[str] = ()) -> None:
    """fn() returns (ok, numbers) or ("skipped", why). Any error fails the check with its text, and so does an
    input it needs that could not be read (cannot)."""
    if cannot:
        out = (False, {"error": "cannot be checked: " + "; ".join(cannot)})
    else:
        try:
            out = fn()
        except Exception as e:  # noqa: BLE001  (a check never ends the run: its error is its result)
            out = (False, {"error": f"{type(e).__name__}: {e}"})
    if out[0] == "skipped":
        r = {"name": name, "result": "skipped", "why": out[1]}
    else:
        r = {"name": name, "result": "passed" if out[0] else "failed", "numbers": out[1]}
    results.append(r)
    tag = {"passed": "PASS", "failed": "FAIL", "skipped": "SKIP"}[r["result"]]
    print(f"{tag} {name}  ({r.get('why') or json.dumps(r.get('numbers'), ensure_ascii=False)})", flush=True)


def load(fn):
    """(value, None), or (None, the error's text)."""
    try:
        return fn(), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--table", type=Path, required=True, help="the state table (packbuilder/states/states.json)")
    ap.add_argument("--state", required=True, help="postal code, as PA")
    ap.add_argument("--pack", type=Path, required=True, help="the assembled pack folder (manifest.json, routing.json)")
    ap.add_argument("--search-db", type=Path, required=True)
    ap.add_argument("--addresses-db", type=Path, required=True)
    ap.add_argument("--routing-report", type=Path, help="JSON with the graph_build of the routing build")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    entry, table_error = load(lambda: state_entry(a.table, a.state))
    manifest, manifest_error = load(lambda: json_object(a.pack / "manifest.json"))
    errors = {"table": table_error and f"the state table: {table_error}",
              "manifest": manifest_error and f"the manifest: {manifest_error}"}
    parts = (manifest or {}).get("parts") or {}
    index_path = a.pack / "routing.json"
    results = []

    def counties():
        n = rows(a.search_db, "SELECT COUNT(DISTINCT osm) FROM place WHERE place_type = 'county'")[0][0]
        return county_count(n, entry["counties"], entry.get("counties_unorganized", []))

    def top_place():
        row = rows(a.search_db, "SELECT name, lat, lon FROM entry WHERE kind = 1 ORDER BY importance DESC LIMIT 1")
        if not row:
            return False, {"error": "no place in the search part"}
        name, lat, lon = row[0]
        engine = search_engine(a.search_db)
        try:
            found = engine.search(name, None, None, limit=PLACE_LIMIT).get("results") or []
        finally:
            engine.db.close()
        return found_by_name((name, float(lat), float(lon)), found)

    def addresses():
        have = {r[0] for r in rows(a.addresses_db,
                                   "SELECT DISTINCT l.county_fips FROM localities l WHERE EXISTS (SELECT 1 FROM streets s "
                                   "WHERE s.locality_id = l.id AND (EXISTS (SELECT 1 FROM addresses x WHERE x.street_id = s.id) "
                                   "OR EXISTS (SELECT 1 FROM ranges g WHERE g.street_id = s.id)))")}
        return address_counties(entry["fips"], entry["counties"], have)

    def zooms():
        m = parts["map"]
        ext = m.get("schema_extensions") or {}
        return map_zooms({"min_zoom": m.get("min_zoom"), "max_zoom": m.get("max_zoom"),
                          "lanes_minzoom": ext.get("lanes_minzoom"), "top_zoom": ext.get("top_zoom")})

    def levels():
        if not index_path.is_file():
            return False, {"error": f"no routing.json in {a.pack}"}
        return tile_levels(json_object(index_path))

    def graph_build():
        if a.routing_report is None:
            return "skipped", "no --routing-report given"
        report = json_object(a.routing_report)
        return same_graph_build(parts["routing"].get("graph_build"), report.get("graph_build"))

    def search_bbox():
        row = rows(a.search_db, "SELECT value FROM meta WHERE key = 'bbox'")
        box = meta_box(row[0][0]) if row else None
        if box is None:
            return False, {"error": f"no usable meta bbox ({row[0][0] if row else 'none'})"}
        return search_box(box, entry["bbox"])

    for name, needs, fn in (
            ("search_counties", ("table",), counties), ("search_top_place", (), top_place),
            ("addresses_counties", ("table",), addresses),
            ("map_bounds", ("table", "manifest"), lambda: bounds_inside(manifest.get("bounds"), entry["bbox"])),
            ("map_zooms", ("manifest",), zooms), ("routing_levels", (), levels),
            ("routing_graph_build", ("manifest",), graph_build), ("search_bbox", ("table",), search_bbox)):
        run_check(results, name, fn, [errors[n] for n in needs if errors[n]])

    failed = [r["name"] for r in results if r["result"] == "failed"]
    report = {"state": str(a.state).upper(), "ok": not failed, "failed": failed,
              "skipped": [r["name"] for r in results if r["result"] == "skipped"], "checks": results,
              "read": {"table": str(a.table), "manifest": str(a.pack / "manifest.json"),
                       "routing_index": str(index_path) if index_path.is_file() else None,
                       "search": str(a.search_db), "addresses": str(a.addresses_db),
                       "routing_report": str(a.routing_report) if a.routing_report else None}}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n{len(failed)} failed, {len(report['skipped'])} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
