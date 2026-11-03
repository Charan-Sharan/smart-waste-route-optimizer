import argparse
import json
from pathlib import Path

from .data import DEFAULT_DATA, generate_sample, load_dataset, write_csv
from .simulation import route_rows, run_week


def main():
    parser = argparse.ArgumentParser(description="Collection experiment on synthetic or imported streets")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--generate-sample", action="store_true")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--demand-multiplier", type=float, default=1)
    parser.add_argument("--threshold", type=float, default=.8)
    parser.add_argument("--unavailable", nargs="*", default=[])
    parser.add_argument("--output", type=Path, default=Path("results"))
    args = parser.parse_args()
    if args.generate_sample:
        generate_sample(args.data)
        print(f"Generated explicitly synthetic sample CSVs in {args.data}")
    try:
        data = load_dataset(args.data)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Cannot run the simulation: {exc}\n"
                    "Import the map dataset successfully first (python -m waste_route.osm --download), "
                    "or choose an existing dataset with --data. No results were generated.\n")
    if not 1 <= args.days <= max(r["day"] for r in data.demand) + 1:
        parser.error("--days must fit the available demand dataset")
    if set(args.unavailable) - {v.id for v in data.vehicles}:
        parser.error("--unavailable contains an unknown vehicle ID")
    results = run_week(data, args.days, args.threshold, args.demand_multiplier, args.unavailable)
    args.output.mkdir(parents=True, exist_ok=True)
    summaries = []
    for method, days in results.items():
        for result in days:
            prefix = args.output / f"{method}_day{result.day + 1}"
            write_csv(str(prefix) + "_routes.csv", route_rows(result.plan))
            write_csv(str(prefix) + "_outcomes.csv", result.outcomes)
            write_csv(str(prefix) + "_households.csv", result.requests_table)
            if data.metadata.get("coordinates") == "EPSG:4326":
                from .mapview import geographic_route_map, route_geojson
                Path(str(prefix) + "_routes.geojson").write_text(json.dumps(route_geojson(data, result.plan)))
                if result.day == 0:
                    geographic_route_map(data, result.plan).write_html(str(prefix) + "_map.html", include_plotlyjs=True)
            summaries.append({k: v for k, v in result.metrics.items() if k != "utilization"})
        distance = sum(d.metrics["distance_km"] for d in days)
        done = sum(d.metrics["actual_completed"] for d in days)
        due = sum(d.metrics["required_requests"] for d in days)
        print(f"{method:10} {distance:8.3f} km | {done}/{due} requests completed")
    write_csv(args.output / "comparison.csv", summaries)
    with (args.output / "experiment.json").open("w", encoding="utf-8") as handle:
        json.dump({"synthetic": data.metadata.get("road_source") == "synthetic", "dataset": data.metadata,
                   "operations_source": "synthetic", "days": args.days, "demand_multiplier": args.demand_multiplier,
                   "threshold": args.threshold, "unavailable": args.unavailable,
                   "shortest_path_backend": data.network.backend,
                   "note": "Independent policy carryover; compare distance alongside service completion.",
                   "metrics": {m: [d.metrics for d in days] for m, days in results.items()}}, handle, indent=2)
    print(f"Results written to {args.output.resolve()}. Operational inputs are simulated; results are not municipal performance claims.")


if __name__ == "__main__":
    main()
