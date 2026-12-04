"""The map build's rules that need no outside package (standard library only, so they can be tested
anywhere):

- which state a key names and where its OpenStreetMap files are: the state table,
  packbuilder/states/states.json (states, state_files);
- the box of a Geofabrik .poly outline (poly_box);
- the tile extent build_pack.py hands to Planetiler (extent_for);
- which parts of a state's Census outline the pack is cut with (drop_parts_east_of_zero).
"""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATES_TABLE = REPO / "packbuilder" / "states" / "states.json"


def states() -> dict:
    """The state table's entries keyed by the postal code in lower case: the 50 states and DC."""
    return json.loads(STATES_TABLE.read_text(encoding="utf-8"))["states"]


def state_files(key: str, snapshot: str) -> dict:
    """A state's name and postal code, and the repository-relative paths of its OpenStreetMap extract of
    the snapshot YYMMDD and of its .poly outline: data/osm/<slug>-<snapshot>.osm.pbf and
    data/osm/<slug>.poly, where the weekly build puts them (slug is Geofabrik's name for the state)."""
    st = states()[key]
    return {"name": st["name"], "usps": st["usps"],
            "osm": f"data/osm/{st['slug']}-{snapshot}.osm.pbf", "poly": f"data/osm/{st['slug']}.poly"}


def poly_box(text: str) -> list:
    """[west, south, east, north] of the points of an Osmosis .poly file, the outline Geofabrik cuts an
    extract with. This box lies inside the box in the extract's header (equal to it for some states,
    smaller for most). The file is a name line, then sections (a name line, one "lon lat" line per point,
    END) and a last END. Holes (sections named "!...") lie inside an outer ring, so their points leave the
    box as it is."""
    lons, lats = [], []
    in_section = False
    for line in text.splitlines()[1:]:
        words = line.split()
        if not words:
            continue
        if words[0] == "END":  # the end of a section, or of the file
            in_section = False
        elif not in_section:  # a section's name
            in_section = True
        else:
            lons.append(float(words[0]))
            lats.append(float(words[1]))
    if not lons:
        raise ValueError("the .poly text has no points")
    return [min(lons), min(lats), max(lons), max(lats)]


def contains(outer, inner) -> bool:
    """Whether box outer [west, south, east, north] holds box inner (edges may touch)."""
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def extent_for(poly_box, clip_box):
    """The tile extent [west, south, east, north] to hand to Planetiler as its --bounds, or None for none.

    Without --bounds Planetiler takes the box in the extract's header as the area it makes tiles for and
    as the filter of the water and land polygons; the pack is then cut to the state's outline, whose box
    is clip_box. poly_box is the box of the extract's .poly, which lies inside the header box (equal to it
    for some states, smaller for most).
    - poly_box 180 degrees wide or more (Alaska's extract runs from -180 to 180): clip_box. Otherwise
      Planetiler would make tiles for a band round the world that the cut then throws away.
    - poly_box holds clip_box (Pennsylvania and most states): then the header box holds it too, and no
      extent is needed: None, so the command stays as it was.
    - otherwise the union of the two boxes. Where the outline reaches past the header box as well
      (Illinois into Lake Michigan, a few states by a little sea or less), this lets the water and land
      reach the state line. Where only the .poly box falls short (Minnesota), the extent was not strictly
      needed and loses nothing: every extent holds the outline's box.
    """
    if poly_box[2] - poly_box[0] >= 180:
        return list(clip_box)
    if contains(poly_box, clip_box):
        return None
    return [min(poly_box[0], clip_box[0]), min(poly_box[1], clip_box[1]),
            max(poly_box[2], clip_box[2]), max(poly_box[3], clip_box[3])]


def drop_parts_east_of_zero(geometry: dict) -> dict:
    """A GeoJSON Polygon or MultiPolygon without the parts that lie wholly east of 0 degrees (every
    longitude of their rings above 0) when another part reaches west of 0 (a longitude below 0).

    Of the 50 states and DC only Alaska has such parts: its Aleutian islands beyond the 180th meridian,
    which the Census file stores with longitudes of 172 to 180 east, so a box round all of Alaska would go
    round the world. The state table's bbox follows the same rule (packbuilder/states/make_states.py,
    outline_box). A part that crosses 0 is kept. When nothing is left out (a Polygon, an outline with no
    part west of 0, an outline with no part wholly east) the same object comes back unchanged.
    """
    if geometry["type"] != "MultiPolygon":
        return geometry
    parts = geometry["coordinates"]
    lowest = [min(point[0] for ring in part for point in ring) for part in parts]
    if not any(lon < 0 for lon in lowest) or all(lon <= 0 for lon in lowest):
        return geometry
    return {"type": "MultiPolygon", "coordinates": [part for part, lon in zip(parts, lowest) if lon <= 0]}
