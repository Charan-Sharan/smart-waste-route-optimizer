"""Synthetic OSM-shaped fixtures: these are not real Bengaluru street extracts."""
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import urllib.error
import unittest
from pathlib import Path
from unittest.mock import patch

from waste_route.data import load_dataset
from waste_route.osm import HSR_BBOX, build_dataset, convert_network, fetch_osm, haversine, map_download_url, parse_osm, query_for


def fixture():
    # Deliberately artificial six-node loop for testing topology, not a city dataset.
    points = [(77.636, 12.911), (77.637, 12.911), (77.638, 12.911),
              (77.638, 12.912), (77.637, 12.912), (77.636, 12.912)]
    return {"osm3s": {"timestamp_osm_base": "TEST FIXTURE"}, "elements": [
        {"type": "node", "id": i + 1, "lon": lon, "lat": lat} for i, (lon, lat) in enumerate(points)] + [
        {"type": "way", "id": 100, "nodes": [1, 2, 3, 4, 5, 6, 1],
         "tags": {"highway": "residential", "name": "Artificial test loop", "oneway": "yes"}}]}


@unittest.skipUnless(importlib.util.find_spec("networkx"), "NetworkX required for OSM import")
class OSMTests(unittest.TestCase):
    def test_direct_osm_api_uses_get_correct_bbox_and_accepts_xml(self):
        raw = b'<osm version="0.6"><meta osm_base="2026-10-18T00:00:00Z"/><node id="1" lon="77.636" lat="12.911"/><node id="2" lon="77.637" lat="12.911"/><way id="100"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/></way></osm>'
        with patch("urllib.request.urlopen", return_value=io.BytesIO(raw)) as opener:
            actual, url = fetch_osm()
        self.assertEqual(actual, raw)
        self.assertEqual(url, "https://api.openstreetmap.org/api/0.6/map?bbox=77.635,12.91,77.643,12.917")
        self.assertEqual(opener.call_args.args[0].get_method(), "GET")
        self.assertEqual(opener.call_count, 1)
        self.assertEqual(parse_osm(raw)["osm3s"]["timestamp_osm_base"], "2026-10-18T00:00:00Z")

    def test_http_500_502_fall_back_to_current_endpoint(self):
        raw = json.dumps(fixture()).encode()
        attempts = [urllib.error.HTTPError("osm", 502, "Bad Gateway", {}, None),
                    urllib.error.HTTPError("overpass", 500, "Internal Server Error", {}, None), io.BytesIO(raw)]
        progress = []
        with patch("urllib.request.urlopen", side_effect=attempts) as opener:
            actual, url = fetch_osm(progress=progress.append)
        self.assertEqual(actual, raw)
        self.assertIn("overpass.private.coffee", url)
        self.assertEqual(opener.call_count, 3)
        self.assertTrue(all(call.args[0].get_method() == "GET" for call in opener.call_args_list))
        self.assertTrue(any("502" in message for message in progress))

    def test_bad_response_falls_back_and_provider_can_be_forced(self):
        raw = json.dumps(fixture()).encode()
        for invalid in (b'<html>Gateway error</html>', b'<osm><node', b'{"elements":[]}'):
            with patch("urllib.request.urlopen", side_effect=[io.BytesIO(invalid), io.BytesIO(raw)]) as opener:
                actual, url = fetch_osm()
            self.assertEqual(actual, raw)
            self.assertEqual(opener.call_count, 2)
        with patch("urllib.request.urlopen", side_effect=OSError("offline")) as opener:
            with self.assertRaisesRegex(ValueError, "no dataset was created"):
                fetch_osm(provider="osm")
            self.assertEqual(opener.call_count, 1)

    def test_incomplete_road_response_is_not_accepted(self):
        data = fixture()
        data["elements"].pop(0)
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())):
            with self.assertRaisesRegex(ValueError, "node coordinates are missing"):
                fetch_osm(provider="osm")

    def test_missing_dataset_cli_is_actionable_without_traceback(self):
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "results"
            result = subprocess.run([sys.executable, "-m", "waste_route", "--data", str(Path(root) / "missing"),
                                     "--output", str(output)], capture_output=True, text=True,
                                    cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(result.returncode, 1)
            self.assertIn("Import the map dataset successfully first", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(output.exists())

    def test_real_distance_units_and_forward_and_reverse_oneway(self):
        self.assertAlmostEqual(haversine((0, 0), (.001, 0)), 111.195, places=2)
        for direction, expected in [("yes", ("1", "2")), ("-1", ("2", "1"))]:
            data = fixture()
            data["elements"][-1]["tags"]["oneway"] = direction
            nodes, edges, stats = convert_network(data)
            self.assertEqual(len(nodes), 6)
            pairs = {(e["source"], e["target"]) for e in edges}
            self.assertIn(expected, pairs)
            self.assertNotIn(tuple(reversed(expected)), pairs)
            self.assertEqual(stats["excluded_disconnected_nodes"], 0)
            self.assertGreater(edges[0]["length_m"], 100)
            self.assertAlmostEqual(edges[0]["travel_min"], edges[0]["length_m"] / 200, places=5)

    def test_roundabout_and_explicit_two_way_override(self):
        data = fixture()
        data["elements"][-1]["tags"] = {"highway": "residential", "junction": "roundabout"}
        self.assertEqual(len(convert_network(data)[1]), 6)
        data["elements"][-1]["tags"]["oneway"] = "no"
        self.assertEqual(len(convert_network(data)[1]), 12)

    def test_access_and_restriction_relation_filter(self):
        for tags in ({"access": "private"}, {"motor_vehicle": "no"}, {"access:conditional": "no @ (Mo-Fr)"}):
            data = fixture()
            data["elements"][-1]["tags"].update(tags)
            with self.assertRaisesRegex(ValueError, "No usable streets"):
                convert_network(data)
        data = fixture()
        data["elements"].append({"type": "relation", "id": 900,
                                  "tags": {"type": "restriction", "restriction": "no_left_turn"},
                                  "members": [{"type": "way", "ref": 100, "role": "from"}]})
        with self.assertRaisesRegex(ValueError, "No usable streets"):
            convert_network(data)

    def test_barrier_and_clipping_do_not_create_shortcuts(self):
        data = fixture()
        data["elements"][-1]["tags"]["oneway"] = "no"
        data["elements"][1]["tags"] = {"barrier": "bollard"}
        _, roads, _ = convert_network(data)
        self.assertFalse(any("2" in (r["source"], r["target"]) for r in roads))
        self.assertFalse(any((r["source"], r["target"]) == ("1", "3") for r in roads))
        data["elements"][1].pop("tags")
        data["elements"][1]["lat"] = 13.0
        _, roads, _ = convert_network(data)
        self.assertFalse(any("2" in (r["source"], r["target"]) for r in roads))

    def test_osm_xml_and_json_parsing(self):
        xml = b'<osm version="0.6"><node id="1" lon="77.636" lat="12.911"/><way id="100"><nd ref="1"/><tag k="highway" v="residential"/></way></osm>'
        data = parse_osm(xml)
        self.assertEqual(data["elements"][1]["nodes"], [1])
        self.assertEqual(parse_osm(json.dumps(fixture()).encode())["elements"], fixture()["elements"])
        with self.assertRaises(ValueError):
            parse_osm(b'{"remark":"Query timed out", "elements":[]}')

    def test_bbox_and_failed_download_do_not_fabricate_roads(self):
        with self.assertRaises(ValueError):
            query_for((12, 77, 13, 78))
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            with self.assertRaisesRegex(ValueError, "Could not download OSM roads"):
                fetch_osm()

    def test_import_provenance_geojson_and_route_feasibility(self):
        from waste_route.routing import Router
        from waste_route.simulation import Simulation
        from waste_route.mapview import geographic_route_map, route_geojson

        raw = json.dumps(fixture()).encode()
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "fixture"
            metadata = build_dataset(raw, output, stops=3, source="synthetic-test-fixture", name="Test fixture")
            self.assertEqual(metadata["operations_source"], "synthetic")
            self.assertEqual(metadata["source_timestamp"], "TEST FIXTURE")
            self.assertEqual((output / "source.json").read_bytes(), raw)
            data = load_dataset(output)
            self.assertEqual(len(data.households), 3)
            sim = Simulation(data)
            requests, _ = sim.prepare_day(0)
            plans = Router(data.network, data.vehicles, data.facilities).compare(requests)
            self.assertEqual(len(plans["optimized"].completed_ids()), 6)
            result = route_geojson(data, plans["optimized"])
            self.assertTrue(result["features"])
            for feature in result["features"]:
                coords = feature["geometry"]["coordinates"]
                pairs = [coords] if feature["geometry"]["type"] == "Point" else coords
                self.assertTrue(all(77 < lon < 78 and 12 < lat < 13 for lon, lat in pairs))
            chart = geographic_route_map(data, plans["optimized"], basemap=False)
            self.assertEqual(chart.layout.map.style, "white-bg")
            self.assertTrue(all(trace.type == "scattermap" for trace in chart.data))
            with self.assertRaisesRegex(ValueError, "not empty"):
                build_dataset(raw, output, stops=3)

    def test_imported_dataset_in_dashboard(self):
        if not importlib.util.find_spec("streamlit"):
            self.skipTest("Optional dashboard packages unavailable")
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "fixture"
            build_dataset(json.dumps(fixture()).encode(), output, stops=3,
                          source="synthetic-test-fixture", name="Test fixture")
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
            app.session_state["directory_Synthetic grid"] = str(output)
            app.run()
            self.assertEqual(list(app.exception), [])
            self.assertEqual(app.metric[0].value, "6 / 6")
            app.checkbox[0].uncheck().run()
            self.assertEqual(list(app.exception), [])
            self.assertTrue(any("OpenStreetMap" in c.value for c in app.caption))
            app.selectbox[1].select("W1").run()
            app.checkbox(key="route_playback").check().run()
            self.assertEqual(list(app.exception), [])
            self.assertIn('"vehicle": "W1"', app.get("iframe")[0].proto.srcdoc)


if __name__ == "__main__":
    unittest.main()
