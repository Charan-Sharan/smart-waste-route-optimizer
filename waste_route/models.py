from dataclasses import dataclass, field


@dataclass(frozen=True)
class Household:
    id: str
    node: str
    window_start: float
    window_end: float
    wet_bin_l: float
    dry_bin_l: float
    wet_days: tuple[int, ...]
    dry_days: tuple[int, ...]
    service_min: float = 2.0


@dataclass(frozen=True)
class Vehicle:
    id: str
    stream: str
    capacity_kg: float
    capacity_l: float
    depot: str
    shift_start: float = 390.0
    shift_end: float = 750.0
    access_class: str = "small"
    available: bool = True


@dataclass(frozen=True)
class Facility:
    id: str
    node: str
    stream: str
    open_min: float
    close_min: float
    unload_min: float


@dataclass(frozen=True)
class Request:
    id: str
    household: str
    node: str
    stream: str
    kg: float
    litres: float
    window_start: float
    window_end: float
    service_min: float
    priority: int  # 0 overdue, 1 scheduled, 2 fill-triggered
    overdue_days: int = 0
    estimated: bool = False


@dataclass(frozen=True)
class Task:
    id: str
    request: Request
    kg: float
    litres: float


@dataclass(frozen=True)
class VehicleState:
    node: str
    minute: float
    kg: float = 0.0
    litres: float = 0.0


@dataclass
class Visit:
    kind: str
    node: str
    arrival: float
    start: float
    departure: float
    load_kg: float
    load_l: float
    distance_m: float
    path: tuple[str, ...]
    task: Task | None = None
    facility: str = ""


@dataclass
class Route:
    vehicle: Vehicle
    tasks: list[Task]
    visits: list[Visit]
    start: VehicleState

    @property
    def distance_m(self) -> float:
        return sum(v.distance_m for v in self.visits)

    @property
    def finish(self) -> float:
        return self.visits[-1].departure if self.visits else self.start.minute


@dataclass
class Plan:
    method: str
    requests: list[Request]
    routes: dict[str, Route]
    unserved: dict[str, str] = field(default_factory=dict)

    @property
    def distance_m(self) -> float:
        return sum(r.distance_m for r in self.routes.values())

    def completed_ids(self) -> set[str]:
        quantities: dict[str, list[float]] = {}
        for route in self.routes.values():
            for task in route.tasks:
                total = quantities.setdefault(task.request.id, [0.0, 0.0])
                total[0] += task.kg
                total[1] += task.litres
        return {r.id for r in self.requests if r.id in quantities
                and quantities[r.id][0] >= r.kg - 1e-7
                and quantities[r.id][1] >= r.litres - 1e-7}

    def objective(self) -> tuple:
        done = self.completed_ids()
        return (*(-sum(r.priority == p and r.id in done for r in self.requests)
                  for p in range(3)), self.distance_m)
