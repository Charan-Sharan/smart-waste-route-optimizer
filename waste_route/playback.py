"""Prepare a timed route for client-side map playback."""
import json
import math
from pathlib import Path


def project_nodes(dataset):
    nodes = dataset.network.nodes
    longitude_scale = 1.0
    if dataset.metadata.get("coordinates") == "EPSG:4326":
        latitude = sum(y for _, y in nodes.values()) / len(nodes)
        longitude_scale = math.cos(math.radians(latitude))
    min_x, max_x = min(x for x, _ in nodes.values()), max(x for x, _ in nodes.values())
    min_y, max_y = min(y for _, y in nodes.values()), max(y for _, y in nodes.values())
    center_x, center_y = (min_x + max_x) / 2, (min_y + max_y) / 2
    scale = 1 / max((max_x - min_x) * longitude_scale / 836, (max_y - min_y) / 366, 1e-12)
    return {
        node: [round(450 + (x - center_x) * longitude_scale * scale, 3),
               round(210 - (y - center_y) * scale, 3)]
        for node, (x, y) in nodes.items()
    }


def route_playback(route, points, roads):
    start = points[route.start.node]
    timeline, path, stops = [[route.start.minute, *start, "At depot", 0]], [start], []
    departure = route.start.minute
    distance = 0.0
    for visit in route.visits:
        position = points[visit.node]
        if len(visit.path) > 1:
            timeline.append([departure, *path[-1], "Driving", distance])
            for source, target in zip(visit.path, visit.path[1:]):
                edge = roads[source, target]
                departure += edge["travel_min"]
                distance += edge["length_m"]
                path.append(points[target])
                if target != visit.node:
                    timeline.append([departure, *points[target], "Driving", distance])
        if visit.kind == "pickup":
            status = f"Collecting at {visit.task.request.household}"
        elif visit.kind == "unload":
            status = f"Unloading at {visit.facility}"
        else:
            status = "Back at depot"
        if visit.start > visit.arrival:
            timeline.append([visit.arrival, *position, "Waiting for service window", distance])
        timeline.append([visit.start, *position, status, distance])
        if visit.departure > visit.start:
            timeline.append([visit.departure, *position, status, distance])
        stops.append([*position, visit.kind, status])
        departure = visit.departure

    return {
        "vehicle": route.vehicle.id,
        "path": path,
        "stops": stops,
        "timeline": timeline,
    }


def pickup_completion_times(routes, completed_ids):
    """Count a planned request once its last pickup task has finished."""
    completion_times = {}
    for route in routes:
        for visit in route.visits:
            if visit.task is None or visit.task.request.id not in completed_ids:
                continue
            request_id = visit.task.request.id
            completion_times[request_id] = max(visit.departure, completion_times.get(request_id, visit.departure))
    return sorted(completion_times.values())


def playback_html(dataset, panels):
    """Render one or more panels against a single simulated clock."""
    points = project_nodes(dataset)
    roads = {(edge["source"], edge["target"]): edge for edge in dataset.network.edges}
    payload = {
        "roads": [[points[source], points[target]] for source, target in roads],
        "panels": [{
            "label": label,
            "color": color,
            "routes": [route_playback(route, points, roads) for route in routes],
            "summary": summary,
        } for label, color, routes, summary in panels],
    }
    encoded = json.dumps(payload, ensure_ascii=True).replace("<", "\\u003c")
    return Path(__file__).with_name("route_playback.html").read_text(encoding="utf-8").replace(
        "__ROUTE_DATA__", encoded
    )
