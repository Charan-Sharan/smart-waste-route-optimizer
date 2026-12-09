"""Optional real Streamlit interaction test; no browser or municipal API required."""
import importlib.util
import unittest
from pathlib import Path

HAS_UI = all(importlib.util.find_spec(name) for name in ("streamlit", "pandas", "plotly"))


@unittest.skipUnless(HAS_UI, "Install requirements.txt to test the dashboard")
class DashboardTests(unittest.TestCase):
    def test_dispatch_comparison_outcomes_recovery_and_no_fleet(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60).run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.metric[0].value, "120 / 120")
        app.selectbox[1].select("W1").run()
        app.checkbox(key="route_playback").check().run()
        self.assertEqual(list(app.exception), [])
        self.assertIn('"vehicle": "W1"', app.get("iframe")[0].proto.srcdoc)
        app.selectbox[1].select("All vehicles").run()
        self.assertEqual(len(app.get("iframe")), 1)
        self.assertIn('"label": "Nearest neighbour"', app.get("iframe")[0].proto.srcdoc)
        self.assertIn('"label": "Optimized"', app.get("iframe")[0].proto.srcdoc)
        self.assertTrue(any("less driving" in notice.value for notice in app.success))
        app.button[0].click().run()  # controlled, identical-request comparison
        self.assertEqual(list(app.exception), [])
        app.button[3].click().run()  # recovery from a mid-shift failure
        self.assertEqual(list(app.exception), [])
        self.assertTrue(any("Failure boundary" in info.value for info in app.info))
        app.selectbox[3].select("partial")
        app.button[1].click().run()  # apply event and recompute all policy histories
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.metric[0].value, "119 / 120")
        app.selectbox[0].select(1).run()
        self.assertEqual(app.metric[2].value, "1")
        app.multiselect[0].set_value(["W1", "W2", "D1", "D2"]).run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(app.metric[0].value.startswith("0 /"))
        self.assertTrue(any("could not be scheduled" in warning.value for warning in app.warning))
        app.text_input[0].set_value("/nonexistent/collection-dataset").run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(any("Cannot read nodes.csv" in error.value for error in app.error))


if __name__ == "__main__":
    unittest.main()
