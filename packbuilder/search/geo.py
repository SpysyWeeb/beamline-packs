"""Small geometry helpers (build time): point-in-polygon on many points, the
counties and municipalities of a state and the locality of each point,
distances, .poly files."""
from __future__ import annotations

import math

import numpy as np
import shapely

EARTH_R_M = 6371008.8


def haversine_m(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_R_M * np.arcsin(np.sqrt(np.minimum(1.0, a)))


def haversine1(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_R_M * math.asin(math.sqrt(min(1.0, a)))


def assign_points(xs: np.ndarray, ys: np.ndarray, polys, cell: float = 0.05) -> np.ndarray:
    """Index of the first polygon (in list order) that contains each point,
    -1 if none. Points are binned into a grid so each polygon only tests the
    points inside its bounding box; polygons are prepared (fast tests)."""
    n = len(xs)
    res = np.full(n, -1, dtype=np.int32)
    if n == 0 or not len(polys):
        return res
    x0, y0 = float(xs.min()), float(ys.min())
    cx = ((xs - x0) / cell).astype(np.int64)
    cy = ((ys - y0) / cell).astype(np.int64)
    ncx = int(cx.max()) + 1
    ncy = int(cy.max()) + 1
    cid = cy * ncx + cx
    order = np.argsort(cid, kind="stable")
    scid = cid[order]
    for pi, poly in enumerate(polys):
        if poly is None or poly.is_empty:
            continue
        minx, miny, maxx, maxy = poly.bounds
        ix0 = max(0, int((minx - x0) / cell))
        ix1 = min(ncx - 1, int((maxx - x0) / cell))
        iy0 = max(0, int((miny - y0) / cell))
        iy1 = min(ncy - 1, int((maxy - y0) / cell))
        if ix1 < ix0 or iy1 < iy0:
            continue
        parts = []
        for iy in range(iy0, iy1 + 1):
            lo = np.searchsorted(scid, iy * ncx + ix0, "left")
            hi = np.searchsorted(scid, iy * ncx + ix1, "right")
            if hi > lo:
                parts.append(order[lo:hi])
        if not parts:
            continue
        cand = np.concatenate(parts)
        cand = cand[res[cand] == -1]
        if len(cand) == 0:
            continue
        shapely.prepare(poly)
        inside = shapely.contains_xy(poly, xs[cand], ys[cand])
        res[cand[inside]] = pi
    return res


def admin_areas(boundaries, geoms, state_poly) -> tuple[list[int], list[int]]:
    """The counties (admin_level 6) and municipalities (admin_level 8; 7 when the state has no level 8
    at all) of a state: the indexes into boundaries / geoms of the named administrative boundaries
    whose representative point lies in state_poly. Either list may be empty (the District of Columbia
    has neither)."""
    def inside_state(g) -> bool:
        return state_poly.contains(g.representative_point())

    county_idx = [i for i, b in enumerate(boundaries) if b["tags"].get("boundary") == "administrative"
                  and b["tags"].get("admin_level") == "6" and b["tags"].get("name") and inside_state(geoms[i])]
    muni_idx = [i for i, b in enumerate(boundaries) if b["tags"].get("boundary") == "administrative"
                and b["tags"].get("admin_level") == "8" and b["tags"].get("name") and inside_state(geoms[i])]
    if not muni_idx:
        muni_idx = [i for i, b in enumerate(boundaries) if b["tags"].get("admin_level") == "7"
                    and b["tags"].get("name") and inside_state(geoms[i])]
    return county_idx, muni_idx


def outside(poly, a, b) -> bool:
    """True when no part of the straight line from point a to point b (lon, lat) lies inside poly; the
    line may touch or run along poly's outline."""
    line = shapely.LineString([a, b])
    return not shapely.intersects(line, poly) or shapely.touches(line, poly)


def only_in_state(xs, ys, m, c, state_poly) -> np.ndarray:
    """True for each point that lies in no municipality (m < 0) and no county (c < 0) but inside the
    state's outline: such a point is kept with no municipality and no county. Only those points are
    tested against the outline."""
    res = np.zeros(len(xs), dtype=bool)
    free = (m < 0) & (c < 0)
    if free.any():
        res[free] = shapely.contains_xy(state_poly, xs[free], ys[free])
    return res


def locality_codes(m, c, only, n_muni: int, n_county: int) -> tuple[np.ndarray, int]:
    """One locality code per point and the number of codes: the point's municipality (0 .. n_muni - 1),
    else its county (n_muni + 1 + the county's index), else, where only is True, the code of "only in
    the state" (n_muni + 1 + n_county), else -1 (outside the state)."""
    nm = n_muni + 1
    loc = np.where(m >= 0, m, np.where(c >= 0, nm + c, np.where(only, nm + n_county, -1))).astype(np.int64)
    return loc, nm + n_county + 1


def way_portions(widx: np.ndarray, loc: np.ndarray, n_codes: int):
    """The vertices with a locality (loc >= 0) cut into portions of one way in one locality: their
    indexes ordered by way, locality and position, and the start and the end of each portion in that
    order. No such vertex: no portion."""
    kidx = np.flatnonzero(loc >= 0)
    # n_codes is above every code, so this orders by way, then locality (and keeps the vertex order)
    comp = widx[kidx].astype(np.int64) * n_codes + loc[kidx]
    order = np.argsort(comp, kind="stable")
    sidx = kidx[order]
    if not len(sidx):
        none = np.zeros(0, dtype=np.int64)
        return sidx, none, none
    bnd = np.flatnonzero(np.diff(comp[order])) + 1
    return sidx, np.concatenate([[0], bnd]), np.concatenate([bnd, [len(sidx)]])


def read_poly(path: str):
    """Osmosis .poly file -> shapely (Multi)Polygon."""
    rings_outer, rings_holes = [], []
    with open(path, encoding="utf-8") as f:
        lines = [ln.strip() for ln in f]
    i = 1  # first line is the name
    while i < len(lines):
        head = lines[i]
        i += 1
        if head == "END" or head == "":
            continue
        pts = []
        while i < len(lines) and lines[i] != "END":
            parts = lines[i].split()
            if len(parts) >= 2:
                pts.append((float(parts[0]), float(parts[1])))
            i += 1
        i += 1
        (rings_holes if head.startswith("!") else rings_outer).append(pts)
    polys = [shapely.Polygon(r) for r in rings_outer]
    geom = shapely.union_all(polys)
    for h in rings_holes:
        geom = geom.difference(shapely.Polygon(h))
    return geom
