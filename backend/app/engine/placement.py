"""Bounded, reproducible placement search. Recheck every returned move."""

import math
import time

from pydantic import BaseModel, ConfigDict, Field
from shapely.affinity import rotate, translate
from shapely.geometry import Point, box

from backend.app.engine.applier import STATION_RADIUS, door_sweep, stations, turn
from backend.app.engine.geometry import physical_shape
from backend.app.models.verification import ProposalAction


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    room: str | None = None
    locked: list[str] = Field(default_factory=list, max_length=500)
    max_move: float = Field(default=10, gt=0, le=1000)
    access: float = Field(default=0.35, ge=0, le=5)
    excluded: list[tuple[float, float, float, float]] = Field(
        default_factory=list, max_length=25
    )


def placements(layout, target, preferences, deadline):
    obstacles = [
        (e, physical_shape(e))
        for e in layout.elements
        if e.type not in {"room", "corridor"}
    ]
    zones = [box(*bounds) for bounds in preferences.excluded]
    zones.extend(Point(xy).buffer(STATION_RADIUS) for xy in stations(layout))
    zones += [
        area
        for e, _ in obstacles
        if e.type == "door" and (area := door_sweep(e)) is not None
    ]
    options = []
    for e, g in obstacles:
        if (
            e.id not in target.affected_elements
            or not e.properties.movable
            or e.type not in {"furniture", "equipment"}
            or e.id in preferences.locked
        ):
            continue
        for room in layout.elements:
            if room.type != "room" or (
                preferences.room and room.id != preferences.room
            ):
                continue
            space = physical_shape(room)
            a, b, c, d = space.bounds
            for angle in (0, 90, 180, 270):
                shape = rotate(g, angle, origin="centroid")
                face = turn(e.properties.front_face, angle)
                x, y, X, Y = shape.bounds
                pad = preferences.access
                x -= pad * (face == "W")
                X += pad * (face == "E")
                y -= pad * (face == "S")
                Y += pad * (face == "N")

                def axis(lo, hi):
                    return (
                        sorted(
                            {
                                lo,
                                hi,
                                (lo + hi) / 2,
                                (lo * 3 + hi) / 4,
                                (lo + hi * 3) / 4,
                                min(hi, max(lo, 0)),
                            }
                        )
                        if hi >= lo
                        else []
                    )

                for dx in axis(a + 0.1 - x, c - 0.1 - X):
                    for dy in axis(b + 0.1 - y, d - 0.1 - Y):
                        if time.monotonic() > deadline or len(options) >= 600:
                            return rank(options)
                        distance = math.hypot(dx, dy)
                        if not 0.0001 <= distance <= preferences.max_move:
                            continue
                        moved = translate(shape, xoff=dx, yoff=dy)
                        envelope = box(x + dx, y + dy, X + dx, Y + dy)
                        if not space.covers(envelope) or any(
                            z.intersects(envelope) for z in zones
                        ):
                            continue
                        gaps = [
                            (o.type, envelope.distance(s))
                            for o, s in obstacles
                            if o.id != e.id
                        ]
                        if any(
                            gap <= (0.45 if kind in {"door", "exit"} else 0.001)
                            for kind, gap in gaps
                        ):
                            continue
                        margin = min(
                            (
                                moved.distance(s)
                                for o, s in obstacles
                                if o.type in {"exit_route", "corridor"}
                            ),
                            default=0,
                        )
                        access = min(
                            (
                                gap
                                for kind, gap in gaps
                                if kind in {"door", "equipment", "exit"}
                            ),
                            default=0,
                        )
                        metrics = (distance, -margin, -access)
                        reason = f"{room.id} · {distance:.2f} m · {angle}° · front {face} · route gap {margin:.2f} m · access gap {access:.2f} m"
                        options.append(
                            (
                                metrics,
                                not space.covers(g),
                                ProposalAction(
                                    action="move_element",
                                    element_id=e.id,
                                    dx=dx,
                                    dy=dy,
                                    angle_deg=angle or None,
                                    reason=reason,
                                ),
                            )
                        )
    return rank(options)


def rank(options):
    """Interleave objective extremes so each gets a chance before the verification cap."""
    result = []
    names = ["Least movement", "Route clearance", "Access clearance"]
    queues = [
        sorted(
            options,
            key=lambda x, i=i: (
                (x[1] if i == 0 else False),
                x[0][i],
                x[0],
                x[2].angle_deg or 0,
            ),
        )
        for i in range(3)
    ]
    seen = set()
    while len(result) < len(options):
        for i, queue in enumerate(queues):
            while queue:
                _, _, action = queue.pop(0)
                if id(action) in seen:
                    continue
                seen.add(id(action))
                action.reason = names[i] + " · " + action.reason
                result.append((i, action))
                break
    return result
