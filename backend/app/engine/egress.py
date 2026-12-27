"""Read-only egress scenarios using the same sampled walking graph as the review."""

import math
from itertools import combinations
from typing import Literal

import networkx as nx
import numpy as np
import shapely as sh
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from backend.app.engine.applier import door_sweep, stations
from backend.app.engine.geometry import physical_shape
from backend.app.engine.navigation import Navigation
from backend.app.engine.study import walking
from backend.app.models.layout import LayoutDocument


class EgressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    plan: LayoutDocument
    mode: Literal["block", "doors", "signs"]
    center: tuple[float, float] | None = None
    radius: float = Field(1, ge=0.25, le=10)
    closed: str | None = None
    reach: float = Field(8, ge=1, le=50)
    threshold: int | None = Field(None, ge=1, le=100000)


def lengths(graph, exits):
    return nx.multi_source_dijkstra_path_length(graph, exits) if exits else {}


def impact(req, nav, graph, targets, exits, step):
    before = lengths(graph, exits)
    ids = sorted({x[0] for x in exits})
    if not ids:
        raise ValueError(
            "No connected exit. Check marked exits and door connections first."
        )
    if len(ids) > 24:
        raise ValueError("Test a smaller section with at most 24 connected exits.")
    if req.closed and req.closed not in ids:
        raise ValueError("This exit is not connected on this plan.")
    if req.closed and req.center:
        raise ValueError("Choose a floor location or one exit to close.")
    accessible = [n for n in targets if n in before]
    sweep = []
    for key in ids:
        disabled = [x for x in exits if x[0] == key]
        active = [x for x in exits if x[0] != key]
        seen = set()
        test = nx.restricted_view(graph, disabled, [])
        for x in active:
            if x not in seen:
                seen.update(nx.node_connected_component(test, x))
        sweep.append({"id": key, "lost": sum(n not in seen for n in accessible)})
    sweep.sort(key=lambda x: -x["lost"])
    closed = req.closed or (None if req.center else sweep[0]["id"])
    if req.center:
        point = Point(req.center)
        if not any(space.covers(point) for space in nav.spaces.values()):
            raise ValueError("Click inside the floor plan to move the blocked area.")
        # Reject edges too, so diagonal steps and portal links cannot jump a disk.
        r = req.radius + nav.width / 2
        edges = list(graph.edges)
        if edges:
            lines = sh.linestrings([[a[1], b[1]] for a, b in edges])
            graph.remove_edges_from(
                edge
                for edge, hit in zip(edges, sh.dwithin(lines, point, r), strict=True)
                if hit
            )
        graph.remove_nodes_from([n for n in graph if math.dist(n[1], req.center) <= r])
    else:
        graph.remove_nodes_from([x for x in exits if x[0] == closed])
    exits = [n for n in exits if n in graph]
    after = lengths(graph, exits)
    counts = {}
    cells = []
    for n in targets:
        key = n[0][0]
        status = (
            "prior"
            if n not in before
            else "zone"
            if n not in graph
            else "lost"
            if n not in after
            else "open"
        )
        row = counts.setdefault(
            key, dict.fromkeys(("prior", "zone", "lost", "open"), 0)
        )
        row[status] += 1
        cells.append([*n[1], status])
    # Compare the same surviving start before and after, prioritizing the largest detour.
    start = max(
        (n for n in accessible if n in after),
        key=lambda n: (after[n] - before[n], after[n]),
        default=None,
    )
    path = (
        nx.multi_source_dijkstra(graph, exits, target=start)[1][::-1] if start else []
    )
    return {
        "mode": "block",
        "step": step,
        "cells": cells,
        "rooms": counts,
        "sweep": sweep,
        "closed": closed,
        "center": req.center,
        "radius": req.radius,
        "route": [n[1] for n in path],
        "to": path[-1][0] if path else None,
        "start": start[0][0] if start else None,
        "before": before.get(start),
        "after": after.get(start),
    }


def pinch(corridor, obstacles, sweep):
    spine = corridor.properties.spine
    if not spine:
        return None
    line = LineString(spine)
    if not line.length:
        return None
    base = physical_shape(corridor).difference(obstacles)
    open_area = base.difference(sweep)
    width = (
        math.hypot(*(np.subtract(base.bounds[2:], base.bounds[:2])))
        if not base.is_empty
        else 0
    )
    best = None

    # Compare the widest continuous interval on each normal to the corridor spine.
    def clear(area, normal):
        cut = area.intersection(normal)
        return max((g.length for g in getattr(cut, "geoms", [cut])), default=0)

    if not width:
        return None
    for d in np.linspace(0, line.length, min(401, math.ceil(line.length / 0.1) + 1)):
        a, b = (
            line.interpolate(max(0, d - 0.01)),
            line.interpolate(min(line.length, d + 0.01)),
        )
        p = line.interpolate(d)
        ang = math.atan2(b.y - a.y, b.x - a.x)
        dx, dy = width * math.sin(ang), width * math.cos(ang)
        normal = LineString([(p.x - dx, p.y + dy), (p.x + dx, p.y - dy)])
        if not sweep.intersects(normal):
            continue
        was, now = clear(base, normal), clear(open_area, normal)
        if was - now > 0.01 and (best is None or now < best["remaining"]):
            best = {
                "id": corridor.id,
                "original": was,
                "remaining": now,
                "point": p.coords[0],
            }
    return best


def door_sector(e):
    p = e.properties
    a, b = e.geometry.coordinates
    if p.hinge == "end":
        a, b = b, a
    radius = p.width_m or math.dist(a, b)
    angle = math.atan2(b[1] - a[1], b[0] - a[0])
    sign = 1 if p.swing_side == "left" else -1
    arc = [
        (a[0] + radius * math.cos(t), a[1] + radius * math.sin(t))
        for t in np.linspace(angle, angle + sign * math.pi / 2, 33)
    ]
    return a, arc, sh.Polygon([a, *arc])


def audit_doors(req, nav):
    doors = [e for e in req.plan.elements if e.type == "door"]
    if len(doors) > 100:
        raise ValueError("Check up to 100 doors at a time.")
    blocks = {
        e.id: physical_shape(e)
        for e in req.plan.elements
        if e.type in {"furniture", "equipment", "exit", "wall"}
    }
    objects = {e.id: e for e in req.plan.elements}
    rows = {}
    sectors = {}
    for e in doors:
        p = e.properties
        row = rows[e.id] = {
            "id": e.id,
            "notes": [],
            "pinches": [],
            "hits": [],
            "arc": [],
        }
        if p.ifc_door_operation_issue:
            row["unknown"] = True
            row["notes"].append("Unsupported or conflicting IFC door operation.")
            continue
        sweep = door_sweep(e)
        if (
            sweep is None
            or len(e.geometry.coordinates) != 2
            or physical_shape(e).length < 0.01
        ):
            row["unknown"] = True
            continue
        a, arc, sector = door_sector(e)
        row.update(hinge=a, arc=arc)
        sectors[e.id] = sector
        for key, shape in blocks.items():
            if (
                objects[key].type == "exit"
                and physical_shape(e).distance(shape) < 0.001
            ):
                continue
            if objects[key].type == "wall":
                # Remove just the jamb along the closed leaf. A return wall
                # extending into the swept sector must still be reported.
                thickness = objects[key].properties.thickness_m or 0.15
                leaf = LineString([a, arc[0]])
                if shape.intersects(leaf):
                    shape = shape.difference(leaf.buffer(thickness))
            if sector.buffer(-0.001).intersects(shape) or (
                objects[key].type == "exit" and sector.covers(shape.centroid)
            ):
                row["hits"].append(key)
        for i, xy in enumerate(stations(req.plan), 1):
            if sweep.covers(Point(xy)):
                row["hits"].append(f"Extinguisher {i}")
        for ref in p.connects or ():
            space = objects.get(ref)
            if not space or space.type != "room":
                continue
            count = space.properties.occupancy_count
            inward = nav.spaces[ref].intersection(sector).area > sector.area * 0.5
            if inward:
                row["inward"] = ref
                if (
                    req.threshold is not None
                    and count is not None
                    and count >= req.threshold
                ):
                    row["notes"].append(
                        f"Opens into {ref} with {count} occupants, at or above your {req.threshold}-person threshold."
                    )
                elif req.threshold is not None and count is None:
                    row["missing_count"] = ref
        for c in req.plan.elements:
            if (
                c.type != "corridor"
                or sector.intersection(nav.spaces[c.id]).area < 0.0001
            ):
                continue
            if not c.properties.spine:
                row["missing_spine"] = c.id
                continue
            cut = pinch(c, nav.barriers, sector)
            if cut:
                row["pinches"].append(cut)
    for i, j in combinations(sectors, 2):
        if sectors[i].intersection(sectors[j]).area > 1e-5:
            rows[i]["hits"].append(j)
            rows[j]["hits"].append(i)
    return {"mode": "doors", "doors": list(rows.values())}


def sight(req, nav, graph, targets, exits, step):
    walk = lengths(graph, exits)
    if not exits:
        raise ValueError("Mark and connect an exit before checking sight lines.")
    if len(exits) > 64:
        raise ValueError("Use a section with fewer exit connections.")
    # Walking barriers remain in the route graph. Only full-height objects
    # obstruct sign rays, and space labels do not introduce partitions.
    envelope = unary_union(list(nav.spaces.values()))
    blockers = unary_union(
        [
            physical_shape(e)
            for e in req.plan.elements
            if e.type == "wall"
            or (
                e.type in {"equipment", "furniture"}
                and getattr(e.properties, "full_height", False) is True
            )
        ]
    )
    sh.prepare(blockers)
    sh.prepare(envelope)
    coords = np.array([n[1] for n in targets])
    component = {
        n: i for i, group in enumerate(nx.connected_components(graph)) for n in group
    }
    labels = np.array([component[n] for n in targets])
    reachable = np.array([n in walk for n in targets])

    def visible(node):
        xy = np.asarray(node[1])
        dist = np.linalg.norm(coords - xy, axis=1)
        mask = (dist <= req.reach) & (labels == component[node]) & reachable
        idx = np.flatnonzero(mask & (dist > 1e-7))
        if len(idx):
            # End just before the target so a marker on the outside edge is visible.
            ends = xy + (coords[idx] - xy) * 1e-6
            rays = sh.linestrings(np.stack([coords[idx], ends], axis=1))
            mask[idx] = ~sh.intersects(blockers, rays) & sh.covers(envelope, rays)
        return mask

    roots = [(x, visible(x), x[0]) for x in dict.fromkeys(exits)]
    direct = np.logical_or.reduce([m for _, m, _ in roots])
    served = direct.copy()
    linked = roots.copy()
    signs = []
    # Only add visible next hops that lead downhill to a reachable exit.
    # This is a bounded greedy search, not a minimum sign-count proof.
    stride = max(1, math.ceil(len(targets) / min(140, max(24, 160000 // len(targets)))))
    candidates = set(range(0, len(targets), stride))
    for group in nav.by_space:
        subset = [i for i, n in enumerate(targets) if n[0][0] == group and reachable[i]]
        if subset and len(candidates) < 220:
            candidates.add(min(subset, key=lambda i: walk[targets[i]]))
    cache = {}
    # At corners the coarse grid may miss the only visible relay. Search
    # backwards from remaining gaps for points that can see both sides.
    probes = 0
    selected = set()
    for _ in range(16):
        if not np.any(reachable & ~served):
            break
        if probes < 30:
            blind = np.flatnonzero(reachable & ~served)
            for gap in blind[:: max(1, math.ceil(len(blind) / 5))][:5]:
                probes += 1
                relays = np.flatnonzero(visible(targets[gap]) & served)
                if len(relays) and len(candidates) < 250:
                    nearest = min(relays, key=lambda i: walk[targets[i]])
                    middle = relays[len(relays) // 2]
                    candidates.update({int(nearest), int(middle)} - selected)
        best = None
        for i in sorted(candidates):
            n = targets[i]
            if not served[i]:
                continue
            options = [
                (math.dist(n[1], t[1]), t, key)
                for t, m, key in linked
                if m[i] and walk[t] < walk[n] - 1e-6
            ]
            if not options:
                continue
            if i not in cache:
                cache[i] = visible(n)
            gain = int(np.count_nonzero(cache[i] & ~served))
            if not gain:
                continue
            length, next_node, key = min(options, key=lambda item: item[0])
            score = (gain, -length)
            if best is None or score > best[0]:
                best = (score, i, next_node, key)
        if best is None:
            break
        (gain, _), i, next_node, key = best
        n = targets[i]
        signs.append(
            {
                "point": n[1],
                "to": next_node[1],
                "next": key,
                "space": n[0][0],
                "gain": gain,
            }
        )
        served |= cache[i]
        linked.append((n, cache[i], f"Sign {len(signs)}"))
        candidates.remove(i)
        selected.add(i)
    cells = [
        [
            *n[1],
            "prior"
            if not reachable[i]
            else "open"
            if direct[i]
            else "linked"
            if served[i]
            else "blind",
        ]
        for i, n in enumerate(targets)
    ]
    return {
        "mode": "signs",
        "cells": cells,
        "step": step,
        "signs": signs,
        "direct": int(direct.sum()),
        "reachable": int(reachable.sum()),
        "remaining": int((reachable & ~served).sum()),
    }


def run(req):
    if len(req.plan.elements) > 500:
        raise ValueError("Use a section with at most 500 elements.")
    nav = Navigation(req.plan)
    if req.mode == "doors":
        return audit_doors(req, nav)
    step = 0.5 if sum(g.area for g in nav.spaces.values()) > 300 else 0.25
    graph, groups, exits, _ = walking(nav, step)
    targets = [n for group in groups.values() for n in group]
    if not targets:
        raise ValueError("No clear floor samples. Check dimensions and obstructions.")
    analysis = impact if req.mode == "block" else sight
    result = analysis(req, nav, graph, targets, exits, step)
    result["unsampled"] = [k for k, nodes in nav.by_space.items() if not nodes]
    return result
