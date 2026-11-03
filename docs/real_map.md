# Running the optimizer on HSR Layout streets

The application supports importing a **real OpenStreetMap road network** for a small part of HSR Layout, Bengaluru. The default study box is south 12.910, west 77.635, north 12.917, east 77.643: roughly 0.78 × 0.87 km. It is a study window, not a ward or sector boundary. [View the area on OpenStreetMap](https://www.openstreetmap.org/#map=16/12.9135/77.6390).

## What has and has not been verified

The importer, geographic route rendering, export and routing integration have automated fixture-based tests. **A genuine HSR extract is now available in `data/hsr_layout`, imported on 18 October 2026 using the direct OpenStreetMap map API.** The original Overpass attempts returned HTTP 500/502; the downloader now tries the direct API first and uses updated Overpass fallbacks. Source bytes and their SHA-256 are retained. The extract has no reported base timestamp, so its import date must not be represented as a guaranteed data freshness date.

The seven-day run on 182 imported road nodes and 391 directed segments completed 330 simulated pickup requests with all three methods. Fixed-order routes totalled 213.055 km, nearest-neighbour routes 92.313 km, and optimized routes 63.557 km. All collected the same 692.885 kg with no final backlog. This establishes software feasibility on a real road network, not measured municipal performance: operational inputs remain simulated. See the [evaluation report](evaluation.md).

The importer conservatively excluded 29 restricted/unsupported road ways and 159 outside/blocked segments, then retained the largest strongly connected component, excluding 129 of 311 usable road nodes. Results apply to this connected subset and 30 demonstration stops, not complete neighbourhood coverage.

In this prepared workspace, skip downloading and run the simulation or open the dashboard directly. The following import command is for a fresh setup without `data/hsr_layout`. After import, routing uses the saved extract offline; only optional background map tiles need internet.

## Import and run

Dependencies are already installed in the prepared `.venv`. Otherwise install `requirements.txt` first.

```bash
.venv/bin/python -m waste_route.osm --download && \
  .venv/bin/python -m waste_route --data data/hsr_layout --days 7 --output results/hsr
.venv/bin/streamlit run app.py
```

Select **HSR Layout · OpenStreetMap** in the dashboard. A **Download HSR streets** button also performs the import when no dataset exists. CLI results include day-one interactive HTML maps for every policy, daily GeoJSON route files, CSVs and an experiment manifest. Open `results/hsr/optimized_day1_map.html` in a browser to share the geographic result without running Streamlit. Plotly JavaScript is embedded; street tiles require internet.

The `&&` prevents the experiment from starting if import fails. Automatic download first uses the core OpenStreetMap map API, then Overpass at `overpass-api.de` and `overpass.private.coffee`. The latter replaces the older Kumi hostname. Requests use GET; progress and individual failures are displayed. HTTP 500/502 errors indicate a failed server response, not a missing Python dependency. A successful response is validated for road ways and referenced nodes before import. See the [OSM map API](https://wiki.openstreetmap.org/wiki/API_v0.6#Retrieving_map_data_by_bounding_box:_GET_/api/0.6/map) and [current Overpass instances](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances).

If all servers fail, [download this HSR map extract in your browser](https://api.openstreetmap.org/api/0.6/map?bbox=77.635,12.910,77.643,12.917), save it as `map.osm`, and import it below or use the dashboard's saved-map uploader. To use only the direct map API, pass `--provider osm`. Existing running Streamlit servers do not need a second launch; refresh the page after importing. The printed local URL is authoritative if port 8501 was already occupied.

To import an existing [OpenStreetMap export](https://www.openstreetmap.org/export) or Overpass JSON response:

```bash
.venv/bin/python -m waste_route.osm --input map.osm
```

The saved export must contain the study area's road ways and their node coordinates, not just an image. For a different small Bengaluru area, specify `--bbox SOUTH WEST NORTH EAST --name "Area name" --output data/another_area`. Bounds are limited to 0.05 degrees per axis to avoid an accidental citywide query. Thirty simulated pickup points are selected by default; change with `--stops 10` through `--stops 60`. The output directory must be empty to prevent overwriting observations or a prior extract.

## Real versus assumed data

| Component | Source after a successful import |
|---|---|
| Road coordinates, connections, road names and mapped one-way directions | Imported OpenStreetMap snapshot |
| Road distance | Sum of geodesic segment distances along the imported geometry |
| Pickup points | Simulated stops selected from real road nodes; not verified household entrances |
| Depot and wet/dry unloading sites | Simulated road-node locations; not claimed municipal facilities |
| Waste generation, collection calendar, bins and truck capacities | Existing reproducible synthetic operational scenario |
| Travel time | Assumed constant 12 km/h; adjustable with `--speed-kph`, not live traffic |

The geographic map draws **paths along imported roads**, not straight lines between pickup pins. Shapes use WGS84 longitude/latitude; separate OSM node identities preserve topology at bridges or crossings. The original grid example remains available for comparison. OpenStreetMap attribution is shown on maps and included in metadata and GeoJSON. [OpenStreetMap copyright and ODbL attribution](https://www.openstreetmap.org/copyright).

## Access and connectivity limitations

The importer respects forward and reverse one-way tags, roundabout direction and explicit two-way overrides. It filters private/non-motor roads and records OSM way IDs. Mapped barriers, conditional restrictions, dimension-restricted roads and ways participating in turn restrictions are excluded conservatively because the prototype lacks a turn-state routing graph and vehicle dimension model. A future production version should model those restrictions precisely rather than remove entire ways. [OSM one-way semantics](https://wiki.openstreetmap.org/wiki/Key:oneway), [OSM access semantics](https://wiki.openstreetmap.org/wiki/Key:access).

Only segments with both original endpoints inside the box are retained; missing/outside nodes are never bridged by invented shortcuts. The largest strongly connected component is selected for the demo, with excluded counts reported. This can omit real service areas, especially near the crop boundary. It must not be interpreted as universal coverage or proof that excluded households are inaccessible.

Raw source bytes, their SHA-256, import time, source snapshot timestamp when available, the Overpass query, exclusions and assumptions are saved in the dataset. Imported maps may be incomplete or outdated. Road widths, current one-way rules, turning space, gates and disposal destinations still need verification with collection workers.

## Feasibility decision

A neighbourhood-scale academic experiment is feasible with the existing algorithms. A credible municipal pilot additionally requires real pickup locations, measured volume/weight, actual fleet and transfer-point data, and observed schedules. Compare policies on identical required pickups and include unloading/return journeys. Report unresolved requests and excluded roads alongside distance. Do not turn an OSM-based simulation into a claim about BBMP/BSWML savings without that field evidence.
