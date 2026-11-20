#!/usr/bin/env python3
"""city_selftest: a city of several sectors (laptop/tools/city_run.py) is what docs/REQUIREMENTS.md 6a decided.

Runs a 3 x 3 city twice and checks, from the recordings alone (plain geometry, not the simulator's own helpers):
  - nine sectors, A to I row by row, each recording a full run with a "city" header block, and a city index listing them;
  - one earthquake: every sector's epicentre is the centre sector's, moved by the sector's offset;
  - exits only on the city's outer edges (the centre sector keeps its exits on its borders as hand-over points);
  - the sectors do not repeat each other: no two sectors inject the same faults into the same teams at the same ticks
    in the first 20 ticks (where sectors sharing a run seed are identical; later their maps make them drift apart),
    or start their teams in the same places;
  - the same city replays the same: every sector's lines are identical in the two runs.
Usage: city_selftest.py [--binary ./tron]
"""
import argparse
import gzip
import json
import os
import pathlib
import subprocess
import sys
import tempfile

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = TOOLS_DIR.parent.parent
GRID = 36
failures = []


def check(cond, what):
    print(('PASS: ' if cond else 'FAIL: ') + what)
    if not cond:
        failures.append(what)


def run_city(binary, out, seed, ticks):
    subprocess.run([sys.executable, str(TOOLS_DIR / 'city_run.py'), str(seed), '--ticks', str(ticks), '--out', str(out),
                    '--binary', str(binary), '--fault-profile', 'combined'], check=True, capture_output=True, text=True)
    idx = next(pathlib.Path(out).glob('*.city.json'))
    return json.loads(idx.read_text()), pathlib.Path(out)


def load(path):
    header, env, lines, frames = None, None, [], []
    with gzip.open(path, 'rt') as fh:
        for line in fh:
            if line.startswith('RECORDING '):
                header = json.loads(line[10:])
                continue
            lines.append(line)
            if line.startswith('STATICENV ') and env is None:
                env = json.loads(line[10:])
            elif line.startswith('LIVEFRAME '):
                frames.append(json.loads(line[10:]))
    return header, env, lines, frames


def on_edges(x, y, edges):
    return (('T' in edges and y == 0) or ('B' in edges and y == GRID - 1) or
            ('L' in edges and x == 0) or ('R' in edges and x == GRID - 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--binary', default=os.environ.get('TRON_BINARY', str(PROJECT_DIR / 'tron')))
    a = ap.parse_args()
    seed, ticks = 1041, 400
    with tempfile.TemporaryDirectory(prefix='city_selftest_') as t:
        idx1, d1 = run_city(a.binary, pathlib.Path(t) / 'one', seed, ticks)
        idx2, d2 = run_city(a.binary, pathlib.Path(t) / 'two', seed, ticks)
        sec = {s['sector']: s for s in idx1['sectors']}
        check([s['sector'] for s in idx1['sectors']] == list('ABCDEFGHI'), f"nine sectors A to I in the city index ({list(sec)})")
        data = {L: load(d1 / s['file']) for L, s in sec.items()}
        check(all(len(v[3]) == ticks for v in data.values()), f"every sector recorded the whole run ({sorted(len(v[3]) for v in data.values())} frames)")
        check(all(v[0] and v[0].get('city', {}).get('sector') == L for L, v in data.items()), "every sector's header names its city and sector")

        ex, ey = data['E'][1]['epicenter']['x'], data['E'][1]['epicenter']['y']
        bad = [L for L, v in data.items() if (v[1]['epicenter']['x'], v[1]['epicenter']['y']) != (ex - sec[L]['offset'][0], ey - sec[L]['offset'][1])]
        check(not bad, f"one earthquake: each sector's epicentre is the centre's, moved by its offset ({bad or 'all agree'})")

        off = []
        for L, v in data.items():
            edges = sec[L]['exit_edges']
            for g in v[1]['gateways']:
                if not (0 in (g['x'], g['y']) or GRID - 1 in (g['x'], g['y'])):
                    off.append((L, g['x'], g['y'], 'not on the border'))
                elif L != 'E' and not on_edges(g['x'], g['y'], edges):
                    off.append((L, g['x'], g['y'], f'not on {edges}'))
        check(not off, f"exits only on the city's outer edges, the centre's on its borders ({off or 'all 27 exits placed right'})")

        def faults(frames):
            first = {}
            for f in frames:
                for tm in f['teams']:
                    if tm.get('fault_mask'):
                        first.setdefault((tm['id'], tm['fault_mask']), f['tick'])
            # the first 20 ticks: later the sectors' different maps make any two runs drift apart anyway, but sectors
            # sharing one run seed inject exactly the same early faults into the same teams (measured)
            return tuple(sorted((k, v) for k, v in first.items() if v <= 20))
        fl = {L: faults(v[3]) for L, v in data.items()}
        starts = {L: tuple((tm['x'], tm['y']) for tm in v[3][0]['teams']) for L, v in data.items()}
        same_f = [(p, q) for p in fl for q in fl if p < q and fl[p] == fl[q]]
        same_s = [(p, q) for p in starts for q in starts if p < q and starts[p] == starts[q]]
        check(all(fl.values()) and not same_f, f"no two sectors inject the same early faults (ticks 0-20; pairs alike: {same_f or 'none'}; early faults per sector {[len(x) for x in fl.values()]})")
        check(not same_s, f"no two sectors start their teams in the same places ({same_s or 'none alike'})")

        sec2 = {s['sector']: s for s in idx2['sectors']}
        diff = [L for L in sec if load(d1 / sec[L]['file'])[2] != load(d2 / sec2[L]['file'])[2]]
        check(not diff, f"the same city replays the same: every sector identical in two runs ({diff or 'all nine'})")

    if failures:
        print(f'\n{len(failures)} city check(s) failed')
        return 1
    print('\nAll city checks passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
