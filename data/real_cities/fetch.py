#!/usr/bin/env python3
"""Fetch the raw data for the real-city scenarios (Antakya 2023, Kathmandu 2015) and check every file.

The sources are listed in sources.json next to this script, each with its URL, size, sha256 and licence. The raw files
(about 660 MB in all) are not in the repository: this script downloads the ones marked refetchable into a cache folder
and checks each against its sha256. The two snapshots that cannot be downloaded again as they were (the Kathmandu
OpenStreetMap export and the points taken from the Copernicus grading) are in snapshots/ and are checked too.

  python3 data/real_cities/fetch.py                     download what is missing, check everything
  python3 data/real_cities/fetch.py --check             check only, download nothing
  python3 data/real_cities/fetch.py --seed-from DIR     first copy matching files found under DIR (by sha256), e.g. an
                                                        earlier download with other file names, then download the rest
  python3 data/real_cities/fetch.py --only antakya      one city (antakya or kathmandu)
  python3 data/real_cities/fetch.py --dest DIR          cache folder (default: ~/.cache/rescuenet/real_cities, or
                                                        $RESCUENET_REAL_CITIES)

Exit status 0 when every file selected is present and matches; 1 otherwise.
"""
import argparse
import gzip
import hashlib
import json
import os
import pathlib
import shutil
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent


def sha256_of(path, gz=False):
    h = hashlib.sha256()
    opener = gzip.open if gz else open
    with opener(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest):
    tmp = dest.with_name(dest.name + '.part')
    req = urllib.request.Request(url, headers={'User-Agent': 'rescuenet-fetch/1'})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as out:
        total = int(r.headers.get('Content-Length') or 0)
        got = 0
        for chunk in iter(lambda: r.read(1 << 20), b''):
            out.write(chunk)
            got += len(chunk)
            if total and sys.stderr.isatty():
                print(f'\r  {got / total:5.1%} of {total / 1e6:.1f} MB', end='', file=sys.stderr)
    if sys.stderr.isatty():
        print(file=sys.stderr)
    tmp.replace(dest)


def index_dir(root):
    """path -> size for every file under root (a file is hashed only when its size matches a source's)."""
    return {p: p.stat().st_size for p in pathlib.Path(root).rglob('*') if p.is_file()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dest', default=os.environ.get('RESCUENET_REAL_CITIES', str(pathlib.Path.home() / '.cache/rescuenet/real_cities')))
    ap.add_argument('--check', action='store_true', help='check only, download nothing')
    ap.add_argument('--seed-from', metavar='DIR', help='copy matching files (by sha256) from DIR before downloading')
    ap.add_argument('--only', choices=['antakya', 'kathmandu'])
    a = ap.parse_args()

    manifest = json.loads((HERE / 'sources.json').read_text())
    sources = [s for s in manifest['sources'] if not a.only or s['city'] == a.only]
    dest = pathlib.Path(a.dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    seeds = index_dir(a.seed_from) if a.seed_from else {}
    bad = 0

    for s in sources:
        if not s['refetchable']:   # a snapshot kept in the repository
            p = HERE / s['file']
            ok = p.exists() and sha256_of(p, gz=True) == s['sha256_uncompressed']
            print(f"{'ok     ' if ok else 'BAD    '} {s['id']:32} in the repository: {s['file']}")
            bad += not ok
            continue
        p = dest / s['file']
        if p.exists() and p.stat().st_size == s['bytes'] and sha256_of(p) == s['sha256']:
            print(f"ok      {s['id']:32} {p}")
            continue
        if seeds:
            for cand, size in seeds.items():
                if size == s['bytes'] and sha256_of(cand) == s['sha256']:
                    shutil.copyfile(cand, p)
                    print(f"copied  {s['id']:32} from {cand}")
                    break
            if p.exists() and sha256_of(p) == s['sha256']:
                continue
        if a.check:
            print(f"MISSING {s['id']:32} {p}")
            bad += 1
            continue
        print(f"get     {s['id']:32} {s['bytes'] / 1e6:.1f} MB from {s['url']}")
        try:
            download(s['url'], p)
        except Exception as e:   # network, 404, proxy: say which and carry on with the rest
            print(f"FAILED  {s['id']:32} {e}")
            bad += 1
            continue
        if sha256_of(p) != s['sha256']:
            print(f"BAD     {s['id']:32} downloaded, but the sha256 differs (the source may have changed): {p}")
            bad += 1
        else:
            print(f"ok      {s['id']:32} {p}")

    print(f"\n{len(sources) - bad} of {len(sources)} sources present and checked; files in {dest}")
    for line in manifest.get('still_to_fetch', []):
        print(f"still to fetch: {line}")
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
