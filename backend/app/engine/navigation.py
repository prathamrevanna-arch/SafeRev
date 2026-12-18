"""Clearance components and their declared portals, shared by R03 and walking studies."""

from itertools import combinations

import networkx as nx
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points, unary_union

from backend.app.engine.geometry import physical_shape


class NavigationCache:
    """One immutable plan per repair step. Never share graphs across requests."""

    def __init__(self):
        self.elements = None
        self.graphs = {}

    def get(self, layout, snap=0.2):
        # Validation copies the plan and may repair its polygons.
        if self.elements != layout.elements:
            self.elements = layout.elements
            self.graphs.clear()
        if snap not in self.graphs:
            self.graphs[snap] = Navigation(layout, snap)
        return self.graphs[snap]


class Navigation:
    def __init__(self, layout, snap=0.2, width=0.9):
        self.graph = nx.Graph()
        self.regions = {}
        self.links = []
        self.unknown = set()
        self.exits = set()
        self.by_space = {}
        self.width = width
        self.radius = r = width / 2 - 1e-7
        self.spaces = {
            e.id: physical_shape(e)
            for e in layout.elements
            if e.type in {"room", "corridor"}
        }
        corridors = [e.id for e in layout.elements if e.type == "corridor"]
        exits = {e.id: physical_shape(e) for e in layout.elements if e.type == "exit"}
        barriers = [
            physical_shape(e)
            for e in layout.elements
            if e.type in {"wall", "furniture", "equipment"}
        ]
        blocked = unary_union(barriers).buffer(r, quad_segs=16)
        self.blocked = blocked
        self.barriers = unary_union(barriers)
        interior = blocked.buffer(-1e-6)
        for space, polygon in self.spaces.items():
            core = polygon.buffer(-r).difference(blocked)
            self.by_space[space] = []
            for part in getattr(core, "geoms", [core]):
                if part.geom_type != "Polygon" or part.area < 1e-12:
                    continue
                node = (space, len(self.by_space[space]))
                self.by_space[space].append(node)
                self.regions[node] = part
                self.graph.add_node(node)

        def connect(left, right, point):
            sides = []
            for key in (left, right):
                if key in exits:
                    if exits[key].distance(point) > snap:
                        return
                    self.exits.add(key)
                    sides.append([(key, point)])
                    continue
                if key not in self.spaces or self.spaces[key].distance(point) > snap:
                    return
                anchors = []
                for node in self.by_space[key]:
                    region = self.regions[node]
                    if region.distance(point) > r + snap + 1e-6:
                        continue
                    q = nearest_points(region, point)[0]
                    if q.distance(point) > 1e-8:
                        segment = LineString([q, point])
                        if segment.intersects(interior) or not self.spaces[key].buffer(
                            snap
                        ).covers(segment):
                            continue
                    elif blocked.contains(point):
                        continue
                    anchors.append((node, q))
                sides.append(anchors)
            for u, p in sides[0]:
                for v, q in sides[1]:
                    self.graph.add_edge(u, v)
                    self.links.append((u, p, point, q, v))

        doors = [e for e in layout.elements if e.type == "door"]
        mapped = set()
        for door in doors:
            g = physical_shape(door)
            refs = door.properties.connects
            if not refs:
                self.unknown.update(
                    k for k, p in self.spaces.items() if p.distance(g) <= snap
                )
                continue
            mapped.add(frozenset(refs))
            size = door.properties.width_m or g.length
            if not size:
                self.unknown.update(refs)
                continue
            if size + 1e-6 < width or (g.length and g.length + 1e-6 < width):
                continue
            connect(*refs, g.centroid)
            # An exit on the mapped opening can be reached from its room side.
            for exit_id, exit_shape in exits.items():
                if exit_shape.distance(g.centroid) < 1e-6 and any(
                    k in corridors for k in refs
                ):
                    for k in refs:
                        if k not in corridors and k in self.spaces:
                            connect(k, exit_id, g.centroid)
        for left, right in combinations(corridors, 2):
            if frozenset((left, right)) in mapped:
                continue
            seam = (
                self.spaces[left]
                .boundary.intersection(self.spaces[right].boundary)
                .difference(blocked)
            )
            for line in getattr(seam, "geoms", [seam]):
                if line.length >= width:
                    connect(left, right, line.interpolate(0.5, normalized=True))
        declared = {k for pair in mapped for k in pair}
        for key, g in exits.items():
            if key in declared:
                continue
            for c in corridors:
                connect(c, key, g.centroid)
        self.reached = set()
        for node in self.exits:
            if node in self.graph:
                self.reached.update(nx.node_connected_component(self.graph, node))

    def status(self, space):
        nodes = self.by_space[space]
        if nodes and all(n in self.reached for n in nodes):
            return "PASS"
        if space in self.unknown or any(
            any(
                isinstance(k, tuple) and k[0] in self.unknown
                for k in nx.node_connected_component(self.graph, n)
            )
            for n in nodes
            if n not in self.reached
        ):
            return "INDETERMINATE"
        return "FAIL"

    def station(self, xy):
        pt = Point(xy)
        if self.barriers.contains(pt):
            raise ValueError("An extinguisher point is inside a wall or obstruction.")
        valid = []
        for key, region in self.regions.items():
            if not self.spaces[key[0]].covers(pt) or pt.distance(region) > 0.8:
                continue
            dest = nearest_points(region, pt)[0]
            segment = LineString([pt, dest])
            if pt.distance(dest) > 1e-8 and (
                not self.spaces[key[0]].covers(segment)
                or segment.crosses(self.barriers)
            ):
                continue
            valid.append((pt.distance(dest), key, dest))
        if not valid:
            raise ValueError(
                "Choose a clear spot inside a room or corridor for the extinguisher."
            )
        return min(valid, key=lambda row: row[0])

    def station_access(self, xy):
        _, key, _ = self.station(xy)
        return {
            node if isinstance(node, str) else node[0]
            for node in nx.node_connected_component(self.graph, key)
        }
