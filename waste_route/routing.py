"""Capacity-constrained insertion with explicit unloading and service windows."""
import math
from dataclasses import replace

from .models import Plan, Request, Route, Task, VehicleState, Visit

EPS = 1e-7


class Infeasible(ValueError):
    pass


class Router:
    def __init__(self, network, vehicles, facilities, states=None):
        self.network = network
        self.vehicles = {v.id: v for v in vehicles if v.available}
        self.facilities = facilities
        self.states = states or {}
        self._evaluations = {}

    def evaluate(self, vehicle_id, tasks):
        key = (vehicle_id, tuple(tasks))
        if key in self._evaluations:
            result = self._evaluations[key]
            if isinstance(result, str):
                raise Infeasible(result)
            return result
        try:
            route = self._evaluate(vehicle_id, tasks)
        except Infeasible as exc:
            self._evaluations[key] = str(exc)
            raise
        if len(self._evaluations) > 12000:
            self._evaluations.clear()
        self._evaluations[key] = route
        return route

    def _evaluate(self, vehicle_id, tasks):
        vehicle = self.vehicles[vehicle_id]
        state = self.states.get(vehicle_id, VehicleState(vehicle.depot, vehicle.shift_start))
        node, minute, kg, litres = state.node, state.minute, state.kg, state.litres
        visits = []
        if kg > vehicle.capacity_kg + EPS or litres > vehicle.capacity_l + EPS:
            raise Infeasible("Initial vehicle load exceeds capacity")

        def travel(destination):
            distance, duration, path = self.network.shortest(node, destination, vehicle.access_class)
            if not math.isfinite(distance):
                raise Infeasible(f"No accessible directed road from {node} to {destination}")
            return distance, minute + duration, path

        def unload(next_node, latest):
            nonlocal node, minute, kg, litres
            options = []
            for facility in self.facilities:
                if facility.stream != vehicle.stream:
                    continue
                distance, duration, path = self.network.shortest(node, facility.node, vehicle.access_class)
                onward, onward_time, _ = self.network.shortest(facility.node, next_node, vehicle.access_class)
                arrival = minute + duration
                start = max(arrival, facility.open_min)
                finish = start + facility.unload_min
                if (math.isfinite(distance + onward) and finish <= facility.close_min + EPS
                        and finish + onward_time <= min(latest, vehicle.shift_end) + EPS):
                    options.append((distance + onward, finish, facility.id,
                                    distance, arrival, start, path, facility))
            if not options:
                raise Infeasible("No compatible unloading facility reachable within opening hours and shift")
            _, finish, _, distance, arrival, start, path, facility = min(options)
            visits.append(Visit("unload", facility.node, arrival, start, finish, 0, 0,
                                distance, path, facility=facility.id))
            node, minute, kg, litres = facility.node, finish, 0.0, 0.0

        for task in tasks:
            req = task.request
            if req.stream != vehicle.stream:
                raise Infeasible("Waste stream incompatible with dedicated vehicle")
            if task.kg > vehicle.capacity_kg + EPS or task.litres > vehicle.capacity_l + EPS:
                raise Infeasible("Pickup task exceeds vehicle capacity")
            if kg + task.kg > vehicle.capacity_kg + EPS or litres + task.litres > vehicle.capacity_l + EPS:
                unload(req.node, req.window_end - req.service_min)
            distance, arrival, path = travel(req.node)
            start = max(arrival, req.window_start)
            departure = start + req.service_min
            if departure > min(req.window_end, vehicle.shift_end) + EPS:
                raise Infeasible(f"Household window or shift exceeded at {req.household}")
            kg += task.kg
            litres += task.litres
            visits.append(Visit("pickup", req.node, arrival, start, departure, kg, litres,
                                distance, path, task=task))
            node, minute = req.node, departure
        if kg > EPS or litres > EPS:
            unload(vehicle.depot, vehicle.shift_end)
        if tasks or visits or node != vehicle.depot:
            distance, arrival, path = travel(vehicle.depot)
            if arrival > vehicle.shift_end + EPS:
                raise Infeasible("Cannot return to depot before shift ends")
            visits.append(Visit("depot", vehicle.depot, arrival, arrival, arrival,
                                kg, litres, distance, path))
        return Route(vehicle, list(tasks), visits, state)

    def split(self, request):
        compatible = [v for v in self.vehicles.values() if v.stream == request.stream]
        if not compatible:
            raise Infeasible("No available vehicle for this waste stream")
        # Use a real vehicle's paired mass/volume limits, never independent maxima.
        count = min(max(1, math.ceil(max(request.kg / v.capacity_kg,
                                        request.litres / v.capacity_l) - EPS))
                    for v in compatible)
        return [Task(f"{request.id}:{i + 1}", request, request.kg / count, request.litres / count)
                for i in range(count)]

    def _insert(self, sequences, request, mode):
        trial = {v: list(tasks) for v, tasks in sequences.items()}
        errors = set()
        for task in self.split(request):
            choices = []
            for vid, vehicle in self.vehicles.items():
                if vehicle.stream != request.stream:
                    continue
                old = self.evaluate(vid, trial[vid])
                positions = range(len(trial[vid]) + 1) if mode == "insertion" else [len(trial[vid])]
                for index in positions:
                    candidate = trial[vid][:index] + [task] + trial[vid][index:]
                    try:
                        route = self.evaluate(vid, candidate)
                    except Infeasible as exc:
                        errors.add(str(exc))
                        continue
                    if mode == "fixed":
                        score = (vid, index)
                    elif mode == "nearest":
                        source = trial[vid][-1].request.node if trial[vid] else old.start.node
                        score = (self.network.shortest(source, request.node, vehicle.access_class)[0], vid)
                    else:
                        score = (route.distance_m - old.distance_m, vid, index)
                    choices.append((score, vid, candidate))
            if not choices:
                raise Infeasible("; ".join(sorted(errors)) or "No feasible vehicle assignment")
            _, vid, candidate = min(choices, key=lambda c: c[0])
            trial[vid] = candidate
        return trial

    def construct(self, requests, mode="insertion"):
        sequences = {vid: [] for vid in self.vehicles}
        # Validate safe unloading/return of initial recovery states before scheduling.
        for vid in sequences:
            self.evaluate(vid, [])
        unserved = {}
        remaining = list(requests)
        while remaining:
            if mode == "fixed":
                request = min(remaining, key=lambda r: (r.household, r.stream, r.id))
            elif mode == "nearest":
                def near(req):
                    distances = []
                    for vid, vehicle in self.vehicles.items():
                        if vehicle.stream == req.stream:
                            origin = sequences[vid][-1].request.node if sequences[vid] else self.states.get(
                                vid, VehicleState(vehicle.depot, vehicle.shift_start)).node
                            distances.append(self.network.shortest(origin, req.node, vehicle.access_class)[0])
                    return (min(distances, default=math.inf), req.id)
                request = min(remaining, key=near)
            else:
                request = min(remaining, key=lambda r: (r.priority, -r.overdue_days,
                                                        r.window_end, r.household, r.id))
            remaining.remove(request)
            try:
                sequences = self._insert(sequences, request, mode)
            except Infeasible as exc:
                unserved[request.id] = str(exc)
        return Plan(mode, list(requests), {v: self.evaluate(v, tasks)
                                         for v, tasks in sequences.items()}, unserved)

    def improve(self, plan, passes=3):
        sequences = {v: list(route.tasks) for v, route in plan.routes.items()}
        # Bounded deterministic first-improvement search; feasibility is fully recomputed.
        for _ in range(passes):
            changed = False
            for vid, tasks in list(sequences.items()):
                old = self.evaluate(vid, tasks)
                accepted = False
                for i in range(len(tasks)):
                    for j in range(i + 2, len(tasks) + 1):
                        trial = tasks[:i] + list(reversed(tasks[i:j])) + tasks[j:]
                        try:
                            candidate = self.evaluate(vid, trial)
                        except Infeasible:
                            continue
                        if candidate.distance_m < old.distance_m - EPS:
                            sequences[vid] = trial
                            accepted = changed = True
                            break
                    if accepted:
                        break
            relocated = False
            for source in sorted(sequences):
                for i, task in enumerate(sequences[source]):
                    for target in sorted(sequences):
                        if self.vehicles[source].stream != self.vehicles[target].stream:
                            continue
                        for j in range(len(sequences[target]) + 1):
                            trial = {v: list(ts) for v, ts in sequences.items()}
                            trial[source].pop(i)
                            index = j - 1 if source == target and j > i else j
                            trial[target].insert(index, task)
                            affected = {source, target}
                            try:
                                new = sum(self.evaluate(v, trial[v]).distance_m for v in affected)
                                old = sum(self.evaluate(v, sequences[v]).distance_m for v in affected)
                            except Infeasible:
                                continue
                            if new < old - EPS:
                                sequences = trial
                                relocated = changed = True
                                break
                        if relocated:
                            break
                    if relocated:
                        break
                if relocated:
                    break
            if not changed:
                break
        # Improved geometry may make previously rejected requests feasible.
        unserved = {}
        for req in sorted((r for r in plan.requests if r.id in plan.unserved),
                          key=lambda r: (r.priority, -r.overdue_days, r.window_end, r.id)):
            try:
                sequences = self._insert(sequences, req, "insertion")
            except Infeasible as exc:
                unserved[req.id] = str(exc)
        return Plan("optimized", plan.requests, {v: self.evaluate(v, tasks)
                                                for v, tasks in sequences.items()}, unserved)

    def compare(self, requests):
        if len({r.id for r in requests}) != len(requests):
            raise ValueError("Request IDs must be unique")
        for r in requests:
            if (r.stream not in {"wet", "dry"} or r.priority not in range(3)
                    or any(not math.isfinite(x) or x < 0 for x in (r.kg, r.litres, r.service_min))
                    or r.window_start > r.window_end):
                raise ValueError(f"Invalid request {r.id}")
        fixed = self.construct(requests, "fixed")
        nearest = self.construct(requests, "nearest")
        insertion = self.construct(requests)
        seed = min([fixed, nearest, insertion], key=lambda p: p.objective())
        improved = self.improve(seed)
        best = min([fixed, nearest, insertion, improved], key=lambda p: p.objective())
        optimized = replace(best, method="optimized")
        return {"fixed": fixed, "nearest": nearest, "optimized": optimized}
