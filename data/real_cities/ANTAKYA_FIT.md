# Antakya fit check

How well does central Antakya (6 Feb 2023 earthquake) fit the simulator's sector format? Analysis only: no simulator code was changed.

Reproduce: `python data/real_cities/antakya_fit_check.py` (options `--data-dir`, `--roads`, `--out`, `--road-rule`). Runs in about 20 s. Outputs are in `data/real_cities/antakya_fit/`: `antakya_squares.csv` (one row per square), `antakya_summary.json` (all numbers below), the PNGs. Numbers in this report come from the default run (`--road-rule hybrid`).

## 1. Short answer

- Buildings fit. No square comes near the 256-block limit (maximum 251 in the densest square of the zone, 747 footprints; median urban square 158 blocks).
- Roads do not fit as they are. Only 11 of 99 urban squares (16 of 148 in all) pass the generator's road checks. The cause is mostly the 2 x 2 rule (77 of 99 urban squares), which real Antakya streets break at 10 m resolution. The importer needs a road-thinning step, not just a rasteriser.
- Damage is heavy and nearly everywhere: 60 % of footprints are hand-labelled damaged. A typical urban square has 83 damaged blocks, far above 20 incidents at a time, so the importer must pick incidents from the damaged blocks.
- The 2026 Microsoft release does not look like it lost destroyed buildings (section 4), but the two damage layers and Microsoft disagree for about 15 % of buildings in each direction.
- Three candidate first sectors: `c8_r10`, `c6_r5`, `c2_r9` (section 6). Their 3 x 3 windows each have only 2 of 9 squares passing the road checks.

## 2. Method (every threshold)

| Step | Rule |
|---|---|
| Zone | Bounding box in lon/lat of the two Zenodo layers (hand labels and SAR), 36.1255 to 36.1786 E, 36.1864 to 36.2311 N. Projected to UTM 37N (EPSG:32637); the four corners form a slightly tilted quadrilateral (UTM grid convergence about 1.7 degrees). |
| Squares | 360 m x 360 m, aligned to the south-west corner (smallest UTM x and y of the corners). Grid is 14 x 15 = 210 candidates; 148 lie fully inside the zone and are kept (62 are cut by the tilted edge). Id `c<x>_r<y>`: x counts from the west, y from the south, both from 0. |
| Footprints | Microsoft `Turkey.csv.gz` + `Syria.csv.gz` (no Syrian building in the box). Prefilter: first vertex inside the lon/lat box + 0.004 degree. 27,118 loaded; 23,057 have their centroid in a kept square ("in the zone"). A footprint belongs to the square holding its centroid. |
| Damaged | Footprint overlaps a hand-labelled polygon with intersection area >= 25 % of the smaller of the two. 9 hand polygons have an empty geometry and were skipped (pyshp cannot read them). |
| Severity | `damage_lev` of the SAR polygon with the largest intersection, among SAR polygons passing the same 25 % rule (my choice: the task said "overlaps most"; the 25 % floor avoids slivers from outline shifts). None if no such polygon. A damaged footprint with SAR level 1 is rated slight (1,155 cases). A damaged footprint with no SAR polygon is "hand-only" (98 cases) and counts as severe in a block. A footprint that SAR rates 3 or 4 but no hand polygon covers is NOT damaged (hand label decides whether). |
| Road cells | OSM highway lines. Class widths as set in `ROAD_WIDTH`: motorway/trunk/primary/secondary (and their links) within 6 m of the centreline; tertiary, residential, unclassified, living_street within 4 m; service, track, footway, path, pedestrian: only the cells the line passes through. Other highway values (steps, cycleway) are ignored. **Rasterisation rule `hybrid` (default, my choice):** the cells the centreline passes through (line sampled every 1 m; a diagonal step also marks one bridging cell so that cells touch by an edge), plus every cell whose centre lies within the class width. See section 5 for why. |
| Water cells | Waterway river and canal within 6 m (cell touched by the buffer), plus `natural=water` rings filled. Streams and ditches ignored. Roads win over water (a bridge stays road). |
| Building cells | A cell where a footprint covers >= 30 % of the cell (>= 30 m2) OR where a footprint centroid falls. Roads and water win. |
| Blocks | Greedy per square: scan row by row (south to north, west to east); at an unassigned building cell grow right over unassigned building cells (max 8), then grow up row by row while the whole span is free building cells (max 8). Blocks never cross a square edge. |
| Block attributes | Footprints whose centroid cell is in the block; a footprint whose centroid cell became road or water goes to the nearest block cell of the same square within 3 cells (3,681 footprints, 16 %; 13 are lost). Worst damage: severe if any damaged footprint has SAR 4 or is hand-only, else moderate (SAR 3), else slight, else none. Damaged blocks = blocks with at least one damaged footprint. Heavy blocks = worst damage moderate or severe. Floors are not recorded: Microsoft height is -1 (unknown) for almost every footprint. |
| Road checks | Copied from `check_roads()` in `laptop/tools/city_generator_selftest.c`: 4-neighbour pieces; fail if a piece has 1-2 cells ("loose"); fail if the largest piece has under 95 % of road cells (`biggest*100 < total*95`); fail if cells in all-road 2 x 2 windows (each cell counted once) exceed 20 % of road cells (integer percent `in_blocks*100/total`). The generator's own self-test also requires a median of 12 % over many maps; not applied per square. A square with no road cells passes the connectivity test (as in the C code) but is flagged. |
| Access | Share of blocks with a road cell within 2 cells (Chebyshev, block rectangle grown by 2, clipped to the square). |
| Urban square | At least 100 footprints. 99 of 148 squares. |
| Candidates | Urban; its 3 x 3 window lies fully in the zone; blocks <= 256; damaged blocks >= 10; roads pass, or nearly pass (largest piece >= 90 %, at most 2 loose pieces, 2 x 2 share <= 25 %). Score = |footprints - median| / median + |damaged blocks - median| / median + 0.25 if roads only nearly pass. Medians are over the urban squares (167 footprints, 83 damaged blocks). Lowest score wins; the three windows must not overlap (centres at least 3 squares apart in x or y), otherwise the top three would be neighbours. 25 squares are eligible; the full ranking top 10 is in the JSON. |

## 3. Numbers per square

Urban squares (n = 99):

| | median | 90th pct | max |
|---|---|---|---|
| Microsoft footprints | 167 | 325 | 747 |
| SAR outlines | 168 | 334 | 874 |
| Blocks | 158 | 205 | 251 |
| Damaged blocks | 83 | 140 | 207 |
| Heavy blocks (moderate or severe) | 68 | 120 | 202 |
| Severe blocks | 19 | 41 | 95 |
| Road cells | 416 | 477 | 572 |
| Blocks with road access | 97 % | 99.6 % | 100 % (min 70 %) |

- Squares over 256 blocks: 0 of 148 (max 251). Under the literal `centre` road rule (section 5), 3 urban squares exceed 256, because gaps in the road raster let buildings merge; that is an artefact, not a real limit.
- Footprints vs SAR outlines: totals 23,057 vs 22,408 in the zone (ratio 1.03); per-square correlation 0.95. The two sources agree on density.
- Water: the median square has no water cells; the most any square has is 168 cells (presumably the Asi river; not checked on the map).
- Damaged blocks per square (all 148): median 60, 90th percentile 129, max 207. See `overview_damaged_blocks.png`: the dense, heavily damaged core is the middle and west; the north-east and south-east edges are lightly built.

![overview](antakya_fit/overview_damaged_blocks.png)

### Road checks, urban squares

Pass all three: 11 of 99 (16 of 148). Nearly pass: 24 more.

| Failure (squares can fail several) | urban squares |
|---|---|
| More than 20 % of road cells in solid 2 x 2 blocks | 77 |
| A loose piece of 1-2 cells | 33 |
| Largest road piece under 95 % | 23 |

- 2 x 2 share: median 30 %, 90th percentile 45 %, max 53 % (limit 20 %).
- Largest piece: median 98.3 %; 23 squares fall under 95 % (min 73 %). Likely causes are separate road islands (river cut, gaps in OSM); not checked square by square.
- Loose pieces: 37 in total over the urban squares, and all 37 touch the square border. They are the ends of roads cut by the sector edge, not real isolated roads.
- 2 of 148 squares have no road cells at all (outside the built-up area).

## 4. Match rates between the sources

(Polygons counted in the zone by centroid; match = intersection >= 25 % of the smaller polygon.)

| Question | Result |
|---|---|
| Hand-labelled damaged buildings with no Microsoft footprint | 2,433 of 16,568 = **14.7 %** (945 = 5.7 % do not overlap any footprint at all) |
| SAR buildings with no Microsoft footprint | 3,476 of 22,408 = **15.5 %** (1,297 = 5.8 % no overlap at all) |
| Footprints damaged (hand label) | 13,832 of 23,057 = 60 % |
| Footprints with no SAR polygon | 4,765 = 21 % |
| Hand polygons covering 2 or more footprints | 1,828 |
| Damaged footprints with SAR level 1 (SAR says undamaged) | 1,155 |
| Not hand-labelled but SAR 3 or 4 | 2,530 (2,030 moderate, 500 severe) |

Does the 2026 release lose destroyed buildings? The hand polygons without a footprint have almost the same SAR-level mix as all hand polygons: SAR level 3 or 4 is 76 % of the unmatched (1,848 of 2,433) against 79 % of all hand polygons; and of the hand polygons with SAR level 4, 13.7 % are unmatched (476 of 3,484) against 14.7 % overall. So unmatched buildings are not concentrated among the most severely damaged ones. **No evidence of a destroyed-building bias**, but I cannot exclude that the footprints were redrawn or merged (a hand polygon spanning several footprints, or footprint outlines shifted by more than the 25 % test tolerates). The 15 % mismatch is about equal in both directions, which points at outline disagreement more than at missing buildings. Uncertain: I did not check by eye outside the three candidate windows.

Copernicus EMSR648 cross-check (built-up blocks of the monitoring product; 3,689 polygons: 3,295 no visible damage, 114 possibly, 212 damaged, 68 destroyed; 144 squares touch one): footprints inside a CEMS "destroyed" block are hand-damaged in 92 % of cases, "damaged" 81 %, "possibly damaged" 73 %, "no visible damage" 60 %. The ordering agrees, but CEMS is much more optimistic (60 % hand-damaged inside "no visible damage" blocks). CEMS blocks are coarse and the product is a monitoring layer from a later date, so I do not read this as an error in the hand labels. Uncertain.

## 5. Road rasterisation: why the default is `hybrid`

The brief's widths (4 m and 6 m from the centreline) cannot be drawn well on 10 m cells. I ran three rules (all numbers urban squares, n = 99):

| Rule | Pass roads | 2 x 2 median | Largest piece median | Loose pieces median | Squares > 256 blocks |
|---|---|---|---|---|---|
| `centre` (literal: cell centre within width) | 0 | 9 % | 16.5 % | 74 | 3 |
| `box` (any part of the cell within width) | 0 | 96 % | 99.2 % | 0 | 0 |
| `hybrid` (default: centreline cells + centre rule) | 11 | 30 % | 98.3 % | 0 | 0 |
| centreline cells only, every class 1 cell wide (run with all widths set to `None`) | 14 | 30 % | 98.3 % | 0 | 0 |

- `centre` shatters the network: an 8 m band misses cells whose centre lies more than 4 m from the line. Almost every square fails connectivity.
- `box` makes every road two or more cells wide, so nearly all road cells sit in 2 x 2 blocks.
- Even 1-cell-wide centrelines give a median 30 % in 2 x 2 blocks (urban squares 14 of 99 pass). The reason is geometry: parallel streets, junction clusters and staircase diagonals in a dense street network at 10 m.
- Sensitivity to the rule is large for roads, small for buildings (blocks per square vary only with merging gaps).

## 6. Candidate first sectors (R2: middle of the road)

Medians among urban squares: 167 footprints, 83 damaged blocks. 25 squares were eligible. Candidate windows are not allowed to overlap. The ranked list continues in the JSON (`top10_ranked`: after c8_r10 and c6_r5 come c7_r8, c4_r6, c5_r5, c7_r9, c2_r9). c7_r8 ranked 3rd but touches the window of candidate 2, so c2_r9 (rank 7 overall) is the third non-overlapping choice and only nearly passes (one loose piece).

| | Candidate 1: `c8_r10` | Candidate 2: `c6_r5` | Candidate 3: `c2_r9` |
|---|---|---|---|
| Footprints / SAR outlines / hand polygons | 148 / 158 / 127 | 179 / 177 / 172 | 184 / 206 / 155 |
| Damaged footprints (slight / moderate / severe) | 118 (27 / 59 / 32) | 164 (32 / 78 / 54) | 135 (21 / 77 / 37) |
| Building cells | 565 | 511 | 409 |
| Blocks (limit 256) | 157 | 141 | 164 |
| Damaged blocks (heavy / severe) | 82 (61 / 24) | 93 (82 / 38) | 95 (83 / 30) |
| Road cells | 303 | 299 | 394 |
| Largest piece / loose pieces / 2 x 2 share | 97 % / 0 / 11 % | 96 % / 0 / 16 % | 99.5 % / 1 / 16 % |
| Roads pass | yes | yes | **no** (1 loose piece) |
| Blocks with road access | 94 % | 92 % | 100 % |
| Water cells | 0 | 0 | 0 |
| CEMS polygons touching (none / possibly / damaged / destroyed) | 15 / 2 / 4 / 0 | 15 / 0 / 5 / 0 | 26 / 0 / 1 / 0 |
| 3 x 3 window: squares passing roads | 2 of 9 | 2 of 9 | 2 of 9 |
| 3 x 3 window: footprints / blocks / damaged blocks | 999 / 1,135 / 589 | 1,614 / 1,447 / 899 | 1,676 / 1,432 / 879 |
| 3 x 3 window: squares over 256 blocks | 0 | 0 | 0 |

Note for all three: 82-95 damaged blocks against at most 20 open incidents. No candidate has water; if a river crossing should be exercised, a square along the Asi is needed (not among the candidates).

![candidate 1](antakya_fit/candidate1_c8_r10.png)

![candidate 2](antakya_fit/candidate2_c6_r5.png)

![candidate 3](antakya_fit/candidate3_c2_r9.png)

## 7. What the real-map importer will need to handle

1. **Road thinning.** About 84 % of urban squares fail the generator's road checks as rasterised. Mostly the 2 x 2 rule: the importer must thin road blobs (drop redundant parallel or footway/service lines, keep one cell wide where streets are close, widen only arterials) or the self-test needs a different rule for imported sectors. Decision for the project: which one.
2. **Rule-dependent roads.** A literal 4 m / 6 m width breaks connectivity (`centre`) or fills 2 x 2 (`box`); the importer needs its own rule, with 4-connected centrelines.
3. **Sector-edge cuts.** All loose road pieces (37 in urban squares) are road ends cut by the border. Roads should be traced across sector seams, or ends within 2 cells of the border should be extended/trimmed. The generator also checks that a road crosses 90 % of sector edges; not checked here.
4. **Disconnected road islands.** 23 urban squares have a largest piece under 95 % (possibly OSM gaps or river-cut roads). Need a repair step (link nearest pieces) or a drop of tiny islands.
5. **Blocks over 256.** Not a problem for the default rule here (max 251), but close to the limit in the densest squares (747 footprints). Keep a cap with a rule for what to drop (smallest, undamaged first). If roads are drawn thinner than in the default, blocks per square rise.
6. **Footprints over roads.** 16 % of footprints (3,681) have their centroid cell on a road or water cell; they were moved to the nearest block, 13 were lost. The importer needs an explicit rule (shift building, shrink road, or drop).
7. **Unmatched damaged buildings.** 14.7 % of hand-labelled buildings (2,433) and 15.5 % of SAR buildings have no Microsoft footprint; 98 footprints are damaged with no SAR severity. Decide: add the hand/SAR outline as a footprint, or ignore. Footprints marked damaged by hand but SAR level 1 (1,155) and SAR 3-4 without a hand label (2,530) need a stated priority (project rule R1: hand label decides whether, SAR how badly).
8. **Damage far above incident capacity.** 60 % of footprints are damaged; a typical square has 83 damaged blocks vs 20 open incidents. The importer or the scenario must sample incidents (for example weighted by worst damage), and say what the other damaged blocks do (visible as rubble but not an incident).
9. **Block merging cost.** The greedy merge gives about one block per footprint (19,321 blocks for 23,057 footprints), so a block mostly stands for 1 building; the "number of real buildings per block" attribute will often be 1, and mixed damage in a block is rare. Worst damage is a fair summary.
10. **No floors.** Microsoft height is -1 almost everywhere; floors will need another source or a default.
11. **Water.** Only river-side squares have water; river crossings (bridges) are kept as road because roads win over water. Streams and ditches are ignored.
12. **Empty hand geometries.** 9 of 17,148 hand-labelled polygons have no geometry; pyshp cannot read them (skipped).

## 8. Uncertain / not verified

- The 25 % overlap rule, the 30 % cell cover, the road widths and the `hybrid` rasterisation are my choices (the brief left some open); results move with them, roads most.
- "Hand-only" and "SAR level 1 but hand-damaged" are rated severe and slight respectively; this is a convention, not data.
- Zone squares near the tilted edge were dropped; the zone covers only the area the two damage layers cover, so there are no squares for the wider town.
- I looked at the pictures of candidate 1 only in detail; the others were generated by the same code.
- The OSM snapshot is dated 2026-07-15 (post-earthquake rebuilding and clearance are in it, while the footprints are the 2026 Microsoft release); roads and buildings do not date from the same moment as the damage labels.
- The git working tree already had modified files in `core/` and `laptop/main.c` before this work; I did not touch them.
