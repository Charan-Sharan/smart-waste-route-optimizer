# Smart Door-to-Door Waste Collection Route Optimizer

A local Python experiment for Bengaluru-focused coursework on graph algorithms and optimization. It schedules household pickups, respects separate mass and volume limits, preserves wet/dry collection streams, and compares feasible vehicle routes.

See the [measured evaluation](docs/evaluation.md) for three seven-day experiments, including an overloaded case where the priority objective trades total pickup count against overdue work and collected mass.

The original `data/sample` dataset is entirely synthetic. **`data/hsr_layout` contains genuine OpenStreetMap streets, with simulated pickup points, waste observations, facilities, capacities and schedules.** The evidence-backed [project report](docs/project_report.md) distinguishes documented Bengaluru problems from hypotheses this simulation can test.

**Real-map mode:** select **HSR Layout · OpenStreetMap** in the dashboard to use the imported 182-node road network. The [HSR Layout guide](docs/real_map.md) explains import, provenance and limitations; the [evaluation](docs/evaluation.md) includes the completed seven-day real-road simulation. The dataset is already present in this workspace; download is only needed when setting up a copy without it.

## Run the dashboard

Requires Python 3.11 or newer. From this directory:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Open the localhost address printed by Streamlit, normally `http://localhost:8501`. In the prepared workspace, dependencies are already installed in `.venv`; run the last command directly. `requirements-lock.txt` records the environment used for validation; use it instead of `requirements.txt` when reproducing that environment on a compatible Python/platform.

The dashboard has four tabs: dispatch routes and household status; comparisons; simulated pickup outcomes and vehicle breakdowns; and the Bengaluru evidence report with downloadable inputs. Settings allow changes in demand, fill threshold, vehicle availability, and CSV dataset directory. The first seven-day calculation takes several seconds and is cached.

## Run without dashboard dependencies

The standard-library Dijkstra implementation makes the CLI and core tests usable offline. When NetworkX is installed, it is selected automatically.

```bash
python3 -m waste_route --days 7 --output results/default
python3 -m waste_route --days 7 --demand-multiplier 3 --unavailable W2 --output results/stress
python3 -m unittest discover -s tests -v
```

Each experiment exports route legs, household inventories, pickup outcomes, daily comparison CSVs and a JSON manifest. Distances include travel to unloading facilities and return to depot. CLI commands do not overwrite sample inputs unless `--generate-sample` is explicitly supplied:

```bash
python3 -m waste_route --generate-sample --days 1
```

To include the optional dashboard tests and NetworkX cross-check, use `.venv/bin/python -m unittest discover -s tests -v`.

## What is implemented

- A deterministic seven-day dataset: 60 anonymous households, four dedicated-stream vehicles, one depot and two unloading points.
- Directed shortest paths, one-way roads and vehicle access restrictions.
- Scheduled, overdue and fill-triggered pickups; missing observations never cancel scheduled service.
- Separate kilogram and litre capacities, split oversized requests, multiple unloading trips, household windows and shift-end return.
- Fixed street-order and capacity-aware nearest-neighbour baselines; cheapest feasible insertion, bounded 2-opt and relocation improvement.
- Selection of the best candidate by completed overdue requests, then scheduled requests, then additional requests, then distance.
- Partial collection, household absence and contamination events, with outstanding waste carried into subsequent days.
- Breakdown recovery preserving completed work and initial loads, with stranded waste on the failed vehicle explicitly reported.

The engine treats each household/stream request as a full-completion scheduling unit. A request needing several tasks is accepted only when all tasks can be inserted; execution can subsequently record partial collection. Every accepted route is feasible, but heuristic rejection is **not a proof** that no feasible route exists.

## Reading and extending the project

- `waste_route/`: CSV validation, graph paths, routing, daily simulation, recovery and CLI.
- `app.py`: local Streamlit dashboard; no accounts, external APIs, telemetry or municipal integration.
- `data/sample/`: editable CSVs; [data dictionary](docs/data_dictionary.md) explains every field and unit.
- `tests/`: independent route invariants, hand-checkable cases and dashboard interaction tests.
- [Project report](docs/project_report.md): local evidence, contribution, limitations and field-validation procedure.

The simulator is not a source-segregation machine, a live traffic predictor, a complete municipal waste system, or a guarantee of citywide savings. See the report for precisely what the results support.
