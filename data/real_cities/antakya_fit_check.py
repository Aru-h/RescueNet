#!/usr/bin/env python3
"""Antakya fit check for the RescueNet real-city map format (analysis only).

Question: how well does central Antakya (6 Feb 2023 earthquake) fit the
simulator's sector format (36 x 36 cells of 10 m, at most 256 rectangular
buildings per sector, road network that passes the generator self-test)?

Pipeline (all thresholds are constants near the top of this file):
  a. Zone = lon/lat bounding box of the two Zenodo damage layers, projected to
     UTM 37N (EPSG:32637). It is cut into 360 m squares aligned to the zone's
     south-west corner (smallest UTM x and y of the projected box corners);
     only squares fully inside the (slightly rotated) zone are kept.
  b. Microsoft footprints are loaded (lon/lat prefilter) and joined to damage:
     DAMAGED = overlaps a hand-labelled polygon (intersection >= 25 % of the
     smaller polygon); SEVERITY = damage_lev of the SAR polygon with the
     largest overlap (same 25 % rule), none if no such polygon.
  c. Each square is rasterised to 36 x 36 cells: roads, water, buildings.
  d. Building cells are merged greedily into rectangular blocks (max 8 x 8).
  e. Road checks copy check_roads() of laptop/tools/city_generator_selftest.c.
  f. Per-square table, g. choice of "middle-of-the-road" candidate squares,
  h. PNG pictures (3x3 windows of the candidates, zone overview).

Usage:
  python antakya_fit_check.py [--data-dir DIR] [--roads FILE] [--out DIR]
Needs shapely >= 2, pyproj, pyshp, numpy, pillow. Reads data only; writes only
into --out.
"""
import argparse, csv, gzip, json, math, re, sys, zipfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import shapefile
import shapely
from shapely.geometry import shape, box, Polygon
from shapely import STRtree
from pyproj import Transformer
from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
DEFAULT_DATA = Path("/tmp/claude-0/-home-user-tron-2026-rescue-coordination/"
                    "71033c49-72e5-5614-8a78-95c7c266d918/scratchpad/research/dl")
DEFAULT_ROADS = REPO / "data/real_cities/snapshots/antakya_osm_roads_water_2026-07-15.geojson.gz"
DEFAULT_OUT = REPO / "data/real_cities/antakya_fit"

# ---- simulator constants -------------------------------------------------
GRID = 36            # cells per sector side
CELL = 10.0          # metres
SQUARE = GRID * CELL  # 360 m
MAX_BUILDINGS = 256   # MAX_ENV_BUILDINGS
MAX_BLOCK = 8         # max block side in cells
# ---- method thresholds ---------------------------------------------------
OVERLAP_FRAC = 0.25   # damage join: intersection >= 25 % of the smaller polygon
CELL_COVER = 0.30     # building cell if footprint covers >= 30 % of the cell
URBAN_MIN_FP = 100    # urban square = at least this many footprints
ORPHAN_RADIUS = 3     # footprint whose centroid cell lost to road/water: nearest block within 3 cells
ACCESS_DIST = 2       # block has access if a road cell is within 2 cells
NEAR_LARGEST = 90     # "nearly passes": largest piece >= 90 %
NEAR_LOOSE = 2        # ... at most 2 loose pieces
NEAR_2X2 = 25         # ... at most 25 % of road cells in 2x2 blocks
MIN_DAMAGED_BLOCKS = 10  # candidate: enough work for 10 teams
# road marking: distance (m) from centreline to cell centre; None = only the cells the line passes through
ROAD_WIDTH = {
    "motorway": 6, "trunk": 6, "primary": 6, "secondary": 6,
    "motorway_link": 6, "trunk_link": 6, "primary_link": 6, "secondary_link": 6,
    "tertiary": 4, "tertiary_link": 4, "residential": 4, "unclassified": 4, "living_street": 4,
    "service": None, "track": None, "footway": None, "path": None, "pedestrian": None,
}  # other highway values (steps, cycleway, ...) are ignored
WATER_WIDTH = {"river": 6, "canal": 6}

COLORS = {  # footprint / block colours: 0 none, 1 slight, 2 moderate, 3 severe, 4 hand-labelled without SAR
    0: (200, 205, 200), 1: (245, 215, 60), 2: (240, 140, 30), 3: (200, 30, 30), 4: (200, 40, 200),
}
ROAD_COL, WATER_COL, GRID_COL = (90, 90, 100), (90, 150, 230), (60, 60, 200)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# =========================================================================
# loading
# =========================================================================
def read_shp(path):
    r = shapefile.Reader(str(path))
    names = [f[0] for f in r.fields[1:]]
    geoms, recs, skipped = [], [], 0
    for i in range(len(r)):
        try:
            g = shape(r.shape(i).__geo_interface__)
        except Exception:   # some records have an empty geometry (pyshp refuses them): skip
            skipped += 1
            continue
        if g.is_empty:
            skipped += 1
            continue
        geoms.append(g); recs.append(dict(zip(names, r.record(i))))
    if skipped:
        log(f"  {Path(path).name}: skipped {skipped} empty geometries")
    return geoms, recs, r.bbox


def to_utm(geoms, tf):
    def f(c):
        x, y = tf.transform(c[:, 0], c[:, 1])
        return np.column_stack([x, y])
    arr = shapely.force_2d(np.array(geoms, dtype=object))
    arr = shapely.transform(arr, f)
    bad = ~shapely.is_valid(arr)
    if bad.any():
        arr[bad] = shapely.make_valid(arr[bad])
    return arr


FIRST = re.compile(rb"\[\[\[(-?[\d.]+), (-?[\d.]+)")


def load_msft(files, bbox, margin=0.004):
    x0, y0, x1, y1 = bbox[0] - margin, bbox[1] - margin, bbox[2] + margin, bbox[3] + margin
    out = []
    for fn in files:
        n = 0
        with gzip.open(fn, "rb") as f:
            for line in f:
                m = FIRST.search(line)
                if not m:
                    continue
                lon, lat = float(m.group(1)), float(m.group(2))
                if x0 <= lon <= x1 and y0 <= lat <= y1:
                    out.append(shape(json.loads(line)["geometry"]))
                    n += 1
        log(f"  {Path(fn).name}: {n} footprints in bbox")
    return out


def pair_overlaps(a, b):
    """All pairs (i, j) of intersecting polygons with intersection area and fraction of the smaller one."""
    tree = STRtree(b)
    ai, bi = tree.query(a, predicate="intersects")
    inter = shapely.area(shapely.intersection(a[ai], b[bi]))
    smaller = np.minimum(shapely.area(a[ai]), shapely.area(b[bi]))
    frac = np.where(smaller > 0, inter / np.maximum(smaller, 1e-9), 0)
    return ai, bi, inter, frac


def best_partner(n, ai, bi, inter, frac, minfrac):
    """For every a-index the b-index with the largest intersection among pairs with frac >= minfrac, else -1."""
    best = np.full(n, -1)
    sel = frac >= minfrac
    ai, bi, inter = ai[sel], bi[sel], inter[sel]
    order = np.lexsort((inter, ai))
    best[ai[order]] = bi[order]  # later (larger) entries overwrite earlier ones
    return best


# =========================================================================
# road checks: exact copy of check_roads() in city_generator_selftest.c
# =========================================================================
def road_checks(road):
    """road: bool array [x][y] 36x36. Returns dict with the generator's numbers."""
    seen = np.zeros_like(road, dtype=bool)
    total = biggest = loose = loose_edge = 0
    for x in range(GRID):
        for y in range(GRID):
            if not road[x, y] or seen[x, y]:
                continue
            q = [(x, y)]
            seen[x, y] = True
            head = size = 0
            edge = False
            while head < len(q):
                cx, cy = q[head]; head += 1; size += 1
                edge |= cx in (0, GRID - 1) or cy in (0, GRID - 1)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < GRID and 0 <= ny < GRID and road[nx, ny] and not seen[nx, ny]:
                        seen[nx, ny] = True
                        q.append((nx, ny))
            total += size
            biggest = max(biggest, size)
            if size <= 2:
                loose += 1
                loose_edge += edge   # loose piece touching the square border (may be cut by the sector edge)
    seen[:] = False
    in_blocks = 0
    for x in range(GRID - 1):
        for y in range(GRID - 1):
            if road[x, y] and road[x + 1, y] and road[x, y + 1] and road[x + 1, y + 1]:
                for i in (0, 1):
                    for j in (0, 1):
                        if not seen[x + i, y + j]:
                            seen[x + i, y + j] = True
                            in_blocks += 1
    pct = in_blocks * 100 // total if total else 0     # integer division as in C
    ok_conn = (not total) or biggest * 100 >= total * 95
    return dict(road_cells=total, largest=biggest,
                largest_pct=round(100.0 * biggest / total, 1) if total else 0.0,
                loose=loose, loose_edge=loose_edge, blob_cells=in_blocks, blob_pct=pct,
                blob_pct_exact=round(100.0 * in_blocks / total, 1) if total else 0.0,
                pass_conn=bool(ok_conn), pass_loose=loose == 0, pass_blob=pct <= 20,
                passes=bool(ok_conn and loose == 0 and pct <= 20))


# =========================================================================
# main
# =========================================================================
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_DATA,
                    help="folder with msft/, zenodo/, cems/ (default: the research download folder)")
    ap.add_argument("--roads", type=Path, default=DEFAULT_ROADS, help="OSM roads/water GeoJSON (.gz)")
    ap.add_argument("--road-rule", choices=["hybrid", "box", "centre"], default="hybrid",
                    help="hybrid (default): road cell = the 4-connected cells the centreline passes through, plus cells whose centre "
                         "lies within the class width; box: any part of the cell within the width (roads become 2+ cells wide); "
                         "centre: only cell centres within the width (leaves gaps, disconnects roads). Water uses box unless centre.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory")
    args = ap.parse_args()
    D, OUT = args.data_dir, args.out
    OUT.mkdir(parents=True, exist_ok=True)
    zen = D / "zenodo/2023Turkey_earthquake_data/Building_damage_data"
    tf = Transformer.from_crs(4326, 32637, always_xy=True)

    # ---- a. zone and squares ----
    log("reading damage layers")
    hand_g, hand_r, hb = read_shp(zen / "Visual_interpretation/Antakya_damage.shp")
    sar_g, sar_r, sb = read_shp(zen / "This_study/Global_GBA_Antakya.shp")
    bbox = (min(hb[0], sb[0]), min(hb[1], sb[1]), max(hb[2], sb[2]), max(hb[3], sb[3]))
    cxs, cys = tf.transform([bbox[0], bbox[2], bbox[2], bbox[0]], [bbox[1], bbox[1], bbox[3], bbox[3]])
    zone = Polygon(list(zip(cxs, cys)))
    ox, oy = min(cxs), min(cys)
    NXc = int(math.ceil((max(cxs) - ox) / SQUARE)); NYc = int(math.ceil((max(cys) - oy) / SQUARE))
    kept = np.zeros((NYc, NXc), bool)
    for sy in range(NYc):
        for sx in range(NXc):
            kept[sy, sx] = zone.contains(box(ox + sx * SQUARE, oy + sy * SQUARE, ox + (sx + 1) * SQUARE, oy + (sy + 1) * SQUARE))
    log(f"zone bbox lon/lat {bbox}; candidate grid {NXc}x{NYc}, kept {kept.sum()} squares")
    GW, GH = NXc * GRID, NYc * GRID  # global cell grid

    # ---- b. footprints and damage join ----
    log("loading Microsoft footprints")
    ms_raw = load_msft([D / "msft/Turkey.csv.gz", D / "msft/Syria.csv.gz"], bbox)
    ms = to_utm(ms_raw, tf)
    hand = to_utm(hand_g, tf); sar = to_utm(sar_g, tf)
    sar_lev = np.array([r["damage_lev"] for r in sar_r])
    ms_c = shapely.centroid(ms)
    mcx, mcy = shapely.get_x(ms_c), shapely.get_y(ms_c)
    ms_sx = np.floor((mcx - ox) / SQUARE).astype(int); ms_sy = np.floor((mcy - oy) / SQUARE).astype(int)
    ok = (ms_sx >= 0) & (ms_sx < NXc) & (ms_sy >= 0) & (ms_sy < NYc)
    inzone = np.zeros(len(ms), bool); inzone[ok] = kept[ms_sy[ok], ms_sx[ok]]
    log(f"  footprints loaded {len(ms)}, centroid in kept squares {inzone.sum()}")

    log("joining damage")
    a_h = pair_overlaps(ms, hand)
    a_s = pair_overlaps(ms, sar)
    ms_hand = best_partner(len(ms), a_h[0], a_h[1], a_h[2], a_h[3], OVERLAP_FRAC) >= 0
    ms_sar_idx = best_partner(len(ms), a_s[0], a_s[1], a_s[2], a_s[3], OVERLAP_FRAC)
    ms_sev = np.where(ms_sar_idx >= 0, sar_lev[np.maximum(ms_sar_idx, 0)], 0)   # 0 = no SAR polygon
    # footprint damage code: 0 none, 1 slight, 2 moderate, 3 severe/destroyed, 4 = hand-labelled but no SAR polygon
    fdmg = np.zeros(len(ms), int)
    sev_map = {1: 1, 2: 1, 3: 2, 4: 3}   # damaged footprint with SAR 1 (undamaged) is rated slight
    for i in np.nonzero(ms_hand)[0]:
        fdmg[i] = 4 if ms_sev[i] == 0 else sev_map[int(ms_sev[i])]
    frank = np.where(fdmg == 4, 3, fdmg)   # block rank: hand-only counts as severe (3)

    def in_zone(g):
        c = shapely.centroid(g); sx = np.floor((shapely.get_x(c) - ox) / SQUARE).astype(int); sy = np.floor((shapely.get_y(c) - oy) / SQUARE).astype(int)
        okk = (sx >= 0) & (sx < NXc) & (sy >= 0) & (sy < NYc); z = np.zeros(len(g), bool); z[okk] = kept[sy[okk], sx[okk]]
        return z, sx, sy
    hand_in, hsx, hsy = in_zone(hand); sar_in, ssx, ssy = in_zone(sar)
    h_ms = pair_overlaps(hand, ms)
    h_any = np.zeros(len(hand), bool); h_any[h_ms[0]] = True
    h_match = best_partner(len(hand), h_ms[0], h_ms[1], h_ms[2], h_ms[3], OVERLAP_FRAC) >= 0
    s_ms = pair_overlaps(sar, ms)
    s_any = np.zeros(len(sar), bool); s_any[s_ms[0]] = True
    s_match = best_partner(len(sar), s_ms[0], s_ms[1], s_ms[2], s_ms[3], OVERLAP_FRAC) >= 0
    hs = pair_overlaps(hand, sar)
    hand_sar = best_partner(len(hand), hs[0], hs[1], hs[2], hs[3], OVERLAP_FRAC)
    hand_sar_lev = np.where(hand_sar >= 0, sar_lev[np.maximum(hand_sar, 0)], 0)
    hz, sz = hand_in, sar_in
    unm = hz & ~h_match
    match = {
        "hand_polygons_in_zone": int(hz.sum()),
        "hand_unmatched_25pct": int(unm.sum()),
        "hand_unmatched_25pct_share": round(float(unm.sum() / max(hz.sum(), 1)), 4),
        "hand_no_overlap_at_all": int((hz & ~h_any).sum()),
        "hand_no_overlap_at_all_share": round(float((hz & ~h_any).sum() / max(hz.sum(), 1)), 4),
        "hand_unmatched_by_sar_level": {str(k): int(((hand_sar_lev == k) & unm).sum()) for k in range(5)},
        "hand_all_by_sar_level": {str(k): int(((hand_sar_lev == k) & hz).sum()) for k in range(5)},
        "sar_polygons_in_zone": int(sz.sum()),
        "sar_unmatched_25pct": int((sz & ~s_match).sum()),
        "sar_unmatched_25pct_share": round(float((sz & ~s_match).sum() / max(sz.sum(), 1)), 4),
        "sar_no_overlap_at_all": int((sz & ~s_any).sum()),
        "sar_unmatched_by_level": {str(k): int(((sar_lev == k) & sz & ~s_match).sum()) for k in range(1, 5)},
        "sar_all_by_level": {str(k): int(((sar_lev == k) & sz).sum()) for k in range(1, 5)},
        "ms_footprints_in_zone": int(inzone.sum()),
        "ms_damaged_in_zone": int((ms_hand & inzone).sum()),
        "ms_without_sar_polygon_in_zone": int((inzone & (ms_sar_idx < 0)).sum()),
        "ms_damaged_without_sar_in_zone": int(((fdmg == 4) & inzone).sum()),
        "ms_damaged_with_sar_level1_in_zone": int((ms_hand & (ms_sev == 1) & inzone).sum()),
        "ms_not_damaged_but_sar_severe_in_zone": int((~ms_hand & (ms_sev == 4) & inzone).sum()),
        "ms_not_damaged_but_sar_moderate_in_zone": int((~ms_hand & (ms_sev == 3) & inzone).sum()),
        "ms_sar_level_counts_in_zone": {str(k): int(((ms_sev == k) & inzone).sum()) for k in range(5)},
    }
    hm = h_ms[3] >= OVERLAP_FRAC
    cnt = np.bincount(h_ms[0][hm], minlength=len(hand))
    match["hand_polygons_matching_2plus_ms"] = int(((cnt >= 2) & hz).sum())
    log("  match:", json.dumps({k: v for k, v in match.items() if "share" in k}))

    # ---- c. rasterise ----
    log("rasterising roads, water, buildings")
    road = np.zeros((GH, GW), bool); water = np.zeros((GH, GW), bool)
    ci = ox + (np.arange(GW) + 0.5) * CELL; cj = oy + (np.arange(GH) + 0.5) * CELL
    CX, CY = np.meshgrid(ci, cj)   # [j, i]
    roads_json = json.load(gzip.open(args.roads, "rt"))
    road_lines = []
    wide = defaultdict(list); thin = []; wlines = []; wpoly = []
    for f in roads_json["features"]:
        p = f["properties"]; g = f["geometry"]
        if g["type"] != "LineString":
            continue
        pts = np.array(g["coordinates"])
        x, y = tf.transform(pts[:, 0], pts[:, 1])
        line = shapely.LineString(np.column_stack([x, y]))
        hw = p.get("highway"); ww = p.get("waterway")
        if hw in ROAD_WIDTH:
            if ROAD_WIDTH[hw]:
                wide[ROAD_WIDTH[hw]].append(line)
            else:
                thin.append(line)
            road_lines.append((hw, line))
        elif ww in WATER_WIDTH:
            wlines.append(line); wide["w%d" % WATER_WIDTH[ww]].append(line)
        elif p.get("natural") == "water":
            if line.is_closed and len(pts) >= 4:
                wpoly.append(Polygon(line))
            else:
                wlines.append(line); wide["w6"].append(line)
    # keptcell mask first (needed to limit the work of the box rule)
    keptcell = np.kron(kept, np.ones((GRID, GRID), bool))
    kj, ki = np.nonzero(keptcell)
    cell_boxes = shapely.box(ox + ki * CELL, oy + kj * CELL, ox + (ki + 1) * CELL, oy + (kj + 1) * CELL)

    def mark(geom, r, rule):
        """cells within r metres of geom. 'centre': cell centre within r. 'box': any part of the cell within r."""
        shapely.prepare(geom)
        if rule == "centre":
            return shapely.contains_xy(geom, CX, CY)
        m = np.zeros((GH, GW), bool)
        m[kj, ki] = shapely.intersects(geom, cell_boxes)
        return m
    for key, lines in wide.items():
        if isinstance(key, str):
            continue
        road |= mark(shapely.union_all(shapely.buffer(np.array(lines, dtype=object), key)), key, "centre" if args.road_rule == "hybrid" else args.road_rule)
    centreline = thin + ([l for k, ls in wide.items() if not isinstance(k, str) for l in ls] if args.road_rule == "hybrid" else [])
    for line in centreline:   # cells the line passes through (sampled every metre), made 4-connected
        c = shapely.get_coordinates(shapely.segmentize(line, 1.0))
        ii = np.floor((c[:, 0] - ox) / CELL).astype(int); jj = np.floor((c[:, 1] - oy) / CELL).astype(int)
        m = (ii >= 0) & (ii < GW) & (jj >= 0) & (jj < GH)
        road[jj[m], ii[m]] = True
        for t in range(1, len(ii)):   # diagonal step between samples: also mark the horizontal neighbour so cells touch by an edge
            if ii[t] != ii[t - 1] and jj[t] != jj[t - 1] and 0 <= ii[t] < GW and 0 <= jj[t - 1] < GH and 0 <= ii[t - 1] < GW and 0 <= jj[t] < GH:
                road[jj[t - 1], ii[t]] = True
    wrule = "centre" if args.road_rule == "centre" else "box"
    if wide.get("w6"):
        geom = shapely.union_all(shapely.buffer(np.array(wide["w6"], dtype=object), 6))
        water |= mark(geom, 6, wrule)
    for pg in wpoly:
        water |= mark(pg, 0, wrule)
    water &= ~road   # roads win over water (bridges stay roads)

    bcell = np.zeros((GH, GW), bool)
    cover_min = CELL_COVER * CELL * CELL
    cen_i = np.floor((mcx - ox) / CELL).astype(int); cen_j = np.floor((mcy - oy) / CELL).astype(int)
    bounds = shapely.bounds(ms)
    for k in range(len(ms)):
        i0 = max(int(math.floor((bounds[k, 0] - ox) / CELL)), 0); i1 = min(int(math.floor((bounds[k, 2] - ox) / CELL)), GW - 1)
        j0 = max(int(math.floor((bounds[k, 1] - oy) / CELL)), 0); j1 = min(int(math.floor((bounds[k, 3] - oy) / CELL)), GH - 1)
        if i0 > i1 or j0 > j1:
            continue
        ii, jj = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1))
        boxes = shapely.box(ox + ii * CELL, oy + jj * CELL, ox + (ii + 1) * CELL, oy + (jj + 1) * CELL)
        area = shapely.area(shapely.intersection(ms[k], boxes))
        sel = area >= cover_min
        bcell[jj[sel], ii[sel]] = True
        if 0 <= cen_i[k] < GW and 0 <= cen_j[k] < GH:
            bcell[cen_j[k], cen_i[k]] = True
    bcell &= ~road & ~water
    road &= keptcell; water &= keptcell; bcell &= keptcell

    # ---- d. blocks ----
    log("merging blocks")
    gblock = np.full((GH, GW), -1, np.int32)
    blocks = []
    for sy in range(NYc):
        for sx in range(NXc):
            if not kept[sy, sx]:
                continue
            gi0, gj0 = sx * GRID, sy * GRID
            b = bcell[gj0:gj0 + GRID, gi0:gi0 + GRID]
            used = np.zeros((GRID, GRID), bool)
            for j in range(GRID):
                for i in range(GRID):
                    if not b[j, i] or used[j, i]:
                        continue
                    w = 1
                    while w < MAX_BLOCK and i + w < GRID and b[j, i + w] and not used[j, i + w]:
                        w += 1
                    h = 1
                    while h < MAX_BLOCK and j + h < GRID and b[j + h, i:i + w].all() and not used[j + h, i:i + w].any():
                        h += 1
                    used[j:j + h, i:i + w] = True
                    bid = len(blocks)
                    gblock[gj0 + j:gj0 + j + h, gi0 + i:gi0 + i + w] = bid
                    blocks.append(dict(sx=sx, sy=sy, i=gi0 + i, j=gj0 + j, w=w, h=h, n=0, dmg=0, ndam=0))
    log(f"  {len(blocks)} blocks")
    lost = Counter()
    fp_block = np.full(len(ms), -1)
    reassigned = 0
    idx_in = np.nonzero(inzone)[0]
    for k in idx_in:
        i, j = cen_i[k], cen_j[k]
        bid = gblock[j, i]
        if bid < 0:   # centroid cell is road/water: nearest block cell of the same square within radius
            sx, sy = ms_sx[k], ms_sy[k]
            best = None
            for dj in range(-ORPHAN_RADIUS, ORPHAN_RADIUS + 1):
                for di in range(-ORPHAN_RADIUS, ORPHAN_RADIUS + 1):
                    jj, ii = j + dj, i + di
                    if 0 <= jj < GH and 0 <= ii < GW and gblock[jj, ii] >= 0:
                        bb = blocks[gblock[jj, ii]]
                        if bb["sx"] == sx and bb["sy"] == sy:
                            d = di * di + dj * dj
                            if best is None or d < best[0]:
                                best = (d, gblock[jj, ii])
            if best is None:
                lost[(sx, sy)] += 1
                continue
            bid = best[1]; reassigned += 1
        fp_block[k] = bid
        bl = blocks[bid]; bl["n"] += 1
        if fdmg[k]:
            bl["ndam"] += 1
        bl["dmg"] = max(bl["dmg"], int(frank[k]))

    # ---- copernicus cross-check ----
    log("Copernicus")
    zc = zipfile.ZipFile(D / "cems/EMSR648_AOI11_GRA_MONIT01_r1_RTP01_v2_vector.zip")
    cj_ = json.loads(zc.read("EMSR648_AOI11_GRA_MONIT01_builtUpA_r1_v2.json"))
    cems_g = to_utm([shape(f["geometry"]) for f in cj_["features"]], tf)
    cems_grade = [f["properties"].get("damage_gra") for f in cj_["features"]]
    cems_by_sq = defaultdict(Counter)
    keys = [(sx, sy) for sy in range(NYc) for sx in range(NXc) if kept[sy, sx]]
    sq_box = np.array([box(ox + sx * SQUARE, oy + sy * SQUARE, ox + (sx + 1) * SQUARE, oy + (sy + 1) * SQUARE) for sx, sy in keys], dtype=object)
    qi, qk = STRtree(cems_g).query(sq_box, predicate="intersects")
    for a_, b_ in zip(qi, qk):
        cems_by_sq[keys[a_]][cems_grade[b_]] += 1
    pts = ms_c[idx_in]
    ci_, pi_ = STRtree(pts).query(cems_g, predicate="contains")
    cems_cross = defaultdict(lambda: [0, 0]); seen_pt = set()
    for c_, p_ in zip(ci_, pi_):
        if p_ in seen_pt:
            continue
        seen_pt.add(p_)
        g = cems_grade[c_]; cems_cross[g][0] += 1; cems_cross[g][1] += int(ms_hand[idx_in[p_]])
    cems_cross = {g: dict(footprints=v[0], hand_damaged=v[1], share=round(v[1] / v[0], 3)) for g, v in cems_cross.items()}
    cems_total = Counter(cems_grade)

    # ---- e/f. per-square table ----
    log("per-square checks")
    sq_rows = []; sq_res = {}
    sar_sq = Counter(); hand_sq = Counter()
    for k in np.nonzero(sz)[0]:
        sar_sq[(ssx[k], ssy[k])] += 1
    for k in np.nonzero(hz)[0]:
        hand_sq[(hsx[k], hsy[k])] += 1
    fp_by_sq = defaultdict(list)
    for k in idx_in:
        fp_by_sq[(ms_sx[k], ms_sy[k])].append(k)
    blocks_by_sq = defaultdict(list)
    for bid, b in enumerate(blocks):
        blocks_by_sq[(b["sx"], b["sy"])].append(bid)
    for (sx, sy) in keys:
        gi0, gj0 = sx * GRID, sy * GRID
        r = road[gj0:gj0 + GRID, gi0:gi0 + GRID]
        rc = road_checks(r.T.copy())    # [x][y]
        bl = [blocks[b] for b in blocks_by_sq[(sx, sy)]]
        acc = 0
        for b in bl:
            li, lj = b["i"] - gi0, b["j"] - gj0
            win = r[max(lj - ACCESS_DIST, 0):min(lj + b["h"] + ACCESS_DIST, GRID), max(li - ACCESS_DIST, 0):min(li + b["w"] + ACCESS_DIST, GRID)]
            acc += bool(win.any())
        fps = fp_by_sq[(sx, sy)]
        lv = Counter(int(ms_sev[k]) for k in fps)
        dm = Counter(int(fdmg[k]) for k in fps)
        cg = cems_by_sq.get((sx, sy), Counter())
        row = dict(
            id=f"c{sx}_r{sy}", sx=sx, sy=sy,
            footprints=len(fps), sar_outlines=sar_sq[(sx, sy)], hand_polygons=hand_sq[(sx, sy)],
            damaged_footprints=sum(1 for k in fps if fdmg[k]),
            fp_sar_none=lv[0], fp_sar1=lv[1], fp_sar2=lv[2], fp_sar3=lv[3], fp_sar4=lv[4],
            dmg_slight=dm[1], dmg_moderate=dm[2], dmg_severe=dm[3], dmg_hand_only=dm[4],
            building_cells=int(bcell[gj0:gj0 + GRID, gi0:gi0 + GRID].sum()),
            blocks=len(bl), over_256=len(bl) > MAX_BUILDINGS,
            damaged_blocks=sum(1 for b in bl if b["ndam"]),
            heavy_blocks=sum(1 for b in bl if b["dmg"] >= 2),
            severe_blocks=sum(1 for b in bl if b["dmg"] >= 3),
            footprints_lost=lost[(sx, sy)],
            road_cells=rc["road_cells"], largest_road_pct=rc["largest_pct"], loose_pieces=rc["loose"], loose_at_edge=rc["loose_edge"],
            blob_pct=rc["blob_pct"], blob_pct_exact=rc["blob_pct_exact"],
            pass_conn=rc["pass_conn"], pass_loose=rc["pass_loose"], pass_blob=rc["pass_blob"], roads_pass=rc["passes"],
            access_pct=round(100.0 * acc / len(bl), 1) if bl else 0.0,
            water_cells=int(water[gj0:gj0 + GRID, gi0:gi0 + GRID].sum()),
            cems_no_damage=cg["No visible damage"], cems_possibly=cg["Possibly damaged"],
            cems_damaged=cg["Damaged"], cems_destroyed=cg["Destroyed"],
        )
        row["urban"] = row["footprints"] >= URBAN_MIN_FP
        sq_rows.append(row); sq_res[(sx, sy)] = row
    with open(OUT / "antakya_squares.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sq_rows[0])); w.writeheader(); w.writerows(sq_rows)

    # ---- g. candidates ----
    urban = [r for r in sq_rows if r["urban"]]
    med_fp = float(np.median([r["footprints"] for r in urban])); med_db = float(np.median([r["damaged_blocks"] for r in urban]))

    def window(r):
        return [sq_res.get((r["sx"] + dx, r["sy"] + dy)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]

    def near(r):
        return r["largest_road_pct"] >= NEAR_LARGEST and r["loose_pieces"] <= NEAR_LOOSE and r["blob_pct"] <= NEAR_2X2

    cand = []
    for r in urban:
        if any(x is None for x in window(r)):
            continue
        if r["over_256"] or r["damaged_blocks"] < MIN_DAMAGED_BLOCKS or not (r["roads_pass"] or near(r)):
            continue
        score = abs(r["footprints"] - med_fp) / med_fp + abs(r["damaged_blocks"] - med_db) / max(med_db, 1) + (0 if r["roads_pass"] else 0.25)
        cand.append((score, r))
    cand.sort(key=lambda t: t[0])
    chosen = []
    for s, r in cand:    # windows must not overlap: squares at least 3 apart (Chebyshev)
        if all(max(abs(r["sx"] - c["sx"]), abs(r["sy"] - c["sy"])) >= 3 for _, c in chosen):
            chosen.append((s, r))
        if len(chosen) == 3:
            break
    cand_out = []
    for rank, (s, r) in enumerate(chosen, 1):
        ws = window(r)
        cand_out.append(dict(rank=rank, score=round(s, 3), square=r, window_pass=sum(1 for x in ws if x["roads_pass"]),
                             window_totals=dict(footprints=sum(x["footprints"] for x in ws), damaged_footprints=sum(x["damaged_footprints"] for x in ws),
                                                blocks=sum(x["blocks"] for x in ws), damaged_blocks=sum(x["damaged_blocks"] for x in ws),
                                                squares_over_256=sum(1 for x in ws if x["over_256"]),
                                                squares_roads_pass=sum(1 for x in ws if x["roads_pass"]))))
    top10 = [dict(id=r["id"], score=round(s, 3), footprints=r["footprints"], damaged_blocks=r["damaged_blocks"], blocks=r["blocks"], roads_pass=r["roads_pass"]) for s, r in cand[:10]]

    def dist(vals):
        v = np.array(vals, float)
        return dict(median=float(np.median(v)), p90=float(np.percentile(v, 90)), max=float(v.max()), min=float(v.min()), mean=round(float(v.mean()), 1))
    fail_reasons = Counter(); ur_fail = Counter()
    for rows, cnt_ in ((sq_rows, fail_reasons), (urban, ur_fail)):
        for r in rows:
            if not r["pass_conn"]: cnt_["largest piece < 95 %"] += 1
            if not r["pass_loose"]: cnt_["loose piece of 1-2 cells"] += 1
            if not r["pass_blob"]: cnt_["more than 20 % in 2x2 blocks"] += 1
    corr = float(np.corrcoef([r["footprints"] for r in sq_rows], [r["sar_outlines"] for r in sq_rows])[0, 1])
    summary = dict(
        zone=dict(lonlat_bbox=bbox, utm_origin=[ox, oy], grid=[NXc, NYc], squares_kept=int(kept.sum()), squares_dropped_partial=int(NXc * NYc - kept.sum())),
        thresholds=dict(road_rule=args.road_rule, overlap_frac=OVERLAP_FRAC, cell_cover=CELL_COVER, urban_min_footprints=URBAN_MIN_FP, orphan_radius=ORPHAN_RADIUS, access_dist=ACCESS_DIST,
                        near_largest=NEAR_LARGEST, near_loose=NEAR_LOOSE, near_2x2=NEAR_2X2, min_damaged_blocks=MIN_DAMAGED_BLOCKS, max_block=MAX_BLOCK),
        match=match,
        counts=dict(squares=len(sq_rows), urban=len(urban), footprints=int(inzone.sum()), sar_outlines=int(sz.sum()), hand_polygons=int(hz.sum()),
                    blocks_total=len(blocks), footprints_lost_total=int(sum(lost.values())), footprints_reassigned_to_nearby_block=reassigned,
                    footprint_vs_sar_corr=round(corr, 3), footprints_vs_sar_ratio=round(float(inzone.sum() / max(sz.sum(), 1)), 3)),
        urban_distributions={k: dist([r[k] for r in urban]) for k in ("footprints", "sar_outlines", "blocks", "damaged_blocks", "heavy_blocks", "severe_blocks", "damaged_footprints", "road_cells", "access_pct", "water_cells")},
        all_distributions={k: dist([r[k] for r in sq_rows]) for k in ("footprints", "blocks", "damaged_blocks")},
        over_256_all=sum(r["over_256"] for r in sq_rows), over_256_urban=sum(r["over_256"] for r in urban),
        roads=dict(pass_all=sum(r["roads_pass"] for r in sq_rows), pass_urban=sum(r["roads_pass"] for r in urban),
                   near_urban=sum(1 for r in urban if not r["roads_pass"] and near(r)),
                   fail_reasons_all=dict(fail_reasons), fail_reasons_urban=dict(ur_fail),
                   only_loose_fail_all=sum(1 for r in sq_rows if (not r["roads_pass"]) and r["pass_conn"] and r["pass_blob"]),
                   loose_pieces_urban_total=sum(r["loose_pieces"] for r in urban), loose_at_edge_urban_total=sum(r["loose_at_edge"] for r in urban),
                   no_roads_all=sum(1 for r in sq_rows if r["road_cells"] == 0),
                   blob_pct_urban=dist([r["blob_pct"] for r in urban]), largest_pct_urban=dist([r["largest_road_pct"] for r in urban]),
                   loose_urban=dist([r["loose_pieces"] for r in urban])),
        medians_urban=dict(footprints=med_fp, damaged_blocks=med_db),
        copernicus=dict(total_by_grade=dict(cems_total), footprint_hand_damaged_share_by_cems_grade=cems_cross,
                        squares_touching_any_cems_polygon=sum(1 for r in sq_rows if r["cems_no_damage"] + r["cems_possibly"] + r["cems_damaged"] + r["cems_destroyed"])),
        candidates=cand_out, top10_ranked=top10, eligible_candidates=len(cand),
    )
    json.dump(summary, open(OUT / "antakya_summary.json", "w"), indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))

    # ---- h. pictures ----
    log("pictures")
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 13); fontb = ImageFont.truetype("DejaVuSans-Bold.ttf", 15); fonts = ImageFont.truetype("DejaVuSans.ttf", 11)
    except Exception:
        font = fontb = fonts = ImageFont.load_default()
    PX = 6   # pixels per cell -> 0.6 px/m
    S = PX / CELL
    W = 3 * GRID * PX
    for c in cand_out:
        sqr = c["square"]; sx0, sy0 = sqr["sx"] - 1, sqr["sy"] - 1
        x_org, y_org = ox + sx0 * SQUARE, oy + sy0 * SQUARE
        wbox = box(x_org - 20, y_org - 20, x_org + 1100, y_org + 1100)

        def px(x, y):
            return ((x - x_org) * S, W - (y - y_org) * S)
        panel_l = Image.new("RGB", (W, W), (250, 250, 247)); dl = ImageDraw.Draw(panel_l)
        for pg in wpoly:
            if shapely.intersects(pg, wbox):
                dl.polygon([px(*p) for p in pg.exterior.coords], fill=(190, 215, 245))
        for line in wlines:
            if shapely.intersects(line, wbox):
                dl.line([px(*p) for p in line.coords], fill=WATER_COL, width=4)
        for hw, line in road_lines:
            if shapely.intersects(line, wbox):
                dl.line([px(*p) for p in line.coords], fill=ROAD_COL, width=3 if ROAD_WIDTH[hw] else 1)
        sel = np.nonzero((mcx >= x_org) & (mcx <= x_org + 1080) & (mcy >= y_org) & (mcy <= y_org + 1080))[0]
        for k in sel:
            if ms[k].geom_type == "Polygon":
                dl.polygon([px(*p) for p in ms[k].exterior.coords], fill=COLORS[int(fdmg[k])], outline=(70, 70, 70))
        for hw, line in road_lines:   # thin centre line on top of footprints
            if ROAD_WIDTH[hw] and shapely.intersects(line, wbox):
                dl.line([px(*p) for p in line.coords], fill=ROAD_COL, width=1)
        panel_r = Image.new("RGB", (W, W), (250, 250, 247)); dr = ImageDraw.Draw(panel_r)
        gi_org, gj_org = sx0 * GRID, sy0 * GRID
        for jj in range(3 * GRID):
            for ii in range(3 * GRID):
                gx, gy = gi_org + ii, gj_org + jj
                if 0 <= gx < GW and 0 <= gy < GH:
                    col = ROAD_COL if road[gy, gx] else WATER_COL if water[gy, gx] else None
                    if col:
                        dr.rectangle([ii * PX, W - (jj + 1) * PX, (ii + 1) * PX - 1, W - jj * PX - 1], fill=col)
        for b in blocks:
            if sx0 <= b["sx"] <= sx0 + 2 and sy0 <= b["sy"] <= sy0 + 2:
                ii, jj = b["i"] - gi_org, b["j"] - gj_org
                dr.rectangle([ii * PX, W - (jj + b["h"]) * PX, (ii + b["w"]) * PX - 1, W - jj * PX - 1], fill=COLORS[b["dmg"]], outline=(60, 60, 60))
        for d in (dl, dr):
            for t in range(4):
                d.line([(t * GRID * PX, 0), (t * GRID * PX, W)], fill=GRID_COL, width=1)
                d.line([(0, t * GRID * PX), (W, t * GRID * PX)], fill=GRID_COL, width=1)
            for dy in range(3):
                for dx in range(3):
                    s = sq_res.get((sx0 + dx, sy0 + dy))
                    if s:
                        d.text((dx * GRID * PX + 3, W - (dy + 1) * GRID * PX + 2), s["id"] + ("" if s["roads_pass"] else " roads fail") + (" >256" if s["over_256"] else ""), fill=(20, 20, 140), font=fonts)
        H0, H1 = 30, 52
        img = Image.new("RGB", (2 * W + 30, H0 + W + H1), (255, 255, 255)); d = ImageDraw.Draw(img)
        d.text((10, 6), f"Candidate {c['rank']}: {sqr['id']} (centre)  footprints {sqr['footprints']}, blocks {sqr['blocks']}, damaged blocks {sqr['damaged_blocks']}; 3x3 window: {c['window_pass']}/9 pass roads, {c['window_totals']['damaged_blocks']} damaged blocks", fill=(0, 0, 0), font=fontb)
        img.paste(panel_l, (10, H0)); img.paste(panel_r, (W + 20, H0))
        d.text((10, H0 + W + 4), "left: real footprints by damage, OSM roads/water, 360 m grid      right: 10 m cells (roads, water, blocks by worst damage). North up.", fill=(0, 0, 0), font=font)
        lx = 10
        for key, name in ((0, "no damage"), (1, "slight"), (2, "moderate"), (3, "severe/destroyed"), (4, "hand-labelled, no SAR (block: severe)")):
            d.rectangle([lx, H0 + W + 28, lx + 14, H0 + W + 40], fill=COLORS[key], outline=(60, 60, 60)); d.text((lx + 19, H0 + W + 26), name, fill=(0, 0, 0), font=font)
            lx += 40 + int(d.textlength(name, font=font))
        d.rectangle([lx, H0 + W + 28, lx + 14, H0 + W + 40], fill=ROAD_COL); d.text((lx + 19, H0 + W + 26), "road", fill=(0, 0, 0), font=font); lx += 70
        d.rectangle([lx, H0 + W + 28, lx + 14, H0 + W + 40], fill=WATER_COL); d.text((lx + 19, H0 + W + 26), "water", fill=(0, 0, 0), font=font)
        img = img.quantize(colors=48, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        img.save(OUT / f"candidate{c['rank']}_{sqr['id']}.png", optimize=True)

    CS = 44
    ov = Image.new("RGB", (max(NXc * CS + 40, 860), NYc * CS + 130), (255, 255, 255)); d = ImageDraw.Draw(ov)
    mx = max(r["damaged_blocks"] for r in sq_rows)

    def ramp(v):
        t = v / mx
        return (int(255 - 40 * t), int(245 - 215 * t), int(225 - 200 * t))
    d.text((20, 6), f"Antakya zone: damaged blocks per 360 m square (max {mx}); c<x>_r<y>: x from west, y from south", fill=(0, 0, 0), font=fontb)
    for (sx, sy), r in sq_res.items():
        x0, y0 = 20 + sx * CS, 34 + (NYc - 1 - sy) * CS
        d.rectangle([x0, y0, x0 + CS - 1, y0 + CS - 1], fill=ramp(r["damaged_blocks"]), outline=(120, 120, 120))
        d.text((x0 + 3, y0 + 3), str(r["damaged_blocks"]), fill=(0, 0, 0), font=font)
        d.text((x0 + 3, y0 + 18), f"{r['footprints']}", fill=(60, 60, 60), font=fonts)
        if not r["roads_pass"]:
            d.line([(x0 + 3, y0 + CS - 5), (x0 + CS - 4, y0 + CS - 5)], fill=(0, 0, 200), width=2)
        if r["over_256"]:
            d.text((x0 + CS - 14, y0 + 3), ">", fill=(200, 0, 0), font=font)
    for c in cand_out:
        sq = c["square"]; x0, y0 = 20 + sq["sx"] * CS, 34 + (NYc - 1 - sq["sy"]) * CS
        for t in range(3):
            d.rectangle([x0 - t, y0 - t, x0 + CS - 1 + t, y0 + CS - 1 + t], outline=(0, 120, 0))
        d.rectangle([x0 + CS - 16, y0 + CS - 18, x0 + CS - 1, y0 + CS - 1], fill=(0, 120, 0)); d.text((x0 + CS - 12, y0 + CS - 17), str(c["rank"]), fill=(255, 255, 255), font=font)
    ly = 34 + NYc * CS + 8
    d.text((20, ly), "in each square: damaged blocks (top), footprints (below). Blue underline: roads fail the generator checks. Red >: over 256 blocks.", fill=(0, 0, 0), font=font)
    d.text((20, ly + 20), "Green frame + number: candidates 1-3. Darker red = more damaged blocks. Blank = outside the zone.", fill=(0, 0, 0), font=font)
    for t in range(0, 101, 5):
        d.rectangle([20 + t * 3, ly + 48, 20 + t * 3 + 3, ly + 62], fill=ramp(mx * t / 100))
    d.text((20, ly + 66), "0", fill=(0, 0, 0), font=font); d.text((300, ly + 66), str(mx), fill=(0, 0, 0), font=font)
    ov = ov.quantize(colors=48, dither=Image.Dither.NONE)
    ov.save(OUT / "overview_damaged_blocks.png", optimize=True)
    log("done")
    print(json.dumps({k: summary[k] for k in ("counts", "medians_urban", "over_256_urban", "roads")}, indent=1, default=str))


if __name__ == "__main__":
    main()
