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

  python3 laptop/tools/city_run.py 1041 --ticks 1200 --fault-profile causal
  python3 laptop/tools/city_run.py 1041 --size 3 --out DIR --binary ./tron
  python3 laptop/tools/city_run.py 1 --place antakya_3x3

--place runs on a real place instead of a generated city (data/real_cities/maps/<place>.city.json: a map per sector).
Streets, buildings and damage are then the place's; the seed only varies the run (teams, faults, worksites).
"""
import argparse
import gzip
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = TOOLS_DIR.parent.parent
MAPS_DIR = PROJECT_DIR / 'data' / 'real_cities' / 'maps'
GRID = 36
LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXY'
RECORDED = ('STATICENV ', 'STATICMAP ', 'LIVEFRAME ')   # the simulator's lines that go into a recording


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


def load_place(place_id, maps=MAPS_DIR):
    """A real place of several sectors: {"id", "title", "size", "maps": {(col, row): {"id", "title", "sha"}}}, or None if
    it is not there or not whole."""
    if not isinstance(place_id, str) or not re.match(r'^[a-z0-9_-]{1,63}$', place_id):
        return None
    try:
        p = json.loads((maps / f'{place_id}.city.json').read_text(encoding='utf-8'))
        got = {(s['col'], s['row']): {'id': s['map'], 'title': p['title'],
                                      'sha': hashlib.sha256((maps / f"{s['map']}.map").read_bytes()).hexdigest()[:16]} for s in p['sectors']}
        if set(got) != {(c, r) for c in range(p['size']) for r in range(p['size'])}:
            return None
        return {'id': place_id, 'title': p['title'], 'size': p['size'], 'maps': got}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def git_commit():
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=PROJECT_DIR, capture_output=True, text=True, timeout=10).stdout.strip() or 'unknown'
    except Exception:
        return 'unknown'


def model_loaded(binary):
    """Was this simulator built with the AI fault predictor? (None if it cannot say.)"""
    try:
        out = subprocess.run([str(binary), '--model-info'], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r'model_loaded\D*([01])', out)
        return None if m is None else m.group(1) == '1'
    except (OSError, subprocess.SubprocessError):
        return None


class Cancelled(Exception):
    """The city run was stopped before it finished."""


def sector_command(binary, header, delay_ms=0):
    """The simulator's command line for one sector, from its recording header."""
    args = [str(binary), str(header['seed']), '1', str(header['ticks']), '--live', '--trace', '--diag', f'--tick-delay-ms={delay_ms}'] + \
        sector_args(header['city'])
    if header.get('map'):
        args.append(f"--map={MAPS_DIR / (header['map']['id'] + '.map')}")
    if header['fault_profile'] and header['fault_profile'] != 'none':
        args += ['--fault-profile', header['fault_profile']]
    if header['link_loss'] is not None:
        args.append(f"--vbus-loss={header['link_loss']}")
    return args


def run_sector(binary, path, header, on_tick=None, cancel=None):
    letter, ticks, args = header['city']['sector'], header['ticks'], sector_command(binary, header)
    frames = 0
    # each sector runs in its own scratch folder: the simulator writes side files (datasets) into its working dir
    with tempfile.TemporaryDirectory(prefix='city_sector_') as work, gzip.open(path, 'wt') as out:
        out.write('RECORDING ' + json.dumps(header) + '\n')
        proc = subprocess.Popen(args, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
        try:
            for line in proc.stdout:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                if line.startswith(RECORDED):
                    out.write(line if line.endswith('\n') else line + '\n')
                    if line.startswith('LIVEFRAME '):
                        frames += 1
                        if on_tick:
                            on_tick()
            rc = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
    if rc != 0:
        raise RuntimeError(f'sector {letter}: the simulator exited with {rc} ({" ".join(args)})')
    if frames != ticks:
        raise RuntimeError(f'sector {letter}: {frames} of {ticks} ticks recorded')
    return letter, frames


def sector_args(city):
    """The simulator options that make a run this sector of its city (a recording header's "city" block)."""
    args = [f'--world-offset={int(city["offset"][0])},{int(city["offset"][1])}', f'--sector-seed={int(city["sector_seed"])}']
    edges = str(city.get('exit_edges') or '')
    if edges and set(edges) <= set('TBLR'):
        args.append(f'--exit-edges={edges}')
    return args


def plan_city(seed, ticks, fault_profile, link_loss, binary, out, size=3, place=None):
    """What a new city will be: (index without its sectors, [(recording path, recording header)]), A to I row by row.
    place: a real place's id (load_place), which also sets the size."""
    real = load_place(place) if place else None
    if place and real is None:
        raise ValueError(f'no real place {place!r} in {MAPS_DIR}')
    size = real['size'] if real else size
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    profile = re.sub(r'[^A-Za-z0-9]+', '', fault_profile or 'none') or 'none'
    base = f'{real["id"] + "_run" + str(seed) if real else f"city{seed}_{size}x{size}"}_{profile}_{time.strftime("%Y%m%d-%H%M%S", time.gmtime())}'
    city_id, n = base, 1
    while (out / f'{city_id}.city.json').exists() or (out / f'{city_id}_sectorA.jsonl.gz').exists():
        n += 1
        city_id = f'{base}-{n}'                   # two cities of the same settings started in the same second
    commit, model = git_commit(), model_loaded(binary)
    created = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    plan = []
    for i, (letter, col, row, ox, oy, edges) in enumerate(layout(size)):
        header = {'type': 'recording_header', 'seed': seed, 'fault_profile': fault_profile, 'ticks': ticks,
                  'link_loss': link_loss, 'start_tick': 0, 'git_commit': commit, 'model_loaded': model, 'created': created,
                  'city': {'id': city_id, 'size': size, 'sector': letter, 'col': col, 'row': row, 'offset': [ox, oy],
                           'sector_seed': sector_seed(seed, i), 'exit_edges': edges or 'all (hand-over points)'}}
        if real:
            header['map'] = real['maps'][(col, row)]
        plan.append((out / f'{city_id}_sector{letter}.jsonl.gz', header))
    index = {'type': 'city', 'id': city_id, 'seed': seed, 'size': size, 'ticks': ticks, 'fault_profile': fault_profile,
             'link_loss': link_loss, 'git_commit': commit, 'model_loaded': model, 'created': created,
             'planning': 'independent sectors (each sector its own 10 teams; no team crosses a border)',
             **({'place': {'id': real['id'], 'title': real['title']}} if real else {})}
    return index, plan


def index_entry(path, header, frames):
    """A sector's line in the city index."""
    return {**{k: header['city'][k] for k in ('sector', 'col', 'row', 'offset', 'sector_seed', 'exit_edges')},
            **({'map': header['map']} if header.get('map') else {}), 'file': path.name, 'frames': frames}


def save_index(index, plan, frames, out):
    """Write the index, which is what makes the recordings a city: always last. Returns it."""
    index = {**index, 'sectors': [index_entry(p, h, frames) for p, h in plan]}
    out = pathlib.Path(out)
    tmp = out / f".{index['id']}.city.tmp"
    tmp.write_text(json.dumps(index, indent=1) + '\n')
    os.replace(tmp, out / f"{index['id']}.city.json")
    return index


def run_city(seed, ticks, fault_profile, link_loss, binary, out, size=3, workers=None, progress=None, cancel=None, place=None):
    """Run a whole city and save it. progress(done_ticks, all_ticks) is called as the sectors run; setting the
    threading.Event cancel stops it (Cancelled). A city that does not finish leaves nothing behind. Returns the index."""
    index, plan = plan_city(seed, ticks, fault_profile, link_loss, binary, out, size, place)
    cancel = cancel or threading.Event()
    lock, done, total = threading.Lock(), [0], ticks * len(plan)

    def on_tick():
        with lock:
            done[0] += 1
            now = done[0]
        if progress:
            progress(now, total)

    failed = None
    with ThreadPoolExecutor(max_workers=max(1, min(workers or os.cpu_count() or 1, len(plan)))) as pool:
        futs = [pool.submit(run_sector, binary, p, h, on_tick, cancel) for p, h in plan]
        for f in as_completed(futs):
            if f.exception() is not None and (failed is None or isinstance(failed, Cancelled)):
                failed = f.exception()
                cancel.set()                      # one sector failed: the others are of no use
    if failed is not None:
        for p, _ in plan:
            p.unlink(missing_ok=True)
        raise failed
    return save_index(index, plan, ticks, out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('seed', type=int, help='the city seed (map and earthquake)')
    ap.add_argument('--size', type=int, default=3, help='sectors per side, odd (default 3)')
    ap.add_argument('--place', default=None, help='a real place, e.g. antakya_3x3 (sets the size)')
    ap.add_argument('--ticks', type=int, default=1200)
    ap.add_argument('--fault-profile', default='causal', help='causal (realistic, the default), none, mobility, communication, resource, combined or random')
    ap.add_argument('--vbus-loss', type=float, default=None)
    ap.add_argument('--binary', default=os.environ.get('TRON_BINARY', str(PROJECT_DIR / 'tron')))
    ap.add_argument('--out', default=os.environ.get('DASHBOARD_RECORDINGS_DIR', str(TOOLS_DIR / 'recordings')))
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    a = ap.parse_args()
    if a.size < 1 or a.size % 2 == 0 or a.size * a.size > len(LETTERS):
        ap.error('--size must be odd, 1 to 5')
    if a.ticks < 1:
        ap.error('--ticks must be at least 1')
    if a.place and load_place(a.place) is None:
        ap.error(f'no real place {a.place} in {MAPS_DIR}')
    t0 = time.time()
    # the sectors run in scratch folders of their own, so a relative path to the simulator must be made absolute
    index = run_city(a.seed, a.ticks, a.fault_profile, a.vbus_loss, pathlib.Path(a.binary).resolve(), a.out, a.size, a.workers,
                     place=a.place)
    print(f"{index['id']}: {len(index['sectors'])} sectors, {a.ticks} ticks each, in {time.time() - t0:.0f} s -> {a.out}")
    for s in index['sectors']:
        print(f"  sector {s['sector']}  offset {s['offset']}  exits {s['exit_edges']:<24} {s['frames']} frames  {s['file']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
