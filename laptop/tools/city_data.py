"""Reading a recorded city (laptop/tools/city_run.py): what the city view draws, and what surrounds each sector.

A city is an index, <id>.city.json, and one ordinary recording per sector. overview() boils the recordings down to one
small object for templates/city.html: each sector's map, its worksites with their states over time, and its teams'
places every EVERY ticks. context() gives a sector's real neighbours in the city, in map_context.py's format, so the
sim page draws the sectors next to it instead of a city generated as if every sector were the centre.
"""
import gzip
import json
import os
import pathlib
import re
import threading

GRID = 36
EVERY = 5                 # ticks between team samples (5 ticks = 3 minutes of mission)
REPORT = 100              # ticks between a sector's reports (one hour of mission; docs/REQUIREMENTS.md R11)
LIVE = {0, 1, 2, 5}       # incident types that can hold a live rescue (static/shared/rn-run.js LIVE)
VERSION = 2               # of the overview's format: a cached one of another version is built again
ID_RE = re.compile(r'^[A-Za-z0-9_-]+$')


def parse_map(static_map):
    """(roads [[x, y, class]], water [[x, y]], bridges [[x, y]]) of a STATICMAP line, as rn-run.js parseMap."""
    roads, water, bridges = [], [], []
    for y, row in enumerate(static_map.get('rows', [])):
        for k in range(0, len(row) - 1, 8):
            x, flags = k // 8, int(row[k:k + 2], 16)
            road = (flags >> 2) & 7
            if flags & 2:
                water.append([x, y])
            if road:
                roads.append([x, y, road])
                if flags & 2:
                    bridges.append([x, y])
    return roads, water, bridges


def report(t, sites, teams):
    """What a sector tells the city on the hour: [tick, worksites waiting, active, done, teams free, teams flagged].
    Only what its teams know: worksites they have found, and teams that three or more peers agree are in trouble
    (consensus tier 2), never the injected faults."""
    states = [w[4][-1][1] for w in sites.values()]
    return [t, states.count(0), sum(1 for s in states if s in (1, 2)), states.count(3),
            sum(1 for m in teams if m['status'] == 0), sum(1 for m in teams if max(m.get('consensus_tier') or [0]) >= 2)]


def inside(place):
    """A real place without the city around it, for drawing several side by side. Its water is kept: it is stored whole."""
    return {**{k: v for k, v in place.items() if k != 'around'}, 'water': place['around']['water']}


class SectorReader:
    """One sector's part of the overview, built from its simulator's lines as they come: feed() each line, out() at any
    moment. The recorded city view and a live one (city_live.py) both read through this, so they cannot disagree."""

    def __init__(self):
        self.env = self.map = None
        self.order, self.sites, self.samples, self.reports, self.last, self.now = [], {}, [], [], 0, []

    def feed(self, line):
        """Take a line in; the frame, if it was one."""
        if line.startswith('STATICENV ') and self.env is None:
            self.env = json.loads(line[10:])
        elif line.startswith('STATICMAP ') and self.map is None:
            self.map = json.loads(line[10:])
        elif line.startswith('LIVEFRAME '):
            return self._frame(json.loads(line[10:]))
        return None

    def _frame(self, frame):
        t = self.last = frame['tick']
        sites, now = self.sites, {i['id']: i for i in frame['incidents']}
        for i in frame['incidents']:              # numbered in the order teams find them, as on the sim page
            if i['type'] in LIVE and i.get('discovered') and i['id'] not in sites:
                self.order.append(i['id'])
                sites[i['id']] = [len(self.order), i['x'], i['y'], t, [[t, i['status'], i['victims']]]]
        for iid, w in sites.items():
            cur = now.get(iid)                    # gone from the frame: finished and cleared away
            state = [cur['status'], cur['victims']] if cur else [3, 0]
            if w[4][-1][1:] != state:
                w[4].append([t] + state)
        self.now = [[m['x'], m['y'], m['status']] for m in frame['teams']]
        if t % EVERY == 0:
            self.samples.append(self.now)
        if t and t % REPORT == 0:
            self.reports.append(report(t, sites, frame['teams']))
        return frame

    def ready(self):
        return self.env is not None and self.map is not None and bool(self.samples)

    def worksites(self):
        return [self.sites[i] for i in self.order]

    def static(self, entry):
        """What never changes during the run. entry: the sector's line in the city index."""
        roads, water, bridges = parse_map(self.map)
        buildings = []
        for b in self.env['buildings']:           # x, y is the footprint's centre cell: store its top-left cell
            w, h = max(1, b.get('w') or 1), max(1, b.get('h') or 1)
            buildings.append([b['x'] - w // 2, b['y'] - h // 2, w, h, b.get('damage', 0)])
        return {**{k: entry[k] for k in ('sector', 'col', 'row', 'offset', 'exit_edges', 'file')},
                **({'map': entry['map']} if entry.get('map') else {}), 'roads': roads, 'water': water, 'bridges': bridges,
                'buildings': buildings, 'exits': [[g['x'], g['y']] for g in self.env.get('gateways', [])],
                'epicenter': self.env.get('epicenter')}

    def out(self, entry):
        return {**self.static(entry), 'last_tick': self.last, 'worksites': self.worksites(), 'teams': self.samples,
                'reports': self.reports}


def read_sector(path, entry):
    """One sector's part of the overview, from its recording."""
    r = SectorReader()
    with gzip.open(path, 'rt') as fh:
        for line in fh:
            r.feed(line)
    if not r.ready():
        raise ValueError(f'{path.name} holds no run')
    return r.out(entry)


def index(folder, city_id):
    """The city's index, or None when there is no such city (or a sector's recording is missing)."""
    if not ID_RE.match(city_id or ''):
        return None
    folder = pathlib.Path(folder)
    try:
        idx = json.loads((folder / f'{city_id}.city.json').read_text())
        if all((folder / s['file']).is_file() for s in idx['sectors']):
            return idx
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def cities(folder):
    """Every complete city in the folder, newest first: its index without the per-sector list."""
    out = []
    for p in pathlib.Path(folder).glob('*.city.json'):
        idx = index(folder, p.name[:-len('.city.json')])
        if idx:
            out.append({**{k: v for k, v in idx.items() if k not in ('type', 'sectors')}, 'mtime': p.stat().st_mtime,
                        'files': [s['file'] for s in idx['sectors']]})
    return sorted(out, key=lambda c: c['mtime'], reverse=True)


_MEMORY = {}
_LOCKS = {}
_GUARD = threading.Lock()


def overview(folder, city_id):
    """The whole city for the city view. Reading nine recordings takes seconds, so the result is kept in memory and on
    disk (folder/.context/). None when there is no such city."""
    folder = pathlib.Path(folder)
    idx = index(folder, city_id)
    if idx is None:
        return None
    key = (str(folder), city_id, max((folder / s['file']).stat().st_mtime for s in idx['sectors']))
    with _GUARD:
        lock = _LOCKS.setdefault(key[:2], threading.Lock())
    with lock:
        if key in _MEMORY:
            return _MEMORY[key]
        disk = folder / '.context' / f'{city_id}.overview.json'
        got = None
        try:
            raw = json.loads(disk.read_text())
            if raw.get('version') == VERSION and raw.get('stamp') == key[2]:
                got = raw
        except (OSError, ValueError, AttributeError):
            pass
        if got is None:
            got = {**{k: v for k, v in idx.items() if k not in ('type', 'sectors')}, 'version': VERSION, 'stamp': key[2],
                   'every': EVERY, 'sectors': [read_sector(folder / s['file'], s) for s in idx['sectors']]}
            try:
                disk.parent.mkdir(parents=True, exist_ok=True)
                tmp = disk.with_name(f'{disk.name}.{os.getpid()}.{threading.get_ident()}.tmp')
                tmp.write_text(json.dumps(got, separators=(',', ':')))
                os.replace(tmp, disk)
            except OSError:
                pass                              # a read-only folder only costs the next start the reading again
        _MEMORY[key] = got
        return got


def context(city, letter):
    """What surrounds a sector: the city's own sectors next to it, in the sector's cells (map_context.py's format). On
    the city's edge there is nothing beyond: the city ends there."""
    me = next(s for s in city['sectors'] if s['sector'] == letter)
    out = {'ring': GRID, 'roads': [], 'water': [], 'bridges': [], 'buildings': []}
    for s in city['sectors']:
        dx, dy = s['col'] - me['col'], s['row'] - me['row']
        if s is me or abs(dx) > 1 or abs(dy) > 1:
            continue
        ox, oy = dx * GRID, dy * GRID
        out['roads'] += [[x + ox, y + oy, c] for x, y, c in s['roads']]
        out['water'] += [[x + ox, y + oy] for x, y in s['water']]
        out['bridges'] += [[x + ox, y + oy] for x, y in s['bridges']]
        out['buildings'] += [[x + ox, y + oy, w, h] for x, y, w, h, _ in s['buildings']]
    return out
