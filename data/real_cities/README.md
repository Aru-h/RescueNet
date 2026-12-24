# Real-city data (Antakya 2023, Kathmandu 2015)

The data behind the real-city scenarios, so that it can be found again exactly as it was when the research was done
(1 November 2026), and the maps made from it (`maps/`), which the simulator runs.

| File | What |
|---|---|
| `sources.json` | Every source: what it is, its URL, file size, sha256, licence, the credit it requires, the date retrieved, and whether it can be downloaded again |
| `fetch.py` | Downloads the sources that can be downloaded again (about 660 MB, kept out of the repository) into a cache folder and checks each sha256 |
| `import_antakya.py` | Turns a 360 m square of Antakya into a sector the simulator can run, or nine of them into a city |
| `maps/` | The result: `.map` for the simulator (`--map`), `.json` for the page, `.city.json` for the nine sectors of a city (`city_run.py --place`). The `.json` holds data derived from OpenStreetMap and Microsoft footprints, so it stays under ODbL 1.0 |
| `snapshots/` | The two sources that cannot be downloaded again as they were, kept here compressed |

```
python3 data/real_cities/fetch.py            # download what is missing into ~/.cache/rescuenet/real_cities, check all
python3 data/real_cities/fetch.py --check    # check only
python3 data/real_cities/import_antakya.py c8_r10   # rebuild maps/antakya_c8_r10.map and .json (needs shapely, pyproj, pyshp, numpy)
python3 data/real_cities/import_antakya.py c8_r10 --city   # and the eight squares around it: maps/antakya_3x3.city.json
```

## The sources

| City | Source | Used for | Licence |
|---|---|---|---|
| Antakya | Liu et al. (2026), building damage data, Zenodo [10.5281/zenodo.18437501](https://doi.org/10.5281/zenodo.18437501): 17,148 hand-labelled damaged buildings, SAR estimate for 23,167 | Damage per building | CC BY 4.0 |
| Antakya | Microsoft Global ML Building Footprints, release 2026-02-03, quadkey 122112011 (Turkey and Syria parts) | Building footprints (no heights, no capture dates) | ODbL 1.0 |
| Antakya | Copernicus EMS [EMSR648](https://mapping.emergency.copernicus.eu/activations/EMSR648), AOI11 Antakya, grading product and monitoring v2 | Damage by city block, as a cross-check | Free reproduction and adaptation with credit |
| Kathmandu | OpenStreetMap buildings, central 2.3 km square, exported 1 November 2026 (snapshot) | Building footprints | ODbL 1.0 |
| Kathmandu | Copernicus EMS [EMSR125](https://mapping.emergency.copernicus.eu/activations/EMSR125), 01 Kathmandu, grading v4 (and the 961 points taken from it, snapshot) | Damage points, gathering points, road blocks | Free reproduction and adaptation with credit |
| Kathmandu | Microsoft Global ML Building Footprints, quadkey 123131221 | Comparison only | ODbL 1.0 |

Antakya roads and water: `snapshots/antakya_osm_roads_water_2026-07-15.geojson.gz` (OpenStreetMap data of 15 July 2026, fetched 20 November 2026). Kept as a snapshot because OpenStreetMap
changes, so a later export is a different map.

## Licences and credit

- **ODbL (OpenStreetMap, Microsoft footprints).** Credit "© OpenStreetMap contributors" or "Microsoft" wherever a map
  made from them is shown. Anything derived from them that is shared (such as the sector files the conversion will
  make) is shared under ODbL too.
- **CC BY 4.0 (Liu et al.).** Credit the authors and the dataset.
- **Copernicus EMS.** Credit "Copernicus Emergency Management Service (© European Union)" with the activation number.

## What the data cannot tell us

- The Kathmandu buildings are today's OpenStreetMap, not the city as it stood in April 2015.
- Copernicus calls its damage information a proxy and near-real-time estimate; very oblique images hide collapses, so
  it is a lower bound.
- Whether the 2026 Microsoft release still holds the buildings destroyed in 2023 is not yet checked.
- The Liu et al. hand labels come from imagery from March 2024 onwards and may include later demolitions.

The research behind this list is in the doc "RescueNet — Türkiye 2023 reconstruction research".
