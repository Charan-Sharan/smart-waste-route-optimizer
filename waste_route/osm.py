"""Import a bounded OSM street extract; operational records remain simulated.

Run python -m waste_route.osm --download, or --input map.osm / extract.json.
Downloads never silently fall back to fabricated streets.
"""
import argparse
import csv
import hashlib
import json
import math
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from .data import HSR_DATA, generate_sample, load_dataset, write_csv

# A small HSR Layout study window, not an administrative boundary.
HSR_BBOX = (12.910, 77.635, 12.917, 77.643)  # south, west, north, east
ENDPOINTS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
DRIVABLE = {"primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
            "service", "primary_link", "secondary_link", "tertiary_link"}
ACCESS_OK = {"yes", "permissive", "designated"}


def validate_bbox(bbox):
    if len(bbox) != 4 or not all(math.isfinite(x) for x in bbox):
        raise ValueError("Bounding box must contain four finite numbers")
    south, west, north, east = bbox
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("Bounding box order is south west north east")
    if north - south > .05 or east - west > .05:
        raise ValueError("Use a neighbourhood window no wider than 0.05 degrees per axis")


def query_for(bbox):
    validate_bbox(bbox)
    box = ",".join(str(v) for v in bbox)
    return f'[out:json][timeout:25];way["highway"]({box})->.roads;(.roads;node(w.roads);rel(bw.roads)["type"="restriction"];);out body;'


def map_download_url(bbox=HSR_BBOX):
    validate_bbox(bbox)
    south, west, north, east = bbox
    # The core OSM map API uses a different bbox order from Overpass.
    return "https://api.openstreetmap.org/api/0.6/map?bbox=" + ",".join(map(str, (west, south, east, north)))


def fetch_osm(bbox=HSR_BBOX, provider="auto", progress=None):
    if provider not in {"auto", "osm", "overpass"}:
        raise ValueError("Map provider must be auto, osm or overpass")
    query = query_for(bbox)
    # For a small window, the core read-only map API avoids dependence on
    # Overpass query servers. GET also works on networks that reject POST.
    urls = [] if provider == "overpass" else [map_download_url(bbox)]
    if provider != "osm":
        urls.extend(endpoint + "?" + urllib.parse.urlencode({"data": query}) for endpoint in ENDPOINTS)
    errors = []
    for url in urls:
        endpoint = url.split("?")[0]
        if progress:
            progress(f"Trying {endpoint} …")
        req = urllib.request.Request(url, headers={
            "User-Agent": "CollectionLab/1.0 (academic neighbourhood routing)",
            "Accept": "application/xml, application/json"})
        try:
            with urllib.request.urlopen(req, timeout=35) as response:
                raw = response.read(20_000_001)
            if len(raw) > 20_000_000:
                raise ValueError("Map response exceeds 20 MB; choose a smaller study area")
            data = parse_osm(raw)
            nodes = {e["id"] for e in data["elements"] if e.get("type") == "node"}
            ways = [e for e in data["elements"] if e.get("type") == "way" and e.get("tags", {}).get("highway")]
            if not nodes or not ways:
                raise ValueError("The map response contains no road ways with nodes")
            if any(n not in nodes for way in ways for n in way.get("nodes", [])):
                raise ValueError("Incomplete map response: road node coordinates are missing")
            return raw, url
        except (OSError, ValueError) as exc:
            errors.append(f"{endpoint}: {exc}")
            if progress:
                progress(f"  Unavailable: {exc}")
    raise ValueError("Could not download OSM roads; no dataset was created. "
                     "The map services may be unavailable or blocked. Try again later, or save "
                     + map_download_url(bbox) + " as map.osm and run --input map.osm. "
                     + " | ".join(errors))


def parse_osm(raw):
    if raw.lstrip().startswith(b"<"):
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise ValueError("Invalid or truncated OSM XML response") from exc
        if root.tag != "osm":
            raise ValueError("Expected an OpenStreetMap XML export")
        elements = []
        for element in root:
            if element.tag not in {"node", "way", "relation"}:
                continue
            item = {"type": element.tag, "id": int(element.attrib["id"]),
                    "tags": {t.attrib["k"]: t.attrib["v"] for t in element.findall("tag")}}
            if element.tag == "node":
                item.update(lat=float(element.attrib["lat"]), lon=float(element.attrib["lon"]))
            elif element.tag == "way":
                item["nodes"] = [int(n.attrib["ref"]) for n in element.findall("nd")]
            else:
                item["members"] = [dict(type=m.attrib["type"], ref=int(m.attrib["ref"]), role=m.attrib["role"])
                                   for m in element.findall("member")]
            elements.append(item)
        meta = root.find("meta")
        stamp = meta.attrib.get("osm_base", "unknown") if meta is not None else root.attrib.get("timestamp", "unknown")
        return {"elements": elements, "osm3s": {"timestamp_osm_base": stamp}}
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list) or data.get("remark"):
        raise ValueError("Expected a complete Overpass JSON response containing elements")
    return data


def haversine(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    value = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(value)))


def permitted(tags):
    access = "yes"
    for key in ("access", "vehicle", "motor_vehicle"):
        access = tags.get(key, access)
    return access in ACCESS_OK


def convert_network(data, bbox=HSR_BBOX, speed_kph=12):
    """Keep real OSM topology; never connect roads just because lines cross."""
    import networkx as nx

    validate_bbox(bbox)
    if not math.isfinite(speed_kph) or not 1 <= speed_kph <= 40:
        raise ValueError("Assumed collection travel speed must be between 1 and 40 km/h")
    south, west, north, east = bbox
    elements = data["elements"]
    coords, blocked = {}, set()
    for item in elements:
        if item["type"] != "node":
            continue
        lon, lat = float(item["lon"]), float(item["lat"])
        if not math.isfinite(lon + lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise ValueError("Invalid OSM node coordinates")
        if west <= lon <= east and south <= lat <= north:
            coords[item["id"]] = (lon, lat)
        tags = item.get("tags", {})
        if not permitted(tags) or tags.get("barrier", "no") not in {"no", "entrance"}:
            blocked.add(item["id"])
    # The base router has no turn-state graph. Conservatively exclude member ways
    # of restriction relations rather than silently routing through forbidden turns.
    restricted = {m["ref"] for e in elements if e["type"] == "relation"
                  and e.get("tags", {}).get("type") == "restriction"
                  for m in e.get("members", []) if m["type"] == "way"}
    edges = {}
    excluded = {"restricted_or_unsupported_ways": 0, "outside_or_blocked_segments": 0}
    for item in elements:
        if item["type"] != "way":
            continue
        tags = item.get("tags", {})
        if tags.get("highway") not in DRIVABLE:
            continue
        unsupported = any(":conditional" in k or k in {"maxweight", "maxheight", "maxwidth", "width", "maxaxleload"}
                          or k.startswith(("oneway:", "motor_vehicle:", "vehicle:")) for k in tags)
        if item["id"] in restricted or not permitted(tags) or unsupported or tags.get("area") == "yes":
            excluded["restricted_or_unsupported_ways"] += 1
            continue
        oneway = tags.get("oneway", "yes" if tags.get("junction") == "roundabout" else "no")
        if oneway not in {"yes", "true", "1", "-1", "no", "false", "0"}:
            excluded["restricted_or_unsupported_ways"] += 1
            continue
        ids = item.get("nodes", [])
        for a, b in zip(ids, ids[1:]):
            if a not in coords or b not in coords or a in blocked or b in blocked:
                excluded["outside_or_blocked_segments"] += 1
                continue
            length = haversine(coords[a], coords[b])
            if a == b or length < .01:
                continue
            directions = [(b, a)] if oneway == "-1" else [(a, b)]
            if oneway in {"no", "false", "0"}:
                directions.append((b, a))
            allowed = "small;large" if tags.get("hgv", "yes") in ACCESS_OK else "small"
            if tags.get("goods", "yes") not in ACCESS_OK:
                continue
            for source, target in directions:
                row = {"source": str(source), "target": str(target), "length_m": round(length, 4),
                       "travel_min": round(length / (speed_kph * 1000 / 60), 6), "allowed": allowed,
                       "name": tags.get("name", "Unnamed road"), "osm_way_id": str(item["id"]),
                       "highway": tags["highway"]}
                previous = edges.get((source, target))
                if previous:
                    # Keep stricter access when duplicate OSM geometries share endpoints.
                    row["allowed"] = ";".join(sorted(set(row["allowed"].split(";")) & set(previous["allowed"].split(";"))))
                edges[source, target] = row
    if not edges:
        raise ValueError("No usable streets in the study box after access filtering")
    graph = nx.DiGraph()
    graph.add_edges_from(edges)
    components = sorted(nx.strongly_connected_components(graph), key=lambda c: (-len(c), min(c)))
    selected = components[0]
    rows = [row for (a, b), row in sorted(edges.items()) if a in selected and b in selected]
    nodes = [{"id": str(i), "x": coords[i][0], "y": coords[i][1]} for i in sorted(selected)]
    stats = {**excluded, "usable_nodes_before_component_selection": len(graph),
             "excluded_disconnected_nodes": len(graph) - len(selected),
             "road_nodes": len(nodes), "directed_segments": len(rows),
             "road_names": sorted({r["name"] for r in rows})}
    return nodes, rows, stats


def build_dataset(raw, output=HSR_DATA, bbox=HSR_BBOX, stops=30, speed_kph=12,
                  source="User-supplied OSM export", name="HSR Layout · Bengaluru"):
    if not 1 <= stops <= 60:
        raise ValueError("Choose between 1 and 60 simulated pickup stops")
    data = parse_osm(raw)
    nodes, roads, stats = convert_network(data, bbox, speed_kph)
    if len(nodes) < stops + 3:
        raise ValueError(f"Only {len(nodes)} mutually reachable road nodes; need {stops + 3}. Expand the box or reduce --stops.")
    # Geographically spread demonstration points, not claimed household entrances.
    ordered = sorted(nodes, key=lambda n: (n["y"], n["x"], n["id"]))
    chosen = [ordered[round(i * (len(ordered) - 1) / (stops + 2))]["id"] for i in range(stops + 3)]
    depot, wet, dry, *pickup_nodes = chosen
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Output directory is not empty: {output}. Choose a new --output directory.")
    # Stage all files and validate before exposing the final dataset.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        staging = Path(staging)
        generate_sample(staging)
        def read(name):
            with (staging / f"{name}.csv").open() as handle:
                return list(csv.DictReader(handle))
        households = read("households")
        if stops > len(households):
            raise ValueError("This demonstration supports at most 60 stops")
        households = households[:stops]
        for household, node in zip(households, pickup_nodes):
            household["node"] = node
        ids = {h["id"] for h in households}
        vehicles, facilities = read("vehicles"), read("facilities")
        for vehicle in vehicles:
            vehicle["depot"] = depot
        for f in facilities:
            f["node"] = wet if f["stream"] == "wet" else dry
        demand = [r for r in read("demand") if r["household"] in ids]
        for file, rows in (("nodes", nodes), ("roads", roads), ("households", households),
                           ("vehicles", vehicles), ("facilities", facilities), ("demand", demand)):
            write_csv(staging / f"{file}.csv", rows)
        metadata = {"name": name, "road_source": "OpenStreetMap", "coordinates": "EPSG:4326",
                    "operations_source": "synthetic", "source_url": source,
                    "source_timestamp": data.get("osm3s", {}).get("timestamp_osm_base", "unknown"),
                    "imported_at": datetime.now(timezone.utc).isoformat(),
                    "source_sha256": hashlib.sha256(raw).hexdigest(), "bbox": list(bbox),
                    "assumed_speed_kph": speed_kph, "pickup_stops": stops, **stats,
                    "attribution": "© OpenStreetMap contributors · ODbL 1.0",
                    "license_url": "https://www.openstreetmap.org/copyright",
                    "limitations": ["Pickup points and depot/unloading sites are simulated, not verified facilities.",
                                    "Travel time uses assumed constant speed; no live traffic.",
                                    "Restriction-member ways, barriers, conditional and dimension-restricted roads excluded conservatively.",
                                    "Only the largest strongly connected component inside the study box is retained.",
                                    "Road access and missing OSM restrictions require field verification before use."]}
        (staging / "metadata.json").write_text(json.dumps(metadata, indent=2))
        (staging / "source.osm" if raw.lstrip().startswith(b"<") else staging / "source.json").write_bytes(raw)
        (staging / "query.overpassql").write_text(query_for(bbox))
        load_dataset(staging)
        output.mkdir(exist_ok=True)
        for file in staging.iterdir():
            file.replace(output / file.name)
    return metadata


def main():
    parser = argparse.ArgumentParser(description="Import real OSM streets with explicitly simulated collection demand")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--download", action="store_true", help="Download the HSR study area (internet required)")
    source.add_argument("--input", type=Path, help="Saved OSM XML or Overpass JSON file")
    parser.add_argument("--provider", choices=("auto", "osm", "overpass"), default="auto",
                        help="auto tries the core OSM map API first, then two Overpass servers")
    parser.add_argument("--bbox", nargs=4, type=float, default=HSR_BBOX, metavar=("S", "W", "N", "E"))
    parser.add_argument("--output", type=Path, default=HSR_DATA)
    parser.add_argument("--name", default="HSR Layout · Bengaluru")
    parser.add_argument("--stops", type=int, default=30)
    parser.add_argument("--speed-kph", type=float, default=12)
    args = parser.parse_args()
    try:
        validate_bbox(args.bbox)
        raw, origin = fetch_osm(args.bbox, args.provider, lambda message: print(message, file=sys.stderr, flush=True)) if args.download else (args.input.read_bytes(), str(args.input))
        metadata = build_dataset(raw, args.output, args.bbox, args.stops, args.speed_kph, origin, args.name)
    except (ValueError, OSError, ET.ParseError, KeyError) as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    print(json.dumps(metadata, indent=2))
    print(f"Ready: python -m waste_route --data {args.output} --days 7")


if __name__ == "__main__":
    main()
