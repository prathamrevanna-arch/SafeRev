"""Bounded supplementary design studies. Coverage is sampled, not certification."""

import math
from itertools import combinations, pairwise

import networkx as nx
import numpy as np
import shapely as sh
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from backend.app.engine.applier import door_sweep
from backend.app.engine.geometry import physical_shape
from backend.app.engine.navigation import Navigation


def samples(region, step):
    if region.is_empty:
        return []
    a, b, c, d = region.bounds
    if (1 + (c - a) / step) * (1 + (d - b) / step) > 50000:
        raise ValueError("Split this study into smaller zones.")
    xs, ys = np.meshgrid(
        np.arange(math.ceil(a / step), math.floor(c / step) + 1),
        np.arange(math.ceil(b / step), math.floor(d / step) + 1),
    )
    inside = sh.intersects_xy(region, xs * step, ys * step)
    return [
        (float(x * step), float(y * step))
        for x, y in zip(xs[inside], ys[inside], strict=True)
    ] or [region.representative_point().coords[0]]


def walking(nav, step):
    graph = nx.Graph()
    groups = {}
    for key, region in nav.regions.items():
        pts = samples(region, step)
        if len(graph) + len(pts) > 12000:
            raise ValueError("More than 12,000 samples. Use a smaller study area.")
        nodes = {pt: (key, pt) for pt in pts}
        groups[key] = list(nodes.values())
        graph.add_nodes_from(nodes.values())
        pairs = [
            (pt, (pt[0] + dx, pt[1] + dy))
            for pt in pts
            for dx, dy in [(step, 0), (0, step), (step, step), (step, -step)]
            if (pt[0] + dx, pt[1] + dy) in nodes
        ]
        if pairs:
            good = sh.covers(region, sh.linestrings(pairs))
            graph.add_weighted_edges_from(
                (nodes[p], nodes[q], math.dist(p, q))
                for (p, q), ok in zip(pairs, good, strict=True)
                if ok
            )

    def anchor(k, pt):
        pos = pt.coords[0]
        node = (k, pos)
        graph.add_node(node)
        if k in groups:
            for n in sorted(groups[k], key=lambda n: math.dist(pos, n[1]))[:8]:
                if n != node and nav.regions[k].buffer(1e-8).covers(
                    LineString([pos, n[1]])
                ):
                    graph.add_edge(node, n, weight=math.dist(pos, n[1]))
        return node

    exits = []
    for u, p, door, q, v in nav.links:
        l, r = anchor(u, p), anchor(v, q)
        mid = (("portal", len(graph)), door.coords[0])
        graph.add_edge(l, mid, weight=p.distance(door))
        graph.add_edge(mid, r, weight=q.distance(door))
        if u in nav.exits:
            exits.append(l)
        if v in nav.exits:
            exits.append(r)
    return graph, groups, exits, anchor


def distances(graph, starts, targets, limit, origin=None):
    lengths = nx.multi_source_dijkstra_path_length(graph, starts) if starts else {}
    unreachable = [p for p in targets if p not in lengths]
    far = max((p for p in targets if p in lengths), key=lengths.get, default=None)
    # The graph is undirected. Search from all destinations and present the
    # shortest walk in the direction a person would actually take.
    chosen = far if origin is None else origin
    route = []
    destination = None
    if chosen in lengths:
        _, path = nx.multi_source_dijkstra(graph, starts, target=chosen)
        route = [n[1] for n in reversed(path)]
        key = path[0][0]
        destination = key if isinstance(key, str) else f"EXT {key[1] + 1}"
    return {
        "origin": chosen[1] if chosen else None,
        "space": chosen[0][0] if chosen else None,
        "destination": destination,
        "distance": lengths.get(chosen),
        "cells": [[*p[1], lengths.get(p)] for p in targets],
        "limit": limit,
        "route": route,
        "maximum": lengths[far] if far else None,
        "missing": len(unreachable),
        "outside": sum(lengths.get(p, math.inf) > limit for p in targets),
    }


def dead_ends(layout, nav):
    # Use only declared corridor axes. Join intersections, split at mapped exits.
    axes = {
        e.id: LineString(e.properties.spine)
        for e in layout.elements
        if e.type == "corridor" and e.properties.spine
    }
    if not axes or len(axes) != sum(e.type == "corridor" for e in layout.elements):
        return None
    if any(
        not nav.spaces[key].covers(line) or line.intersects(nav.blocked)
        for key, line in axes.items()
    ):
        return None
    merged = unary_union(list(axes.values()))
    graph = nx.Graph()
    ends = set()
    for line in getattr(merged, "geoms", [merged]):
        positions = {line.project(Point(p)) for p in line.coords}
        for u, _, pt, _, v in nav.links:
            if (v in nav.exits or u in nav.exits) and pt.distance(line) < 0.25:
                d = line.project(pt)
                positions.add(d)
                ends.add(line.interpolate(d).coords[0])
        pts = [line.interpolate(d).coords[0] for d in sorted(positions)]
        graph.add_edges_from(pairwise(pts))
    if not ends:
        return None
    if any(
        not ends.intersection(component) for component in nx.connected_components(graph)
    ):
        return None
    runs = []
    for node in graph:
        if graph.degree(node) != 1 or node in ends:
            continue
        path = [node]
        while True:
            nxt = next((x for x in graph[path[-1]] if x not in path), None)
            if nxt is None:
                break
            path.append(nxt)
            if graph.degree(nxt) != 2 or nxt in ends:
                break
        if len(path) > 1:
            runs.append(path)
    return max(runs, key=lambda p: LineString(p).length, default=[])


def analyze(layout, s, propose=False, start=None):
    if len(layout.elements) > 500:
        raise ValueError("Use at most 500 elements per study.")
    nav = Navigation(layout)
    step = 0.5 if sum(g.area for g in nav.spaces.values()) > 300 else 0.25
    graph, groups, exits, anchor = walking(nav, step)
    targets = [n for group in groups.values() for n in group]
    if not targets:
        raise ValueError("No sampleable walking area at 0.90 m clearance.")
    chosen = None
    if start is not None:
        point = Point(start)
        region = next((k for k, g in nav.regions.items() if g.covers(point)), None)
        if region is not None:
            # Snap to a visible grid sample in the same clearance component.
            nearest = min(groups[region], key=lambda n: math.dist(n[1], start))
            segment = LineString([start, nearest[1]])
            if math.dist(nearest[1], start) <= step and (
                nearest[1] == start or nav.regions[region].covers(segment)
            ):
                chosen = nearest
    result = {
        "invalid_start": start is not None and chosen is None,
        "step": step,
        "travel": distances(graph, exits, targets, s.travel, chosen),
        "dead": dead_ends(layout, nav),
        "missing_spaces": [k for k, v in nav.by_space.items() if not v],
        "hints": [],
    }
    ext = s.extinguishers
    if ext is not None:
        limit, cap, rating = {
            "light": (20, 300, 2),
            "moderate": (20, 150, 3),
            "high": (15, 100, 4),
            "us-a": (22.9, None, None),
            "custom": (s.distance, None, None),
        }[s.preset]
        if len(set(ext)) != len(ext):
            raise ValueError("Use distinct extinguisher locations.")
        starts = []
        for xy in ext:
            gap, key, q = nav.station(xy)
            node = anchor(key, q)
            src = (("station", len(starts)), xy)
            graph.add_edge(src, node, weight=gap)
            starts.append(src)
        area = unary_union(list(nav.spaces.values())).area
        minimum = max(1 if area < 100 else 2, math.ceil(area / cap)) if cap else None
        coverage = distances(graph, starts, targets, limit, chosen)
        result["ext"] = {
            **coverage,
            "components": sum(
                1
                for component in nx.connected_components(graph)
                if not component.isdisjoint(target_set)
            )
            if (target_set := set(targets))
            else 0,
            "points": ext,
            "minimum": minimum,
            "rating": rating,
            "cap": cap,
        }
        if propose and coverage["outside"]:
            missed = {
                n
                for n, cell in zip(targets, coverage["cells"], strict=True)
                if cell[2] is None or cell[2] > limit
            }
            keep_clear = unary_union(
                [
                    area
                    for d in layout.elements
                    if d.type == "door"
                    for area in (physical_shape(d).buffer(1), door_sweep(d))
                    if area is not None
                ]
            )
            # Evaluate near-boundary access positions, with a bounded search per
            # component. Never walk through obstacles to reach a station.
            keep_clear = keep_clear.union(
                unary_union(
                    [
                        physical_shape(e).buffer(1)
                        for e in layout.elements
                        if e.type == "exit"
                    ]
                )
            )
            pool = []
            for region, group in groups.items():
                boundary = nav.spaces[region[0]].boundary
                pts = sh.points([n[1] for n in group])
                good = (sh.distance(pts, boundary) < 0.85) & ~sh.covers(keep_clear, pts)
                valid = [
                    n
                    for n, ok in zip(group, good, strict=True)
                    if ok and all(math.dist(n[1], p) > 0.5 for p in ext)
                ]
                pool.extend(
                    valid[:: max(1, math.ceil(len(valid) / max(4, 96 // len(groups))))]
                )
            paths = {
                n: nx.single_source_dijkstra_path_length(graph, n, cutoff=limit)
                for n in pool[:128]
            }
            result["ext"]["tested"] = len(paths)
            for _ in range(min(12, 50 - len(ext))):
                if not missed:
                    break

                def score(n, remaining=missed, paths=paths):
                    covered = remaining.intersection(paths[n])
                    travel = [paths[n][k] for k in covered]
                    return len(covered), -max(travel, default=0), -math.fsum(travel)

                best = max(paths, key=score, default=None)
                if best is None:
                    break
                lengths = paths.pop(best)
                reached = missed.intersection(lengths)
                if not reached:
                    break
                result["hints"].append(
                    {
                        "kind": "extinguishers",
                        "point": best[1],
                        "space": best[0][0],
                        "gain": len(reached),
                        "areas": sorted({k[0][0] for k in reached}),
                        "longest": max(lengths[k] for k in reached),
                    }
                )
                missed -= reached
                paths = {
                    n: d for n, d in paths.items() if math.dist(n[1], best[1]) > 0.5
                }
    if s.heads is not None:
        result["sprinkler"] = sprinklers(
            layout, nav, s, step, result["hints"] if propose else None
        )
        proposed = [h["point"] for h in result["hints"] if h["kind"] == "heads"]
        if proposed:
            preview = sprinklers(
                layout,
                nav,
                s.model_copy(update={"heads": [*s.heads, *proposed]}),
                step,
                None,
            )
            result["sprinkler"]["projected"] = {
                k: preview[k] for k in ("outside", "conflicts", "rooms")
            }
    if result["invalid_start"]:
        for k in ("travel", "ext"):
            if k in result:
                result[k].update(
                    route=[], origin=None, space=None, distance=None, destination=None
                )
    return result


def sprinklers(layout, nav, s, step, hints):
    walls = unary_union(
        [physical_shape(e) for e in layout.elements if e.type == "wall"]
    )
    if s.minimum > s.span or s.offset > s.wall_limit:
        raise ValueError("Check the minimum and maximum sprinkler distances.")
    points = [Point(x) for x in s.heads]
    cells = []
    conflicts = []
    used = set()
    rooms = []
    names = {e.id: getattr(e.properties, "name", None) or e.id for e in layout.elements}
    for key, g in nav.spaces.items():
        room = g.difference(walls)
        name = names[key]
        if key in s.exclude:
            used.update(i for i, p in enumerate(points) if room.contains(p))
            continue
        if room.is_empty:
            continue
        pts = samples(room, step)
        if len(cells) + len(pts) > 16000:
            raise ValueError("Too many ceiling samples.")
        local = [i for i, p in enumerate(points) if room.contains(p)]
        used.update(local)
        neighbors = nx.Graph()
        neighbors.add_nodes_from(local)
        for i, j in combinations(local, 2):
            if not room.covers(LineString([points[i], points[j]])):
                continue
            d = points[i].distance(points[j])
            if d <= s.span:
                neighbors.add_edge(i, j)
            if d < s.minimum:
                conflicts.append(
                    f"{name} sprinklers {i + 1} and {j + 1} are too close. Allow {s.minimum:g} m between them."
                )
        if local and not nx.is_connected(neighbors):
            conflicts.append(
                f"{name} has separate groups. Keep neighboring sprinklers within {s.span:g} m."
            )
        if len(local) * s.area < room.area:
            conflicts.append(
                f"{name} needs at least {math.ceil(room.area / s.area)} sprinklers for {room.area:g} m² at {s.area:g} m² each."
            )
        covered = np.full(len(pts), np.inf)
        for i in local:
            p = points[i]
            if room.boundary.distance(p) < s.offset:
                conflicts.append(
                    f"Move sprinkler {i + 1} at least {s.offset:g} m from the wall in {name}."
                )
            rays = sh.linestrings([[p.coords[0], q] for q in pts])
            visible = sh.covers(room, rays)
            covered = np.minimum(covered, np.where(visible, sh.length(rays), np.inf))
        edge = sh.distance(sh.points(pts), room.boundary) < step * 0.5 + 1e-8
        limits = np.where(edge, min(s.radius, s.wall_limit), s.radius)
        missed = covered > limits
        if np.any(edge & (covered > s.wall_limit)):
            conflicts.append(
                f"Part of the {name} perimeter is more than {s.wall_limit:g} m from a sprinkler."
            )
        covered = np.where(edge & missed & (covered <= s.radius), np.inf, covered)
        cells.extend(
            [*q, float(v) if math.isfinite(v) else None]
            for q, v in zip(pts, covered, strict=True)
        )
        rooms.append(
            {"id": key, "heads": len(local), "outside": int(missed.sum()), "total": len(pts)}
        )
        if hints is not None and (missed.any() or len(local) * s.area < room.area):
            remaining = 100 - len(points) - sum(h["kind"] == "heads" for h in hints)
            additions = plan_heads(
                room, s, pts, limits, missed, [points[i] for i in local], remaining
            )
            hints.extend(
                {"kind": "heads", "point": pt, "space": key, "gain": gain}
                for pt, gain in additions
            )
    if len(used) != len(points):
        conflicts.append(
            "A sprinkler is outside the ceiling or inside a wall. Undo the placement or remove it in settings."
        )
    return {
        "rooms": rooms,
        "points": s.heads,
        "cells": cells,
        "limit": s.radius,
        "conflicts": conflicts,
        "outside": sum(c[2] is None or c[2] > s.radius for c in cells),
    }


def plan_heads(room, s, pts, limits, missed, existing, remaining):
    """Prefer a balanced layout for an empty rectangular ceiling. For
    irregular spaces or infill, score visible, unserved samples instead."""
    if remaining <= 0:
        return []
    a, b, c, d = room.bounds
    w, h = c - a, d - b

    def coverage(pt, mask):
        indices = np.flatnonzero(mask)
        rays = sh.linestrings([[pt, pts[i]] for i in indices])
        ok = sh.covers(room, rays) & (sh.length(rays) <= limits[indices])
        return indices[ok]

    if room.equals(sh.box(a, b, c, d)):
        capacity = remaining + len(existing)
        choices = []
        for nx_ in range(1, capacity + 1):
            for ny in range(1, capacity // nx_ + 1):
                dx, dy = w / nx_, h / ny
                far = math.hypot(dx / 2, dy / 2)
                if (
                    min(dx, dy) / 2 < s.offset
                    or dx * dy > s.area
                    or far > min(s.radius, s.wall_limit)
                ):
                    continue
                if nx_ > 1 and not s.minimum <= dx <= s.span:
                    continue
                if ny > 1 and not s.minimum <= dy <= s.span:
                    continue
                choices.append((nx_ * ny, far, abs(dx - dy), nx_, ny))
        for _, _, _, cols, rows in sorted(choices):
            pts_grid = [
                (a + (i + 0.5) * w / cols, b + (j + 0.5) * h / rows)
                for i in range(cols)
                for j in range(rows)
            ]
            # Fill unoccupied slots around fixed heads. Verify actual distances
            # after snapping, including perimeter samples, before accepting.
            if existing:
                fixed = [p.coords[0] for p in existing]
                pts_grid = [
                    q
                    for q in pts_grid
                    if all(math.dist(q, p) >= max(s.minimum, 0.01) for p in fixed)
                ]
                if (
                    not pts_grid
                    or len(pts_grid) > remaining
                    or (len(pts_grid) + len(existing)) * s.area < room.area
                ):
                    continue
                all_pts = fixed + pts_grid
                neighbors = nx.Graph()
                neighbors.add_nodes_from(all_pts)
                neighbors.add_edges_from(
                    (x, y)
                    for x, y in combinations(all_pts, 2)
                    if math.dist(x, y) <= s.span
                )
                if not nx.is_connected(neighbors):
                    continue
                if missed.any():
                    xy = np.asarray(pts)[missed]
                    if np.any(
                        np.minimum.reduce(
                            [np.hypot(xy[:, 0] - x, xy[:, 1] - y) for x, y in pts_grid]
                        )
                        > limits[missed]
                    ):
                        continue
            # Attribute shared samples to the closest proposed head.
            nearest = np.argmin(
                [
                    np.hypot(np.array(pts)[:, 0] - x, np.array(pts)[:, 1] - y)
                    for x, y in pts_grid
                ],
                axis=0,
            )
            return sorted(
                [
                    (p, int(((nearest == i) & missed).sum()))
                    for i, p in enumerate(pts_grid)
                ],
                key=lambda x: -x[1],
            )
    if not missed.any():
        return []
    # Sample the whole ceiling, including covered points near uncovered edges.
    # Restrict the exact line-of-sight work on large plans.
    coords = np.asarray(pts)
    ok = (sh.distance(sh.points(coords), room.boundary) >= s.offset) & sh.contains_xy(
        room, coords[:, 0], coords[:, 1]
    )
    for p in existing:
        ok &= np.hypot(coords[:, 0] - p.x, coords[:, 1] - p.y) >= s.minimum
    valid = coords[ok]
    budget = max(24, min(180, 150000 // len(pts)))
    stride = max(1, math.ceil(len(valid) / budget))
    pool = {tuple(map(float, p)): coverage(p, missed) for p in valid[::stride]}
    left = missed.copy()
    added = []
    for _ in range(min(remaining, 20)):
        if not left.any() or not pool:
            break

        def score(p, mask=left, candidates=pool):
            idx = candidates[p]
            return int(mask[idx].sum()), room.boundary.distance(Point(p))

        best = max(pool, key=score)
        gain = score(best)[0]
        if not gain:
            break
        added.append((best, gain))
        left[pool[best]] = False
        pool = {p: idx for p, idx in pool.items() if math.dist(p, best) >= s.minimum}
    return added
