"""Failure snapshots at completed-visit boundaries, with no teleporting vehicles."""
from dataclasses import dataclass, replace

from .models import VehicleState
from .routing import Router


@dataclass
class Recovery:
    plan: object
    completed_task_ids: list[str]
    stranded_load_kg: float
    stranded_load_l: float
    states: dict
    cutoff: float


def recover(dataset, plan, failed_vehicle, minute):
    if failed_vehicle not in plan.routes:
        raise ValueError("Select an available vehicle from the plan")
    if not min(r.start.minute for r in plan.routes.values()) <= minute <= max(
            r.vehicle.shift_end for r in plan.routes.values()):
        raise ValueError("Failure time must be within the modeled shift")
    # Snap backward to a visit completion for the failed truck. This explicit
    # boundary model avoids inventing an intermediate location on a road edge.
    failed_route = plan.routes[failed_vehicle]
    cutoff = max([failed_route.start.minute] + [v.departure for v in failed_route.visits if v.departure <= minute])
    states, completed = {}, []
    remaining = {r.id: [r.kg, r.litres] for r in plan.requests}
    last_states = {}
    for vid, route in plan.routes.items():
        state = route.start
        # A working vehicle finishes an in-progress leg/service before rerouting.
        for visit in route.visits:
            if state.minute >= cutoff:
                break
            state = VehicleState(visit.node, visit.departure, visit.load_kg, visit.load_l)
            if visit.task:
                task = visit.task
                completed.append(task.id)
                remaining[task.request.id][0] -= task.kg
                remaining[task.request.id][1] -= task.litres
        last_states[vid] = state
        if vid != failed_vehicle:
            states[vid] = replace(state, minute=max(state.minute, cutoff))
    requests = []
    completed_requests = {t.request.id for route in plan.routes.values() for t in route.tasks if t.id in completed}
    for req in plan.requests:
        kg, litres = remaining[req.id]
        if kg > 1e-7 or litres > 1e-7 or req.id not in completed_requests:
            requests.append(replace(req, id=req.id + "-recovery", kg=max(0, kg), litres=max(0, litres)))
    vehicles = [r.vehicle for vid, r in plan.routes.items() if vid != failed_vehicle]
    router = Router(dataset.network, vehicles, dataset.facilities, states)
    recovered = router.compare(requests)["optimized"]
    stranded = last_states[failed_vehicle]
    return Recovery(recovered, completed, stranded.kg, stranded.litres, states, cutoff)
