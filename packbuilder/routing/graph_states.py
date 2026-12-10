"""The states of one routing graph, and the report over the packs cut from it.

The state table (packbuilder/states/states.json) gives the states a graph may hold, their extract
names and their boundary relations; the graph's name follows from its states. Each state's pack is
cut on its own, so a cut that fails costs that state only. The packs step writes the build report
(REPORT_FORMAT); the pairs step adds one route between the box centres of every two states whose
packs share a tile.

Standard library only: build.py and fetch_boundaries.py need osmium and Valhalla, this file does
not, so its rules are tested on any machine (tests/).
"""
from __future__ import annotations

import itertools
import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE_TABLE = REPO / "packbuilder" / "states" / "states.json"
UNITED_STATES = 148838  # the boundary relation of the country
# A graph of up to this many states is named by its states ("pa-oh-ca"), a larger one by their count ("us51").
NAMED_UP_TO = 3
MERGE_PACKAGE = "osmium-tool"  # the Ubuntu package of the `osmium` command
# The map time of an extract: its header's osmosis_replication_timestamp, e.g. 2026-11-29T21:20:59Z.
MAP_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", re.ASCII)
MAP_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
REPORT_FORMAT = "beamline-routing-build-report/1"
NO_ROAD = 171  # Valhalla's error "No suitable edges near location"
NO_ROAD_RESULT = "no road near a centre"
# The pair check asks a pair once more with this search_cutoff on both locations when a centre has no road
# near it: a box's centre can lie in a lake or out at sea, far from the nearest road.
WIDE_SEARCH_M = 150_000


def state_table() -> dict[str, dict]:
    """The entries of the state table, keyed by the postal code in lower case."""
    return json.loads(STATE_TABLE.read_text(encoding="utf-8"))["states"]


def routing_states(value: str, table: dict[str, dict]) -> dict[str, str]:
    """The graph's states from BEAMLINE_ROUTING_STATES (keys of the table, comma-separated), in the
    order given, as {key: Geofabrik slug}. SystemExit when none is given or one is not in the table."""
    keys = [s.strip() for s in value.split(",") if s.strip()]
    unknown = [s for s in keys if s not in table]
    if not keys or unknown:
        raise SystemExit(f"BEAMLINE_ROUTING_STATES={value!r}: keys of packbuilder/states/states.json, comma-separated"
                         + (f" (not in it: {', '.join(unknown)})" if unknown else ""))
    return {s: table[s]["slug"] for s in keys}


def graph_name(states) -> str:
    """The states joined by "-" for up to NAMED_UP_TO states ("pa", "pa-oh-ca"), else "us" and their
    count ("us51")."""
    states = list(states)
    return "-".join(states) if len(states) <= NAMED_UP_TO else f"us{len(states)}"


def boundary_relations(table: dict[str, dict]) -> dict[int, str]:
    """{relation id: name} of the boundaries the admin database is built from: every state of the
    table, then the United States."""
    rel = {e["osm_relation"]: e["name"] for e in table.values()}
    rel[UNITED_STATES] = "United States"
    return rel


def is_map_time(value: str) -> bool:
    """[value] is a map time as the extracts' header writes it (2026-11-29T21:20:59Z): the whole
    string, and a real date and time."""
    if MAP_TIME.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value, MAP_TIME_FORMAT)
    except ValueError:
        return False
    return True


def merge_command(out: Path, inputs: list[Path]) -> list:
    """The command that joins several state extracts into [out]: `osmium merge`. SystemExit with one
    line naming the package when `osmium` is not on PATH."""
    exe = shutil.which("osmium")
    if exe is None:
        raise SystemExit(f"[inputs] osmium is not on PATH: install the package {MERGE_PACKAGE} "
                         "(build/setup_ubuntu.sh does); it merges the extracts of several states")
    return [exe, "merge", "--verbose", "--overwrite", "--output", out, *inputs]


def one_line(e: BaseException) -> str:
    """An error as one line: its message's first line (with the error's type unless it is a RuntimeError),
    the repository's path written <repo> (no local absolute path goes into a report)."""
    lines = str(e).replace(str(REPO), "<repo>").strip().splitlines()
    text = lines[0] if lines else ""
    return text if type(e) is RuntimeError and text else f"{type(e).__name__}: {text}"


# ---------------------------------------------------------------- the packs
def cut_states(states, cut, packs: Path) -> dict[str, dict]:
    """Each state's pack cut on its own: [cut](state) gives the pack's figures (build.make_pack's
    answer) or raises. A state whose cut raised has no folder under [packs] afterwards (a half-written
    one is removed), and the next state is cut all the same.
    {state: {"cut": "ok", "result": figures, "seconds"} or {"cut": "failed", "error": one line, "seconds"}},
    in the order of [states]."""
    out: dict[str, dict] = {}
    for st in states:
        t0 = time.perf_counter()
        try:
            out[st] = {"cut": "ok", "result": cut(st)}
        except Exception as e:  # one state's failure must not end the other states' cuts
            shutil.rmtree(Path(packs) / st, ignore_errors=True)
            out[st] = {"cut": "failed", "error": one_line(e)}
            print(f"[packs] {st}: the cut failed: {out[st]['error']}", flush=True)
        out[st]["seconds"] = round(time.perf_counter() - t0, 1)
    return out


def graph_builds(cuts: dict[str, dict]) -> dict[str, str]:
    """{state: graph_build} of the packs that were cut."""
    return {st: c["result"]["graph_build"] for st, c in cuts.items() if c["cut"] == "ok"}


def packs_error(cuts: dict[str, dict]) -> str | None:
    """Why the packs step fails, or None: no pack was cut, or the cut packs carry different graph builds."""
    builds = graph_builds(cuts)
    if not builds:
        return "no pack was cut: " + "; ".join(f"{st}: {c['error']}" for st, c in cuts.items())
    by_build: dict[str, list[str]] = {}
    for st, b in builds.items():
        by_build.setdefault(b, []).append(st)
    if len(by_build) > 1:
        return "the cut packs carry different graph builds: " + "; ".join(
            f"{', '.join(sts)} {b}" for b, sts in sorted(by_build.items()))
    return None


def shared_tiles(manifests: dict[str, dict]) -> list[dict]:
    """Every pair of packs that hold at least one tile of the same path: how many such tiles, their
    bytes and whether each is byte-identical in both (same SHA-256). Pairs sorted by key; a pair that
    shares no tile is not listed."""
    tiles = {st: {t["path"]: (t["sha256"], t["bytes"]) for t in m["tiles"]} for st, m in manifests.items()}
    out = []
    for a, b in itertools.combinations(sorted(tiles), 2):
        common = tiles[a].keys() & tiles[b].keys()
        if common:
            out.append({"states": [a, b], "tiles": len(common), "bytes": sum(tiles[a][p][1] for p in common),
                        "identical": all(tiles[a][p][0] == tiles[b][p][0] for p in common)})
    return out


def packs_report(snapshot: str, name: str, cuts: dict[str, dict], manifests: dict[str, dict]) -> dict:
    """The build report of the packs step from [cuts] (cut_states) and the cut packs' [manifests]:
    one entry per state in the build's order; graph_build is the cut packs' common value, None when
    no pack was cut or they differ (packs_error)."""
    states = {}
    for st, c in cuts.items():
        if c["cut"] == "ok":
            r = c["result"]
            states[st] = {"cut": "ok", "seconds": c["seconds"], "tiles": r["tiles"], "tar_bytes": r["tar_bytes"],
                          "levels": r["levels"]}
        else:
            states[st] = {"cut": "failed", "seconds": c["seconds"], "error": c["error"]}
    builds = set(graph_builds(cuts).values())
    return {"format": REPORT_FORMAT, "snapshot": snapshot, "graph_name": name,
            "graph_build": builds.pop() if len(builds) == 1 else None,
            "states": states, "shared_tiles": shared_tiles(manifests)}


# ---------------------------------------------------------------- the pair check
def box_centre(bbox: list[float]) -> dict:
    """The centre of a [west, south, east, north] box, as a route location."""
    w, s, e, n = bbox
    return {"lat": round((s + n) / 2, 6), "lon": round((w + e) / 2, 6)}


def pair_result(resp: dict) -> tuple[str, str | None]:
    """A pair's result from a route answer (route_lib.route): "routed" with the route's length and
    time, NO_ROAD_RESULT (Valhalla's error 171) or "not routed", each with the error."""
    if "error" not in resp:
        s = resp["trip"]["summary"]
        return "routed", f"{s['length']:.1f} km, {s['time'] / 60:.0f} min"
    err = resp["error"]
    if isinstance(err, dict):
        code, text = err.get("error_code"), f"{err.get('error_code')} {err.get('error')}"
    else:
        text = str(err)
        head = text.split(" ", 1)[0]
        code = int(head) if head.isdigit() else None
    lines = text.strip().splitlines()
    return (NO_ROAD_RESULT if code == NO_ROAD else "not routed"), (lines[0] if lines else None)


def check_pairs(pairs, table: dict[str, dict], route) -> list[dict]:
    """One route for each pair of states, from the centre of the first one's bbox to the centre of
    the second one's; [route](from, to) gives route_lib.route's answer. When a centre has no road near
    it, the pair is asked once more with search_cutoff WIDE_SEARCH_M on both locations, and its detail
    says so; if that finds none either, the result stays NO_ROAD_RESULT. The list gates nothing, so an
    error of one request is that pair's result."""
    out = []
    for a, b in pairs:
        wide = False
        try:
            ends = [box_centre(table[a]["bbox"]), box_centre(table[b]["bbox"])]
            result, detail = pair_result(route(*ends))
            if result == NO_ROAD_RESULT:
                wide = True
                result, detail = pair_result(route(*[dict(e, search_cutoff=WIDE_SEARCH_M) for e in ends]))
        except Exception as e:  # a raised error is never read as Valhalla's error code
            result, detail = "not routed", one_line(e)
        if wide:
            detail = f"wide search (search_cutoff {WIDE_SEARCH_M} m): {detail}"
        out.append({"states": [a, b], "result": result, "detail": detail})
    return out
