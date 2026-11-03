# Reproducible evaluation

Run date: 17 October 2026. Python 3.13.5, NetworkX 3.6.1; the full validated package set is recorded in `requirements-lock.txt`. These results use the included seed-42 synthetic dataset. They are not measurements of Bengaluru's municipal service.

## Default seven-day experiment

Command: `.venv/bin/python -m waste_route --days 7 --output results/default`

| Policy | Distance (km) | Completed / required requests | Collected mass (kg) | Final inventory (kg) |
|---|---:|---:|---:|---:|
| Fixed street order | 267.928 | 660 / 660 | 1,373.747 | 0 |
| Nearest neighbour | 226.128 | 660 / 660 | 1,373.747 | 0 |
| Optimized | 198.014 | 660 / 660 | 1,373.747 | 0 |

On this specific synthetic dataset, the optimized route set travels about 26.1% less than fixed order and 12.4% less than nearest neighbour, with the same completed requests and collected mass. This is a demonstration result, not an expected citywide saving.

## Three-times demand, one wet vehicle unavailable

Command: `.venv/bin/python -m waste_route --days 7 --demand-multiplier 3 --unavailable W2 --output results/stress`

| Policy | Distance (km) | Completed / required requests | Final inventory (kg) |
|---|---:|---:|---:|
| Fixed street order | 389.176 | 675 / 675 | 0 |
| Nearest neighbour | 346.769 | 675 / 675 | 0 |
| Optimized | 305.583 | 675 / 675 | 0 |

This scenario remains feasible for the modeled fleet. Its extra requests arise from the bin-fill trigger; the simulation does not assume a vehicle outage necessarily causes missed work.

## Eight-times demand, one vehicle per stream

Command: `.venv/bin/python -m waste_route --days 7 --demand-multiplier 8 --unavailable W2 D2 --output results/overloaded`

| Policy | Distance (km) | Completed / required requests | Overdue requests completed | Collected mass (kg) | Final inventory (kg) |
|---|---:|---:|---:|---:|---:|
| Fixed street order | 494.661 | 538 / 826 | 9 | 7,298.312 | 3,691.664 |
| Nearest neighbour | 427.773 | 576 / 825 | 45 | 8,219.176 | 2,770.800 |
| Optimized | 480.483 | 428 / 826 | 262 | 9,571.144 | 1,418.832 |

The optimizer's overdue-first objective clears more accumulated mass and more overdue requests, but completes fewer total service requests and travels farther than nearest neighbour. This is a material tradeoff, not an improvement on every metric. Weekly request denominators differ because each policy has its own backlog and fill-triggered pickups. The implemented objective gives an identical-input guarantee relative to retained daily candidates; it does not optimize the whole week's total request count.

An operational pilot must agree with supervisors whether overdue service, completed request count, collected mass or travel is most important during severe shortages. This implementation preserves the agreed overdue-first objective and makes its effects visible.

## Validation performed

- **21 automated tests passed**, including both shortest-path implementations and real Streamlit AppTest interactions for dispatch, identical-input comparisons, partial collection, next-day carryover, breakdown recovery, an unavailable fleet and an invalid dataset directory.
- **6,502 exported route legs** across the three experiments were independently checked against road edges, vehicle access, travel distance/time, payload and volume limits, household windows, unloading windows and final depot return.
- No capacity violations or incompatible stream assignments were reported in these experiments.
- Dependency consistency passed (`pip check`); Python source compilation passed.
- A socket-based server launch was blocked by the execution sandbox (`PermissionError` creating a socket). Streamlit AppTest ran successfully without a listening server. Launch `.venv/bin/streamlit run app.py` from a normal local terminal to view the dashboard.

Raw CSVs and JSON manifests are under `results/default`, `results/stress` and `results/overloaded` in the prepared workspace. The CLI regenerates them; `results/` is excluded from version control because it contains generated artifacts.

## HSR Layout real-road experiment — 18 October 2026

Source: OpenStreetMap core map API, bounding box west 77.635, south 12.910, east 77.643, north 12.917. Source SHA-256: `934363f79354b8e90b7c5ada9f80b04079809aa5aa3c79c3e9cecc8dbd967a36`. The imported snapshot has 182 road nodes and 391 directed segments after conservative access and connectivity filtering. Road names include 12th Main Road, 17th Cross Road and 19th Cross Road. Operational data consists of 30 simulated pickup points, four vehicles and simulated depot/unloading locations; it is not an actual municipal collection beat.

Command: `.venv/bin/python -m waste_route --data data/hsr_layout --days 7 --output results/hsr`

| Policy | Distance (km) | Completed / required requests | Collected mass (kg) | Final inventory (kg) |
|---|---:|---:|---:|---:|
| Fixed street order | 213.055 | 330 / 330 | 692.885 | 0 |
| Nearest neighbour | 92.313 | 330 / 330 | 692.885 | 0 |
| Optimized | 63.557 | 330 / 330 | 692.885 | 0 |

Optimized distance is about 31.2% below nearest neighbour on this particular scenario. Fixed order is an arbitrary demonstration baseline, not an observed BSWML route. These percentages cannot be used as predicted municipal savings.

Validation: 34 automated tests passed, including downloader HTTP 500/502 failover, XML/JSON handling and missing-dataset errors. The saved source hash was checked and the imported graph reproduced from the raw XML. An independent check validated 1,087 exported route legs for topology, access classes, distance/time, vehicle capacities, household/facility windows and depot return. No capacity or stream violations were reported.

The filtering removed 29 restricted/unsupported ways and 159 outside/blocked segments; component selection excluded 129 of the 311 usable nodes. Actual road legality, household locations and transfer sites need field validation before an operational trial. Outputs include daily GeoJSON and day-one interactive HTML maps in `results/hsr`.
