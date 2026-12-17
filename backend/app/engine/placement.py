"""Bounded, reproducible placement search. Recheck every returned move."""

import math
import time

from pydantic import BaseModel, ConfigDict, Field
from shapely.affinity import translate
from shapely.geometry import box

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
    options = []
    for e, g in obstacles:
        if (
            e.id not in target.affected_elements
            or not e.properties.movable
            or e.type not in {"furniture", "equipment"}
            or e.id in preferences.locked
        ):
            continue
        x, y, X, Y = g.bounds
        for room in layout.elements:
            if room.type != "room" or (
                preferences.room and room.id != preferences.room
            ):
                continue
            if time.monotonic() > deadline or len(options) > 500:
                break
            space = physical_shape(room)
            a, b, c, d = space.bounds

            # Positions inset from each wall, at centre, and nearest to source.
            def axis(lo, hi, start):
                return sorted(
                    {
                        lo,
                        hi,
                        (lo + hi) / 2,
                        (lo * 3 + hi) / 4,
                        (lo + hi * 3) / 4,
                        min(hi, max(lo, start)),
                    }
                )

            for u in axis(a + 0.1, c - (X - x) - 0.1, x):
                for w in axis(b + 0.1 + preferences.access, d - (Y - y) - 0.1, y):
                    if time.monotonic() > deadline:
                        return sorted(options, key=lambda item: item[0])
                    dx, dy = round(u - x, 5), round(w - y, 5)
                    distance = math.hypot(dx, dy)
                    if not 0 < distance <= preferences.max_move:
                        continue
                    moved = translate(g, xoff=dx, yoff=dy)
                    envelope = box(x + dx, y + dy - preferences.access, X + dx, Y + dy)
                    if not space.covers(envelope) or any(
                        z.intersects(envelope) for z in zones
                    ):
                        continue
                    if any(
                        o.id != e.id
                        and envelope.distance(shape)
                        <= (0.45 if o.type in {"door", "exit"} else 0.001)
                        for o, shape in obstacles
                    ):
                        continue
                    margin = min(
                        (
                            moved.distance(s)
                            for o, s in obstacles
                            if o.type == "exit_route"
                        ),
                        default=0,
                    )
                    penalty = 0 if space.covers(g) else 2
                    score = distance + penalty - min(margin, 1) * 0.3
                    reason = f"{room.id} · move {distance:.2f} m ({dx:+.2f}, {dy:+.2f}) · south access {preferences.access:g} m · route gap {margin:.2f} m"
                    options.append(
                        (
                            score,
                            ProposalAction(
                                action="move_element",
                                element_id=e.id,
                                dx=dx,
                                dy=dy,
                                reason=reason,
                            ),
                        )
                    )
    return sorted(options, key=lambda item: item[0])
