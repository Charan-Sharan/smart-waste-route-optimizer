"""CSV datasets with explicit provenance for synthetic or imported road networks."""
import csv
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

from .graph import RoadNetwork
from .models import Facility, Household, Vehicle

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data" / "sample"
HSR_DATA = DEFAULT_DATA.parent / "hsr_layout"


@dataclass
class Dataset:
    network: RoadNetwork
    households: list[Household]
    vehicles: list[Vehicle]
    facilities: list[Facility]
    demand: list[dict]
    metadata: dict = field(default_factory=dict)


def write_csv(path, rows):
    rows = list(rows)
    if not rows:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def generate_sample(directory=DEFAULT_DATA, seed=42):
    directory = Path(directory)
    rng = random.Random(seed)
    nodes = [{"id": f"N{i:02}", "x": i % 8, "y": i // 8} for i in range(64)]
    edges = []
    for i in range(64):
        for j in (i + 1 if i % 8 < 7 else -1, i + 8 if i < 56 else -1):
            if j < 0:
                continue
            length = rng.randint(120, 230)
            edge = {"source": f"N{i:02}", "target": f"N{j:02}", "length_m": length,
                    "travel_min": round(length / 200, 3),
                    "allowed": "small" if i % 8 in (2, 3) and j == i + 8 else "small;large"}
            edges.append(edge)
            if not (j == i + 1 and i // 8 % 2 == 1):
                edges.append({**edge, "source": edge["target"], "target": edge["source"]})
    households = []
    for i in range(1, 61):
        households.append({"id": f"H{i:03}", "node": f"N{i:02}",
                           "window_start": 390, "window_end": 750,
                           "wet_bin_l": 20, "dry_bin_l": 50,
                           "wet_days": "0;1;2;3;4;5;6", "dry_days": "0;2;4;6",
                           "service_min": 2})
    vehicles = [{"id": f"{stream[0].upper()}{i}", "stream": stream,
                 "capacity_kg": 90 if stream == "wet" else 70,
                 "capacity_l": 240 if stream == "wet" else 350,
                 "depot": "N00", "shift_start": 390, "shift_end": 750,
                 "access_class": "small", "available": 1}
                for stream in ("wet", "dry") for i in (1, 2)]
    facilities = [{"id": "F-WET", "node": "N62", "stream": "wet", "open_min": 390,
                   "close_min": 750, "unload_min": 10},
                  {"id": "F-DRY", "node": "N63", "stream": "dry", "open_min": 390,
                   "close_min": 750, "unload_min": 10}]
    demand = []
    for day in range(7):
        for h in households:
            for stream in ("wet", "dry"):
                kg = round(rng.uniform(1.2, 3.8) if stream == "wet" else rng.uniform(.3, 1.2), 3)
                density = .45 if stream == "wet" else .085
                demand.append({"day": day, "household": h["id"], "stream": stream,
                               "generated_kg": kg, "generated_l": round(kg / density, 3),
                               "observed_day": day if rng.random() > .08 else ""})
    for name, rows in (("nodes", nodes), ("roads", edges), ("households", households),
                       ("vehicles", vehicles), ("facilities", facilities), ("demand", demand)):
        write_csv(directory / f"{name}.csv", rows)


def load_dataset(directory=DEFAULT_DATA):
    directory = Path(directory)

    def rows(name):
        try:
            with (directory / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
                result = list(csv.DictReader(handle))
        except OSError as exc:
            raise ValueError(f"Cannot read {name}.csv: {exc}") from exc
        if not result:
            raise ValueError(f"{name}.csv is empty")
        return result

    def number(row, field, positive=False):
        value = float(row[field])
        if not math.isfinite(value) or value < 0 or (positive and value == 0):
            raise ValueError(f"{field} must be finite and {'positive' if positive else 'nonnegative'}")
        return value

    def unique(items, name):
        identifiers = [r["id"] if isinstance(r, dict) else r.id for r in items]
        if len(set(identifiers)) != len(identifiers) or any(not x for x in identifiers):
            raise ValueError(f"Duplicate or empty ID in {name}")

    try:
        node_rows = rows("nodes")
        unique(node_rows, "nodes")
        nodes = {r["id"]: (float(r["x"]), float(r["y"])) for r in node_rows}
        if any(not math.isfinite(c) for xy in nodes.values() for c in xy):
            raise ValueError("Node coordinates must be finite")
        roads = [{"source": r["source"], "target": r["target"],
                  "length_m": number(r, "length_m", True),
                  "travel_min": number(r, "travel_min", True),
                  "allowed": tuple(r["allowed"].split(";")),
                  "name": r.get("name", ""), "osm_way_id": r.get("osm_way_id", ""),
                  "highway": r.get("highway", "")} for r in rows("roads")]

        def days(value):
            result = tuple(int(n) for n in value.split(";") if n)
            if any(n not in range(7) for n in result) or len(set(result)) != len(result):
                raise ValueError("Collection calendar days must be unique integers from 0 to 6")
            return result

        households = [Household(r["id"], r["node"], number(r, "window_start"),
                                number(r, "window_end"), number(r, "wet_bin_l", True),
                                number(r, "dry_bin_l", True), days(r["wet_days"]),
                                days(r["dry_days"]), number(r, "service_min", True))
                      for r in rows("households")]
        vehicle_rows = rows("vehicles")
        if any(r["available"] not in {"0", "1"} for r in vehicle_rows):
            raise ValueError("Vehicle available must be 0 or 1")
        vehicles = [Vehicle(r["id"], r["stream"], number(r, "capacity_kg", True),
                            number(r, "capacity_l", True), r["depot"],
                            number(r, "shift_start"), number(r, "shift_end"),
                            r["access_class"], r["available"] == "1") for r in vehicle_rows]
        facilities = [Facility(r["id"], r["node"], r["stream"], number(r, "open_min"),
                                number(r, "close_min"), number(r, "unload_min", True))
                      for r in rows("facilities")]
        for name, items in (("households", households), ("vehicles", vehicles), ("facilities", facilities)):
            unique(items, name)
        for h in households:
            if h.node not in nodes or h.window_start + h.service_min > h.window_end:
                raise ValueError(f"Invalid node or service window: {h.id}")
        for v in vehicles:
            if (v.depot not in nodes or v.shift_start >= v.shift_end
                    or v.stream not in {"wet", "dry"} or v.access_class not in {"small", "large"}):
                raise ValueError(f"Invalid vehicle: {v.id}")
        for f in facilities:
            if (f.node not in nodes or f.open_min + f.unload_min > f.close_min
                    or f.stream not in {"wet", "dry"}):
                raise ValueError(f"Invalid unloading facility: {f.id}")
        demand = []
        seen = set()
        household_ids = {h.id for h in households}
        for r in rows("demand"):
            day = int(r["day"])
            key = (day, r["household"], r["stream"])
            observed = int(r["observed_day"]) if r["observed_day"] else None
            if (day < 0 or key in seen or r["household"] not in household_ids
                    or r["stream"] not in {"wet", "dry"}
                    or observed is not None and (observed < 0 or observed > day)):
                raise ValueError(f"Invalid or duplicate demand record: {key}")
            seen.add(key)
            demand.append({"day": day, "household": r["household"], "stream": r["stream"],
                           "generated_kg": number(r, "generated_kg"),
                           "generated_l": number(r, "generated_l"), "observed_day": observed})
        expected = {(day, h.id, stream) for day in range(max(r["day"] for r in demand) + 1)
                    for h in households for stream in ("wet", "dry")}
        if seen != expected:
            raise ValueError("Demand must include both streams for every household on every day")
        metadata_path = directory / "metadata.json"
        metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {
            "name": "Synthetic neighbourhood", "road_source": "synthetic", "coordinates": "illustrative",
            "operations_source": "synthetic"}
        if not isinstance(metadata, dict):
            raise ValueError("metadata.json must contain an object")
        if metadata.get("coordinates") == "EPSG:4326" and any(
                not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in nodes.values()):
            raise ValueError("Geographic node coordinates must be longitude, latitude")
        return Dataset(RoadNetwork(nodes, roads), households, vehicles, facilities, demand, metadata)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Invalid CSV schema: missing or invalid field {exc}") from exc
