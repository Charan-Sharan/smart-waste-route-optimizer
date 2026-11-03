"""Demand accumulation, pickup outcomes, metrics, and seven-day comparisons."""
from dataclasses import dataclass, replace

from .models import Request
from .routing import Router

METHODS = ("fixed", "nearest", "optimized")
EVENTS = ("collected", "partial", "unavailable", "contamination")


@dataclass
class Inventory:
    kg: float = 0.0
    litres: float = 0.0
    pending_since: int | None = None
    last_pickup: int | None = None
    observed_day: int | None = None


@dataclass
class DayResult:
    day: int
    plan: object
    metrics: dict
    outcomes: list[dict]
    requests_table: list[dict]


class Simulation:
    def __init__(self, dataset, threshold=.8, demand_multiplier=1.0, unavailable=()):
        if not 0 < threshold <= 1 or not 0 < demand_multiplier <= 20:
            raise ValueError("Threshold must be in (0, 1] and demand multiplier in (0, 20]")
        self.data = dataset
        self.threshold = threshold
        self.multiplier = demand_multiplier
        self.vehicles = [replace(v, available=v.available and v.id not in unavailable) for v in dataset.vehicles]
        self.inventory = {(h.id, s): Inventory() for h in dataset.households for s in ("wet", "dry")}
        self.next_day = 0

    def prepare_day(self, day):
        if day != self.next_day:
            raise ValueError("Days must run sequentially from zero")
        records = [r for r in self.data.demand if r["day"] == day]
        if not records:
            raise ValueError(f"No demand data for day {day}")
        for row in records:
            inv = self.inventory[row["household"], row["stream"]]
            inv.kg += row["generated_kg"] * self.multiplier
            inv.litres += row["generated_l"] * self.multiplier
            inv.observed_day = row["observed_day"]
        requests, table = [], []
        for h in self.data.households:
            for stream in ("wet", "dry"):
                inv = self.inventory[h.id, stream]
                capacity = getattr(h, f"{stream}_bin_l")
                scheduled = day % 7 in getattr(h, f"{stream}_days")
                stale = inv.observed_day is None or day - inv.observed_day > 1
                due = scheduled or inv.pending_since is not None or inv.litres >= capacity * self.threshold
                priority = 0 if inv.pending_since is not None and inv.pending_since < day else (1 if scheduled else 2)
                overdue = day - inv.pending_since if inv.pending_since is not None else 0
                if due:
                    if inv.pending_since is None:
                        inv.pending_since = day
                    requests.append(Request(f"D{day}-{h.id}-{stream}", h.id, h.node, stream,
                                            inv.kg, inv.litres, h.window_start, h.window_end,
                                            h.service_min, priority, overdue, stale))
                table.append({"household": h.id, "stream": stream, "kg": round(inv.kg, 3),
                              "litres": round(inv.litres, 3), "bin_l": capacity,
                              "fill_percent": round(inv.litres / capacity * 100, 1),
                              "due": due, "priority": ("overdue", "scheduled", "fill-triggered")[priority] if due else "not due",
                              "overdue_days": overdue, "last_pickup_day": inv.last_pickup,
                              "observation_day": inv.observed_day,
                              "demand_source": "model estimate" if stale else "synthetic observation",
                              "overflow": inv.litres > capacity})
        return requests, table

    def finish_day(self, day, plan, table, events=None):
        events = events or {}
        for key, event in events.items():
            if event not in EVENTS:
                raise ValueError(f"Unknown pickup outcome: {event}")
            if key not in {r.id for r in plan.requests}:
                raise ValueError(f"Pickup outcome refers to an unknown request: {key}")
        done = plan.completed_ids()
        outcomes = []
        actual_complete = set()
        collected_kg = collected_l = 0.0
        for req in plan.requests:
            inv = self.inventory[req.household, req.stream]
            event = events.get(req.id, "collected") if req.id in done else "unserved"
            fraction = {"collected": 1.0, "partial": .5}.get(event, 0.0)
            kg, litres = req.kg * fraction, req.litres * fraction
            inv.kg = max(0.0, inv.kg - kg)
            inv.litres = max(0.0, inv.litres - litres)
            collected_kg += kg
            collected_l += litres
            if event == "collected":
                inv.pending_since = None
                inv.last_pickup = day
                actual_complete.add(req.id)
            outcomes.append({"request_id": req.id, "household": req.household, "stream": req.stream,
                             "outcome": event, "collected_kg": round(kg, 3), "collected_l": round(litres, 3),
                             "remaining_kg": round(inv.kg, 3), "remaining_l": round(inv.litres, 3),
                             "reason": plan.unserved.get(req.id, "Follow-up required" if fraction < 1 else "")})
        metrics = plan_metrics(plan)
        metrics.update({"day": day, "actual_completed": len(actual_complete),
                        "actual_collected_kg": round(collected_kg, 3),
                        "actual_collected_l": round(collected_l, 3),
                        "outstanding_required_kg": round(sum(r.kg for r in plan.requests) - collected_kg, 3),
                        "outstanding_required_l": round(sum(r.litres for r in plan.requests) - collected_l, 3),
                        "end_inventory_kg": round(sum(i.kg for i in self.inventory.values()), 3),
                        "overflow_bin_events": sum(t["overflow"] for t in table),
                        "contamination_incidents": sum(o["outcome"] == "contamination" for o in outcomes),
                        "overdue_completed": sum(r.priority == 0 and r.id in actual_complete for r in plan.requests),
                        "scheduled_completed": sum(r.priority == 1 and r.id in actual_complete for r in plan.requests)})
        self.next_day += 1
        return DayResult(day, plan, metrics, outcomes, table)


def plan_metrics(plan):
    done = plan.completed_ids()
    capacity_violations = incompatible = 0
    utilizations = []
    for route in plan.routes.values():
        vehicle = route.vehicle
        for visit in route.visits:
            capacity_violations += int(visit.load_kg > vehicle.capacity_kg + 1e-7
                                       or visit.load_l > vehicle.capacity_l + 1e-7)
            incompatible += int(visit.task is not None and visit.task.request.stream != vehicle.stream)
        utilizations.append({"vehicle": vehicle.id,
                             "peak_mass_percent": round(max((v.load_kg for v in route.visits), default=0) / vehicle.capacity_kg * 100, 1),
                             "peak_volume_percent": round(max((v.load_l for v in route.visits), default=0) / vehicle.capacity_l * 100, 1)})
    return {"method": plan.method, "required_requests": len(plan.requests),
            "planned_completed": len(done), "planned_unserved": len(plan.requests) - len(done),
            "overdue_requests": sum(r.priority == 0 for r in plan.requests),
            "scheduled_requests": sum(r.priority == 1 for r in plan.requests),
            "distance_km": round(plan.distance_m / 1000, 3),
            "working_minutes": round(sum(r.finish - r.start.minute for r in plan.routes.values()), 2),
            "unloading_visits": sum(v.kind == "unload" for r in plan.routes.values() for v in r.visits),
            "capacity_violations": capacity_violations, "incompatible_assignments": incompatible,
            "max_pickup_lateness_min": round(max((max(0, v.departure - v.task.request.window_end)
                for route in plan.routes.values() for v in route.visits if v.task), default=0), 3),
            "max_overdue_days": max((r.overdue_days for r in plan.requests), default=0),
            "utilization": utilizations}


def run_week(dataset, days=7, threshold=.8, demand_multiplier=1.0, unavailable=(), events=None):
    """Each policy has its own carryover; all share exogenous daily demand."""
    results = {}
    for method in METHODS:
        simulation = Simulation(dataset, threshold, demand_multiplier, unavailable)
        daily = []
        for day in range(days):
            requests, table = simulation.prepare_day(day)
            router = Router(dataset.network, simulation.vehicles, dataset.facilities)
            plan = router.compare(requests)[method] if method == "optimized" else router.construct(requests, method)
            applicable = {k: v for k, v in (events or {}).get(day, {}).items()
                          if k in {r.id for r in requests}}
            daily.append(simulation.finish_day(day, plan, table, applicable))
        results[method] = daily
    return results


def route_rows(plan):
    rows = []
    for vid, route in plan.routes.items():
        for index, visit in enumerate(route.visits):
            rows.append({"vehicle": vid, "stream": route.vehicle.stream, "sequence": index + 1,
                         "kind": visit.kind, "node": visit.node,
                         "household": visit.task.request.household if visit.task else "",
                         "request_id": visit.task.request.id if visit.task else "",
                         "facility": visit.facility, "arrival_min": round(visit.arrival, 2),
                         "service_start_min": round(visit.start, 2), "departure_min": round(visit.departure, 2),
                         "load_kg": round(visit.load_kg, 3), "load_l": round(visit.load_l, 3),
                         "leg_distance_m": round(visit.distance_m, 2), "path": ";".join(visit.path)})
    return rows
