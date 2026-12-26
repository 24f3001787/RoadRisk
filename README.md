# RoadRisk: rural-highway risk screening and intervention prioritiser

**Road Safety Hackathon 2027 (IIT Madras) · Theme 1: Safer Speeds on Rural Roads and Highways**
**Pilot corridor:** NH-65 in Telangana (Zaheerabad – Sangareddy – Hyderabad – Choutuppal – Suryapet – Kodad), about 316 km.

## What it does
District road-safety committees have long lists of "black spots" but no open, repeatable way to decide
**which stretches to inspect first and which low-cost fix to try**. RoadRisk:

1. cuts the highway into about 500 m stretches and measures each one (curve radius from geometry, lanes,
   division, lighting, speed limit, surface, ramps, roundabouts, lane drops, works);
2. scores each stretch with a transparent risk index, with a **day / night / all-hours** view;
3. explains every score ("why this stretch?") and shows how much of it rests on real data versus assumptions;
4. recommends fixes with **published effect sizes** and relative costs, and plans a budget;
5. checks itself: data completeness, weight sensitivity and, once coordinates are added, agreement with
   police/NHAI black spots.

**Road users protected:** everyone on high-speed rural highways: car occupants, truck and bus occupants,
two-wheeler riders, and pedestrians at village crossings.

## Run it
```bash
pip install -r requirements.txt
python app.py            # http://127.0.0.1:5000
python tests/test_smoke.py
```
Python 3.10+. Needs internet only for the background map tiles (OpenStreetMap); Leaflet is bundled. No API keys.
Team: Kondle Sri Saanvi, Sunkari Hasini, Singa Srivally. Step-by-step run and check guide: `docs/RUN_AND_CHECK.md`. Demo script: `docs/DEMO_SCRIPT.md`.

## What is real, what is assumed
| Item | Status |
|---|---|
| Road geometry and tags | **Real**: OpenStreetMap (Overpass export of NH-65), ODbL. |
| Curve radius, length, lanes, division | **Measured** from that geometry. |
| Lighting, speed limit, surface | **Real where tagged** (13%, 23%, 28% of stretches). Missing = *assumed* and flagged, never treated as safe. |
| Telangana 2025 context (27,236 accidents, 7,687 deaths, 41.6% at night, over-speeding, NH share) | **Real**: MoRTH *Road Accidents in India 2025*; see `data/context/telangana_2025.json` for table references. |
| Crash-reduction ranges for fixes | **Published**: US FHWA Proven Safety Countermeasures (FHWA-SA-21-071). Transfer to India is an **assumption**. |
| Index weights | **Derived from published risk ratios** (table on the Validation page), not fitted to crashes. Two minor weights are judgment, flagged. |
| Costs | **Relative units**, anchored to one real number: a curve-sign package of about ₹34,000 in materials (Telangana Common Schedule of Rates 2024-25, Part-II p.38, our assumed quantities); lighting uses the SoR solar-light rates (Part-III ELEC-3.7.1). Other fixes are order-of-magnitude estimates. See `config/costs.json`. |
| Crash locations, traffic volume | **Not available openly.** See "Adding real data". |

There is **no accuracy percentage** because no stretch-level crash outcomes were available. The index ranks
engineering risk factors; it is a screening tool, not a crash predictor.

## Index
`score = 100 × Σ(weight × hazard) / Σ(weight)` over eight factors, each hazard 0–1.
**Weights = ln(RR), normalised**, where RR is how many times riskier the worst state of a factor is than its best state (risk factors multiply, so log-risks add, as in the AASHTO Highway Safety Manual):

| Factor | RR | Weight | Source |
|---|---|---|---|
| Junctions and merges | 4.55 | 0.267 | FHWA: roundabout cuts fatal+injury crashes 78-82% (low end) |
| Speed environment | 3.25 | 0.208 | Elvik 2009 power model, rural fatal exponent 4.1, 80 vs 60 km/h |
| Night visibility | 3.0 | 0.193 | NHTSA DOT HS 810 948: fatality rate about 3x at night |
| Curve sharpness | 2.05 | 0.126 | AASHTO HSM curve CMF, R=150 m |
| Pedestrians and settlements | 1.56 | 0.078 | FHWA crossings cut pedestrian crashes 25-47% (midpoint) |
| Pavement | 1.3 | 0.046 | judgment (no usable published number) |
| Works, lane drops, structures | 1.3 | 0.046 | judgment |
| Head-on / run-off exposure | 1.22 | 0.035 | MoRTH 2025: head-on = 18.9% of deaths; FHWA: median barrier up to 96% |

The first version used expert guesses (`OLD_WEIGHTS` in `roadrisk/scoring.py`); they were replaced once and frozen, not tuned to the test.
Night view multiplies visibility ×2.0, curves ×1.3, pedestrians ×1.2; day view multiplies visibility ×0.3 (assumption).
"All hours" blends the two using the real share of night accidents (41.6%). Rural = more than 25 km from the nearest urban centre listed in config/settings.json (default: Hyderabad; an assumption). Pieces shorter than 30 m are ignored.

## Results (honest summary)
- 1,606 stretches (1,264 rural), 631 km of carriageway. Mean data confidence 65%.
- **Black-spot check** (16 of 22 listed NHAI/police black spots located, positions approximate): 10 of 16 fall in the riskiest 10% of stretches and 13 of 16 in the riskiest 20% when the village and junction factors are switched off (the fair version, since the spots were located from village positions); 12 of 16 in the top 20% with every factor on. Chance would give about 1.6 / 3.2. Small sample, so intervals are wide (top 20%: 57-93%).
- **Where it fails:** Mukundapuram (10th percentile), Narketpally (22nd, with all factors on), the IIT Hyderabad spot and Chautuppal (fair version 35th and 47th). These are listed on the Validation page.
- **Stability:** across 200 random weight changes the rank correlation is 0.93 (worst 5%: 0.88), but only 54% of the top-10% stretches stay in it. Use the list to decide where to inspect first, not as a verdict.
- No accuracy percentage is claimed. Not modelled: traffic volume, real speeds, weather.

## Adding real data (everything is optional; the app runs without it)
| File | What | Effect |
|---|---|---|
| `data/optional/junctions.geojson` | side-road junction nodes (query below) | "Junctions" factor becomes data-backed |
| `data/optional/pois.geojson` | bus stops, crossings, schools, villages (query below) | "Pedestrians" factor becomes data-backed |
| `data/validation/black_spots_nh65.csv` | 16 of 22 listed black spots located (approximate); the other 6 are not on NH-65 or could not be verified | Validation page runs the black-spot check (more spots = stronger test) |
| `data/optional/crashes.csv` | police/iRAD records: `lat,lon,killed,injured` | observed deaths shown per stretch |
| `config/costs.json` | Schedule-of-Rates values, `inr_per_unit` | rupee totals in the planner and report |

Overpass Turbo queries (https://overpass-turbo.eu → paste → Run → Export → GeoJSON):

```
/* junctions.geojson */
[out:json][timeout:180];
area["name"="Telangana"]["admin_level"="4"]->.a;
way["highway"]["ref"~"NH ?65"](area.a)->.nh;
way(around.nh:5)["highway"]["highway"!~"^(trunk|trunk_link|motorway|motorway_link|construction)$"]->.side;
node(w.nh)(w.side);
out;
```
```
/* pois.geojson */
[out:json][timeout:180];
area["name"="Telangana"]["admin_level"="4"]->.a;
way["highway"]["ref"~"NH ?65"](area.a)->.nh;
(
  node(around.nh:60)["highway"~"^(bus_stop|crossing)$"];
  nwr(around.nh:300)["amenity"~"^(school|college|university|hospital|clinic|marketplace|bus_station)$"];
  node(around.nh:600)["place"~"^(village|town|hamlet|suburb)$"];
);
out center;
```

## Use it on another road
1. Export that highway from Overpass (change `NH ?65` in the first query) and save it under `data/raw/`.
2. Edit `config/settings.json`: `highway_file`, `black_spots_file` (optional), `projection_lat` (the road's average latitude) and `urban_centres` (towns along the road and the radius treated as built-up; `[]` = everything rural).
3. Change the header text in `templates/base.html` and the state figures in `data/context/telangana_2025.json` (that state's row of the MoRTH report). Restart the app.

## Who deploys it and what it takes
- **Users:** district road-safety coordination committees, the police road-safety wing, NHAI regional offices and R&B engineers.
- **Run cost:** one laptop or a small server; free open data; no licences.
- **After the pilot:** feed the state's iRAD crash records (`crashes.csv`) so the same pipeline reports observed
  deaths per stretch; re-fit weights on those records with spatial cross-validation; add traffic counts
  as an exposure term; extend to other highways by exporting their OpenStreetMap geometry.

## Limits (also on the Validation page)
Weights come from mostly US studies; traffic volume is missing; side-road junctions and villages are missing until loaded;
lighting and speed limits are sparsely tagged; fix effects come from US studies; weather is not modelled;
the night view is an assumption-based re-weighting except for the observed 41.6% night share.

## Layout
```
app.py                 Flask app and JSON API
roadrisk/segments.py   OSM ways -> measured stretches (+ optional layers)
roadrisk/scoring.py    hazards, weights, day/night/all views, explanations
roadrisk/interventions.py   fix catalogue, effect ranges, budget planner
roadrisk/validate.py   completeness, sensitivity, black-spot check
templates/             map, validation and printable report pages
data/ config/ tests/
```

## Credits
Road data © OpenStreetMap contributors (ODbL). Accident statistics: Ministry of Road Transport and Highways,
*Road Accidents in India 2025*. Fix effect sizes: US Federal Highway Administration, *Proven Safety
Countermeasures* (FHWA-SA-21-071 and cited fact sheets). Black-spot names: NHAI list reported by The Hans India
and Telangana Today. Libraries: Flask, NumPy, Leaflet.

See `docs/DEMO_SCRIPT.md` for the 2-minute demo video script.
