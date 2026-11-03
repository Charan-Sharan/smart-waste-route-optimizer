"""Geographic views and GeoJSON exports using actual road-node coordinates."""
import plotly.graph_objects as go

COLORS = ["#0f766e", "#2563eb", "#d97706", "#9333ea"]


def geographic_route_map(dataset, plan, selected="All vehicles", basemap=True):
    figure = go.Figure()
    longitudes, latitudes = [], []
    for edge in dataset.network.edges:
        for node in (edge["source"], edge["target"]):
            lon, lat = dataset.network.nodes[node]
            longitudes.append(lon)
            latitudes.append(lat)
        longitudes.append(None)
        latitudes.append(None)
    figure.add_trace(go.Scattermap(lon=longitudes, lat=latitudes, mode="lines",
                                  line=dict(color="#94a3b8", width=2), name="Imported streets", hoverinfo="skip"))
    for index, (vid, route) in enumerate(plan.routes.items()):
        if selected not in {"All vehicles", vid}:
            continue
        path = [route.start.node]
        for visit in route.visits:
            path.extend(visit.path[1:])
        xy = [dataset.network.nodes[n] for n in path]
        color = COLORS[index % len(COLORS)]
        figure.add_trace(go.Scattermap(lon=[p[0] for p in xy], lat=[p[1] for p in xy], mode="lines",
                                      line=dict(color=color, width=4), name=f"{vid} · {route.vehicle.stream}"))
        pickups = [(i + 1, v) for i, v in enumerate(route.visits) if v.task]
        figure.add_trace(go.Scattermap(lon=[dataset.network.nodes[v.node][0] for _, v in pickups],
                                      lat=[dataset.network.nodes[v.node][1] for _, v in pickups],
                                      mode="markers", marker=dict(size=10, color=color),
                                      text=[f"Visit {i} · {v.task.request.household} · simulated pickup" for i, v in pickups],
                                      hovertemplate="%{text}<extra></extra>", name=f"{vid} pickups"))
    depots = sorted({v.depot for v in dataset.vehicles})
    locations = [("Simulated depot", n, "#0f172a") for n in depots] + [
        (f"{f.id} · simulated unloading", f.node, "#b45309") for f in dataset.facilities]
    for label, node, color in locations:
        lon, lat = dataset.network.nodes[node]
        figure.add_trace(go.Scattermap(lon=[lon], lat=[lat], mode="markers", name=label,
                                      marker=dict(size=16, color=color), text=[label],
                                      hovertemplate="%{text}<extra></extra>"))
    coords = list(dataset.network.nodes.values())
    figure.update_layout(map=dict(style="open-street-map" if basemap else "white-bg",
                                  center=dict(lon=sum(p[0] for p in coords) / len(coords),
                                              lat=sum(p[1] for p in coords) / len(coords)), zoom=15.5),
                         height=580, margin=dict(l=0, r=0, t=0, b=0), legend=dict(orientation="h"),
                         title=None)
    return figure


def study_area_map(bbox):
    south, west, north, east = bbox
    figure = go.Figure(go.Scattermap(lon=[west, east, east, west, west], lat=[south, south, north, north, south],
                                   mode="lines", fill="toself", line=dict(color="#0f766e", width=3),
                                   name="HSR study window (no routes loaded)"))
    figure.update_layout(map=dict(style="open-street-map", center=dict(lon=(west + east) / 2, lat=(south + north) / 2), zoom=15),
                         height=420, margin=dict(l=0, r=0, t=0, b=0))
    return figure


def route_geojson(dataset, plan):
    if dataset.metadata.get("coordinates") != "EPSG:4326":
        raise ValueError("GeoJSON export requires geographic coordinates")
    features = []
    for vid, route in plan.routes.items():
        for index, visit in enumerate(route.visits):
            coordinates = [list(dataset.network.nodes[n]) for n in visit.path]
            properties = {"vehicle": vid, "stream": route.vehicle.stream, "sequence": index + 1,
                          "kind": visit.kind, "arrival_min": visit.arrival,
                          "load_kg": visit.load_kg, "load_l": visit.load_l,
                          "operations_source": "synthetic", "road_source": dataset.metadata.get("road_source")}
            geometry = {"type": "LineString", "coordinates": coordinates} if len(coordinates) > 1 else {
                "type": "Point", "coordinates": coordinates[0]}
            features.append({"type": "Feature", "geometry": geometry, "properties": properties})
    return {"type": "FeatureCollection", "features": features,
            "attribution": dataset.metadata.get("attribution", ""), "dataset": dataset.metadata}
