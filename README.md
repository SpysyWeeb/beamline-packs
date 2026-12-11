# Beamline packs

The offline data of [Beamline](#about-beamline), a driving-first navigation app for Android: one **state
pack** per US state, rebuilt every week from fresh OpenStreetMap data and published here as GitHub
Releases. The app reads the list of packs (`catalog.json`) and downloads a state's files; nothing else
is ever sent to or read from this repository.

- **What a pack holds:** the map (vector tiles, PMTiles), the routing tiles (Valhalla) and their index,
  the search index (SQLite) and, optionally, house numbers (SQLite). Data only: the map style ships in
  the app.
- **For a comma device** (StarPilot): three more files per pack build, the search code
  (`search-code.tar`: a frozen release of the code, `packbuilder/comma/search-release`, whose SHA-256
  StarPilot pins, with the pack's own rule files), the roads as StarPilot's own road-line tiles (`roads.tar`) and the roads in
  Mapd's format for its speed-limit map (`mapd.tar`), offered with the shared parts by `comma.json`
  (format `beamline-comma-catalog/1`). The app never reads them.
- **States:** only Pennsylvania is published so far; other states follow one at a time as each
  passes its checks: Pennsylvania and Ohio, then New York, New Jersey, Maryland, Delaware and West
  Virginia, then the rest. The build is written to take any of the 50 states and the District of
  Columbia (the state table, `packbuilder/states/states.json`); the states it publishes are one line
  in `build/config.json` ("states").
- **How often:** every Monday early morning (09:17 UTC: 4:17 AM US Eastern in winter, 5:17 AM in
  summer), plus a "Run workflow" button, which, as set up now, publishes only on `main` and only
  when its "publish" box is ticked (off by default).
- **Kept:** the newest two builds of each state. The catalog names only the newest; the one before
  stays a week longer for phones still downloading it. A build that a catalog names is never
  deleted.

> This repository is exported from the Beamline app repository (see `SOURCE.md`). Change files there
> and export again; changes made here are overwritten by the next export.

## Where the packs are

| Release tag | What it holds |
|---|---|
| `catalog` | `catalog.json`: the newest pack of every state, every file with its size and SHA-256; `comma.json`: the same for a comma device (a state's entry there may name an earlier build, see "How the weekly build works") |
| `us-<state>-<YYYYMMDDhhmm>` | one build of one state (`us-pa-...` for Pennsylvania): `manifest.json`, one file per part (gzip where it pays) and, when its comma side passed, the three comma files |
| `inputs` | the build's slower-changing inputs (below); not a pack, the app never reads it |

The catalog's address is `https://github.com/<owner>/beamline-packs/releases/download/catalog/catalog.json`;
it names every file by a path relative to itself (`../us-pa-202611230917/map.pmtiles`), the layout of
GitHub Releases. A published release is never rebuilt: a newer build is a new release.

The app reads the catalog and downloads the packs from these releases (no login: the repository is
public). To put a build on a phone by hand instead: `gh release download us-pa-<version> --dir pa`,
then `python3 build/release_to_archive.py pa` writes `us-pa-<date>.tar` (every part checked), the
file the app's "Use a file instead" reads.

## Licences

**The data** (written in every release too):

- Map, routing and search data, and the comma files' roads: **© OpenStreetMap contributors**, available under the
  [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL). The packs are
  a Produced Work and a Derivative Database of OpenStreetMap; anyone may use and share them under
  the ODbL with that credit. See `ATTRIBUTION.md`.
- House numbers: OpenStreetMap (ODbL) and the **U.S. Census Bureau TIGER/Line** address ranges and
  county subdivisions (public domain, a US government work) for every state; as set up now, for
  Pennsylvania only, also the **USDOT National Address Database** release 24 (US public domain) and,
  in Lackawanna County, the **City of Scranton GIS** 911 address points (public domain, PDDL 1.0).
- Low-zoom map context: Natural Earth (public domain); OpenStreetMap water and land polygons from
  osmdata.openstreetmap.de (ODbL); time zones from timezone-boundary-builder (ODbL), build time only.

**The tools** (build time only; nothing of them is in a pack):
Planetiler 0.10.2 (Apache-2.0); the Protomaps basemap profile 4.15.2 (BSD-3-Clause; schema adapted
from Tilezen, MIT) with Beamline's patch (`packbuilder/map/profile/`, BSD-3-Clause like the profile);
Apache Maven 3.9.16 (Apache-2.0); OpenJDK 25 (GPL-2.0 with the Classpath Exception); Valhalla 3.9.1
from the pyvalhalla wheel (MIT); pyosmium 4.3.2 (BSD-2-Clause, with libosmium, BSL-1.0); shapely 2.2.0
(BSD-3-Clause, with GEOS, LGPL-2.1); numpy (BSD-3-Clause); psutil (BSD-3-Clause); pmtiles (BSD-3-Clause);
Mapd, StarPilot's `mapd_repo` (MIT), with the Go modules its `go.sum` pins, built with Go 1.25.1
(BSD-3-Clause), for the comma files' Mapd archives;
pyshp (MIT); openpyxl and et_xmlfile (MIT); usaddress, python-crfsuite and probableparsing (MIT);
requests (Apache-2.0); urllib3, charset-normalizer (MIT); idna (BSD-3-Clause); certifi (MPL-2.0); and,
installed by the map builder's pinned list but not used here, playwright (Apache-2.0), pillow
(MIT-CMU), greenlet, pyee (MIT), typing_extensions (PSF-2.0). Each builder's README and
`requirements.txt` list theirs; the search index also carries the iD tagging schema's category words
(ISC; `packbuilder/search/THIRD_PARTY_NOTICES.md`).

**The code in this repository** is under the MIT License (`LICENSE`), the same as the app. The data
licences above apply to the packs.

## How the weekly build works

A chain of jobs on GitHub's free hosted machines (`.github/workflows/weekly.yml`, whose first
lines list them), with one entry point for the building (`build/weekly.py`):

1. **Privacy scan** (`build/privacy_scan.py`, required, in the first job and in every state's job):
   generic patterns only (home paths, private network addresses, e-mail addresses, token-like
   strings, device identifiers, binary or large files). Nothing is built when it finds anything.
2. **Plan** (`build/matrix.py plan`): the run's states (`build/config.json` "states", or the states
   the "Run workflow" button names), whether the run publishes (step 8), and one OpenStreetMap day
   for the whole run. The day is chosen by asking Geofabrik which dated files exist: the days one,
   two and three before today are tried in that order, and the first day for which the checksum
   files of three sample states of the run (the first, the middle and the last; fewer in a run of
   fewer states) are there and at least 20 minutes old is the run's day (at most nine small
   requests). Only those sample files are asked for: another state's file of that day may still be
   missing, and that state is then not fetched (step 3). When Geofabrik answers but none of the three
   days qualifies, nothing is built; when it cannot be reached from that machine, the day is two days
   before today. One day for every state, because the states' roads are built together (step 4)
   from extracts of one moment of the map.
3. **Inputs.** The fetch jobs (`build/fetch.py`) get each state's extract of the run's day from
   Geofabrik (`<state>-YYMMDD.osm.pbf`, checked against its MD5, and its `.poly`): at most 8 states a
   machine and 4 machines at once, one file at a time with a pause between files, never a folder
   listing or a "latest" file. Geofabrik refuses connections from part of the machines GitHub gives
   for its standard label: in the trial runs of 2026-12-04 every refused machine was one GitHub
   hosts in Amazon's cloud, and every machine that connected was one it hosts in Microsoft's. The
   first job and the fetch jobs therefore run on GitHub's free ARM machines (`ubuntu-24.04-arm`),
   which connected in those runs. That is an observation, not a promise, so a state that a machine
   could not fetch (refused, the file not there yet, a failed download) is still tried again by the
   next level on a fresh machine, up to four levels. Each fetched extract is handed on to the later jobs;
   its header's replication date is the pack's OpenStreetMap date. A state that no level fetched
   keeps last week's pack (below): the workflow never builds from an older copy of an extract. The
   `inputs` job refreshes the shared inputs once for the run and builds Mapd's program once (when it
   fails, each state's job uses the copies of the `inputs` release and builds Mapd itself); each
   state's job restores its own house-number inputs and refreshes them by the same rule. The
   slower-changing inputs come from the `inputs` release; each is fetched from its publisher again
   only when the publisher has a newer file and the kept copy is at least four weeks old (water and
   land polygons, Natural Earth, QRank), or never (the Census, TIGER/Line and NAD files and the time
   zones, which the builders pin by version or SHA-256). The Scranton points are fetched again every
   four weeks. Only the inputs that a published build used are saved back to the release. A release
   is used rather than the Actions cache because the cache drops an entry not used for 7 days (a
   weekly run is right at that edge, and a failed week would lose it) and holds 10 GB, while a
   release keeps its files until they are replaced.
4. **Routing** (one job, `weekly.py routing`): the roads of every fetched state are built as one
   routing graph (`packbuilder/routing`) and cut into one routing pack per state. One graph, because
   a phone can hold routing packs of one graph build only (the app refuses to mix two, and so does
   `packbuilder/routing/packs.py`), and a route crosses a state line only when both states' packs of
   one graph build are on the phone (one state's pack alone reaches about 19 km past its line).
   Every extract must carry the same map time; a state whose extract carries another is left out of
   the graph, and so is a state whose cut fails; the others go on. When the routing job fails, no
   state's job runs and nothing is published that week: every phone keeps last week's packs, which
   still fit together. For the same reason a publishing run builds the whole configured list, never
   a part of it, which would get a graph build that matches no other published state. One graph for
   all states is the choice made on 2026-12-04, provided the graph of all 51 states fits one of
   GitHub's free machines; a rehearsal on 2026-12-04 showed that it does (its figures are at the end
   of this section). Should it stop fitting, the alternatives are graphs of regional groups (states
   of two groups cannot share a phone, and a trip past a group's edge works only about 19 km into
   the next group) or one graph per state (one state per phone).
5. **Build, one job per state** (at most 8 at once; pinned versions, as the builders pin them): the
   map (`packbuilder/map`), the search index (`packbuilder/search`), the house numbers
   (`packbuilder/addresses`), the pack with the state's routing pack from the routing job
   (`packbuilder/pack/assemble.py`, format 3), then the pack's comma files (`packbuilder/comma`): the
   search code (the frozen release in `packbuilder/comma/search-release`, never the working copy in
   `packbuilder/search`: each file's size and SHA-256 are pinned in `packbuilder/comma/pins.json` and
   named by StarPilot, so a pack never brings code StarPilot has not named; with this week's
   `ranking.json` and `abbreviations.json`), the road tiles from the pack's map, and Mapd's archives made from the same extract by
   Mapd's own generator, built from StarPilot's public source at a pinned commit with Go 1.25.1
   (installed only from go.dev's archive whose SHA-256 `packbuilder/comma/pins.json` pins).
6. **Checks** (a state is published only when every one passes): the pack reads and every checksum
   matches (`tools/read_pack.py --verify`); the search tests (`packbuilder/search/tests`, thresholds
   in `build/config.json`), with the search check's points: the state's own in `build/config.json`
   "state_info", else points derived from its pack (its largest place inside it, and points 75 km
   outside its box); the routing part installs the way the app installs it, the test routes of
   `build/route_checks.json` plan with lengths near their references, and five trips from the pack's
   largest place to the next five plan (at least four of them; a state whose towns are not all joined
   by road, as Alaska and Hawaii, names the six places in `build/route_checks.json`
   "generated_places"); the pack against the state table,
   which comes from the Census (`build/check_state.py`: the counties its search part and its house
   numbers know, its largest place found by name, the map's bounds and zooms, the search part's box,
   the routing levels and the routing build); the pack is not much smaller
   than the published one (95 % of its size, 90 % of each part; `--allow-smaller` from the
   "Run workflow" button passes a deliberate change). On a state's first publish every check that
   can run must run and pass (the size comparison has nothing to compare with and is passed over).
   Apart from these, the comma files are checked:
   all there and keeping their rules (`packbuilder/comma/check.py`: the search code is the pinned
   release and, unpacked and imported in a separate Python the way StarPilot loads it, finds known
   places in this week's search file, such as Peach Street and Erie in Pennsylvania or, in a state
   without such a list, its largest place by name; every road tile passes StarPilot's decoder checks;
   Mapd itself admits the archives).
7. **Catalog site** of each state (`packbuilder/catalog/build_catalog.py --check`, then
   `packbuilder/comma/catalog.py --check` for `comma.json`).
8. **Publish** (one job, the only one whose token can write: the workflow's own `GITHUB_TOKEN` with
   contents: write, no other secret), only on `main`, on the schedule or with "publish" ticked. A
   publishing run builds exactly the configured states, on the day it chooses itself, to the end;
   with "publish" ticked, a run started with other states, a given day or a stop after routing is
   refused. First it reads the published catalogs and decides what each planned state gets:
   published, published already (when the job is run again), or kept, with the reason (not fetched,
   left out of the routing graph or its cut failed, its build or a check failed, a file that is not
   the one its catalog entry gives). When the published catalog cannot be read although packs are
   published, nothing is decided and the run stops. A build older than the published one is never
   published. Then, drafts first: each state gets a complete draft release, every file uploaded and
   read back; a release left by a failed attempt is reused only when its files' checksums match, and
   is made anew otherwise; a state whose draft fails twice keeps its published pack and is left out.
   `catalog.json` is merged from the published one and this run's entries and checked (every other
   entry must be the one published); if that check fails, nothing is published and the drafts are
   deleted. Only after the draft of every state it names is complete are the drafts made public and
   `catalog.json` uploaded, so a phone never sees a catalog that names files not yet there. If the
   catalog upload fails, the published catalog is read back before anything is undone, and the
   releases are set back to drafts only when it is verifiably the earlier one; when none is left
   (GitHub replaces a file by deleting it first), the earlier one is put back. `comma.json` follows:
   one that fails its own check is left as it was, while the phone packs are published and the run
   ends as failed. Pruning keeps the newest two builds of each state and never deletes one that
   `catalog.json` or `comma.json` names; then the inputs the published states used are saved to
   `inputs`. The job can be run again. GitHub calls that can safely be repeated are tried again, and
   the job waits when the token's requests for the hour run low; the waiting after failures is
   capped (45 minutes before the drafts are made public, 45 from then on), so an outage ends the job
   by itself, as failed. Drafts that a failed or cancelled job leaves behind are deleted, never a
   release that a published catalog names. Its report (each state published or
   kept and why, the catalogs before and after) is on the run's summary page and kept with the run.

   **Dry publish.** Every other run (not on `main`, or "publish" not ticked) ends in a dry publish
   instead, on a token that can only read: the same decisions and phases into a folder laid out like
   the releases, and its report says that nothing was sent to GitHub. Then `catalog.json` and
   `comma.json` are compared in shape with the published ones (`weekly.py compare-catalog`), leaving
   out the values that change every week (the serial and times, the packs' versions, the map day,
   the road build, sizes and hashes). The folder's catalogs and the comparisons are kept with the
   run. A run that stops after the routing job has no dry publish.

**A state that fails keeps last week's pack.** A state that is not fetched, is left out of the
routing graph, or whose build or checks fail is not published that week: its catalog entry, its
releases and its `comma.json` entry stay as they were, and the other states go on. (A state whose
job fails only on its comma side still has its phone pack published, below.) The run then ends as
failed, so it is seen, and its summary names the states and the reasons.

What that means for a phone that holds two states: the routing packs of all its states must come
from one road build, which each `catalog.json` entry names (`graph_build`; an entry published before
that key existed has none until its state is built again, and the app then reads it from the pack's
manifest). From 0.1.45 the app updates the states on a phone together, in one step, so in a normal
week they all move to the new road build at once. In a week in which one state kept last week's
pack, the catalog names two road builds: a phone that holds that state and another one is offered no
update, and the app says which state the update is waiting for. Adding a state whose road build is
newer than the phone's states updates those states in the same step. A state that is itself on an
older road build than the phone's states, or whose road build the catalog does not yet have for
every state on the phone, cannot be added that week, and the app says so. It is cured when the kept
state catches up, normally the next Monday. Versions before 0.1.45 update one state at a time: on
them a phone with two states moves to a new road build only by removing one state, updating the
other and adding the first again.

**The comma side never holds back the phone's packs.** Every comma step (Mapd's setup, the three
comma files, their check, `comma.json`) is kept apart: when one fails, the state's phone pack and its
`catalog.json` entry are built, checked and published exactly as if there were no comma side, and
the state's job ends as failed, with the reason in its log and summary. A state's comma files and its
`comma.json` entry are published only when its job recorded its comma side as passed and every comma
file is the one that entry gives; otherwise `comma.json` keeps the state's published entry, which may
then name an earlier build than `catalog.json` does (no build it names is deleted), or has no entry
for a state whose comma files were never built. Every comma step has a time limit of 30
minutes (`build/config.json` "comma"): a stalled step (a git fetch or a Go module download in Mapd's
setup) is killed with everything it started and counts as that step's failure, so it cannot use up
the job's time and hold back the phone's packs. `comma.json`'s serial is a real UTC time
(`YYYYMMDDhhmmss`); one that is not, or that lies more than two days ahead of the clock, is never
written or published (a comma refuses it).

The run's numbers (time, memory and disk of every step, sizes, the comparison with last week) are on
the workflow run's summary page.

### Runner

Every job runs on one of GitHub's free hosted machines: `ubuntu-24.04` (4 cores, 16 GB of memory),
or `ubuntu-24.04-arm` for the first job and the fetch jobs, which run only Python; the jobs
that build or publish free disk space first, and the routing and state jobs make sure there is swap
(4 GB when the machine has none). No self-hosted machine and no paid runner is used. The routing and
state jobs stop at 345 minutes, inside GitHub's 6 hours per job. California's trial run of
2026-11-26, one state on one machine, peaked at 7.7 GB of memory (house numbers) and used 36 of the
machine's 145 GB of disk (the app repository's `docs/next-round.md`, "Every state's packs, built on
GitHub's machines only"). The routing job of many states builds one graph of them all on one
machine. For all 51 states a rehearsal on 2026-12-04 took 173 minutes (building the tiles 120 of
them), with 7.8 GB of private memory at its peak inside a memory group of 13 GB, and the free disk
never under 34 GB; the 51 routing packs are 22.8 GB together, the largest Texas's at 1.48 GB.

## Run it yourself (Ubuntu 24.04)

```
sudo sh build/setup_ubuntu.sh                        # python3.12-venv, OpenJDK 25, git, osmium-tool; gcc, pkg-config, zlib1g-dev (Mapd)
python3 build/weekly.py setup                        # the builders' virtual environments, the map tools, Mapd
python3 build/weekly.py run --store ~/packs-inputs [--previous-catalog ~/packs-site/catalog/catalog.json]
                                                     # build and check; the site is in data/out/site
python3 build/weekly.py gather --results data/out/results --packs data/out/site --planned '["pa"]' --local ~/packs-site
python3 build/weekly.py publish --local ~/packs-site --store ~/packs-inputs
python3 packbuilder/catalog/serve_packs.py --root ~/packs-site
python3 packbuilder/catalog/catalog_client.py get http://127.0.0.1:8765/catalog/catalog.json PA --out pa
python3 tools/read_pack.py pa --verify
```

A local `run` builds every state of `build/config.json` "states" (or of `BEAMLINE_STATES`, such as
`pa,oh`) in one go, their roads as one graph, and fetches each state's latest Geofabrik extract
itself: when that file cannot be downloaded or does not match its MD5, the newest dated extract of
the same folder that matches its own MD5 is used if its map date is at most 10 days old
(`build/config.json` "extract_fallback"); when Geofabrik gives nothing usable at all, an extract
kept in the store, under the same age limit. The log and `run.json` say which file was used and why.
Leave out `--previous-catalog` the first time: every state then counts as a first publish, and every
check that can run is required. `gather` decides what the folder gets, as the publish job does (for
several states, list them all in `--planned`), and `publish` writes it into the folder, laid out
like the releases. About 20 GB of free disk and 7 GB of memory are enough for Pennsylvania;
everything is written under `data/` (ignored by git).

## Files

| Path | What |
|---|---|
| `build/weekly.py` | the weekly build's one entry point (setup, run, routing, inputs, gather, publish and the dry publish's helpers) |
| `build/matrix.py` | the workflow's plan (states, day, publishing) and the list of fetched states |
| `build/fetch.py` | one fetch job: the dated extracts of one shard of the states |
| `build/config.json` | the states, threads, memory, the fetch and routing jobs' settings, the checks' thresholds, the kept inputs |
| `build/check_routes.py`, `build/route_checks.json` | the test routes and the generated trips |
| `build/check_state.py` | the pack against the state table |
| `build/privacy_scan.py` | the privacy scan |
| `build/release_to_archive.py` | a release's files to the app's pack archive |
| `build/setup_ubuntu.sh` | the system packages (the workflow's and a local machine's) |
| `packbuilder/states/states.json` | the state table: the 50 states and the District of Columbia, made from Census files and OpenStreetMap's boundary relation ids (described in the app repository) |
| `packbuilder/` | the pack builders (each folder has its README); `packbuilder/comma` the comma files and `comma.json` |
| `tools/` | the pinned tool fetchers, `read_pack.py` (the pack reader) |
| `.github/workflows/weekly.yml` | the workflow |

## About Beamline

Beamline is an offline-first, driving-first navigation app for Android: maps, routing, search and
guidance work with no connection, from these packs. The pack format (format 3) and the catalog
format (`beamline-catalog/1`) are described in the app repository (`docs/pack-format.md`,
`docs/catalog-format.md`); `tools/read_pack.py` and `packbuilder/catalog/catalog_client.py` read
them with nothing but Python's standard library. The comma files and `comma.json` are described in `docs/comma-pack-format.md` here.
