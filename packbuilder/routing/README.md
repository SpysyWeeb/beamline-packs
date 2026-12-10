# Routing pack builder (Valhalla)

Builds one Valhalla routing graph for the states of a run together (Pennsylvania
and Ohio unless told otherwise; any of the 50 states and the District of
Columbia), cuts it into per-state routing packs, and tests installing,
uninstalling and routing with them. Results and the reasoning are in
[docs/experiments/01-routing.md](../../docs/experiments/01-routing.md).

Engine: Valhalla 3.9.1, the version bundled by valhalla-mobile 0.6.4 (the
Android/iOS wrapper), installed from the `pyvalhalla` 3.9.1 wheel. The wheel
contains the C++ build tools, so nothing has to be compiled. Works on Windows
and Linux (x86_64, aarch64).

## Prerequisites

- **Python 3.12** (the pinned pyvalhalla wheels are `cp312-abi3`;
  `tools/fetch_routing_env.py` stops on any other version). Windows x64,
  Linux x86_64 or Linux aarch64.
- **The OSM inputs** in `data/osm/` (not made by this builder): for each state
  its Geofabrik extract `<slug>-261114.osm.pbf` with its `.md5` file and its
  `<slug>.poly` (`pennsylvania-261114.osm.pbf`, `pennsylvania.poly`, ...;
  the slug is the state's `slug` in the state table). The repo's downloader is
  `tools/fetch_osm_extracts.ps1` (Geofabrik). The snapshot date `261114` is
  `SNAPSHOT` in `common.py`; the file names must match it. The `inputs` step
  waits up to an hour for each extract to appear with a matching MD5 (a local
  build may start while the downloader is still at work), then stops with a
  `TimeoutError`. It waits for none when its stamp shows it built from these
  very extracts before (the weekly build deletes them after `inputs`): with
  none of them left and the graph's input still there it says so in one line
  and skips; otherwise it stops at once naming the missing ones.
- **`osmium`** on PATH when the graph has more than one state (Ubuntu package
  `osmium-tool`, installed by the packs repository's `build/setup_ubuntu.sh`;
  elsewhere from the osmium-tool project): `osmium merge` joins the states'
  extracts. Without it the `inputs` step of
  several states stops with one line that names the package. One state does
  not need it.
- Network access for the `timezones` step (timezone-boundary-builder release,
  SHA-256 pinned) and the `boundaries` step (OSM API / Overpass).
- About 20 GB free disk for PA+OH: the tile build peaks at about 5.5 GB
  (temporary files + tiles), then merged input 0.6 GB, tiles 1.2 GB, packs
  1.2 GB, device 1.1 GB, test devices 5 GB, plus up to 4 GB of modified pack
  copies while the tests run (deleted at the end). The experiments
  (`exp_*`) add about 1.1-1.5 GB each.

## Setup (once)

```
python tools/fetch_routing_env.py        # creates .venv/routing, pinned + SHA-256-checked pyvalhalla
```

All commands below run from the repo root with that venv's Python
(`.venv/routing/Scripts/python` on Windows, `.venv/routing/bin/python` on Linux).
Heavy steps use 4 threads (`BEAMLINE_THREADS` to change). The weekly build of the packs repository
also sets:

- `BEAMLINE_SNAPSHOT`: the extracts' YYMMDD, default `261114`.
- `BEAMLINE_ROUTING_STATES`: the graph's states, comma-separated, default `pa,oh`. Any key of the
  state table, [packbuilder/states/states.json](../states/states.json), is accepted (the 50 states
  and `dc`); the extract names, the boxes and the boundary relations come from that table, and no
  list of states is kept here. A single state uses its own extract unmerged.
- `BEAMLINE_ROUTING_MAP_TIME`: the extracts' map time, the `osmosis_replication_timestamp` of their
  header (for example `2026-11-29T21:20:59Z`). When it is set, the `boundaries` step uses it and
  reads no extract (in the weekly build the extracts are deleted after the `inputs` step); when it
  is not set, the step reads it from the first state's extract.

The graph's name is its states joined by `-` for up to three states, in the order they are given
(`pa`, `pa-oh`, `pa-oh-ca`; `oh,pa` gives `oh-pa`), else `us` and their count (`us51`). It is part of the merged input's file name and of the graph
build every pack carries, `<snapshot>-<graph name>-v<Valhalla version>-b<tile set id>`
(`261129-pa-v3.9.1-b18098` for Pennsylvania alone). A phone holds states of one graph build only.

## Build (one command per step; finished steps are skipped unless `--force`)

```
python packbuilder/routing/build.py all
```

| step | what it does | output (under `data/routing/`) |
|---|---|---|
| `inputs` | waits until `data/osm/*-261114.osm.pbf` match their `.md5`; for several states joins them with `osmium merge` into a temporary file (an object that several extracts contain is kept once), then opens the entrance pieces tagged as driveways (`driveways.py`; 4,112 ways in Pennsylvania's 2026-11-14 extract) and deletes the temporary file. One state: its extract with the driveways opened. A state's extract is never deleted | `osm/pa-oh-261114.osm.pbf` |
| `timezones` | downloads timezone-boundary-builder 2026d (SHA-256 pinned), builds the timezone DB with the wheel's own SQLite/SpatiaLite (`tzdb.py`) | `build/tz_world.sqlite` |
| `config` | `valhalla_build_config` with our paths, 4 threads, driving-only graph | `build/valhalla.json` |
| `boundaries` | complete boundary relations of the United States and every state of the table (52 relations) at the map time (`fetch_boundaries.py`); its stamp counts how many came from Overpass at the map time and how many from the OSM API's current data (`boundaries.sources`: `overpass-attic`, `osm-api-current`), and names each relation's source under `boundaries.per_relation` | `osm/boundaries-261114.osm.pbf` |
| `admins` | `valhalla_build_admins` on those boundaries | `build/admins.sqlite` |
| `tiles` | `valhalla_build_tiles` on the merged extract | `build/valhalla_tiles/` |
| `packs` | `valhalla_build_extract -g` with each state polygon, plus a manifest (tile list, SHA-256, graph build id); each state's cut on its own; the build report | `packs/<state>/routing-<state>-261114.tar`, `manifest.json`; `packs/report.json` |
| `pairs` | one route between the box centres of every two states whose packs share a tile, on the uncut tiles (a report; it gates nothing) | `pair_check` in `packs/report.json` |

No step after `inputs` reads a state's extract, nor needs one to decide whether it is done, when
`BEAMLINE_ROUTING_MAP_TIME` is set; the weekly build deletes the extracts after `inputs`.
`merge_osm.py`, the Python merge the `inputs` step used before (too slow for many states), is kept
to compare the two merges; `fetch_boundaries.py` still merges the boundaries' pieces with it.

Each state's cut stands alone. A cut that fails (`valhalla_build_extract` or anything after it)
leaves no folder for that state under `packs/` (a half-written one is removed) and is listed in
the report with its error; the other states are cut all the same. The `packs` step ends with exit
code 0 when at least one pack was cut, and fails when none was, or when two cut packs carry
different graph builds (both named). A failed `valhalla_build_tiles` still ends the build.

The `packs` step writes `packs/report.json` every time it runs, also when cuts failed:

```json
{"format": "beamline-routing-build-report/1", "snapshot": "261130", "graph_name": "pa-oh-ca",
 "graph_build": "261130-pa-oh-ca-v3.9.1-b18098",
 "states": {"pa": {"cut": "ok", "seconds": 12.3, "tiles": 1234, "tar_bytes": 123456,
                   "levels": {"0": {"tiles": 1, "bytes": 2}}},
            "ca": {"cut": "failed", "seconds": 3.1, "error": "one line"}},
 "shared_tiles": [{"states": ["oh", "pa"], "tiles": 41, "bytes": 123, "identical": true}],
 "pair_check": [{"states": ["oh", "pa"], "result": "routed", "detail": "512.3 km, 301 min"}]}
```

- `graph_build`: the cut packs' common value; `null` when no pack was cut (or when they differ,
  which fails the step).
- `states`: one entry per state of the build, in the build's order; `seconds` is the time of the
  state's cut.
- `shared_tiles`: every pair of cut states whose packs hold at least one tile of the same path: how
  many, their bytes, and whether every one of them is byte-identical (same SHA-256) in both packs.
  Pairs are sorted by key; a pair that shares no tile is not listed.
- `pair_check`, added by the `pairs` step (absent with one state, or until that step has run): for
  each pair of `shared_tiles`, one route from the centre of the first state's `bbox` (state table) to
  the centre of the second's, asked on the uncut tiles with the plain request of `route_lib.py`.
  `result` is `routed` (`detail`: length and time), `not routed` or `no road near a centre`
  (Valhalla's error 171), the last two with the error as `detail`. A box's centre can lie in a lake
  or out at sea, so a pair with no road near a centre is asked once more with a wide search
  (`search_cutoff` 150 km on both locations, `WIDE_SEARCH_M` in `graph_states.py`); its `detail` then
  starts with `wide search`, and if that finds no road either, the result stays `no road near a
  centre`. It is the only check that the one graph joins neighbouring states (every other check
  installs one state's pack alone). It gates nothing: the `pairs` step ends with exit code 0 whatever
  the pairs' results, also when the engine cannot be opened (each pair then carries that error). It
  ends with exit code 1 only when `packs/report.json` is missing or cannot be read, that is when the
  `packs` step has not finished; with no pair it does not open the engine. Both steps write the
  report through a temporary file and a rename, so it is never found half-written.

Each stamp (`data/routing/build/stamps/<step>.json`) records the size and
mtime of the step's input files (and pinned values such as the timezone
release). A step whose recorded inputs changed is rebuilt, and that changes
the inputs of the steps after it. Stamps written before signatures existed
(the 2026-11-15 tiles and packs) are trusted as they are.

Experiments (not in `all`): `build.py tiles-unmerged` (two PBFs given directly
to `valhalla_build_tiles`), `build.py tiles-allmodes` (keep walking/cycling
edges), `build.py tiles-disk` (disk footprint before cleanup),
`compare_unmerged.py`, `measure_compression.py`, `find_crossings.py`.

## Install packs into the one tile set the engine loads

```
python packbuilder/routing/packs.py install pa          # first install: --layout tar (default) or dir
python packbuilder/routing/packs.py install oh
python packbuilder/routing/packs.py install pa oh       # release update: replaces both in one step
python packbuilder/routing/packs.py uninstall oh
python packbuilder/routing/packs.py list
```

The device folder (default `data/routing/device/`) then holds `routing.tar`
(or `tiles/`), `device.json` (layout and engine version) and a `valhalla.json`
whose tile path is relative to the device folder. Open the engine with
`packs.engine_config(device)`, which resolves that path. The engine settings
the device needs (matrix limits, hard exclusions, ...) come from
`device_config.json` and the `requires_config` of `presets.json`.

Rules `packs.py` enforces: all installed packs come from one graph build;
installing an installed state replaces it (an update); a pack built for
another Valhalla version than the engine is refused (manifest and every tile
header); every tile is checked against its manifest SHA-256; the layout is
fixed at the first install. Reopen the engine after an install or uninstall.

## Experiments and tests

```
python packbuilder/routing/route_eval.py crossings   # route across the PA/OH line at 6 crossings
python packbuilder/routing/route_eval.py presets     # presets.json x trips.json table
python packbuilder/routing/route_eval.py tune        # the sweeps behind presets.json
python packbuilder/routing/route_eval.py extras      # alternates, 4-stop trip, stop types
python packbuilder/routing/route_eval.py matrix      # 1x40 / 40x1 sources_to_targets
python packbuilder/routing/route_eval.py latency     # cold/warm latency, process memory
python packbuilder/routing/test_routing.py           # asserts the behaviours (25 checks, about 3-4 min)
python3 -m unittest discover -s packbuilder/routing/tests   # the build's rules, in seconds
```

`packbuilder/routing/tests` holds the tests that need no outside tool: no Valhalla, no `osmium`
program, no pyosmium, no psutil and no built tiles (plain `python3`, any directory). They stand in
for those modules and remove the stand-ins afterwards. `test_routing.py` needs the built tiles.

## Data files (rules live here, not in code)

- `presets.json`: the six route presets as Valhalla `auto` costing options
  (or a candidate pool with a select rule, or a fallback with a condition),
  with the tuning notes, the engine settings they need (`requires_config`)
  and the app-side result checks (`checks`, e.g. warn when a route end is
  more than 1 km from the requested point). `route_lib.validate_preset`
  checks option names and ranges against Valhalla 3.9.1.
- `device_config.json`: engine settings for the device (matrix limits, no
  admin/timezone databases, single thread).
- `trips.json`: test places, the 21 fixed trips, the six border-crossing test
  points, the PA-only edge probes, the multi-stop and stop-type trips, the
  matrix corridor.
- `banner.json`: rules of the guidance banner (following-turn limits 0.5 mi
  and 1 min, lane-row rules, distance texts), read by the app's banner model
  (`android/routing/banner`, docs/experiments/09-routing-on-device.md).

The Android app copies `presets.json`, `device_config.json`, `banner.json`,
`trips.json` and the device `valhalla.json` with
`android/routing/scripts/sync_data.py`; edit them here, never the copies.

## Files

| file | role |
|---|---|
| `common.py` | paths, the run's states and settings, running the wheel's tools, wall time / memory measurement |
| `graph_states.py` | the states of a graph from the state table, the graph's name, the boundary relations, the merge command, each state's cut on its own, the build report and the pair check (standard library only; `tests/`) |
| `merge_osm.py` | streaming merge of sorted PBFs with de-duplication (pyosmium); the boundaries' pieces, and the comparison with `osmium merge` |
| `driveways.py` | the entrance pieces of lots tagged `service=driveway` go into the graph's input as plain service roads (Valhalla closes driveways to through travel); the rule is in its head; `test_driveways.py` |
| `tzdb.py` | timezone DB without the spatialite CLI |
| `fetch_boundaries.py` | complete admin boundary relations (Overpass attic query, OSM API fallback) |
| `build.py` | the build steps above |
| `packs.py` | install / update / uninstall / list packs, device config |
| `route_lib.py` | requests from presets, preset candidate pools, route summaries |
| `route_eval.py` | the experiments |
| `test_routing.py` | the assertions |
| `find_crossings.py` | finds roads crossing the PA/OH line (used once to pick test points) |

Licences: pyvalhalla/Valhalla MIT, pyosmium BSD-2-Clause, shapely BSD-3-Clause,
psutil BSD-3-Clause; map data © OpenStreetMap contributors (ODbL 1.0); timezone
polygons from timezone-boundary-builder (ODbL 1.0). All of these are build-time
only; the device runs valhalla-mobile (MIT) with the tiles.
