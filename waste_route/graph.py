"""Directed shortest paths, cached by vehicle class and origin.

NetworkX is used when installed. The heap implementation makes the experiment
and correctness suite usable offline without optional dashboard packages.
"""
import heapq
import math

try:
    import networkx as nx
except ImportError:
    nx = None


class RoadNetwork:
    def __init__(self, nodes: dict, edges: list[dict], backend: str = "auto"):
        self.nodes = nodes
        self.edges = edges
        self.backend = "networkx" if nx is not None and backend != "python" else "python"
        if backend == "networkx" and nx is None:
            raise ImportError("Install networkx to use that backend")
        self._cache = {}
        self._graphs = {}
        self._adj = {}
        seen = set()
        for edge in edges:
            a, b = edge["source"], edge["target"]
            if a not in nodes or b not in nodes:
                raise ValueError(f"Unknown road endpoint: {a} -> {b}")
            if (a, b) in seen:
                raise ValueError(f"Duplicate directed road: {a} -> {b}")
            seen.add((a, b))
            if not edge["allowed"] or set(edge["allowed"]) - {"small", "large"}:
                raise ValueError("Road access classes must be small or large")
            for field in ("length_m", "travel_min"):
                if not math.isfinite(edge[field]) or edge[field] <= 0:
                    raise ValueError(f"Road {field} must be finite and positive")
            self._adj.setdefault(a, []).append(edge)

    def shortest(self, source: str, target: str, access: str = "small"):
        if source not in self.nodes or target not in self.nodes:
            raise ValueError("Unknown road node")
        key = (source, access)
        if key not in self._cache:
            if self.backend == "networkx":
                if access not in self._graphs:
                    graph = nx.DiGraph()
                    graph.add_nodes_from(self.nodes)
                    for e in self.edges:
                        if access in e["allowed"]:
                            graph.add_edge(e["source"], e["target"], **e)
                    self._graphs[access] = graph
                distances, paths = nx.single_source_dijkstra(
                    self._graphs[access], source, weight="length_m")
                lookup = {(e["source"], e["target"]): e for e in self.edges}
                self._cache[key] = {
                    n: (distances[n], sum(lookup[a, b]["travel_min"]
                        for a, b in zip(path, path[1:])), tuple(path))
                    for n, path in paths.items()}
            else:
                best = {source: (0.0, 0.0, (source,))}
                queue = [(0.0, source)]
                while queue:
                    distance, node = heapq.heappop(queue)
                    if distance != best[node][0]:
                        continue
                    for edge in self._adj.get(node, []):
                        if access not in edge["allowed"]:
                            continue
                        dest = edge["target"]
                        candidate = distance + edge["length_m"]
                        if candidate < best.get(dest, (math.inf,))[0]:
                            best[dest] = (candidate,
                                          best[node][1] + edge["travel_min"],
                                          best[node][2] + (dest,))
                            heapq.heappush(queue, (candidate, dest))
                self._cache[key] = best
        return self._cache[key].get(target, (math.inf, math.inf, ()))
