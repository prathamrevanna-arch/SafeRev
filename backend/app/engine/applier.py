from __future__ import annotations

import math
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from shapely.affinity import rotate, translate
from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from backend.app.engine.geometry import (
    GeometryValidationError,
    from_shapely,
    physical_shape,
    to_shapely,
    validate_geometry,
)
from backend.app.engine.navigation import NavigationCache
from backend.app.models.layout import LayoutDocument
from backend.app.models.verification import ApplyResult, ProposalAction

_MOVABLE_PLAN_TYPES = {"furniture", "equipment"}
_CONTAINER_TYPES = {"room", "corridor"}
_COLLISION_TYPES = {"wall", "door", "furniture", "equipment", "exit"}


def _has_extra_params(action: ProposalAction, allowed: set[str]) -> str | None:
    optional_fields = ("dx", "dy", "angle_deg")
    unexpected = [
        name
        for name in optional_fields
        if name not in allowed and getattr(action, name) is not None
    ]
    if unexpected:
        return f"Unexpected parameter(s) for {action.action}: {', '.join(unexpected)}"
    return None


def _require_finite(name: str, value: float | None) -> float:
    if value is None or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"Parameter '{name}' must be a finite number")
    return float(value)


def door_sweep(e):
    from shapely.geometry import Polygon

    p = e.properties
    if (
        e.geometry.kind != "linestring"
        or p.ifc_door_operation_issue
        or not p.hinge
        or not p.swing_side
    ):
        return None
    a, b = e.geometry.coordinates[0], e.geometry.coordinates[-1]
    if p.hinge == "end":
        a, b = b, a
    angle = math.atan2(b[1] - a[1], b[0] - a[0])
    radius = p.width_m or math.dist(a, b)
    sign = 1 if p.swing_side == "left" else -1
    angles = [angle + sign * math.pi * i / 64 for i in range(33)]
    return Polygon(
        [
            a,
            *[
                (a[0] + radius * math.cos(t), a[1] + radius * math.sin(t))
                for t in angles
            ],
        ]
    ).buffer(0.002)


# Reserve half the walking model's 0.90 m width at each access point.
STATION_RADIUS = 0.45


def stations(layout):
    return (layout.study.extinguishers or []) if layout.study else []


def _validate_movable_candidate(
    layout: LayoutDocument,
    target_id: str,
    target_type: str,
    movable: bool | None,
    candidate: BaseGeometry,
) -> str | None:
    """Check blueprint containment and physical-clearance rules for a move/turn."""
    if target_type not in _MOVABLE_PLAN_TYPES or movable is not True:
        return "Only an explicitly movable furniture or equipment item can be moved or rotated."

    containers = [
        element
        for element in layout.elements
        if element.type in _CONTAINER_TYPES
        and to_shapely(element.geometry).covers(candidate)
    ]
    if len(containers) != 1:
        return (
            f"Candidate geometry must lie fully within exactly one room or corridor; "
            f"it is contained by {len(containers)}."
        )

    for index, xy in enumerate(stations(layout), 1):
        if candidate.distance(Point(xy)) <= STATION_RADIUS:
            return f"Keep the access area around extinguisher {index} clear."

    collisions = sorted(
        element.id
        for element in layout.elements
        if element.id != target_id
        and element.type in _COLLISION_TYPES
        and (
            physical_shape(element).intersects(candidate)
            or (
                element.type == "door"
                and (arc := door_sweep(element)) is not None
                and arc.intersects(candidate)
            )
        )
    )
    if collisions:
        return "Candidate geometry overlaps another plan element: " + ", ".join(
            collisions
        )
    return None


def turn(face, angle):
    if angle % 90:
        return None
    return "SENW"[("SENW".index(face or "S") + int(angle / 90)) % 4]


def apply_proposal(
    layout: LayoutDocument,
    proposal: ProposalAction | dict[str, Any],
    *,
    source_nav: NavigationCache | None = None,
    candidate_nav: NavigationCache | None = None,
) -> ApplyResult:
    """Apply a whitelisted proposal action to a deep copy of a layout.

    Never mutates the input layout (Version A or Version B). Runs
    validate_geometry after any geometry modification.
    """
    try:
        action = (
            proposal
            if isinstance(proposal, ProposalAction)
            else ProposalAction.model_validate(proposal)
        )
    except ValidationError as exc:
        return ApplyResult(valid=False, error=f"Invalid proposal: {exc}")

    working_copy = layout.model_copy(deep=True)
    working_copy.version_label = "WORKING_COPY"
    working_copy.layout_version_id = f"{layout.layout_version_id}--wc-{uuid4().hex[:8]}"

    target_index = next(
        (i for i, el in enumerate(working_copy.elements) if el.id == action.element_id),
        None,
    )
    if target_index is None:
        return ApplyResult(
            valid=False,
            error=f"Element '{action.element_id}' not found in layout",
        )
    target = working_copy.elements[target_index]

    try:
        if action.action == "move_element":
            if err := _has_extra_params(action, {"dx", "dy", "angle_deg"}):
                return ApplyResult(valid=False, error=err)
            dx = _require_finite("dx", action.dx)
            dy = _require_finite("dy", action.dy)
            if math.hypot(dx, dy) < 1e-4:
                return ApplyResult(
                    valid=False,
                    error="move_element displacement (dx, dy) cannot be zero",
                )
            shape = to_shapely(target.geometry)
            if action.angle_deg:
                if action.angle_deg not in {90, 180, 270}:
                    return ApplyResult(
                        valid=False, error="Combined move requires a quarter turn."
                    )
                shape = rotate(shape, action.angle_deg, origin="centroid")
                target.properties.front_face = turn(
                    target.properties.front_face, action.angle_deg
                )
            moved = translate(shape, xoff=dx, yoff=dy)
            target.geometry = from_shapely(moved)

        elif action.action == "rotate_element":
            if err := _has_extra_params(action, {"angle_deg"}):
                return ApplyResult(valid=False, error=err)
            angle_deg = _require_finite("angle_deg", action.angle_deg)
            if abs(angle_deg) < 1e-4:
                return ApplyResult(
                    valid=False,
                    error="rotate_element angle_deg cannot be zero",
                )
            rotated = rotate(
                to_shapely(target.geometry),
                angle_deg,
                origin="centroid",
                use_radians=False,
            )
            target.geometry = from_shapely(rotated)
            target.properties.front_face = turn(target.properties.front_face, angle_deg)

        elif action.action == "remove_element":
            if err := _has_extra_params(action, set()):
                return ApplyResult(valid=False, error=err)
            if (
                target.type not in _MOVABLE_PLAN_TYPES
                or target.properties.movable is not True
            ):
                return ApplyResult(
                    valid=False,
                    error=f"Element '{target.id}' is not movable and cannot be removed",
                )
            working_copy.elements.pop(target_index)

        elif action.action == "flag_for_manual_redesign":
            if err := _has_extra_params(action, set()):
                return ApplyResult(valid=False, error=err)
            if action.reason:
                working_copy.warnings.append(
                    f"Element {target.id} flagged for manual redesign: {action.reason}"
                )
            return ApplyResult(
                valid=True,
                working_copy=working_copy,
                warnings=list(working_copy.warnings),
            )

        else:
            return ApplyResult(
                valid=False, error=f"Unsupported action: {action.action}"
            )

    except (ValueError, GeometryValidationError) as exc:
        return ApplyResult(valid=False, error=str(exc))

    try:
        validated, warnings = validate_geometry(working_copy)
    except GeometryValidationError as exc:
        return ApplyResult(valid=False, error=str(exc))

    if action.action in {"move_element", "rotate_element"}:
        validated_target = next(
            (el for el in validated.elements if el.id == action.element_id), None
        )
        if validated_target is None:
            return ApplyResult(
                valid=False, error="The edited element disappeared during validation."
            )
        candidate_error = _validate_movable_candidate(
            validated,
            validated_target.id,
            validated_target.type,
            validated_target.properties.movable,
            to_shapely(validated_target.geometry),
        )
        if candidate_error:
            return ApplyResult(valid=False, error=candidate_error)

        if stations(layout):
            before = (source_nav or NavigationCache()).get(layout)
            after = (candidate_nav or NavigationCache()).get(validated)
            for index, xy in enumerate(stations(layout), 1):
                try:
                    if before.station_access(xy) - after.station_access(xy):
                        return ApplyResult(
                            valid=False,
                            error=f"This change cuts off access to extinguisher {index}.",
                        )
                except ValueError as exc:
                    return ApplyResult(valid=False, error=str(exc))

    return ApplyResult(valid=True, working_copy=validated, warnings=warnings)
