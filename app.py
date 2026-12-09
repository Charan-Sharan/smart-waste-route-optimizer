"""Run with: streamlit run app.py"""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from waste_route.data import DEFAULT_DATA, HSR_DATA, load_dataset
from waste_route.mapview import geographic_route_map, route_geojson, study_area_map
from waste_route.osm import HSR_BBOX, build_dataset, fetch_osm, map_download_url
from waste_route.playback import pickup_completion_times, playback_html
from waste_route.recovery import recover
from waste_route.routing import Infeasible, Router
from waste_route.simulation import METHODS, plan_metrics, route_rows, run_week

st.set_page_config(page_title="Collection Lab · Bengaluru", page_icon="♻️", layout="wide")

COLORS = ["#0f766e", "#2563eb", "#d97706", "#9333ea"]
LABELS = {"fixed": "Fixed street order", "nearest": "Nearest neighbour", "optimized": "Optimized"}
embed_html = getattr(st, "iframe", components.html)


@st.cache_data(show_spinner="Simulating collection and comparing routes…")
def experiment(directory, fingerprint, multiplier, threshold, unavailable, events_json):
    dataset = load_dataset(directory)
    events = {int(k): v for k, v in json.loads(events_json).items()}
    return run_week(dataset, min(7, max(r["day"] for r in dataset.demand) + 1),
                    threshold, multiplier, unavailable, events)


def clock(minute):
    value = round(minute)
    return f"{value // 60:02}:{value % 60:02}"


def route_map(dataset, plan, selected):
    if dataset.metadata.get("coordinates") == "EPSG:4326":
        return geographic_route_map(dataset, plan, selected, st.session_state.get("basemap", True))
    figure = go.Figure()
    xs, ys = [], []
    for edge in dataset.network.edges:
        for node in (edge["source"], edge["target"]):
            x, y = dataset.network.nodes[node]
            xs.append(x)
            ys.append(y)
        xs.append(None)
        ys.append(None)
    figure.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#d5dce2", width=1),
                               hoverinfo="skip", name="Roads"))
    house_nodes = [dataset.network.nodes[h.node] for h in dataset.households]
    figure.add_trace(go.Scatter(x=[p[0] for p in house_nodes], y=[p[1] for p in house_nodes],
                               mode="markers", marker=dict(size=6, color="#94a3b8"),
                               text=[h.id for h in dataset.households], hovertemplate="%{text}<extra></extra>",
                               name="Household entrances"))
    for index, (vid, route) in enumerate(plan.routes.items()):
        if selected != "All vehicles" and vid != selected:
            continue
        path = [route.start.node]
        for visit in route.visits:
            path.extend(visit.path[1:])
        xy = [dataset.network.nodes[n] for n in path]
        figure.add_trace(go.Scatter(x=[p[0] for p in xy], y=[p[1] for p in xy], mode="lines",
                                   line=dict(color=COLORS[index % len(COLORS)], width=3),
                                   name=f"{vid} · {route.vehicle.stream}", opacity=.8,
                                   text=path, hovertemplate="%{text}<extra>%{fullData.name}</extra>"))
        pickups = [(n + 1, v) for n, v in enumerate(route.visits) if v.task]
        if selected != "All vehicles":
            figure.add_trace(go.Scatter(x=[dataset.network.nodes[v.node][0] for _, v in pickups],
                                       y=[dataset.network.nodes[v.node][1] for _, v in pickups],
                                       mode="markers+text", text=[str(n) for n, _ in pickups], textposition="top center",
                                       marker=dict(size=9, color=COLORS[index % len(COLORS)]),
                                       customdata=[[v.task.request.household, clock(v.start)] for _, v in pickups],
                                       hovertemplate="%{customdata[0]} · %{customdata[1]}<extra></extra>",
                                       name="Visit sequence"))
    for label, node, color, symbol in [("Depot", dataset.vehicles[0].depot, "#0f172a", "square")] + [
            (f.id, f.node, "#b45309", "diamond") for f in dataset.facilities]:
        x, y = dataset.network.nodes[node]
        figure.add_trace(go.Scatter(x=[x], y=[y], mode="markers+text", text=[label], textposition="bottom center",
                                   marker=dict(size=15, color=color, symbol=symbol), name=label))
    figure.update_layout(height=530, margin=dict(l=10, r=10, t=20, b=10),
                         paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                         xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x"),
                         legend=dict(orientation="h", y=1.12))
    return figure


st.title("Collection Lab")
st.markdown("**Door-to-door waste collection · Bengaluru project prototype**")

with st.sidebar:
    st.header("Experiment settings")
    mode = st.radio("Road network", ["Synthetic grid", "HSR Layout · OpenStreetMap"])
    preset = HSR_DATA if mode.startswith("HSR") else DEFAULT_DATA
    directory = st.text_input("CSV dataset directory", str(preset), key=f"directory_{mode}")
    try:
        dataset = load_dataset(directory)
        fingerprint = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                            for p in sorted(Path(directory).iterdir()) if p.suffix in {".csv", ".json"})
    except (ValueError, OSError) as exc:
        st.error(str(exc))
        if mode.startswith("HSR"):
            st.caption("The HSR road extract has not been imported. Download it once; later routing runs work offline.")
            if st.button("Download HSR streets"):
                try:
                    with st.spinner("Downloading and validating OpenStreetMap roads…"):
                        progress = st.empty()
                        raw, endpoint = fetch_osm(progress=progress.caption)
                        build_dataset(raw, directory, source=endpoint)
                    st.rerun()
                except (ValueError, OSError) as error:
                    st.error(str(error))
            st.code(".venv/bin/python -m waste_route.osm --download", language="bash")
            st.link_button("Open map download in browser", map_download_url())
            uploaded = st.file_uploader("Or import a saved OSM map", type=["osm", "xml", "json"])
            if uploaded is not None and st.button("Import saved map"):
                try:
                    build_dataset(uploaded.getvalue(), directory, source="User-supplied export: " + uploaded.name)
                    st.rerun()
                except (ValueError, OSError, KeyError) as error:
                    st.error(str(error))
            st.caption("For a saved map export in the terminal, use --input map.osm instead of --download. No synthetic road fallback is used.")
            st.plotly_chart(study_area_map(HSR_BBOX), width="stretch")
            st.caption("Study window only. Background tiles need internet; collection routes are not yet loaded. © OpenStreetMap contributors.")
        st.stop()
    if dataset.metadata.get("coordinates") == "EPSG:4326":
        st.checkbox("Show online street basemap", value=True, key="basemap")
    multiplier = st.slider("Waste generation multiplier", .5, 4.0, 1.0, .25)
    threshold = st.slider("Additional pickup fill threshold (%)", 50, 100, 80, 5) / 100
    unavailable = tuple(st.multiselect("Unavailable vehicles", [v.id for v in dataset.vehicles]))
    st.caption("Scheduled pickups remain due at any fill level. Vehicle capacity and shifts apply to every method.")
    st.caption(f"Shortest paths: {dataset.network.backend} · directed roads")

if dataset.metadata.get("coordinates") == "EPSG:4326":
    st.caption(f"{dataset.metadata.get('name', 'Imported map')} · Real imported road geometry; pickup points, depot, unloading locations, waste quantities and travel speeds are simulated.")
    st.caption("Map data © OpenStreetMap contributors · [ODbL](https://www.openstreetmap.org/copyright). Routes require local access verification before operational use.")
else:
    st.caption("Synthetic neighbourhood, demand, capacities and travel times. This is an academic simulation, not live municipal data.")
signature = (directory, fingerprint, multiplier, threshold, unavailable)
if st.session_state.get("signature") != signature:
    st.session_state.signature = signature
    st.session_state.events = {}
events = st.session_state.events
results = experiment(directory, fingerprint, multiplier, threshold, unavailable, json.dumps(events, sort_keys=True))
day = st.selectbox("Simulation day", range(len(results["optimized"])), format_func=lambda d: f"Day {d + 1}")
method = st.segmented_control("Routing method", METHODS, default="optimized", format_func=lambda m: LABELS[m]) or "optimized"
result = results[method][day]
plan = result.plan
metrics = result.metrics

columns = st.columns(4)
columns[0].metric("Pickups completed", f"{metrics['actual_completed']} / {metrics['required_requests']}")
columns[1].metric("Planned distance", f"{metrics['distance_km']:.2f} km")
columns[2].metric("Overdue requests", metrics["overdue_requests"])
columns[3].metric("Uncollected required waste", f"{metrics['outstanding_required_kg']:.1f} kg")
dispatch, compare, operations, evidence = st.tabs(["Dispatch", "Compare routes", "Pickup & breakdown scenarios", "Evidence & data"])

with dispatch:
    selected = st.selectbox("Show route", ["All vehicles", *plan.routes])
    selected_route = plan.routes.get(selected)
    can_play = selected_route is not None and selected_route.finish > selected_route.start.minute
    if can_play and st.checkbox("Show route playback", key="route_playback"):
        st.caption(f"{selected} · Simulated shift time · Playback follows the planned road segments.")
        color = COLORS[list(plan.routes).index(selected) % len(COLORS)]
        embed_html(playback_html(dataset, [(selected, color, [selected_route], None)]), height=510)
    else:
        if selected == "All vehicles" and any(route.visits for route in plan.routes.values()):
            st.caption("Select a vehicle to play its route.")
        st.plotly_chart(route_map(dataset, plan, selected), width="stretch")
        st.caption("Imported street geometry" if dataset.metadata.get("coordinates") == "EPSG:4326" else "Illustrative road graph")
        st.caption("Route sequence numbers include unloading visits. CSV paths preserve directed road order.")
    if dataset.metadata.get("coordinates") == "EPSG:4326":
        st.download_button("Download routes as GeoJSON", json.dumps(route_geojson(dataset, plan), indent=2),
                           f"day{day + 1}_{method}.geojson", "application/geo+json")
    rows = route_rows(plan)
    display_rows = [r for r in rows if selected == "All vehicles" or r["vehicle"] == selected]
    frame = pd.DataFrame(display_rows)
    if not frame.empty:
        for key in ("arrival_min", "service_start_min", "departure_min"):
            frame[key.removesuffix("_min")] = frame[key].map(clock)
        st.dataframe(frame.drop(columns=["arrival_min", "service_start_min", "departure_min", "path"]), hide_index=True, width="stretch")
    else:
        st.info("No route visits for this selection.")
    st.download_button("Download route CSV", pd.DataFrame(rows).to_csv(index=False),
                       file_name=f"day{day + 1}_{method}_routes.csv", mime="text/csv")
    st.markdown("**Household service status**")
    st.dataframe(pd.DataFrame(result.requests_table), hide_index=True, width="stretch")
    if plan.unserved:
        st.warning(f"{len(plan.unserved)} requests could not be scheduled by this method.")
        st.dataframe(pd.DataFrame([{"request": k, "reason": v} for k, v in plan.unserved.items()]), hide_index=True)
    st.markdown("**Vehicle utilization**")
    st.dataframe(pd.DataFrame(metrics["utilization"]), hide_index=True, width="stretch")

with compare:
    st.subheader("Head-to-head route replay")
    baseline_method = st.segmented_control(
        "Baseline", ("nearest", "fixed"), default="nearest", format_func=LABELS.__getitem__,
        key="comparison_baseline",
    ) or "nearest"
    optimized = results["optimized"][day].plan
    baseline = results[baseline_method][day].plan
    if baseline.requests != optimized.requests:
        baseline = Router(dataset.network, [route.vehicle for route in optimized.routes.values()],
                          dataset.facilities).construct(optimized.requests, baseline_method)
    st.caption(f"Day {day + 1} · Same {len(optimized.requests)} pickup requests, fleet and constraints · One simulated clock")
    baseline_done = baseline.completed_ids()
    optimized_done = optimized.completed_ids()
    saved_m = baseline.distance_m - optimized.distance_m
    if optimized_done and baseline_done == optimized_done and saved_m > 0:
        st.success(f"**{saved_m / baseline.distance_m:.1%} less driving** · "
                   f"{saved_m / 1000:.2f} km saved with the same {len(optimized_done)} planned pickups.")
    elif baseline_done != optimized_done:
        overdue_ids = {request.id for request in optimized.requests if request.priority == 0}
        st.info(f"The plans serve different requests. Overdue pickups planned: "
                f"{len(baseline_done & overdue_ids)} for the baseline and "
                f"{len(optimized_done & overdue_ids)} for the optimizer.")
    with st.expander("Estimated fuel use"):
        mileage = st.number_input("Assumed fleet mileage (km/L)", min_value=0.1, value=5.0, step=0.5)
        st.caption("Both fleets use the same assumed mileage. Estimates cover driving distance and exclude idling.")
        fuel = st.columns(3)
        fuel[0].metric(f"{LABELS[baseline_method]} fuel", f"{baseline.distance_m / 1000 / mileage:.2f} L")
        fuel[1].metric("Optimized fuel", f"{optimized.distance_m / 1000 / mileage:.2f} L")
        fuel[2].metric("Fuel saved" if saved_m >= 0 else "Additional fuel",
                       f"{abs(saved_m) / 1000 / mileage:.2f} L")
    if any(route.visits for candidate in (baseline, optimized) for route in candidate.routes.values()):
        panels = []
        finish_times = []
        for candidate, color, completed in ((baseline, "#a04a10", baseline_done),
                                             (optimized, COLORS[0], optimized_done)):
            routes = [route for route in candidate.routes.values() if route.visits]
            finish = max((round(route.finish) for route in routes), default=None)
            summary = {"distance": candidate.distance_m / 1000, "completed": len(completed),
                       "required": len(optimized.requests), "finish": clock(finish) if finish is not None else "—",
                       "pickup_times": pickup_completion_times(routes, completed)}
            panels.append((LABELS[candidate.method], color, routes, summary))
            finish_times.append(finish)
        baseline_finish, optimized_finish = finish_times
        if baseline_finish is not None and optimized_finish is not None:
            finish_delta = optimized_finish - baseline_finish
            if finish_delta:
                direction = "later" if finish_delta > 0 else "earlier"
                unit = "minute" if abs(finish_delta) == 1 else "minutes"
                st.caption(f"The optimizer’s last truck returns {abs(finish_delta)} {unit} {direction}.")
            else:
                st.caption("Both fleets have the same last return time to the nearest minute.")
        embed_html(playback_html(dataset, panels), height=545)
    else:
        st.info("This scenario has no planned trips to replay.")

    st.markdown("**Seven-day policy experiment**")
    st.caption("Each policy receives the same generated waste and fleet. Uncollected waste carries into its own next day, so later required pickup sets can differ. Compare distance alongside completion.")
    summary = []
    daily_rows = []
    for name, days in results.items():
        summary.append({"method": LABELS[name],
                        "distance_km": round(sum(d.metrics["distance_km"] for d in days), 3),
                        "completed": sum(d.metrics["actual_completed"] for d in days),
                        "required": sum(d.metrics["required_requests"] for d in days),
                        "final_inventory_kg": days[-1].metrics["end_inventory_kg"],
                        "overflow_bin_days": sum(d.metrics["overflow_bin_events"] for d in days),
                        "capacity_violations": sum(d.metrics["capacity_violations"] for d in days),
                        "incompatible_assignments": sum(d.metrics["incompatible_assignments"] for d in days)})
        daily_rows.extend({k: v for k, v in d.metrics.items() if k != "utilization"} for d in days)
    st.dataframe(pd.DataFrame(summary), hide_index=True, width="stretch")
    chart = go.Figure()
    for index, (name, days) in enumerate(results.items()):
        chart.add_trace(go.Scatter(x=[d.day + 1 for d in days], y=[d.metrics["distance_km"] for d in days],
                                   mode="lines+markers", name=LABELS[name], line=dict(color=COLORS[index])))
    chart.update_layout(xaxis_title="Day", yaxis_title="Planned distance (km)", height=340)
    st.plotly_chart(chart, width="stretch")
    st.download_button("Download daily comparison", pd.DataFrame(daily_rows).to_csv(index=False),
                       "comparison.csv", "text/csv")
    with st.expander("Detailed comparison for all methods"):
        st.caption("Compare all three methods on the selected day's identical requests.")
        if st.button("Compare identical inputs"):
            vehicles = [route.vehicle for route in optimized.routes.values()]
            comparison = Router(dataset.network, vehicles, dataset.facilities).compare(optimized.requests)
            st.dataframe(pd.DataFrame([{k: v for k, v in plan_metrics(p).items() if k != "utilization"}
                                       for p in comparison.values()]), hide_index=True, width="stretch")

with operations:
    st.markdown("**Record a simulated pickup outcome**")
    st.caption("Partial collection removes 50% of the request. Unavailable or contaminated pickups remain outstanding. The same event is applied to each policy if it visits that request; these scenarios do not shorten planned travel.")
    if plan.requests:
        with st.form("pickup_event"):
            request_id = st.selectbox("Household / waste stream", [r.id for r in plan.requests])
            outcome = st.selectbox("Outcome", ["collected", "partial", "unavailable", "contamination"])
            submit = st.form_submit_button("Apply outcome and replay week")
        if submit:
            st.session_state.events.setdefault(str(day), {})[request_id] = outcome
            st.rerun()
    if st.button("Reset pickup outcomes"):
        st.session_state.events = {}
        st.rerun()
    st.dataframe(pd.DataFrame(result.outcomes), hide_index=True, width="stretch")
    st.download_button("Download household outcomes", pd.DataFrame(result.outcomes).to_csv(index=False),
                       f"day{day + 1}_{method}_outcomes.csv", "text/csv")
    st.markdown("**Breakdown recovery from the planned route**")
    st.caption("An independent planning scenario, before pickup-outcome overrides. The failed truck stops at its last completed visit; working trucks finish any leg already in progress. Recovery retains collected quantities and existing vehicle loads.")
    if plan.routes:
        with st.form("breakdown"):
            failed = st.selectbox("Failed vehicle", list(plan.routes))
            start = int(min(r.start.minute for r in plan.routes.values()))
            end = int(max(r.vehicle.shift_end for r in plan.routes.values()))
            failure_min = st.slider("Failure time (minutes after midnight)", start, end, min(start + 90, end), 5)
            recover_now = st.form_submit_button("Calculate recovery routes")
        if recover_now:
            try:
                recovery = recover(dataset, plan, failed, failure_min)
                st.info(f"Failure boundary: {clock(recovery.cutoff)}. Already completed tasks: {len(recovery.completed_task_ids)}. "
                        f"Load awaiting separate recovery on failed vehicle: {recovery.stranded_load_kg:.1f} kg / {recovery.stranded_load_l:.1f} L.")
                st.plotly_chart(route_map(dataset, recovery.plan, "All vehicles"), width="stretch")
                st.dataframe(pd.DataFrame(route_rows(recovery.plan)), hide_index=True, width="stretch")
                if recovery.plan.unserved:
                    st.warning("Some remaining pickups need additional resources.")
                    st.json(recovery.plan.unserved)
                st.download_button("Download recovery routes", pd.DataFrame(route_rows(recovery.plan)).to_csv(index=False),
                                   "recovery_routes.csv", "text/csv")
            except (Infeasible, ValueError) as exc:
                st.error(f"Recovery requires supervisor intervention: {exc}")
    else:
        st.info("Enable at least one vehicle to simulate a breakdown.")

with evidence:
    if dataset.metadata.get("coordinates") == "EPSG:4326":
        st.markdown("**Road data provenance and assumptions**")
        st.json(dataset.metadata)
    st.markdown((Path(__file__).parent / "docs" / "project_report.md").read_text(encoding="utf-8"))
    st.markdown("**Input files**")
    for filename in ("nodes", "roads", "households", "vehicles", "facilities", "demand"):
        path = Path(directory) / f"{filename}.csv"
        st.download_button(f"Download {filename}.csv", path.read_bytes(), path.name, "text/csv", key=filename)
