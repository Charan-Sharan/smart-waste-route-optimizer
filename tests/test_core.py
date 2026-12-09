import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from waste_route.data import Dataset, generate_sample, load_dataset
from waste_route.graph import RoadNetwork, nx
from waste_route.models import Facility, Household, Request, Task, Vehicle, VehicleState
from waste_route.playback import pickup_completion_times
from waste_route.recovery import recover
from waste_route.routing import Infeasible, Router
from waste_route.simulation import Simulation, plan_metrics, run_week


def network(backend="python"):
    nodes = {n: (i, 0) for i, n in enumerate("DABF")}
    lengths = [("D", "A", 100), ("A", "B", 100), ("B", "F", 100),
               ("D", "F", 600), ("A", "F", 300)]
    edges = []
    for a, b, length in lengths:
        for source, target in ((a, b), (b, a)):
            edges.append(dict(source=source, target=target, length_m=length,
                              travel_min=length / 100, allowed=("small", "large")))
    return RoadNetwork(nodes, edges, backend)


def vehicle(identifier="W1", **kwargs):
    return replace(Vehicle(identifier, "wet", 10, 20, "D", 0, 100), **kwargs)


def facility(**kwargs):
    return replace(Facility("FW", "F", "wet", 0, 100, 2), **kwargs)


def request(identifier="r1", node="A", **kwargs):
    return replace(Request(identifier, identifier, node, "wet", 3, 5, 0, 90, 1, 1), **kwargs)


def tiny_data(days=3):
    households = [Household("H1", "A", 0, 90, 20, 50, tuple(range(7)), (0, 2, 4, 6), 1)]
    demand = [dict(day=d, household="H1", stream=s, generated_kg=1.0,
                   generated_l=2.0, observed_day=None) for d in range(days) for s in ("wet", "dry")]
    return Dataset(network(), households, [vehicle(), vehicle("D1", stream="dry")],
                   [facility(), facility(id="FD", stream="dry")], demand)


class GraphTests(unittest.TestCase):
    def test_shortest_path_includes_directed_edges(self):
        distance, time, path = network().shortest("D", "F")
        self.assertEqual((distance, time, path), (300, 3, ("D", "A", "B", "F")))

    def test_one_way_and_vehicle_access(self):
        road = RoadNetwork({"A": (0, 0), "B": (1, 0)},
                           [dict(source="A", target="B", length_m=10, travel_min=1, allowed=("small",))])
        self.assertEqual(road.shortest("A", "B", "small")[0], 10)
        self.assertTrue(math.isinf(road.shortest("B", "A")[0]))
        self.assertTrue(math.isinf(road.shortest("A", "B", "large")[0]))

    def test_bad_road_is_rejected(self):
        with self.assertRaises(ValueError):
            RoadNetwork({"A": (0, 0)}, [dict(source="A", target="A", length_m=-1, travel_min=1, allowed=("small",))])

    @unittest.skipIf(nx is None, "Optional NetworkX is not installed")
    def test_networkx_and_python_agree(self):
        for source in "DABF":
            for target in "DABF":
                self.assertEqual(network("python").shortest(source, target),
                                 network("networkx").shortest(source, target))


class RoutingTests(unittest.TestCase):
    def router(self, **kwargs):
        return Router(network(), kwargs.get("vehicles", [vehicle()]), kwargs.get("facilities", [facility()]),
                      kwargs.get("states"))

    def assert_feasible(self, plan, road=None, facilities=None):
        road = road or network()
        facilities = facilities or [facility()]
        all_tasks = []
        for route in plan.routes.values():
            v = route.vehicle
            kg, litres = route.start.kg, route.start.litres
            previous = route.start.node
            previous_time = route.start.minute
            for visit in route.visits:
                self.assertEqual(visit.path[0], previous)
                self.assertEqual(visit.path[-1], visit.node)
                distance, duration, _ = road.shortest(previous, visit.node, v.access_class)
                self.assertAlmostEqual(visit.distance_m, distance)
                self.assertAlmostEqual(visit.arrival, previous_time + duration)
                if visit.task:
                    task = visit.task
                    all_tasks.append(task.id)
                    self.assertEqual(task.request.stream, v.stream)
                    self.assertGreaterEqual(visit.start, task.request.window_start)
                    self.assertLessEqual(visit.departure, task.request.window_end + 1e-7)
                    kg += task.kg
                    litres += task.litres
                elif visit.kind == "unload":
                    f = next(f for f in facilities if f.id == visit.facility)
                    self.assertEqual(f.stream, v.stream)
                    self.assertGreaterEqual(visit.start, f.open_min)
                    self.assertLessEqual(visit.departure, f.close_min + 1e-7)
                    kg = litres = 0
                self.assertAlmostEqual(kg, visit.load_kg)
                self.assertAlmostEqual(litres, visit.load_l)
                self.assertLessEqual(kg, v.capacity_kg + 1e-7)
                self.assertLessEqual(litres, v.capacity_l + 1e-7)
                previous, previous_time = visit.node, visit.departure
            self.assertLessEqual(route.finish, v.shift_end + 1e-7)
            if route.visits:
                self.assertEqual(route.visits[-1].node, v.depot)
                self.assertEqual(route.visits[-1].load_kg, 0)
        self.assertEqual(len(all_tasks), len(set(all_tasks)))

    def test_unloading_and_return_are_counted(self):
        router = self.router()
        requests = [request("a", kg=8), request("b", node="B", kg=8)]
        plan = router.compare(requests)["optimized"]
        self.assertEqual(len(plan.completed_ids()), 2)
        self.assertEqual(sum(v.kind == "unload" for r in plan.routes.values() for v in r.visits), 2)
        self.assert_feasible(plan)

    def test_volume_constraint_independent_of_weight(self):
        plan = self.router().compare([request("a", litres=18), request("b", node="B", litres=18)])["optimized"]
        self.assert_feasible(plan)
        self.assertEqual(plan_metrics(plan)["unloading_visits"], 2)

    def test_oversized_request_is_split_and_fully_accounted(self):
        plan = self.router().compare([request(kg=25, litres=45)])["optimized"]
        self.assertEqual(plan.completed_ids(), {"r1"})
        self.assertEqual(len(plan.routes["W1"].tasks), 3)
        last_pickup = max(visit.departure for visit in plan.routes["W1"].visits if visit.task)
        self.assertEqual(pickup_completion_times(plan.routes.values(), plan.completed_ids()), [last_pickup])
        self.assert_feasible(plan)

    def test_closed_facility_and_missing_stream_are_explained(self):
        plan = self.router(facilities=[facility(close_min=1)]).compare([request()])["optimized"]
        self.assertIn("unloading", plan.unserved["r1"])
        plan = self.router().compare([request(stream="dry")])["optimized"]
        self.assertIn("No available vehicle", plan.unserved["r1"])

    def test_household_and_shift_windows(self):
        for req, fleet in [(request(window_end=1), [vehicle()]), (request(), [vehicle(shift_end=5)])]:
            plan = self.router(vehicles=fleet).compare([req])["optimized"]
            self.assertFalse(plan.completed_ids())
            self.assertTrue(plan.unserved)

    def test_waiting_for_window_is_accounted(self):
        plan = self.router().compare([request(window_start=20)])["optimized"]
        self.assertEqual(plan.routes["W1"].visits[0].start, 20)
        self.assert_feasible(plan)

    def test_no_fleet_or_disconnected_request(self):
        plan = self.router(vehicles=[]).compare([request()])["optimized"]
        self.assertFalse(plan.routes)
        self.assertIn("r1", plan.unserved)
        road = network()
        road.nodes["Z"] = (5, 5)
        plan = Router(road, [vehicle()], [facility()]).compare([request(node="Z")])["optimized"]
        self.assertIn("No accessible", plan.unserved["r1"])

    def test_initial_load_forces_unload(self):
        router = self.router(states={"W1": VehicleState("A", 10, 9, 18)})
        plan = router.compare([request(kg=5, litres=10)])["optimized"]
        self.assertEqual(plan.routes["W1"].visits[0].kind, "unload")
        self.assert_feasible(plan)

    def test_optimized_retains_best_feasible_baseline(self):
        requests = [request(str(i), node="A" if i % 2 else "B", kg=7, litres=12,
                            priority=i % 3, window_end=20) for i in range(8)]
        plans = self.router(vehicles=[vehicle(shift_end=30)]).compare(requests)
        self.assertLessEqual(plans["optimized"].objective(), plans["fixed"].objective())
        self.assertLessEqual(plans["optimized"].objective(), plans["nearest"].objective())
        for plan in plans.values():
            self.assert_feasible(plan)

    def test_cache_respects_changed_demands(self):
        router = self.router()
        self.assertEqual(len(router.compare([request()])["optimized"].completed_ids()), 1)
        self.assertEqual(len(router.compare([request(window_end=0)])["optimized"].completed_ids()), 0)


class SimulationTests(unittest.TestCase):
    def test_scheduled_empty_bins_and_stale_observations_are_kept(self):
        sim = Simulation(tiny_data())
        requests, table = sim.prepare_day(0)
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(r.estimated for r in requests))
        self.assertTrue(all(t["fill_percent"] < 80 for t in table))

    def test_partial_contamination_and_missed_pickups_carry_over(self):
        for event, remaining in [("partial", .5), ("contamination", 1), ("unavailable", 1)]:
            data = tiny_data()
            sim = Simulation(data)
            requests, table = sim.prepare_day(0)
            plan = Router(data.network, data.vehicles, data.facilities).compare(requests)["optimized"]
            result = sim.finish_day(0, plan, table, {requests[0].id: event})
            self.assertAlmostEqual(sim.inventory["H1", "wet"].kg, remaining)
            next_requests, _ = sim.prepare_day(1)
            wet = next(r for r in next_requests if r.stream == "wet")
            self.assertEqual(wet.priority, 0)
            self.assertEqual(wet.overdue_days, 1)
            self.assertAlmostEqual(wet.kg, remaining + 1)
            self.assertEqual(result.metrics["actual_completed"], 1)

    def test_fill_threshold_creates_unscheduled_request(self):
        data = tiny_data()
        data.households = [replace(data.households[0], dry_days=(), dry_bin_l=2)]
        requests, _ = Simulation(data).prepare_day(0)
        self.assertEqual(next(r.priority for r in requests if r.stream == "dry"), 2)

    def test_reproducible_week_and_all_fleet_unavailable(self):
        data = tiny_data()
        first = run_week(data, days=3)
        second = run_week(data, days=3)
        self.assertEqual([d.metrics for d in first["optimized"]], [d.metrics for d in second["optimized"]])
        failed = run_week(data, days=3, unavailable=["W1", "D1"])
        self.assertEqual(failed["optimized"][-1].metrics["actual_completed"], 0)
        self.assertEqual(failed["optimized"][-1].metrics["end_inventory_kg"], 6)

    def test_breakdown_keeps_completed_work_and_vehicle_load(self):
        data = tiny_data()
        data.vehicles = [vehicle(), vehicle("W2")]
        reqs = [request("a", kg=8), request("b", node="B", kg=8), request("c", kg=8)]
        plan = Router(data.network, data.vehicles, data.facilities).compare(reqs)["optimized"]
        active = next(vid for vid, route in plan.routes.items() if route.tasks)
        first_pickup = next(v for v in plan.routes[active].visits if v.task)
        recovery = recover(data, plan, active, first_pickup.departure)
        self.assertIn(first_pickup.task.id, recovery.completed_task_ids)
        self.assertNotIn(active, recovery.plan.routes)
        self.assertAlmostEqual(recovery.stranded_load_kg, first_pickup.load_kg)
        self.assertNotIn(first_pickup.task.request.id + "-recovery", [r.id for r in recovery.plan.requests])
        RoutingTests().assert_feasible(recovery.plan, data.network, data.facilities)


class DatasetTests(unittest.TestCase):
    def test_generated_csvs_reproduce_exactly_and_load(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            generate_sample(first)
            generate_sample(second)
            for path in Path(first).glob("*.csv"):
                self.assertEqual(path.read_bytes(), (Path(second) / path.name).read_bytes())
            data = load_dataset(first)
            self.assertEqual(len(data.households), 60)
            self.assertEqual(len(data.demand), 840)
            self.assertEqual(len(data.vehicles), 4)
            path = Path(first) / "vehicles.csv"
            path.write_text(path.read_text().replace("90,240", "0,240"))
            with self.assertRaises(ValueError):
                load_dataset(first)


if __name__ == "__main__":
    unittest.main()
