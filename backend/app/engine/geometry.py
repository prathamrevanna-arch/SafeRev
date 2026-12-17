from __future__ import annotations

from shapely import make_valid
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from backend.app.models.layout import GeometryConfig, GeometrySpec, LayoutDocument


class GeometryValidationError(ValueError):
    """A layout contains a shape that cannot safely be used for analysis."""


def physical_shape(element):
    shape = to_shapely(element.geometry)
    if element.type == "wall" and shape.geom_type == "LineString":
        return shape.buffer((element.properties.thickness_m or 0.15)/2, cap_style="flat", join_style="mitre")
    return shape


def to_shapely(spec: GeometrySpec) -> BaseGeometry:
    """Translate the shared point/linestring/polygon shape into Shapely."""
    coords = spec.coordinates
    try:
        if spec.kind == "point":
            return Point(coords)
        if spec.kind == "linestring":
            return LineString(coords)
        if spec.kind == "polygon":
            return Polygon(coords[0], coords[1:])
    except (TypeError, ValueError, IndexError) as exc:
        raise GeometryValidationError(
            f"Could not construct {spec.kind} geometry: {exc}"
        ) from exc
    raise GeometryValidationError(f"Unsupported geometry kind: {spec.kind}")


def from_shapely(geometry: BaseGeometry) -> GeometrySpec:
    """Translate supported Shapely output back to the shared JSON shape."""
    if geometry.is_empty:
        raise GeometryValidationError("Cannot convert an empty geometry")
    if geometry.geom_type == "Point":
        return GeometrySpec(kind="point", coordinates=[geometry.x, geometry.y])
    if geometry.geom_type == "LineString":
        return GeometrySpec(
            kind="linestring",
            coordinates=[list(point[:2]) for point in geometry.coords],
        )
    if geometry.geom_type == "Polygon":
        rings = [[list(point[:2]) for point in geometry.exterior.coords]]
        rings.extend(
            [[list(point[:2]) for point in ring.coords] for ring in geometry.interiors]
        )
        return GeometrySpec(kind="polygon", coordinates=rings)
    raise GeometryValidationError(
        f"Cannot represent {geometry.geom_type} as one agreed geometry"
    )


def validate_geometry(
    layout: LayoutDocument,
    geometry_config: GeometryConfig | None = None,
) -> tuple[LayoutDocument, list[str]]:
    """Validate a copy of the layout; reject empty, multi-piece, or high-drift repairs."""
    normalized = layout.model_copy(deep=True)
    warnings = list(normalized.warnings)
    min_x, min_y, max_x, max_y = normalized.bounds
    area_tol = (
        geometry_config.repair_area_tolerance_ratio
        if geometry_config is not None
        else 0.01
    )

    for element in normalized.elements:
        geometry = to_shapely(element.geometry)
        if geometry.is_empty:
            raise GeometryValidationError(f"Element {element.id} has empty geometry")
        if geometry.is_valid and (
            (geometry.geom_type == "LineString" and geometry.length == 0)
            or (geometry.geom_type == "Polygon" and geometry.area == 0)
        ):
            raise GeometryValidationError(
                f"Element {element.id} has unusable zero-length or zero-area geometry"
            )

        if not geometry.is_valid:
            original_area = float(geometry.area) if geometry.geom_type == "Polygon" else None
            repaired = make_valid(geometry, method="structure", keep_collapsed=False)
            # The shared schema represents one point, line, or polygon per element.
            # Keep every floor-plan component safe: never silently drop a smaller part.
            if (
                repaired.is_empty
                or repaired.geom_type != geometry.geom_type
                or not repaired.is_valid
            ):
                raise GeometryValidationError(
                    f"Element {element.id} cannot be repaired as one valid {geometry.geom_type}; review the source geometry"
                )
            if geometry.geom_type == "Polygon":
                if original_area is None or original_area <= 0:
                    raise GeometryValidationError(
                        f"Element {element.id} has zero or undefined original polygon area and cannot be repaired"
                    )
                rel_change = abs(float(repaired.area) - original_area) / original_area
                if rel_change > area_tol:
                    raise GeometryValidationError(
                        f"Element {element.id} polygon repair changed area by {rel_change:.1%}, exceeding the {area_tol:.0%} tolerance"
                    )
            try:
                element.geometry = from_shapely(repaired)
            except GeometryValidationError as exc:
                raise GeometryValidationError(f"Element {element.id}: {exc}") from exc
            warnings.append(
                f"Element {element.id} was repaired in a working copy; the uploaded layout is unchanged."
            )
            geometry = repaired

        # Repairs can change a shape's dimensions, so check usability again after
        # repair before returning a layout that downstream rules will trust.
        if (geometry.geom_type == "LineString" and geometry.length == 0) or (
            geometry.geom_type == "Polygon" and geometry.area == 0
        ):
            raise GeometryValidationError(
                f"Element {element.id} repair produced unusable geometry"
            )

        gx0, gy0, gx1, gy1 = geometry.bounds
        if (
            gx0 < min_x - 1e-3
            or gy0 < min_y - 1e-3
            or gx1 > max_x + 1e-3
            or gy1 > max_y + 1e-3
        ):
            raise GeometryValidationError(
                f"Element {element.id} extends outside the declared layout bounds"
            )

    normalized.warnings = warnings
    return normalized, warnings


def geometry_copy(spec: GeometrySpec) -> BaseGeometry:
    """Return a fresh Shapely geometry so callers cannot mutate input data."""
    return to_shapely(spec)

