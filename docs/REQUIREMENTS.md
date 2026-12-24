# REQUIREMENTS (the website, the sim page and its maps)

One place for everything the RescueNet pages must do. When a page and this file disagree, either the page is wrong or
this file is out of date: fix one of them in the same commit. Status: **DONE**, **PARTLY** (says what is missing),
**TO DO**, **OPEN** (a decision not made yet).

Research behind the map rules: the "Map notation" tab of the research doc. Code that implements them:
`laptop/tools/static/shared/rn-notation.js` (colours, classes, symbols, legend), used by every map.

## 1. Who the pages are for

| ID | Requirement | Status |
|---|---|---|
| A1 | A non-technical visitor (judge, press, public) understands what they are looking at within a few seconds, without reading a manual: a city, damaged buildings, teams moving, sites being worked and finished. | OPEN (sim page not built) |
| A2 | A technical reader (rescue coordinator, engineer) can read exact positions, IDs, timings, injected faults versus what was detected, and the radio traffic, one click away from the first view. | OPEN |
| A3 | Both audiences see the same data. No view shows something the others hide, except the ground-truth switch (H3). | OPEN |

## 2. Honesty (applies to every page, text and drawing)

| ID | Requirement | Status |
|---|---|---|
| H1 | No claims of lives saved, of "catching" something earlier than human operators, or of a working multi-board LoRa network. The board demo shows that the code runs on the STM32N6570-DK under µT-Kernel, on one board. See `docs/CLAIMS.md`. | DONE on the landing page |
| H2 | Simulated runs are labelled as simulated; real-city runs say which parts are real (map, damage) and which are simulated (teams, victims, faults). | PARTLY (run list cards do this; sim page TO DO) |
| H3 | Ground truth (injected faults, incidents no team knows about yet) is shown only behind a clearly labelled switch, and is never mixed into what the system "knows". | TO DO |
| H4 | Where a field standard has no honest equivalent in the simulator, the map leaves it out instead of imitating it: no D (deceased) victims, no A/B triage letters, no invented team IDs or INSARAG classifications. | DONE in the notation rules; TO DO on the sim page |
| H5 | Real data is credited as its licence requires (Liu et al. CC BY 4.0; OpenStreetMap ODbL; Copernicus EMS © European Union; Microsoft ODbL). | DONE on the run list |

## 3. Map notation (field standards)

Follows the INSARAG Guidelines 2020. A new version takes effect on 1 January 2027: re-check this section then.

| ID | Requirement | Standard | Status |
|---|---|---|---|
| N1 | Building damage, 0–100 in the simulator: 75+ red `#FF0000`, 50–74 orange `#E69800`, 25–49 yellow `#FFFF00`, below 25 an ink outline. Legend names the simulator's own classes (severe, moderate, slight). | Copernicus EMS grading colours | DONE (run list); TO DO (sim 2D and 3D) |
| N2 | The standard colours never follow the page's clock palette; only outlines take the page's ink, and every fill has an outline. | Contrast | DONE |
| N3 | Epicentre: a star. | USGS ShakeMap | DONE (run list) |
| N4 | Blocked road: crimson diamond with a white bar. | Copernicus "road barrier" | DONE (symbol) |
| N5 | Safe zones are "assembly points"; spontaneous gathering (real-city data) is magenta and drawn differently. | OCHA icon name; Copernicus "spontaneous site" | DONE (run list) |
| N6 | Incidents that could hold a live rescue (collapse, confined space, survivor signal, mass casualty) are worksites with an INSARAG ID: sector letter, hyphen, number in order of discovery (A-3). Numbering is computed over the whole run, so IDs never change while scrubbing. | INSARAG Vol II Man B 5.5 | TO DO |
| N7 | Sector letters skip I and O. The simulated grid (36 × 36) is one sector, A; the sectors around it are B, C, … the same size, nearest first. Sectors are a display overlay and the legend says so (the simulator does not sectorise). | INSARAG 5.5.3 | TO DO |
| N8 | Worksite state: outlined (no team yet), blue (team working), green with a line through the whole marking (complete). | ICMS colours; INSARAG 6.2 completion line | DONE (symbol); TO DO (sim) |
| N9 | Live victims shown as L-n. | INSARAG victim marking | TO DO |
| N10 | Gas, fire and chemical incidents are hazards written in plain words (GAS, FIRE, CHEM), not worksites. | INSARAG 6.2 | TO DO |
| N11 | Sector assessment, supplies, evacuation and road-clearing tasks are "other tasks" (small triangle), not worksites. | | DONE (symbol); TO DO (sim) |
| N12 | Never rely on colour alone: every status also differs in shape or line. | Colour-vision research | DONE in the symbols |
| N13 | Teams are "Team 4" with a status shape; no invented country codes. | | TO DO |

## 4. Pages and how they connect

```
Landing -> How do you want to connect?
   |- Simulation        -> Mission setup -> Sim page (live)
   |- Board             -> Connect a board -> Sim page (live, fed by the board)
   '- Watch a recorded run -> Run list -> Sim page (replay)
```

| ID | Requirement | Status |
|---|---|---|
| P1 | Landing page with the Simulation / Board choice and a "Watch a recorded run" link. In the app it opens `/replay`; as a hosted page it opens the published run list. | DONE |
| P2 | Run list: featured runs (real cities first, then our own scenarios), then "Your runs" (closed by default, live count), maps the same size in both. | DONE |
| P3 | One sim page, `/sim?run=…`, for replay; live runs and boards later feed the same page. "Take over from here" turns a replay into a live run without leaving the page. | TO DO |
| P4 | The app's `/` becomes the landing page; the old dashboard (`templates/index.html`, `static/dashboard/`) is removed, and `/` redirects to `/landing`. | DONE |
| P5 | Mission setup step after choosing Simulation: city (seed, or another at random), mission length (2, 6, 12 or 24 h), what goes wrong (realistic, the default: the causal fault model at its field rates; or none, movement, radio, supplies, mixed, rough, which are stress tests), radio loss under Advanced; 1 sector or 3 x 3, a city live at a pace or simulated first and watched after; a summary and the matching `./tron` command beside it. Only options the simulator really takes (`/api/run-live`: seed, ticks, fault_profile, link_loss); team count is shown as fixed. | PARTLY (built; Start opens the current dashboard until the sim page reads the choices) |

## 5. Sim page

| ID | Requirement | Status |
|---|---|---|
| S1 | Two map views: 3D (the default) and flat 2D (the fallback when WebGL is missing). The 2.5D view is removed. | TO DO |
| S2 | Both views carry over the old dashboard's behaviour (camera, map model, 3D view, replay, selection, timeline, consensus ring); its code (`static/dashboard/`) is removed, and the sim page (`templates/sim.html`, `static/shared/`) is the only implementation. The change is the look and the notation. | TO DO |
| S3 | Camera: the old dashboard's controls (drag to rotate, tilt between 15° and straight down, right-drag to pan, wheel to zoom at the cursor, Top, Reset, follow a team, fly to a site, Esc stops), plus a quick return to the standard angle. | TO DO |
| S4 | Timeline: play, pause, step, speed, scrubber with markers (worksite identified, worksite complete, detections), jump to the next event. Mission clock as "T+2 h 59 min" (one tick is 36 s). | TO DO |
| S5 | Teams panel: status in words, stamina and equipment as two labelled meters (dashed below 30, where the simulator sends a team to rest or restock), current worksite, what peers detected; injected faults only under ground truth (H3). Rows grow to fill the panel when there are few teams and shrink to a compact size before the list scrolls. | TO DO (frames carry `equipment` since this change; older recordings show "–") |
| S6 | Technical panels one click away: detection timeline (injected versus detected), peer-network ring, radio counters, raw tables. | TO DO |
| S7 | Event list in plain sentences built from the frames ("T+1 h 12 min: A-3 identified, 4 live victims reported"). | TO DO |
| S8 | Links to a moment: `/sim?run=…&t=…&view=flat`. | TO DO |
| S9 | Keyboard: Space play/pause, ←/→ one tick, Shift+←/→ ten, J next event, 1–0 pick a team, Esc back. | TO DO |

## 6. Map edge, zones and exits (OPEN)

The current map is one 36 × 36 grid. Real cities (Antakya, Kathmandu) are irregular, larger and made of several zones.

| ID | Question | Current thinking | Status |
|---|---|---|---|
| E1 | How is the edge of the simulated area shown? | The area is outlined in green (Copernicus area of interest). Around it, one sector deep on every side, the city carries on faded: `static/shared/rn-context.js` continues the roads, water and damage at the edge (roads leaving the map carry on at their class, a coast stays sea, a river keeps meandering, damage follows the run's own damage-by-distance curve). Drawn on the page, not simulated, not selectable, and never called the simulator's output. | DONE on the sim page (flat and 3D) |
| E2 | How do several zones fit together (e.g. Kathmandu's 19 sectors)? | One simulated grid is one INSARAG sector (A in a single-grid run). A multi-zone city is several grids, one sector each, with its own letter and boundary. | OPEN |
| E4 | Bigger maps in sim mode (later version). Board mode stays one 36 × 36 sector. Sim mode is sized in whole sectors (1 × 1, 2 × 2, 3 × 3), each sector its own cell of 10 teams running today's consensus (it is written for at most 16 teams), with cross-sector hand-off after. Needs: the grid size as a laptop build option, the generator's building and junction limits scaled (they are laptop-only storage, so the board is unaffected), `check-state-hash` still bit-for-bit for one sector, and a fresh evaluation before any claim about larger maps. | | DEFERRED |
| E3 | Exit tunnels (evacuation gateways). The old dashboard's tunnels used brute-forced paths and caused problems. | Not carried over. Redesign: exits sit where real roads cross the area's edge, derived from the road network, not searched for. | OPEN; old tunnel code excluded |

### 6a. Several sectors and real cities: decisions (20 November 2026)

Order of work: several sectors on the generated cities first, then a real city laid onto them. Raw data is saved and
checked in `data/real_cities/` (sources, licences, `fetch.py`, the Kathmandu snapshots).

| ID | Decision | Status |
|---|---|---|
| R1 | Real maps simulate on 10 m **blocks**: neighbouring real buildings merged into blocks (at most 256 a sector), each block carrying how many real buildings it holds, its worst damage and floors. The map *draws* the real building outlines over the blocks, each with its own damage. A 5 m simulation grid is a separate, later project (the grid size is used 329 times in 32 files; speeds, stamina, search radius and distances are in cells; the AI model's inputs are in cells; the board would grow 4x per grid table). | DECIDED |
| R2 | The first real sector is a middle-of-the-road one: density near the median, damage enough to keep 10 teams busy but not beyond them and the 20 incident slots. Show 2-3 candidates with numbers and pictures before building. Chosen: Antakya square `c8_r10` (152 buildings, 122 damaged, 34 of them severely). In the app: Setup, Place; `./tron ... --map=FILE`; importer `data/real_cities/import_antakya.py`. | DONE |
| R3 | Antakya damage: Liu et al. hand labels say *whether* a building is damaged, their SAR estimate *how badly*; Copernicus EMSR648 is a cross-check only. | DECIDED |
| R4 | Keep 20 incident slots per sector; the page says a run is a sample of the real damage. | DECIDED |
| R5 | Antakya is the only real city for now. The best-documented alternative found is Christchurch 2011 (`data/real_cities/RESEARCH_best_documented_quake.md`); for Kathmandu the UNOSAT Sankhu map (300 structures graded) was checked: a PDF only, CC BY-NC-SA 3.0, preliminary. Results are worded "on a reconstruction of central Antakya", never "in real earthquakes". | DECIDED |
| R6 | Sectors are independent cells of 10 teams (as INSARAG sectors ran); teams crossing sectors is a later project. | DECIDED |
| R7 | 3 x 3 sectors: DONE. Antakya's squares c7-c9 x r9-r11 (1,025 buildings) run as a recorded city: Setup, Place Antakya, Size 3 x 3; `city_run.py 1 --place antakya_3x3`. Streets cut by a sector's edge need not join inside it (teams walk open ground); what must hold is that the nine join up as one network. Still parked: teams arriving at their documented times (Antakya: Turkish teams from about tick 70, first international teams about tick 2,200, 45 international teams in Hatay's cell; sources in the doc "RescueNet — Türkiye 2023 reconstruction research") needs teams that join mid-run and a rule for how many of the region's teams worked in our ~1 km2; at most 10 a sector in today's core. | 3 x 3 DONE, arrivals PARKED (research kept) |
| R8 | Recorded several-sector runs first, live after. A live city runs one simulator per sector on one clock (`laptop/tools/city_live.py`): pause, pace and stop are for the whole city; any sector opens on the sim page and takes orders while the others carry on; stopping keeps what was played. Left alone, it is line for line the recorded city. | DONE |
| R9 | The city view: `/city` in the app (`templates/city.html`, data from `laptop/tools/city_data.py`). Every sector of a recorded city on one map at any moment, a table of its worksites and teams, click into a sector on the sim page (its own letter: E-1, E-2, ...; its real neighbours around it; take-over continues that very sector) and back. Cities are started from the setup page (Size: 3 x 3), run in the background with progress and Stop, and listed in the run list. `laptop/tools/city_site/build.py` exports one city as a static site from the same pages. | DONE |
| R11 | How sectors plan together: independent (done); an hourly report from every sector (worksites, free teams, teams flagged by three or more peers), shown on the city view, that no team acts on and that is assumed to arrive (done); teams moving between sectors only later, with team arrivals (R7). | DONE as far as decided |
| R10 | (Done for Antakya: `data/real_cities/ANTAKYA_FIT.md`.) Before the importer: a fit check that lays a real area onto the 3 x 3 grid and reports per sector the buildings and blocks against 256, whether the roads pass the generator's checks, and the damage against 10 teams and 20 slots (no simulator change). | DONE |

## 7. Platform

| ID | Requirement | Status |
|---|---|---|
| T1 | Works fully offline: every library and font is served by the app (`laptop/tools/static/`). | DONE (landing, run list) |
| T2 | Dashboard install: `pip install -r laptop/tools/requirements-app.txt` (Flask, pyserial), with an offline wheelhouse option. | DONE |
| T3 | Hosted copies (claude.ai artifacts) of the landing page and run list work without the app and say what needs the app. | DONE |
| T4 | Every page follows the clock palette (`static/shared/rn-sky.js`). Desktop and laptop screens only: the program never runs on a phone, so pages are not designed or tested for phone width. | DONE (landing, run list) |
| T5 | Respect "reduce motion". | PARTLY (old 3D view has it) |

## 8. Fatigue estimate: "tiring faster than expected" (OPEN, planned)

Idea: predict how fast each team should tire and recover, learn each team's own rates as it works, and flag a team
whose observed fatigue keeps running well ahead of that prediction. The same expected-versus-observed check the
detector already uses for other faults (and the mission execution twin uses for work left), applied to energy.
In the simulator stamina comes from a fixed formula (`core/team.c`: `change_stamina`, `team_travel_stamina_cost`,
the fitness tiers' soft floors), so the check only means something once a fault exists that changes it.

| ID | Step | Status |
|---|---|---|
| F1 | Research real work and rest data for rescue and fire crews (firefighter rehab standards such as NFPA 1584, USAR field and physiology studies): energy use by activity (heavy work, travel with load, standby), work-before-rest limits, recovery rates, heat and fitness effects. Record sources and numbers in the research doc, with their limits. | TO DO |
| F2 | Fatigue model: drain per tick by activity (work, travel, carrying load), recovery per tick while resting, starting rates from F1. Each team's rates are learned online (a simple filter on its own history), so a fitter team is not flagged for being fit. | TO DO |
| F3 | What counts as "observed" outside the simulator: time worked versus rested, slowing down on comparable terrain, optionally wearables (heart rate). Nobody reports a stamina percentage in the field, so the model must work from these. | TO DO |
| F4 | A new fault in the simulator that makes a team tire faster (standing in for injury, heat stress or illness), so the check can be measured like the other fault classes: detection rate, false alarms, delay, paired by seed. | TO DO |
| F5 | Wording: the alert says "tiring faster than expected", never "stamina fault confirmed"; results go into `docs/CLAIMS.md` as SIM-ONLY until tested against real data. | TO DO |
| F6 | On the sim page: the stamina meter shows the expected band behind the observed value, and the team row says "tiring faster than expected" when the gap stays large. | TO DO (after F1–F4) |

## 9. Open work (the running list)

Everything still to do that is not already a row above. Add to it as things come up; move a row to its section (or
delete it) when it is done.

| ID | What | Status |
|---|---|---|
| W1 | Named replay scenarios: which special runs to build and what to call them. The loading screen already shows a run's name and city (`static/shared/rn-loader.js`). | OPEN (choose them) |
| W2 | Re-run the detection evaluation on the rebuilt cities and update or withdraw each SIM-ONLY number in `docs/CLAIMS.md` (they were measured on the old cities). | DEFERRED (after the dashboard ships). A first run on the rebuilt cities (seeds 1001-1020, 3000 ticks, random faults, commit 24e661c) found: with the AI model, more incidents resolved (+3.0 a run, CI [1.4, 5.0]) and nearly every detection acted on, but far fewer faults detected (radio 51% to 8% by the system decision); rules vs rules+consensus: no real difference. Re-run with `make evaluate` before writing it into CLAIMS. |
| W3 | Board mode on real hardware: launch, the map, sending a team (`/api/board/override` and its acks), stop. So far only against the test-only fake board (`DASHBOARD_FAKE_BOARD=1`, `make check-sim-e2e`). | TO DO |
| W4 | On the sim page: the exits on the map (and a generator check that every exit is reachable from every safe zone), the radio per team in the Technical tab, the Worksites tab in the order the allocator weighs them. | DONE |
| W5 | Checks to bring over from the retired dashboard test into `check-sim-e2e` (list in the retirement commit's report; old test at `git show 49d5270:laptop/tools/dashboard_e2e_selftest.py`): stricter take-over comparison (teams, incidents, the new recording's `takeover_from`), run-control edge cases, Release clearing the frame's `override`, no drag-and-drop on a recording, building footprints and damage history from the data, the flat fallback without WebGL, 3D camera (orbit, zoom, Reset, Top, Follow), the page fitting the window. | DEFERRED (after the dashboard ships) |
| W6 | `KNOWN_LIMITATIONS.md` section D was reworded from the code when the old dashboard was retired: check each item against the running sim page. | DEFERRED (after the dashboard ships) |
| W7 | The published landing artifact (the copy with the run list) is behind the app: no intro, no speed choice, the old board link. Republish only if that link is shared. | TO DO (if shared) |
| W8 | City generator follow-ups, including the exits redesign (section 6). Also: 6 of seeds 1001-2000 go over the 20% limit for road in solid 2 x 2 blocks (21-24%; seeds 1225, 1298, 1384, 1618, 1834, 1850); seeds 1-200 pass. | DEFERRED |
