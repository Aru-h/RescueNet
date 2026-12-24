#!/usr/bin/env python3
"""Checks every real place in data/real_cities/maps against what the simulator does with it (make check-real-map).

The simulator must take a real map as it is: the same streets, water, buildings, damage and blocked streets as in the
file, nothing dug or knocked down during the run, worksites only at buildings the survey found damaged, and every
assembly point and exit reachable. A map that does not fit must be refused. The sectors of a city must join up: water
and streets go on across every border.

  real_map_selftest.py [MAP ...]      only these maps (e.g. antakya_c8_r10), or "cities" for the borders"""
import json
import subprocess
import sys
import tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
MAPS = ROOT / "data" / "real_cities" / "maps"
G = 36
CITIES = [json.loads(p.read_text()) for p in sorted(MAPS.glob("*.city.json"))]
# a sector of a city has its exits on the city's outer edges; run it with those
EDGES = {s["map"]: [f"--exit-edges={e}"] for c in CITIES for s in c["sectors"]
         for e in ["".join(k for k, on in (("T", s["row"] == 0), ("B", s["row"] == c["size"] - 1), ("L", s["col"] == 0), ("R", s["col"] == c["size"] - 1)) if on)] if e}
failed = 0


def check(ok, what):
    global failed
    failed += not ok
    print(("PASS  " if ok else "FAIL  ") + what)


def read_map(path):
    t = path.read_text().split("\n")
    at = {k: t.index(k) + 1 for k in ("ground", "blocked", "assembly", "zones")}
    m = {k: t[i:i + G] for k, i in at.items()}
    n = next(i for i, l in enumerate(t) if l.startswith("buildings "))
    m["buildings"] = [tuple(int(v) for v in l.split()) for l in t[n + 1:n + 1 + int(t[n].split()[1])]]
    return m


def start(path, seed, ticks, cwd):
    return subprocess.Popen([str(ROOT / "tron"), str(seed), "1", str(ticks), "--live", "--trace", "--diag", "--tick-delay-ms=0",
                             "--fault-profile", "combined", f"--map={path}", *EDGES.get(path.stem, [])], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def cells(static):
    """road, water and blocked cells of a STATICMAP"""
    road, water, blocked = {}, set(), set()
    for y, row in enumerate(static["rows"]):
        for x in range(G):
            f = int(row[x * 8:x * 8 + 2], 16)
            if (f >> 2) & 7:
                road[(x, y)] = (f >> 2) & 7
            if f & 2:
                water.add((x, y))
            if f & 32:
                blocked.add((x, y))
    return road, water, blocked


def check_map(path):
    print(f"-- {path.stem}")
    m, place = read_map(path), json.loads(path.with_suffix(".json").read_text())
    want_road, want_water = {}, set()
    for y, row in enumerate(m["ground"]):
        for x, c in enumerate(row):
            if c in "1234abcd":
                want_road[(x, y)] = "1234".index(c) + 1 if c in "1234" else "abcd".index(c) + 1
            if c in "~abcd":
                want_water.add((x, y))
    want_blocked = {(x, y) for y, r in enumerate(m["blocked"]) for x, c in enumerate(r) if c == "#"}
    want_blocks = [(x + w // 2, y + h // 2, w, h, fl, dmg, n) for x, y, w, h, fl, dmg, n in m["buildings"]]
    damage = {(b[0], b[1]): b[5] for b in want_blocks}
    cut = {(x, y) for y, r in enumerate(m["ground"]) for x, c in enumerate(r) if c == ":"}
    points = {(x, y) for y, r in enumerate(m["assembly"]) for x, c in enumerate(r) if c == "+"}

    with tempfile.TemporaryDirectory() as tmp:
        dirs = []
        for s in (1, 2, 3):
            (Path(tmp) / str(s)).mkdir()
            dirs.append((s, start(path, s, 1200, Path(tmp) / str(s))))
        for s, p in dirs:
            maps, envs, sites, zones, last, stood = [], [], {}, set(), None, set()
            for l in p.stdout:
                if l.startswith("STATICMAP "):
                    maps.append(json.loads(l[10:]))
                elif l.startswith("STATICENV "):
                    envs.append(json.loads(l[10:]))
                elif l.startswith("LIVEFRAME "):
                    last = json.loads(l[10:])
                    stood |= {(t["x"], t["y"]) for t in last["teams"]}
                    for i in last["incidents"]:
                        sites.setdefault(i["id"], (i["type"], i["x"], i["y"]))
                    zones |= {(z["x"], z["y"]) for z in last["safezones"] if z.get("capacity", 0) > 0}
            p.wait()
            check(p.returncode == 0 and last["tick"] >= 1199 and envs[0].get("map") == path.stem, f"run {s}: 12 hours run to the end on this map")
            first, end = cells(maps[0]), cells(maps[-1])
            check(first[0] == want_road and first[1] == want_water, f"run {s}: exactly the file's {len(want_road)} street cells and its water; none dug")
            check(first[2] == want_blocked, f"run {s}: exactly the file's {len(want_blocked)} blocked street cells")
            check(end[0] == want_road and end[1] == want_water, f"run {s}: the streets are the same at the end")
            got = [[(b["x"], b["y"], b["w"], b["h"], b["floors"], b["damage"], b["count"]) for b in e["buildings"]] for e in envs]
            check(got[0] == want_blocks, f"run {s}: exactly the file's {len(want_blocks)} blocks, floors, damage and counts")
            check(all(g == want_blocks for g in got), f"run {s}: the surveyed damage does not change during the run")
            collapses = [(x, y) for t, x, y in sites.values() if t == 0]
            check(len(collapses) >= 10 and all(damage.get(c, 0) >= 50 for c in collapses), f"run {s}: {len(collapses)} collapse worksites, all at buildings surveyed as moderate or severe")
            check(bool(zones) and zones <= points, f"run {s}: the teams' assembly points are the file's")
            dry = {(x, y) for x in range(G) for y in range(G)} - (want_water - set(want_road)) - cut
            check(stood <= dry, f"run {s}: no team is ever in the water" + (" or on the land that is cut off" if cut else ""))
            a = min(zones)
            seen, q = {a}, deque([a])
            while q:
                x, y = q.popleft()
                for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if c in dry and c not in seen:
                        seen.add(c)
                        q.append(c)
            exits = {(g["x"], g["y"]) for g in envs[0]["gateways"]}
            sides = (EDGES.get(path.stem) or ["=TBLR"])[0].split("=")[1]
            on = {(x, y) for x, y in seen if (y == 0 and "T" in sides) or (y == G - 1 and "B" in sides) or (x == 0 and "L" in sides) or (x == G - 1 and "R" in sides)}
            streets = exits & set(want_road)
            # exits are 100 m apart where they can be; one is on open ground only where no street leaves that far from the others
            spare = [r for r in on & set(want_road) if all(abs(r[0] - e[0]) + abs(r[1] - e[1]) >= 10 for e in streets)]
            check(len(exits) == 3 and exits <= on and streets and (len(streets) == 3 or not spare), f"run {s}: three exits, {len(streets)} on streets, all reachable from the assembly points")
            check(zones <= seen, f"run {s}: every assembly point can be reached from the others")

        S = place["summary"]
        out = place["outlines"]
        check(place["id"] == path.stem and len(out) == S["buildings"] == sum(b[6] for b in want_blocks) + S["cut_off_buildings"] + S["lost"], f"the page's {len(out)} outlines are the buildings the blocks stand for" + (f", and {S['cut_off_buildings']} on cut-off land" if S["cut_off_buildings"] else ""))
        worst = {}
        for o in out:
            if o["block"] is None:
                continue
            worst[o["block"]] = max(worst.get(o["block"], 0), o["damage"])
        check(worst == {i: b[5] for i, b in enumerate(want_blocks)}, "each block carries the worst damage of its buildings")
        check(all(place.get(k) for k in ("known", "assumed", "credit", "sources")), "the place says what is known, what is assumed, and whose data it is")

        text = path.read_text()
        row = next(i for i, l in enumerate(text.split("\n")) if l == "ground") + 1
        lines = text.split("\n")
        b0 = next(i for i, l in enumerate(lines) if l.startswith("buildings ")) + 1

        def with_line(i, v):
            return "\n".join(lines[:i] + [v] + lines[i + 1:])
        bad = {"cut short": text[:len(text) // 2], "no 'end'": text.replace("\nend", ""), "a short row": with_line(row, lines[row][:-1]),
               "an unknown character": with_line(row, "?" + lines[row][1:]), "another grid": text.replace("grid 36 36", "grid 40 40"),
               "a building off the map": with_line(b0, "35 35 4 4 4 60 1"), "two buildings in one place": with_line(b0, lines[b0 + 1]),
               "a wrong version": text.replace("MAP 1", "MAP 2", 1)}
        for what, t in bad.items():
            f = Path(tmp) / "bad.map"
            f.write_text(t)
            r = subprocess.run([str(ROOT / "tron"), "1", "1", "5", f"--map={f}"], cwd=tmp, capture_output=True, text=True, timeout=20)
            if r.returncode != 2 or "map " not in r.stderr:
                check(False, f"a bad map is refused: {what} (exit {r.returncode})")
                break
        else:
            check(True, f"bad maps are refused with a reason: {', '.join(bad)}")


def pieces(cells):
    left, out = set(cells), []
    while left:
        q = [left.pop()]
        n = 1
        while q:
            x, y = q.pop()
            for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if c in left:
                    left.remove(c)
                    q.append(c)
                    n += 1
        out.append(n)
    return sorted(out, reverse=True)


def check_borders(city):
    """The sectors laid side by side: one street network, one river."""
    print(f"-- {city['id']}")
    road, water, cut, step = {}, set(), set(), []
    for s in city["sectors"]:
        for y, row in enumerate(read_map(MAPS / f"{s['map']}.map")["ground"]):
            for x, c in enumerate(row):
                at = (s["col"] * G + x, s["row"] * G + y)
                if c in "1234abcd":
                    road[at] = c
                if c in "~abcd":
                    water.add(at)
                if c == ":":
                    cut.add(at)
    n = city["size"] * G
    check(len(city["sectors"]) == city["size"] ** 2 and len({(s["col"], s["row"]) for s in city["sectors"]}) == city["size"] ** 2, f"{len(city['sectors'])} sectors, each in its place")
    for b in range(G, n, G):
        for i in range(n):
            step += [(b, i)] if ((b - 1, i) in water) != ((b, i) in water) else []
            step += [(i, b)] if ((i, b - 1) in water) != ((i, b) in water) else []
    check(len(step) <= 4, f"the water goes on across the borders ({len(step)} cells differ, as its banks slant)")
    p = pieces(road)
    check(p[0] >= .95 * len(road), f"the streets are one network across the borders ({p[0]} of {len(road)} cells; other pieces {p[1:]})")
    p = pieces({(x, y) for x in range(n) for y in range(n)} - (water - set(road)))
    check(len(p) == 1, "every dry cell of the city can be walked to from every other")
    outlines = [tuple(map(tuple, o["rings"][0])) for s in city["sectors"] for o in json.loads((MAPS / f"{s['map']}.json").read_text())["outlines"]]
    check(len(set(outlines)) == len(outlines), f"{len(outlines)} buildings, none in two sectors")


found = sorted(MAPS.glob("*.map"))
check(bool(found), f"{len(found)} real map(s) in data/real_cities/maps")
want = sys.argv[1:]
if not want:                                    # everything: a process a map, two at a time (each runs three simulators)
    with ThreadPoolExecutor(2) as pool:
        for r in pool.map(lambda n: subprocess.run([sys.executable, __file__, n], capture_output=True, text=True), [f.stem for f in found] + ["cities"]):
            print("\n".join(r.stdout.split("\n")[1:-2]) + r.stderr)
            failed += r.returncode != 0
for f in found:
    if f.stem in want:
        check_map(f)
if "cities" in want:
    for c in CITIES:
        check_borders(c)
print(f"{'FAILED: ' + str(failed) if failed else 'ALL PASS'}")
sys.exit(1 if failed else 0)
