#!/usr/bin/env python3
"""Run a city of several sectors as recorded runs (docs/REQUIREMENTS.md section 6a, M1-M8).

A city is N x N sectors of 36 x 36 cells (3 x 3 by default, about 1.1 km), lettered as INSARAG letters sectors: A at the
top left, row by row, so in 3 x 3 E is the centre. Each sector is its own simulator process (`tron --live`), at its
place in the city (--world-offset), so roads, the river and the one earthquake carry on across the borders:

  - the map and the earthquake come from the city seed; the earthquake is drawn in the centre sector, which is hit
    hardest, and damage falls off with distance across the others;
  - each sector's run (its 10 teams, incidents, injected faults, exits) comes from its own sector seed (--sector-seed),
    derived from the city seed and the sector's letter, so the sectors do not repeat each other and the same city
    always replays the same;
  - sectors are independent (M5 A): a sector's teams stay in it and never hear of the others;
  - exits only on the city's outer edges (--exit-edges). A sector with no outer edge (the centre of 3 x 3) keeps exits
    on its borders as hand-over points, where its evacuees are passed to the next sector (not simulated further).

Each sector is written as an ordinary recording (RECORDING header + the simulator's STATICENV / STATICMAP / LIVEFRAME
lines, as the app writes them), so each opens alone on the sim page; its header carries a "city" block (city id,
sector letter, offset, sector seed, exit edges). A city index, <city id>.city.json, lists the sectors and their files.

  python3 laptop/tools/city_run.py 1041 --ticks 1200 --fault-profile combined
  python3 laptop/tools/city_run.py 1041 --size 3 --out DIR --binary ./tron
"""
import argparse
import gzip
import json
import os
import pathlib
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = TOOLS_DIR.parent.parent
GRID = 36
LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXY'
RECORDED = ('STATICENV ', 'STATICMAP ', 'LIVEFRAME ')


def sector_seed(city_seed, index):
    """The seed of a sector's run: a fixed mix of the city seed and the sector's index (0 = A), never 0 (0 means "no
    sector seed" to the simulator) and never the city seed itself."""
    s = (city_seed * 2654435761 + (index + 1) * 40503 * 65537 + 0x9E3779B9) & 0xFFFFFFFF
    return s if s not in (0, city_seed & 0xFFFFFFFF) else (s ^ 0x5BD1E995) or 1


def layout(size):
    """[(letter, col, row, offset_x, offset_y, exit_edges)] for a size x size city centred on the home sector."""
    half = size // 2
    out = []
    for row in range(size):
        for col in range(size):
            i = row * size + col
            edges = ''.join(e for e, on in (('T', row == 0), ('B', row == size - 1), ('L', col == 0), ('R', col == size - 1)) if on)
            out.append((LETTERS[i], col, row, (col - half) * GRID, (row - half) * GRID, edges))
    return out


def git_commit():
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=PROJECT_DIR, capture_output=True, text=True, timeout=10).stdout.strip() or 'unknown'
    except Exception:
        return 'unknown'


def run_sector(binary, city_seed, ticks, fault_profile, link_loss, sector, path, header):
    letter, col, row, ox, oy, edges = sector
    args = [str(binary), str(city_seed), '1', str(ticks), '--live', '--trace', '--diag', '--tick-delay-ms=0',
            f'--world-offset={ox},{oy}', f'--sector-seed={header["city"]["sector_seed"]}']
    if edges:
        args.append(f'--exit-edges={edges}')
    if fault_profile and fault_profile != 'none':
        args += ['--fault-profile', fault_profile]
    if link_loss is not None:
        args.append(f'--vbus-loss={link_loss}')
    frames = 0
    with gzip.open(path, 'wt') as out:
        out.write('RECORDING ' + json.dumps(header) + '\n')
        # each sector runs in its own scratch folder: the simulator writes side files (datasets) into its working dir
        work = path.parent / f'.city_work_{path.stem}'
        work.mkdir(exist_ok=True)
        proc = subprocess.Popen(args, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
        for line in proc.stdout:
            if line.startswith(RECORDED):
                out.write(line if line.endswith('\n') else line + '\n')
                frames += line.startswith('LIVEFRAME ')
        rc = proc.wait()
        for f in work.iterdir():
            f.unlink()
        work.rmdir()
    if rc != 0:
        raise RuntimeError(f'sector {letter}: the simulator exited with {rc} ({" ".join(args)})')
    return letter, frames


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('seed', type=int, help='the city seed (map and earthquake)')
    ap.add_argument('--size', type=int, default=3, help='sectors per side, odd (default 3)')
    ap.add_argument('--ticks', type=int, default=1200)
    ap.add_argument('--fault-profile', default='combined')
    ap.add_argument('--vbus-loss', type=float, default=None)
    ap.add_argument('--binary', default=os.environ.get('TRON_BINARY', str(PROJECT_DIR / 'tron')))
    ap.add_argument('--out', default=os.environ.get('DASHBOARD_RECORDINGS_DIR', str(TOOLS_DIR / 'recordings')))
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    a = ap.parse_args()
    if a.size < 1 or a.size % 2 == 0 or a.size * a.size > len(LETTERS):
        ap.error('--size must be odd, 1 to 5')

    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    profile = re.sub(r'[^A-Za-z0-9]+', '', a.fault_profile or 'none') or 'none'
    stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    city_id = f'city{a.seed}_{a.size}x{a.size}_{profile}_{stamp}'
    commit = git_commit()
    sectors = layout(a.size)
    plan = []
    for i, s in enumerate(sectors):
        letter, col, row, ox, oy, edges = s
        header = {'type': 'recording_header', 'seed': a.seed, 'fault_profile': a.fault_profile, 'ticks': a.ticks,
                  'link_loss': a.vbus_loss, 'start_tick': 0, 'git_commit': commit,
                  'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  'city': {'id': city_id, 'size': a.size, 'sector': letter, 'col': col, 'row': row, 'offset': [ox, oy],
                           'sector_seed': sector_seed(a.seed, i), 'exit_edges': edges or 'all (hand-over points)'}}
        plan.append((s, out / f'{city_id}_sector{letter}.jsonl.gz', header))

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, min(a.workers, len(plan)))) as pool:
        futs = [pool.submit(run_sector, a.binary, a.seed, a.ticks, a.fault_profile, a.vbus_loss, s, p, h) for s, p, h in plan]
        done = dict(f.result() for f in futs)
    index = {'type': 'city', 'id': city_id, 'seed': a.seed, 'size': a.size, 'ticks': a.ticks,
             'fault_profile': a.fault_profile, 'link_loss': a.vbus_loss, 'git_commit': commit,
             'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
             'planning': 'independent sectors (each sector its own 10 teams; no team crosses a border)',
             'sectors': [{'sector': h['city']['sector'], 'col': h['city']['col'], 'row': h['city']['row'],
                          'offset': h['city']['offset'], 'sector_seed': h['city']['sector_seed'],
                          'exit_edges': h['city']['exit_edges'], 'file': p.name, 'frames': done[h['city']['sector']]}
                         for s, p, h in plan]}
    (out / f'{city_id}.city.json').write_text(json.dumps(index, indent=1) + '\n')
    print(f'{city_id}: {len(plan)} sectors, {a.ticks} ticks each, in {time.time() - t0:.0f} s -> {out}')
    for s in index['sectors']:
        print(f"  sector {s['sector']}  offset {s['offset']}  exits {s['exit_edges']:<24} {s['frames']} frames  {s['file']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
