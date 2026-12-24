#!/usr/bin/env python3
"""Turn one 360 m square of central Antakya into a sector the simulator can run (docs/REQUIREMENTS.md section 6a, R1-R6).

  python3 data/real_cities/fetch.py --only antakya          the raw data (about 620 MB, once)
  python3 data/real_cities/import_antakya.py c8_r10         writes maps/antakya_c8_r10.map and .json
  python3 data/real_cities/import_antakya.py c8_r10 --city  that square and the eight around it, and maps/antakya_3x3.city.json

Squares are the fit check's (antakya_fit_check.py, ANTAKYA_FIT.md), and so are the rules for roads, footprints and
damage; blocks differ (one a building, see below). The .map is what the simulator reads (format: laptop/world_map.c); the .json is for the page and for checking:
the real outlines, where every number comes from, and what was assumed. Rows run north to south, as on the screen.

Needs shapely >= 2, pyproj, pyshp and numpy. The same input always gives the same files.
"""
import argparse
import functools
import gzip
import json
import math
import os
import sys
import zipfile
from collections import Counter, deque
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import Polygon, box

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from antakya_fit_check import (CELL, GRID, MAX_BLOCK, MAX_BUILDINGS, ORPHAN_RADIUS, OVERLAP_FRAC, ROAD_WIDTH,  # noqa: E402
                               SQUARE, WATER_WIDTH, best_partner, load_msft, pair_overlaps, read_shp, road_checks, to_utm)

DEFAULT_DATA = Path(os.environ.get('RESCUENET_REAL_CITIES', Path.home() / '.cache/rescuenet/real_cities'))
OSM = HERE / 'snapshots/antakya_osm_roads_water_2026-07-15.geojson.gz'
HAND = '2023Turkey_earthquake_data/Building_damage_data/Visual_interpretation/Antakya_damage'
SAR = '2023Turkey_earthquake_data/Building_damage_data/This_study/Global_GBA_Antakya'

# the mainshock: USGS us6000jllz, M7.8, 6 Feb 2023 01:17:34 UTC
QUAKE = (37.014, 37.226, 78)
# damage on the simulator's 0-100 scale, one value inside each class of the page's legend (25 / 50 / 75)
DAMAGE = {0: 0, 1: 35, 2: 60, 3: 85}
DAMAGE_NAME = {0: 'none', 1: 'slight', 2: 'moderate', 3: 'severe'}
SAR_TO_CLASS = {0: 3, 1: 1, 2: 1, 3: 2, 4: 3}      # of a hand-labelled building; 0 = no radar estimate, taken as severe
ROAD_CLASS = {'motorway': 4, 'trunk': 4, 'primary': 4, 'secondary': 3, 'tertiary': 3, 'residential': 2, 'unclassified': 2,
              'living_street': 2, 'service': 1, 'track': 1, 'footway': 1, 'path': 1, 'pedestrian': 1}
STOREY_M = 3.0
DEFAULT_FLOORS = 4        # where no height is known: "two to five stories" were the most damaged (Karakale et al.)
DEBRIS_REACH = 5.0        # m from a severe building's wall that its rubble is taken to reach
DEBRIS_SHARE = 0.5        # a street cell is blocked when that covers at least this much of it
APART = 14                # cells (city-block) an assembly point should be from the others
ZONES = 10


def log(*a):
    print(*a, file=sys.stderr, flush=True)


@functools.lru_cache(None)
def layer(data, name):
    """One shapefile of the damage archive, unpacked beside it on first use."""
    out = data / 'antakya_layers'
    if not (out / f'{name}.shp').exists():
        with zipfile.ZipFile(data / '2023Turkey_earthquake_data.zip') as z:
            for m in z.namelist():
                if m.rsplit('.', 1)[0] == name:
                    z.extract(m, out)
    return read_shp(out / f'{name}.shp')


def cells_of_line(line, x0, y0):
    """The cells a line passes through, made 4-connected (the fit check's rule), as (col, row from the south)."""
    c = shapely.get_coordinates(shapely.segmentize(line, 1.0))
    ii = np.floor((c[:, 0] - x0) / CELL).astype(int)
    jj = np.floor((c[:, 1] - y0) / CELL).astype(int)
    out = set(zip(ii.tolist(), jj.tolist()))
    for t in range(1, len(ii)):
        if ii[t] != ii[t - 1] and jj[t] != jj[t - 1]:
            out.add((int(ii[t]), int(jj[t - 1])))
    return {(i, j) for i, j in out if 0 <= i < GRID and 0 <= j < GRID}


def flood(free, start):
    seen, q = {start: 0}, deque([start])
    while q:
        i, j = q.popleft()
        for n in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if n in free and n not in seen:
                seen[n] = seen[(i, j)] + 1
                q.append(n)
    return seen


@functools.lru_cache(None)
def osm():
    return json.load(gzip.open(OSM, 'rt'))['features']


def raster(x0, y0, tf, near):
    """One square's streets and water on its cells: ({cell: class}, {water cell}, [(class, line)], [water shape])."""
    road, water, lines, rivers = {}, set(), [], []
    grid_boxes = {(i, j): box(x0 + i * CELL, y0 + j * CELL, x0 + (i + 1) * CELL, y0 + (j + 1) * CELL) for i in range(GRID) for j in range(GRID)}
    mid = {c: shapely.Point(x0 + (c[0] + .5) * CELL, y0 + (c[1] + .5) * CELL) for c in grid_boxes}
    for f in osm():
        p, g = f['properties'], f['geometry']
        if g['type'] != 'LineString':
            continue
        pts = np.array(g['coordinates'])
        line = shapely.LineString(np.column_stack(tf.transform(pts[:, 0], pts[:, 1])))
        if not line.intersects(near):
            continue
        hw = p.get('highway')
        if hw in ROAD_WIDTH:
            cls = ROAD_CLASS[hw.removesuffix('_link')]
            cells = cells_of_line(line, x0, y0)
            if ROAD_WIDTH[hw]:
                cells |= {c for c, m in mid.items() if m.distance(line) < ROAD_WIDTH[hw]}
            for c in cells:
                road[c] = max(road.get(c, 0), cls)
            lines.append((cls, line))
        elif p.get('waterway') in WATER_WIDTH or p.get('natural') == 'water':
            area = Polygon(line) if p.get('natural') == 'water' and line.is_closed and len(pts) >= 4 else line.buffer(6)
            water |= {c for c, b in grid_boxes.items() if b.intersects(area)}
            rivers.append(area)
    return road, water, lines, rivers


def as_grid(road):
    grid = np.zeros((GRID, GRID), bool)
    for c in road:
        grid[c] = True
    return grid


def thin(roads, x0, y0, lines):
    """Streets of several squares, {(sx, sy): {cell: class}}, with the solid patches made one cell wide in every square
    that fails the 2 x 2 rule. On a 10 m grid a wide road or a dual carriageway becomes a patch. A cell goes only if the
    streets around it stay joined without it, the least important and the farthest from its street's centreline first.
    All squares are thinned together, so streets still meet at the borders. (x0, y0): the corner of square (0, 0)."""
    whole = {(sx * GRID + i, sy * GRID + j): v for (sx, sy), r in roads.items() for (i, j), v in r.items()}
    todo = {k for k, r in roads.items() if not road_checks(as_grid(r))['pass_blob']}
    around = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]

    def spare(c):
        i, j = c
        if not any(all((i + a + u, j + b + v) in whole for u in (0, 1) for v in (0, 1)) for a in (0, -1) for b in (0, -1)):
            return False                                            # not in a 2 x 2 patch
        n = [(i + a, j + b) in whole for a, b in around]
        return sum(n[t] and not (n[t + 1] and n[(t + 2) % 8]) for t in (0, 2, 4, 6)) == 1

    def off(c):
        p = shapely.Point(x0 + (c[0] + .5) * CELL, y0 + (c[1] + .5) * CELL)
        return round(min((p.distance(line) for cls, line in lines if cls == whole[c]), default=0), 2)
    order = sorted((c for c in whole if (c[0] // GRID, c[1] // GRID) in todo), key=lambda c: (whole[c], -off(c), c))
    changed = True
    while changed:
        changed = False
        for c in order:
            if c in whole and spare(c):
                del whole[c]
                changed = True
    return {k: {c: v for c, v in r.items() if (k[0] * GRID + c[0], k[1] * GRID + c[1]) in whole} for k, r in roads.items()}


def spread(cells, k, first):
    """k cells far apart from each other: each next one is the farthest from those chosen (ties: lowest cell)."""
    chosen = [first]
    while len(chosen) < min(k, len(cells)):
        chosen.append(max(sorted(cells), key=lambda c: min(abs(c[0] - o[0]) + abs(c[1] - o[1]) for o in chosen)))
    return chosen


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--city', action='store_true', help='also the eight squares around it, as a city of 3 x 3 sectors')
    ap.add_argument('square', help='the fit check\'s square, e.g. c8_r10')
    ap.add_argument('--data', type=Path, default=DEFAULT_DATA)
    ap.add_argument('--out', type=Path, default=HERE / 'maps')
    a = ap.parse_args()
    sx, sy = (int(v[1:]) for v in a.square.split('_'))
    if not a.city:
        print(json.dumps(build(a, sx, sy), indent=1))
        return
    tf = Transformer.from_crs(4326, 32637, always_xy=True)
    x0, y0, _ = corner(a, sx - 1, sy - 1, tf)
    near = box(x0, y0, x0 + 3 * SQUARE, y0 + 3 * SQUARE).buffer(60)
    raw = {(c, r): raster(x0 + c * SQUARE, y0 + r * SQUARE, tf, near) for c in range(3) for r in range(3)}
    before = {k: road_checks(as_grid(v[0])) for k, v in raw.items()}
    roads = thin({k: v[0] for k, v in raw.items()}, x0, y0, raw[(0, 0)][2])
    sectors = []
    for row in range(3):                                            # as on the screen: the north row first
        for col in range(3):
            key = (col, 2 - row)
            s = build(a, sx - 1 + col, sy + 1 - row, roads[key])
            s['patches_pct_before_thinning'] = before[key]['blob_pct']
            sectors.append({'col': col, 'row': row, 'map': f'antakya_c{sx - 1 + col}_r{sy + 1 - row}', 'summary': s})
            print(sectors[-1]['map'], {k: s[k] for k in ('buildings', 'blocks', 'by_damage', 'cut_off_buildings', 'cut_off_cells', 'road_cells', 'blocked_road_cells')}, s['road_checks'])
    city = {'id': 'antakya_3x3', 'title': 'Antakya, February 2023', 'size': 3, 'sectors': sectors}
    (a.out / 'antakya_3x3.city.json').write_text(json.dumps(city, ensure_ascii=False, indent=1) + '\n')


def corner(a, sx, sy, tf):
    """The south-west corner of a square in metres, and the area that both damage layers cover."""
    hb, sb = layer(a.data, HAND)[2], layer(a.data, SAR)[2]
    bbox = (min(hb[0], sb[0]), min(hb[1], sb[1]), max(hb[2], sb[2]), max(hb[3], sb[3]))
    cx, cy = tf.transform([bbox[0], bbox[2], bbox[2], bbox[0]], [bbox[1], bbox[1], bbox[3], bbox[3]])
    return min(cx) + sx * SQUARE, min(cy) + sy * SQUARE, Polygon(list(zip(cx, cy)))


def build(a, sx, sy, thinned=None):
    """Write one square's .map and .json, and return its numbers. thinned: its streets, when they were thinned."""
    square_id = f'c{sx}_r{sy}'
    tf = Transformer.from_crs(4326, 32637, always_xy=True)
    back = Transformer.from_crs(32637, 4326, always_xy=True)

    log('damage layers')
    hand_g, sar_g, sar_r = layer(a.data, HAND)[0], *layer(a.data, SAR)[:2]
    x0, y0, surveyed = corner(a, sx, sy, tf)
    square = box(x0, y0, x0 + SQUARE, y0 + SQUARE)
    if not surveyed.contains(square):
        raise SystemExit(f'{square_id} is not fully inside the area both damage layers cover')
    extent = box(x0 - SQUARE, y0 - SQUARE, x0 + 2 * SQUARE, y0 + 2 * SQUARE)      # and the squares around it, for the page
    near = extent.buffer(60)

    def close(geoms, recs=None):
        g = to_utm(geoms, tf)
        keep = np.nonzero(shapely.intersects(g, near))[0]
        return g[keep], ([recs[i] for i in keep] if recs else None)

    hand, _ = close(hand_g)
    sar, sar_rec = close(sar_g, sar_r)
    lon, lat = back.transform([x0 - 440, x0 + SQUARE + 440, x0 - 440, x0 + SQUARE + 440], [y0 - 440, y0 - 440, y0 + SQUARE + 440, y0 + SQUARE + 440])
    log('footprints')
    ms, _ = close(load_msft([a.data / 'msft_Turkey_122112011.csv.gz'], (min(lon), min(lat), max(lon), max(lat)), margin=0.001))

    # ---- every building: a Microsoft footprint, or a hand-labelled outline that touches none of them ----
    hi, _, _, _ = pair_overlaps(hand, ms)
    added = [i for i in range(len(hand)) if i not in set(hi.tolist())]
    shapes = np.concatenate([ms, hand[added]]) if added else ms
    ah, bh, inter, frac = pair_overlaps(shapes, hand)
    labelled = best_partner(len(shapes), ah, bh, inter, frac, OVERLAP_FRAC) >= 0
    as_, bs, inter, frac = pair_overlaps(shapes, sar)
    radar = best_partner(len(shapes), as_, bs, inter, frac, OVERLAP_FRAC)
    height_field = next((f for f in ('height', 'Height', 'HEIGHT') if sar_rec and f in sar_rec[0]), None)
    buildings, neighbours = [], []
    for k, g in enumerate(shapes):
        c = shapely.centroid(g)
        r = sar_rec[radar[k]] if radar[k] >= 0 else None
        level = int(r['damage_lev']) if r else 0
        height = float(r[height_field]) if r and height_field and r[height_field] and float(r[height_field]) > 0 else None
        cls = SAR_TO_CLASS[level] if labelled[k] else 0
        inside = x0 <= c.x < x0 + SQUARE and y0 <= c.y < y0 + SQUARE       # a building belongs to the square of its centre
        if not inside and not extent.contains(c):
            continue
        (buildings if inside else neighbours).append(dict(geom=g, cx=c.x, cy=c.y, cls=cls, level=level, labelled=bool(labelled[k]), height=height,
                              floors=max(1, round(height / STOREY_M)) if height else None, source='hand' if k >= len(ms) else 'microsoft'))
    buildings.sort(key=lambda b: (b['cy'], b['cx']))
    neighbours.sort(key=lambda b: (b['cy'], b['cx']))

    # ---- roads and water ----
    log('roads and water')
    road, water, lines, rivers = raster(x0, y0, tf, near)
    if thinned is not None:
        road = thinned
    grid_boxes = {(i, j): box(x0 + i * CELL, y0 + j * CELL, x0 + (i + 1) * CELL, y0 + (j + 1) * CELL) for i in range(GRID) for j in range(GRID)}
    checks = road_checks(as_grid(road))
    if not checks['pass_blob']:
        raise SystemExit(f'{square_id}: its streets are solid patches on this grid; import it with --city, which thins them: {checks}')
    # Teams walk open ground as well as streets, so streets that join only outside the square are no obstacle. Land that
    # cannot be reached at all (across a river with no bridge here) is cut off: drawn, but no part of the run.
    dry = {c for c in grid_boxes if c not in water or c in road}
    main_net = max((set(flood(set(road), c)) for c in sorted(road)), key=len)
    reach = flood(dry, min(main_net))
    cut = dry - set(reach)
    road = {c: v for c, v in road.items() if c not in cut}          # a street there is drawn, but is no part of the run

    # ---- one block a building: the rectangle of free cells that fits its outline best ----
    # (The fit check merged covered cells into rectangles, which cut slanting buildings into slivers: one real building
    # could then hold several worksites.) Large buildings choose first; one with no free cell of its own joins the
    # nearest block, which then stands for several buildings and shows the worst damage among them.
    log('blocks')
    street = set(road) | water | cut
    owner, blocks = {}, []

    def best_rect(b):
        l, s, r, n = b['geom'].bounds
        i0, i1 = max(0, int((l - x0) // CELL)), min(GRID - 1, int((r - x0) // CELL))
        j0, j1 = max(0, int((s - y0) // CELL)), min(GRID - 1, int((n - y0) // CELL))
        cover = {(i, j): b['geom'].intersection(grid_boxes[(i, j)]).area for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)}
        free = {c for c in cover if c not in street and c not in owner}
        best = None
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                for w in range(1, min(MAX_BLOCK, i1 - i + 1) + 1):
                    for h in range(1, min(MAX_BLOCK, j1 - j + 1) + 1):
                        cells = [(i + u, j + v) for u in range(w) for v in range(h)]
                        if not free.issuperset(cells):
                            break
                        got = sum(cover[c] for c in cells)
                        fit = got / (b['geom'].area + w * h * CELL * CELL - got)      # shared area over joint area
                        if got > 0 and (best is None or fit > best[0] + 1e-9):
                            best = (fit, i, j, w, h, cells)
        return best

    lost = shared = 0
    for n in sorted(range(len(buildings)), key=lambda n: (-round(buildings[n]['geom'].area, 1), n)):
        b = buildings[n]
        b['cut'] = (int((b['cx'] - x0) // CELL), int((b['cy'] - y0) // CELL)) in cut
        if b['cut']:
            b['block'] = None
            continue
        got = best_rect(b)
        if got:
            b['block'] = len(blocks)
            owner.update({c: len(blocks) for c in got[5]})
            blocks.append(dict(i=got[1], j=got[2], w=got[3], h=got[4], fit=got[0], members=[n]))
            continue
        c = (int((b['cx'] - x0) // CELL), int((b['cy'] - y0) // CELL))
        opts = sorted(((c[0] - o[0]) ** 2 + (c[1] - o[1]) ** 2, o) for o in owner
                      if abs(c[0] - o[0]) <= ORPHAN_RADIUS and abs(c[1] - o[1]) <= ORPHAN_RADIUS)
        b['block'] = owner[opts[0][1]] if opts else None
        if opts:
            blocks[b['block']]['members'].append(n)
            shared += 1
        else:
            lost += 1
    for b in blocks:
        of = [buildings[n] for n in b['members']]
        b['cls'] = max(m['cls'] for m in of)
        known = [m['floors'] for m in of if m['floors']]
        b['floors'] = max(known) if known else DEFAULT_FLOORS
    if not 1 <= len(blocks) <= MAX_BUILDINGS:
        raise SystemExit(f'{len(blocks)} blocks; the simulator holds {MAX_BUILDINGS}, and merging small ones is not built yet')

    # ---- debris: assumed, not surveyed ----
    severe = [b['geom'] for b in buildings + neighbours if b['cls'] == 3]
    rubble = shapely.union_all([g.buffer(DEBRIS_REACH) for g in severe]) if severe else Polygon()
    blocked = {c for c, cls in road.items() if cls <= 2 and c not in water and
               rubble.intersection(grid_boxes[c]).area >= DEBRIS_SHARE * CELL * CELL}

    # ---- assembly points: open ground, not official sites ----
    built = set(owner)
    open_ground = sorted(c for c in grid_boxes if c not in road and c in reach and all(
        0 <= c[0] + u < GRID and 0 <= c[1] + v < GRID and (c[0] + u, c[1] + v) not in built and (c[0] + u, c[1] + v) not in water
        for u in range(-1, 2) for v in range(-1, 2)))
    if len(open_ground) < 4:
        raise SystemExit('fewer than four places of open ground for assembly points')
    clearance = {c: min(max(abs(c[0] - o[0]), abs(c[1] - o[1])) for o in built) for c in open_ground}
    points = [max(open_ground, key=lambda c: (clearance[c], -c[0], -c[1]))]      # the widest open ground, then others well apart
    while len(points) < 4:
        points.append(max((c for c in open_ground if c not in points), key=lambda c: (
            min(APART, min(abs(c[0] - p[0]) + abs(c[1] - p[1]) for p in points)), clearance[c], -c[0], -c[1])))

    # ---- search zones: ten areas of about equal size, each round a street cell ----
    streets = sorted(main_net - blocked)
    centres = spread(streets, ZONES, min(streets, key=lambda c: abs(c[0] - GRID / 2) + abs(c[1] - GRID / 2)))
    for _ in range(30):
        zone = {c: min(range(ZONES), key=lambda k: ((c[0] - centres[k][0]) ** 2 + (c[1] - centres[k][1]) ** 2, k)) for c in grid_boxes}
        nxt = []
        for k in range(ZONES):
            own = [c for c in grid_boxes if zone[c] == k]
            m = (sum(c[0] for c in own) / len(own), sum(c[1] for c in own) / len(own))
            nxt.append(min((c for c in streets if zone[c] == k), key=lambda c: ((c[0] - m[0]) ** 2 + (c[1] - m[1]) ** 2, c)))
        if nxt == centres:
            break
        centres = nxt
    zone = {c: min(range(ZONES), key=lambda k: ((c[0] - centres[k][0]) ** 2 + (c[1] - centres[k][1]) ** 2, k)) for c in grid_boxes}

    # ---- write ----
    name = f'antakya_{square_id}'
    flip = GRID - 1                                                 # row 0 is the north edge
    qx, qy = tf.transform(QUAKE[0], QUAKE[1])
    quake = (int((qx - x0) // CELL), flip - int((qy - y0) // CELL))

    def rows(ch):
        return '\n'.join(''.join(ch((i, flip - r)) for i in range(GRID)) for r in range(GRID))

    order = sorted(range(len(blocks)), key=lambda k: (flip - blocks[k]['j'] - blocks[k]['h'] + 1, blocks[k]['i']))
    number = {k: n for n, k in enumerate(order)}                    # the simulator's building ids follow the file's order
    text = [f'RESCUENET-MAP 1\nname {name}\ngrid {GRID} {GRID}\nquake {quake[0]} {quake[1]} {QUAKE[2]}',
            'ground', rows(lambda c: 'abcd'[road[c] - 1] if c in road and c in water else str(road[c]) if c in road else '~' if c in water else ':' if c in cut else '.'),
            'blocked', rows(lambda c: '#' if c in blocked else '.'),
            'assembly', rows(lambda c: '+' if c in points else '.'),
            'zones', rows(lambda c: str(zone[c])),
            'centres ' + ' '.join(f'{i} {flip - j}' for i, j in centres), f'buildings {len(blocks)}']
    for k in order:
        b = blocks[k]
        text.append(f"{b['i']} {flip - b['j'] - b['h'] + 1} {b['w']} {b['h']} {b['floors']} {DAMAGE[b['cls']]} {len(b['members'])}")
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f'{name}.map').write_text('\n'.join(text) + '\nend\n')

    def outline(g):
        """Rings in cells from the north-west corner, two decimals (10 cm)."""
        polys = [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon']
        return [[[round((x - x0) / CELL, 2), round(GRID - (y - y0) / CELL, 2)] for x, y in p.exterior.coords[:-1]] for p in polys]

    def path(line, within=square):
        part = line.intersection(within)
        return [[[round((x - x0) / CELL, 2), round(GRID - (y - y0) / CELL, 2)] for x, y in p.coords]
                for p in getattr(part, 'geoms', [part]) if p.geom_type == 'LineString' and p.length > 0]
    west, south = back.transform(x0, y0)
    east, north = back.transform(x0 + SQUARE, y0 + SQUARE)
    sources = {s['id']: s for s in json.loads((HERE / 'sources.json').read_text())['sources']}
    known = sum(b['floors'] is not None for b in buildings)
    beyond = [b for b in buildings if b['cut']]
    info = {
        'id': name, 'title': 'Antakya, February 2023', 'place': 'Antakya, Hatay, Türkiye', 'square': square_id,
        'bounds': [round(v, 6) for v in (west, south, east, north)], 'crs': 'EPSG:32637', 'origin_m': [round(x0, 1), round(y0, 1)],
        'summary': {
            'buildings': len(buildings), 'from_microsoft': sum(b['source'] == 'microsoft' for b in buildings),
            'from_hand_labels_only': sum(b['source'] == 'hand' for b in buildings), 'labelled_damaged': sum(b['labelled'] for b in buildings),
            'by_damage': {DAMAGE_NAME[k]: sum(b['cls'] == k for b in buildings) for k in range(4)},
            'severe_without_radar': sum(b['labelled'] and b['level'] == 0 for b in buildings),
            'blocks': len(blocks), 'blocks_by_damage': {DAMAGE_NAME[k]: sum(b['cls'] == k for b in blocks) for k in range(4)},
            'buildings_sharing_a_block': shared, 'cut_off_buildings': sum(b['cut'] for b in buildings), 'cut_off_cells': len(cut), 'lost': lost, 'median_block_fit': round(float(np.median([b['fit'] for b in blocks])), 2),
            'heights_known': known, 'floors': dict(sorted(Counter(b['floors'] for b in buildings if b['floors']).items())),
            'neighbours': len(neighbours), 'neighbours_unsurveyed': sum(not surveyed.contains(b['geom'].centroid) for b in neighbours),
            'road_cells': len(road), 'blocked_road_cells': len(blocked), 'road_checks': checks},
        'known': ['Where the buildings stand and their outlines', 'The streets, as mapped in July 2026', 'Which buildings were damaged: hand labels, from images taken from March 2024 on, so some may have been demolished later',
                  'How badly: a radar estimate of each hand-labelled building',
                  f'The epicentre: magnitude 7.8, about {round(math.hypot(qx - x0, qy - y0) / 1000)} km to the north-east, far off this map'],
        'assumed': ['Blocked streets: no survey exists. A street cell counts as blocked when at least half of it lies within 5 m of a severely damaged building',
                    'Assembly points: open ground picked from the map, not the official sites',
                    'Exits: three places on the edge, on streets where these leave at least 100 m apart',
                    'Every building is a home; what it was used for is not in the data',
                    f'{len(buildings) - known} of {len(buildings)} buildings have no height and count as {DEFAULT_FLOORS} floors' if known < len(buildings) else 'Floors: height divided by 3 m',
                    'Worksites: the simulator opens them at damaged buildings by its own rules; they are not the real rescue sites',
                    *(['The streets are drawn as they are, but where wide roads fill the 10 m grid the run uses a narrower version'] if thinned is not None and thinned != raster(x0, y0, tf, near)[0] else []),
                    *([f"Across the river, {len(beyond)} building{'s' * (len(beyond) != 1)} cannot be reached inside this square: drawn, but no part of the run"] if beyond else []),
                    'Teams, victims and radio faults are simulated, not taken from the real operation'],
        'credit': 'Buildings: Microsoft Global ML Building Footprints (ODbL). Streets: © OpenStreetMap contributors (ODbL). Damage: Liu et al., Zenodo 18437501 (CC BY 4.0). Epicentre: USGS',
        'sources': [{k: sources[i].get(k) for k in ('id', 'url', 'sha256', 'licence') if sources[i].get(k)} for i in
                    ('antakya_damage_zenodo', 'antakya_footprints_msft_turkey', 'antakya_osm_roads_water')],
        'outlines': [{'rings': outline(b['geom']), 'damage': DAMAGE[b['cls']], 'block': None if b['block'] is None else number[b['block']],
                      'floors': b['floors'], 'source': b['source']} for b in buildings],
        'streets': [{'class': c, 'line': p} for c, l in lines for p in path(l)],
        # the squares around it, as they really are: drawn faded, not simulated. damage null = outside the damage survey
        'around': {
            'outlines': [{'rings': outline(b['geom']), 'damage': DAMAGE[b['cls']] if surveyed.contains(b['geom'].centroid) else None} for b in neighbours],
            'streets': [{'class': c, 'line': p} for c, l in lines for p in path(l, extent.difference(square))],
            'water': outline(shapely.union_all(rivers).intersection(extent)) if rivers else []},
    }
    (a.out / f'{name}.json').write_text(json.dumps(info, ensure_ascii=False, separators=(',', ':')) + '\n')
    return info['summary']


if __name__ == '__main__':
    main()
