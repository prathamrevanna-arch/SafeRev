"""Bounded supplementary design studies. Coverage is sampled, not certification."""

import math
from itertools import combinations, pairwise

import networkx as nx
import numpy as np
import shapely as sh
from shapely.affinity import rotate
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


def analyze(layout, s, propose=False, start=None, *, nav=None):
    if len(layout.elements) > 500:
        raise ValueError("Use at most 500 elements per study.")
    nav = nav or Navigation(layout)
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
        shortage = max(0, (minimum or 0) - len(ext))
        if propose and (coverage["outside"] or shortage):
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
            for _ in range(min(max(12, shortage), 50 - len(ext))):
                if not missed and not shortage:
                    break

                def score(n, remaining=missed, paths=paths):
                    covered = (remaining or target_set).intersection(paths[n])
                    travel = [paths[n][k] for k in covered]
                    return len(covered), -max(travel, default=0), -math.fsum(travel)

                best = max(paths, key=score, default=None)
                if best is None:
                    break
                lengths = paths.pop(best)
                reached = missed.intersection(lengths)
                if not reached and not shortage:
                    break
                served = reached or target_set.intersection(lengths)
                shortage = max(0, shortage - 1)
                result["hints"].append(
                    {
                        "kind": "extinguishers",
                        "point": best[1],
                        "space": best[0][0],
                        "gain": len(reached),
                        "areas": sorted({k[0][0] for k in served}),
                        "longest": max(lengths[k] for k in served),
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
    active = {k: g for k, g in nav.spaces.items() if k not in s.exclude}
    for k in s.exclude:
        if k in nav.spaces:
            used.update(
                i
                for i, p in enumerate(points)
                if nav.spaces[k].difference(walls).contains(p)
            )
    # A room label is not a physical partition. Keep the original IDs for
    # reporting and proposals, but test coverage over each continuous ceiling.
    ceiling = unary_union(list(active.values())).difference(walls)
    for room in sh.get_parts(ceiling):
        if not room.area:
            continue
        parts = {
            k: g.intersection(room) for k, g in active.items() if g.intersects(room)
        }
        parts = {k: g for k, g in parts.items() if g.area}
        name = " / ".join(names[k] for k in parts)
        local = [i for i, p in enumerate(points) if room.contains(p)]
        used.update(local)
        for i, j in combinations(local, 2):
            if points[i].distance(points[j]) < s.minimum and room.covers(
                LineString([points[i], points[j]])
            ):
                conflicts.append(
                    f"{name} sprinklers {i + 1} and {j + 1} are too close. Allow {s.minimum:g} m between them."
                )
        heads = [points[i] for i in local]
        for i in local:
            if room.boundary.distance(points[i]) < s.offset:
                conflicts.append(
                    f"Move sprinkler {i + 1} at least {s.offset:g} m from the wall in {name}."
                )
        short = len(heads) * s.area < room.area - 1e-8
        if short:
            conflicts.append(
                f"{name} needs at least {math.ceil(room.area / s.area)} sprinklers for {room.area:g} m² at {s.area:g} m² each."
            )
        # Measure a rectangular ceiling in its own axes, even on a rotated CAD plan.
        frame = room.minimum_rotated_rectangle
        rectangle = math.isclose(frame.area, room.area, rel_tol=1e-10)
        angle = 0.0
        if rectangle and not room.equals(room.envelope):
            a, b = frame.exterior.coords[:2]
            angle = math.atan2(b[1] - a[1], b[0] - a[0])
        center = room.centroid
        grid = (
            rotate(room, -angle, origin=center, use_radians=True).envelope
            if angle
            else room
        )
        grid_heads = (
            [rotate(p, -angle, origin=center, use_radians=True) for p in heads]
            if angle
            else heads
        )
        axes = np.array(
            [[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]]
        )
        if rectangle and heads:
            conflicts.extend(grid_conflicts(grid, grid_heads, s, name))
        elif any(
            room.covers(LineString([p, q]))
            and (p.x == q.x or p.y == q.y)
            and p.distance(q) > s.span
            and all(
                max(abs(r.x - (p.x + q.x) / 2), abs(r.y - (p.y + q.y) / 2)) > s.span / 2
                for r in heads
            )
            for p, q in combinations(heads, 2)
        ):
            conflicts.append(f"{name} has separate groups beyond {s.span:g} m.")
        grid_samples = []
        assigned = set()
        for key, part in parts.items():
            pts = samples(part, step)
            if len(cells) + len(pts) > 16000:
                raise ValueError("Too many ceiling samples.")
            xy = np.asarray(pts)
            covered = np.full(len(pts), np.inf)
            for p in heads:
                rays = sh.linestrings([[p.coords[0], q] for q in pts])
                delta = xy - p.coords[0]
                reach = np.max(np.abs(delta @ axes if angle else delta), axis=1)
                covered = np.minimum(
                    covered, np.where(sh.covers(room, rays), reach, np.inf)
                )
            edge = sh.distance(sh.points(pts), room.boundary) < step * 0.5 + 1e-8
            limits = np.minimum(
                s.radius,
                np.where(
                    edge & (not rectangle), min(s.wall_limit, s.span / 2), s.span / 2
                ),
            )
            missed = covered > limits + 1e-8
            if np.any(edge & missed):
                conflicts.append(
                    f"Part of the {name} perimeter is outside sprinkler coverage."
                )
            cells.extend(
                [*q, None if gap else min(s.radius, float(v))]
                for q, v, gap in zip(pts, covered, missed, strict=True)
            )
            own = [i for i in local if i not in assigned and part.covers(points[i])]
            assigned.update(own)
            rooms.append(
                {
                    "id": key,
                    "heads": len(own),
                    "outside": int(missed.sum()),
                    "total": len(pts),
                }
            )
            if hints is not None and rectangle:
                grid_samples.append((xy, limits, missed))
            elif hints is not None and (missed.any() or short):
                remaining = 100 - len(points) - sum(h["kind"] == "heads" for h in hints)
                additions = plan_heads(
                    part,
                    s,
                    pts,
                    limits,
                    missed,
                    [points[i] for i in own],
                    remaining,
                    False,
                )
                hints.extend(
                    {"kind": "heads", "point": pt, "space": key, "gain": gain}
                    for pt, gain in additions
                )
        if grid_samples and (short or any(m.any() for _, _, m in grid_samples)):
            # Plan once across open seams and attribute each suggestion to one space.
            xy, limits, missed = (
                np.concatenate(col) for col in zip(*grid_samples, strict=True)
            )
            origin = np.asarray(center.coords[0])
            grid_pts = (xy - origin) @ axes + origin
            remaining = 100 - len(points) - sum(h["kind"] == "heads" for h in hints)
            for pt, gain in plan_heads(
                grid, s, grid_pts, limits, missed, grid_heads, remaining
            ):
                world = tuple(map(float, (np.asarray(pt) - origin) @ axes.T + origin))
                key = next(k for k, part in parts.items() if part.covers(Point(world)))
                hints.append(
                    {"kind": "heads", "point": world, "space": key, "gain": gain}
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


def grid_conflicts(room, heads, s, name):
    """Use adjacent spacing or twice the end-wall distance on each grid axis."""
    bounds = room.bounds
    for p in heads:
        spans = []
        for axis in (0, 1):
            pos = p.coords[0][axis]
            row = [
                q.coords[0][axis] - pos
                for q in heads
                if abs(q.coords[0][1 - axis] - p.coords[0][1 - axis]) < 1e-7
            ]
            sides = []
            for sign, wall in ((-1, bounds[axis]), (1, bounds[axis + 2])):
                gap = min((sign * d for d in row if sign * d > 0), default=None)
                if gap is None:
                    gap = 2 * abs(pos - wall)
                    if gap > 2 * min(s.wall_limit, s.span / 2) + 1e-8:
                        return [f"{name} exceeds the perpendicular perimeter limit."]
                elif gap > s.span + 1e-8:
                    return [f"{name} has separate groups beyond {s.span:g} m."]
                sides.append(gap)
            spans.append(max(sides))
        if math.prod(spans) > s.area + 1e-8:
            return [f"{name} exceeds {s.area:g} m² per sprinkler (S x L)."]
    return []


def plan_heads(room, s, pts, limits, missed, existing, remaining, rectangle=True):
    """Prefer a balanced layout for an empty rectangular ceiling. For
    irregular spaces or infill, score visible, unserved samples instead."""
    if remaining <= 0:
        return []
    a, b, c, d = room.bounds
    w, h = c - a, d - b

    def coverage(pt, mask):
        indices = np.flatnonzero(mask)
        rays = sh.linestrings([[pt, pts[i]] for i in indices])
        ok = sh.covers(room, rays) & (
            np.max(np.abs(np.asarray(pts)[indices] - pt), axis=1) <= limits[indices]
        )
        return indices[ok]

    if room.equals(sh.box(a, b, c, d)):
        capacity = remaining + len(existing)
        choices = []
        for nx_ in range(1, capacity + 1):
            for ny in range(1, capacity // nx_ + 1):
                dx, dy = w / nx_, h / ny
                far = max(dx, dy) / 2 if rectangle else math.hypot(dx / 2, dy / 2)
                if (
                    min(dx, dy) / 2 < s.offset
                    or dx * dy > s.area + 1e-8
                    or far > min(s.radius, s.wall_limit, s.span / 2) + 1e-8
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
                            [
                                np.maximum(abs(xy[:, 0] - x), abs(xy[:, 1] - y))
                                for x, y in pts_grid
                            ]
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
