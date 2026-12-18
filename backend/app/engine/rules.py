from __future__ import annotations

import math
import uuid
from collections.abc import Iterable
from typing import overload

from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union

from backend.app.engine.geometry import (
    GeometryValidationError,
    physical_shape,
    to_shapely,
    validate_geometry,
)
from backend.app.engine.navigation import NavigationCache
from backend.app.engine.profiles import SAFEREV_DEMO_ILLUSTRATIVE_V1
from backend.app.models.layout import (
    AssessmentOutcome,
    AssessmentResult,
    FindingEvidenceGeometry,
    GeometryConfig,
    GeometrySpec,
    LayoutDocument,
    LayoutElement,
    MeasurementUnit,
    ProfileVersion,
    RuleConfig,
    RuleEvaluation,
    RuleEvaluationStatus,
    RuleFinding,
    RuleSubjectResult,
)

ENABLED_DEMO_RULES: tuple[str, ...] = ("R01", "R02", "R03", "R04", "R07")
DEFERRED_DEMO_RULES: tuple[str, ...] = ("R05", "R06", "R08", "R09", "R10")
LEGACY_RULE_IDS = {"CORRIDOR_CLEARANCE", "EXIT_OBSTRUCTION", "EXIT_REACHABILITY"}

_EXPECTED_UNIT_SCALES: dict[str, float] = {
    "m": 1.0,
    "mm": 0.001,
    "cm": 0.01,
    "ft": 0.3048,
    "in": 0.0254,
}


def _finding(
    layout: LayoutDocument,
    key: str,
    rule: str,
    status: str,
    affected: list[str],
    measured: float | None,
    required: float | None,
    explanation: str,
    pinch: tuple[float, float] | None = None,
    severity: str | None = None,
    unit: MeasurementUnit = "m",
    evidence_geometry: list[FindingEvidenceGeometry] | None = None,
    evidence_metrics: dict[str, int | float | str | bool | None] | None = None,
) -> RuleFinding:
    return RuleFinding(
        finding_id=uuid.uuid4(),
        finding_key=key,
        rule_id=rule,
        status=status,
        severity=severity
        or {"PASS": "info", "FAIL": "high", "INDETERMINATE": "warning"}.get(
            status, "info"
        ),
        affected_elements=affected,
        measured_value=measured,
        required_value=required,
        unit=unit,
        pinch_point=pinch,
        evidence_geometry=evidence_geometry if evidence_geometry is not None else [],
        evidence_metrics=evidence_metrics if evidence_metrics is not None else {},
        explanation=explanation,
        layout_version_id=layout.layout_version_id,
    )


def _aggregate_status(
    statuses: list[RuleEvaluationStatus], empty_status: RuleEvaluationStatus = "PASS"
) -> RuleEvaluationStatus:
    if not statuses:
        return empty_status
    if any(s == "FAIL" for s in statuses):
        return "FAIL"
    if any(s == "INDETERMINATE" for s in statuses):
        return "INDETERMINATE"
    if any(s == "NOT_EVALUATED" for s in statuses):
        return "NOT_EVALUATED"
    if all(s == "NOT_APPLICABLE" for s in statuses):
        return "NOT_APPLICABLE"
    return "PASS"


def _barriers(layout):
    return _obstacles(layout) + [
        (e, physical_shape(e)) for e in layout.elements if e.type == "wall"
    ]


def _obstacles(layout: LayoutDocument) -> list[tuple[LayoutElement, BaseGeometry]]:
    return [
        (e, to_shapely(e.geometry))
        for e in layout.elements
        if e.type in {"furniture", "equipment"}
    ]


def _evaluate_r01(layout: LayoutDocument, config: RuleConfig) -> RuleEvaluation:
    min_ext = config.min_plan_extent_m
    max_ext = config.max_plan_extent_m
    if min_ext is None or max_ext is None:
        return RuleEvaluation(
            rule_id="R01",
            status="NOT_EVALUATED",
            not_evaluated_reason="MISSING_PROFILE_THRESHOLD: min_plan_extent_m and max_plan_extent_m are required",
            findings=[],
            subject_results=[],
        )

    if (
        layout.source_units == "UNKNOWN"
        and layout.unit_resolution_status != "CONFIRMED_IN_PREFLIGHT"
    ) or layout.unit_resolution_status == "UNRESOLVED":
        f = _finding(
            layout,
            "UNITS_VALIDATION:UNRESOLVED_SOURCE_UNITS",
            "R01",
            "INDETERMINATE",
            [],
            None,
            None,
            "Source units are unknown or unresolved; measurement-dependent rules cannot run reliably.",
            severity="warning",
            unit="count",
            evidence_metrics={
                "source_units": layout.source_units,
                "unit_resolution_status": layout.unit_resolution_status,
            },
        )
        return RuleEvaluation(
            rule_id="R01",
            status="INDETERMINATE",
            not_evaluated_reason=None,
            findings=[f],
            subject_results=[
                RuleSubjectResult(
                    subject_id="LAYOUT",
                    status="INDETERMINATE",
                    finding_keys=[f.finding_key],
                )
            ],
        )

    findings: list[RuleFinding] = []
    scale = layout.transform.scale_factor_to_m
    expected_scale = _EXPECTED_UNIT_SCALES.get(layout.source_units)
    scale_invalid = (
        not math.isfinite(scale)
        or scale <= 0
        or (expected_scale is not None and scale != expected_scale)
    )
    if scale_invalid:
        findings.append(
            _finding(
                layout,
                "UNITS_VALIDATION:INVALID_SCALE_FACTOR",
                "R01",
                "FAIL",
                [],
                1.0,
                0.0,
                f"Scale factor {scale} is invalid for declared source_units '{layout.source_units}'.",
                severity="critical",
                unit="count",
                evidence_metrics={
                    "source_units": layout.source_units,
                    "scale_factor_to_m": scale,
                    "expected_scale_factor_to_m": expected_scale,
                },
            )
        )

    min_x, min_y, max_x, max_y = layout.bounds
    plan_extent_m = max(max_x - min_x, max_y - min_y)
    if plan_extent_m < min_ext or plan_extent_m > max_ext:
        required = min_ext if plan_extent_m < min_ext else max_ext
        findings.append(
            _finding(
                layout,
                "UNITS_VALIDATION:PLAN_EXTENT_OUT_OF_RANGE",
                "R01",
                "FAIL",
                [],
                round(plan_extent_m, 4),
                required,
                f"Normalized plan extent {plan_extent_m:.3f} m is outside configured range [{min_ext:.3f}, {max_ext:.3f}] m.",
                severity="critical",
                unit="m",
                evidence_metrics={
                    "plan_extent_m": round(plan_extent_m, 4),
                    "min_plan_extent_m": min_ext,
                    "max_plan_extent_m": max_ext,
                },
            )
        )

    if not findings:
        findings.append(
            _finding(
                layout,
                "UNITS_VALIDATION:PLAN_EXTENT",
                "R01",
                "PASS",
                [],
                round(plan_extent_m, 4),
                max_ext,
                f"Source units '{layout.source_units}' ({layout.unit_resolution_status}) and plan extent {plan_extent_m:.3f} m are valid.",
                severity="info",
                unit="m",
                evidence_metrics={
                    "source_units": layout.source_units,
                    "unit_resolution_status": layout.unit_resolution_status,
                    "scale_factor_to_m": scale,
                    "plan_extent_m": round(plan_extent_m, 4),
                },
            )
        )

    agg = _aggregate_status([f.status for f in findings])
    return RuleEvaluation(
        rule_id="R01",
        status=agg,
        not_evaluated_reason=None,
        findings=findings,
        subject_results=[
            RuleSubjectResult(
                subject_id="LAYOUT",
                status=agg,
                finding_keys=[f.finding_key for f in findings],
            )
        ],
    )


def _evaluate_r02(
    checked_layout: LayoutDocument,
    geometry_config: GeometryConfig,
    repaired_ids: set[str],
) -> RuleEvaluation:
    if not checked_layout.elements:
        return RuleEvaluation(
            rule_id="R02",
            status="PASS",
            not_evaluated_reason=None,
            findings=[],
            subject_results=[
                RuleSubjectResult(subject_id="LAYOUT", status="PASS", finding_keys=[])
            ],
        )

    findings: list[RuleFinding] = []
    subjects: list[RuleSubjectResult] = []
    min_poly_area = geometry_config.min_polygon_area_m2

    for element in checked_layout.elements:
        geom = to_shapely(element.geometry)
        ev_geom = [
            FindingEvidenceGeometry(
                role="element_geometry",
                geometry=element.geometry,
                element_ids=[element.id],
            )
        ]
        repaired = element.id in repaired_ids
        if element.geometry.kind == "polygon" and geom.area < min_poly_area:
            key = f"GEOMETRY_VALIDATION:{element.id}:BELOW_MIN_POLYGON_AREA"
            f = _finding(
                checked_layout,
                key,
                "R02",
                "FAIL",
                [element.id],
                round(float(geom.area), 6),
                min_poly_area,
                f"Element {element.id} polygon area {geom.area:.4f} m² is below minimum {min_poly_area:.4f} m².",
                severity="high",
                unit="m2",
                evidence_geometry=ev_geom,
                evidence_metrics={"geometry_kind": "polygon", "repaired": repaired},
            )
            findings.append(f)
            subjects.append(
                RuleSubjectResult(
                    subject_id=element.id, status="FAIL", finding_keys=[key]
                )
            )
        else:
            issue_code = "REPAIRED_WITHIN_TOLERANCE" if repaired else "VALID"
            key = f"GEOMETRY_VALIDATION:{element.id}:{issue_code}"
            unit: MeasurementUnit = "m2" if element.geometry.kind == "polygon" else "m"
            measured = (
                round(float(geom.area), 4)
                if element.geometry.kind == "polygon"
                else (
                    round(float(geom.length), 4)
                    if element.geometry.kind == "linestring"
                    else 0.0
                )
            )
            required = min_poly_area if element.geometry.kind == "polygon" else 0.0
            f = _finding(
                checked_layout,
                key,
                "R02",
                "PASS",
                [element.id],
                measured,
                required,
                f"Element {element.id} ({element.geometry.kind}) geometry is valid"
                + (" after bounded repair." if repaired else "."),
                severity="info",
                unit=unit,
                evidence_geometry=ev_geom,
                evidence_metrics={
                    "geometry_kind": element.geometry.kind,
                    "repaired": repaired,
                },
            )
            findings.append(f)
            subjects.append(
                RuleSubjectResult(
                    subject_id=element.id, status="PASS", finding_keys=[key]
                )
            )

    agg = _aggregate_status([s.status for s in subjects])
    return RuleEvaluation(
        rule_id="R02",
        status=agg,
        not_evaluated_reason=None,
        findings=findings,
        subject_results=subjects,
    )


def _poly_parts(geom: BaseGeometry) -> list[Polygon]:
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom] if geom.area > 0 else []
    geoms = getattr(geom, "geoms", None)
    if geoms is None:
        return []
    parts: list[Polygon] = []
    for part in geoms:
        parts.extend(_poly_parts(part))
    return parts


def _corridor_spine(element: LayoutElement, geom: BaseGeometry) -> LineString:
    raw = element.properties.spine
    if raw:
        return LineString(raw)
    if not isinstance(geom, Polygon) or not geom.equals(geom.convex_hull):
        raise GeometryValidationError(
            "Corridor shape needs an explicit spine to measure clearance."
        )
    mrr = geom.minimum_rotated_rectangle
    if mrr.area <= 0 or abs(geom.area - mrr.area) > 0.01 * mrr.area:
        raise GeometryValidationError(
            "Corridor shape needs an explicit spine to measure clearance."
        )
    rect = list(mrr.exterior.coords)[:4]
    edges = [(Point(rect[i]).distance(Point(rect[(i + 1) % 4])), i) for i in range(4)]
    long_i = max(edges)[1]
    a, b = Point(rect[long_i]), Point(rect[(long_i + 1) % 4])
    dx, dy = b.x - a.x, b.y - a.y
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    center = geom.centroid
    minx, miny, maxx, maxy = geom.bounds
    span = math.hypot(maxx - minx, maxy - miny) + 1.0
    axis_line = LineString(
        [
            (center.x - ux * span, center.y - uy * span),
            (center.x + ux * span, center.y + uy * span),
        ]
    )
    parts = _line_parts(geom.intersection(axis_line))
    if not parts:
        raise GeometryValidationError(
            "Corridor shape needs an explicit spine to measure clearance."
        )
    return max(parts, key=lambda seg: seg.length)


def _validate_corridor_spine_coverage(
    geom: BaseGeometry,
    spine: LineString,
    geometry_config: GeometryConfig,
) -> None:
    """Verify exact geometric coverage of the corridor polygon by its spine without extra tolerances."""
    fp_eps = 1e-9
    if (
        not geom.buffer(fp_eps).covers(spine)
        or geom.intersection(spine).length <= fp_eps
    ):
        raise GeometryValidationError(
            "Explicit corridor spine leaves the corridor polygon or has zero interior length."
        )

    coords = list(spine.coords)
    if len(coords) < 2:
        raise GeometryValidationError(
            "Explicit corridor spine must contain at least two points."
        )

    if not spine.is_closed:
        start_dist = geom.boundary.distance(Point(coords[0]))
        end_dist = geom.boundary.distance(Point(coords[-1]))
        if start_dist > fp_eps or end_dist > fp_eps:
            raise GeometryValidationError(
                "Explicit corridor spine does not reach the corridor boundary across its full length."
            )

    minx, miny, maxx, maxy = geom.bounds
    span = math.hypot(maxx - minx, maxy - miny) + 1.0
    rings = [geom.exterior, *geom.interiors] if isinstance(geom, Polygon) else []
    verts = [Point(c[:2]) for r in rings for c in r.coords]
    covered: list[BaseGeometry] = []
    seg_end_transects: list[
        tuple[
            int,
            tuple[tuple[float, ...], tuple[float, ...]],
            tuple[tuple[float, ...], tuple[float, ...]],
        ]
    ] = []

    for idx in range(len(coords) - 1):
        a, b = Point(coords[idx]), Point(coords[idx + 1])
        seg_len = a.distance(b)
        if seg_len <= fp_eps:
            continue
        dx, dy = (b.x - a.x) / seg_len, (b.y - a.y) / seg_len
        nx, ny = -dy, dx

        ts: set[float] = {0.0, seg_len}
        t = geometry_config.corridor_max_sample_step_m
        while t < seg_len:
            ts.add(round(t, 6))
            t += geometry_config.corridor_max_sample_step_m
        for v in verts:
            proj = (v.x - a.x) * dx + (v.y - a.y) * dy
            if 0.0 <= proj <= seg_len:
                ts.add(proj)

        sorted_ts = sorted(ts)
        segs_t: list[tuple[float, tuple[tuple[float, ...], tuple[float, ...]]]] = []
        for t in sorted_ts:
            p = Point(a.x + dx * t, a.y + dy * t)
            tr = LineString(
                [(p.x - nx * span, p.y - ny * span), (p.x + nx * span, p.y + ny * span)]
            )
            parts = _line_parts(tr.intersection(geom))
            if not parts:
                continue
            nearest = min(parts, key=lambda s: s.distance(p))
            if nearest.distance(p) > fp_eps:
                continue

            c0, c1 = nearest.coords[0], nearest.coords[-1]
            s0 = (c0[0] - p.x) * nx + (c0[1] - p.y) * ny
            s1 = (c1[0] - p.x) * nx + (c1[1] - p.y) * ny
            low, high = (c0, c1) if s0 <= s1 else (c1, c0)

            for end_pt in (low, high):
                tip = Point(end_pt)
                if p.distance(tip) <= fp_eps * 2.0:
                    continue
                narrow_hits = 0
                for frac in (0.6, 0.8):
                    q = Point(p.x + (tip.x - p.x) * frac, p.y + (tip.y - p.y) * frac)
                    if not geom.covers(q):
                        break
                    ax = LineString(
                        [
                            (q.x - dx * span, q.y - dy * span),
                            (q.x + dx * span, q.y + dy * span),
                        ]
                    )
                    ax_parts = _line_parts(ax.intersection(geom))
                    if not ax_parts:
                        break
                    ax_near = min(ax_parts, key=lambda s: s.distance(q))
                    if (
                        ax_near.distance(q) <= fp_eps
                        and not ax_near.intersects(spine.buffer(fp_eps))
                        and spine.distance(q) > ax_near.length + fp_eps
                    ):
                        narrow_hits += 1
                if narrow_hits == 2:
                    raise GeometryValidationError(
                        "Explicit corridor spine does not cover an unspined corridor branch; supply a full multi-segment spine or split into non-overlapping corridor segments."
                    )

            segs_t.append((t, (low, high)))

        if segs_t:
            seg_end_transects.append((idx, segs_t[0][1], segs_t[-1][1]))

        # Intersect exact perpendicular slabs between consecutive sorted stations and keep
        # only components traversed by this segment sub-span (excluding unrelated arms).
        for k in range(len(sorted_ts) - 1):
            t0, t1 = sorted_ts[k], sorted_ts[k + 1]
            if t1 - t0 <= fp_eps:
                continue
            p0 = Point(a.x + dx * t0, a.y + dy * t0)
            p1 = Point(a.x + dx * t1, a.y + dy * t1)
            sub_slab = Polygon(
                [
                    (p0.x - nx * span, p0.y - ny * span),
                    (p0.x + nx * span, p0.y + ny * span),
                    (p1.x + nx * span, p1.y + ny * span),
                    (p1.x - nx * span, p1.y - ny * span),
                    (p0.x - nx * span, p0.y - ny * span),
                ]
            )
            sub_line = LineString([p0, p1])
            for piece in _poly_parts(geom.intersection(sub_slab)):
                if piece.intersection(sub_line).length > fp_eps:
                    covered.append(piece)

    for k in range(len(seg_end_transects) - 1):
        _, _, prev_end = seg_end_transects[k]
        idx_next, next_start, _ = seg_end_transects[k + 1]
        a = Point(coords[idx_next - 1])
        b = Point(coords[idx_next])
        c = Point(coords[idx_next + 1])
        v1x, v1y = b.x - a.x, b.y - a.y
        v2x, v2y = c.x - b.x, c.y - b.y
        cross = v1x * v2y - v1y * v2x
        if abs(cross) <= 1e-12:
            continue
        prev_out = prev_end[0] if cross > 0 else prev_end[1]
        next_out = next_start[0] if cross > 0 else next_start[1]
        outer_corner = Point(
            prev_out[0] + next_out[0] - b.x, prev_out[1] + next_out[1] - b.y
        )
        miter = Polygon([b, Point(prev_out), outer_corner, Point(next_out), b]).buffer(
            0
        )
        if miter.is_valid and miter.area > 0:
            covered.append(miter.intersection(geom))

    if not covered:
        raise GeometryValidationError(
            "Explicit corridor spine does not cover measurable corridor geometry."
        )
    residual = geom.difference(unary_union(covered))
    # Any uncovered polygon area beyond numerical floating-point noise rejects partial coverage.
    if residual.area > fp_eps:
        raise GeometryValidationError(
            "Explicit corridor spine covers only part of the corridor polygon; supply a full-length spine or split into non-overlapping corridor segments."
        )


def _sample_distances(
    spine: LineString,
    step_m: float,
    junction_exclusion_radius_m: float,
    precision_m: float,
    projected_geoms: Iterable[BaseGeometry] = (),
) -> list[float]:
    length = spine.length
    if (
        not math.isfinite(length)
        or length <= 2.0 * junction_exclusion_radius_m + precision_m
    ):
        return []

    start = junction_exclusion_radius_m
    end = length - junction_exclusion_radius_m
    distances: list[float] = []
    d = start
    while d < end - 1e-9:
        distances.append(round(d, 6))
        d += step_m
    distances.append(round(end, 6))

    # Project obstacle and corridor boundary vertices onto the spine so pinches
    # between regular sample stations are detected reliably, strictly outside
    # the junction exclusion zone.
    for geom in projected_geoms:
        if isinstance(geom, Polygon):
            rings = [geom.exterior, *geom.interiors]
            coords = [pt for ring in rings for pt in ring.coords]
        elif hasattr(geom, "coords"):
            coords = list(geom.coords)
        else:
            coords = []
        for pt in coords:
            proj = float(spine.project(Point(pt[:2])))
            if start <= proj <= end:
                distances.append(round(proj, 6))

    return sorted(set(distances))


def _line_parts(geom: BaseGeometry) -> list[LineString]:
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if geom.length > 0 else []
    geoms = getattr(geom, "geoms", None)
    if geoms is None:
        return []
    parts: list[LineString] = []
    for part in geoms:
        parts.extend(_line_parts(part))
    return parts


def _transect_width(
    spine: LineString,
    distance: float,
    corridor_geom: BaseGeometry,
    navigable: BaseGeometry,
    precision_m: float,
) -> float:
    """Measure widest contiguous navigable cross-section perpendicular to spine at distance."""
    p = spine.interpolate(distance)
    eps = min(1e-4, max(spine.length / 4.0, 1e-6))
    p0 = spine.interpolate(max(0.0, distance - eps))
    p1 = spine.interpolate(min(spine.length, distance + eps))
    dx, dy = p1.x - p0.x, p1.y - p0.y
    norm = math.hypot(dx, dy)
    if norm <= 1e-12:
        return 0.0

    nx, ny = -dy / norm, dx / norm
    minx, miny, maxx, maxy = corridor_geom.bounds
    span = math.hypot(maxx - minx, maxy - miny) + 1.0
    transect = LineString(
        [(p.x - nx * span, p.y - ny * span), (p.x + nx * span, p.y + ny * span)]
    )
    corr_segments = _line_parts(transect.intersection(corridor_geom))
    if not corr_segments:
        return 0.0
    nearest_seg = min(corr_segments, key=lambda seg: seg.distance(p))
    if nearest_seg.distance(p) > max(precision_m, 1e-6):
        return 0.0

    nav_parts = _line_parts(nearest_seg.intersection(navigable))
    if len(nav_parts) > 1:
        nav_parts = _line_parts(unary_union(nav_parts))
    return max((seg.length for seg in nav_parts), default=0.0)


def _evaluate_r04(
    layout: LayoutDocument,
    config: RuleConfig,
    geometry_config: GeometryConfig,
) -> RuleEvaluation:
    if config.min_corridor_clearance_m is None or config.critical_width_ratio is None:
        return RuleEvaluation(
            rule_id="R04",
            status="NOT_EVALUATED",
            not_evaluated_reason="MISSING_PROFILE_THRESHOLD: min_corridor_clearance_m and critical_width_ratio are required",
            findings=[],
            subject_results=[],
        )

    min_width = config.min_corridor_clearance_m
    critical_width = min_width * config.critical_width_ratio
    obstacles = _barriers(layout)
    corridors = [
        (e, to_shapely(e.geometry)) for e in layout.elements if e.type == "corridor"
    ]
    if not corridors:
        return RuleEvaluation(
            rule_id="R04",
            status="NOT_APPLICABLE",
            not_evaluated_reason="Layout contains no corridor elements.",
            findings=[],
            subject_results=[],
        )

    findings: list[RuleFinding] = []
    subjects: list[RuleSubjectResult] = []
    overlap_partners: dict[str, set[str]] = {}

    # Overlapping corridor polygons make their navigable width ambiguous; abutting is OK.
    for i, (a, ga) in enumerate(corridors):
        for b, gb in corridors[i + 1 :]:
            if ga.intersection(gb).area > 1e-9:
                overlap_partners.setdefault(a.id, set()).add(b.id)
                overlap_partners.setdefault(b.id, set()).add(a.id)

    for corridor, _ in corridors:
        if corridor.id not in overlap_partners:
            continue
        partners = sorted(overlap_partners[corridor.id])
        affected = [corridor.id, *partners]
        key = f"CORRIDOR_CLEARANCE:{corridor.id}"
        f = _finding(
            layout,
            key,
            "CORRIDOR_CLEARANCE",
            "INDETERMINATE",
            affected,
            None,
            min_width,
            "Corridor segments overlap; split them into non-overlapping abutting segments or define one corridor with a spine.",
            evidence_geometry=[
                FindingEvidenceGeometry(
                    role="overlapping_corridors",
                    geometry=corridor.geometry,
                    element_ids=affected,
                )
            ],
        )
        findings.append(f)
        subjects.append(
            RuleSubjectResult(
                subject_id=corridor.id, status="INDETERMINATE", finding_keys=[key]
            )
        )

    for corridor, geom in corridors:
        if corridor.id in overlap_partners:
            continue
        try:
            spine = _corridor_spine(corridor, geom)
            _validate_corridor_spine_coverage(geom, spine, geometry_config)
        except (GeometryValidationError, ValueError) as exc:
            reason = (
                str(exc)
                if isinstance(exc, GeometryValidationError) and str(exc)
                else "Corridor shape needs a complete spine covering the corridor to measure clearance."
            )
            f = _finding(
                layout,
                f"CORRIDOR_CLEARANCE:{corridor.id}",
                "CORRIDOR_CLEARANCE",
                "INDETERMINATE",
                [corridor.id],
                None,
                min_width,
                reason,
                evidence_geometry=[
                    FindingEvidenceGeometry(
                        role="corridor_geometry",
                        geometry=corridor.geometry,
                        element_ids=[corridor.id],
                    )
                ],
            )
            findings.append(f)
            subjects.append(
                RuleSubjectResult(
                    subject_id=corridor.id,
                    status="INDETERMINATE",
                    finding_keys=[f.finding_key],
                )
            )
            continue

        intersecting_obstacles = [(e, g) for e, g in obstacles if g.intersects(geom)]
        blockers = [g for _, g in intersecting_obstacles]
        navigable = geom.difference(unary_union(blockers)) if blockers else geom
        sample_dists = _sample_distances(
            spine,
            geometry_config.corridor_max_sample_step_m,
            geometry_config.junction_exclusion_radius_m,
            geometry_config.precision_m,
            projected_geoms=[geom, *blockers],
        )
        samples = [spine.interpolate(d) for d in sample_dists]
        values = [
            (
                _transect_width(spine, d, geom, navigable, geometry_config.precision_m),
                p,
            )
            for d, p in zip(sample_dists, samples, strict=True)
        ]
        if not values:
            f = _finding(
                layout,
                f"CORRIDOR_CLEARANCE:{corridor.id}",
                "CORRIDOR_CLEARANCE",
                "INDETERMINATE",
                [corridor.id],
                None,
                min_width,
                "Corridor spine has no measurable interior outside the configured junction exclusion radius.",
                evidence_geometry=[
                    FindingEvidenceGeometry(
                        role="corridor_geometry",
                        geometry=corridor.geometry,
                        element_ids=[corridor.id],
                    )
                ],
            )
            findings.append(f)
            subjects.append(
                RuleSubjectResult(
                    subject_id=corridor.id,
                    status="INDETERMINATE",
                    finding_keys=[f.finding_key],
                )
            )
            continue

        width, point = min(values, key=lambda item: (item[0], item[1].x, item[1].y))
        status = "PASS" if width >= min_width else "FAIL"
        # A different disconnected strip at every station is not one usable route.
        if status == "PASS" and blockers:
            parts = _poly_parts(navigable)
            if len(parts) > 1 and not any(
                all(
                    _transect_width(spine, d, geom, part, geometry_config.precision_m)
                    >= min_width
                    for d in sample_dists
                )
                for part in parts
            ):
                status = "INDETERMINATE"
        severity = (
            "info"
            if status == "PASS"
            else ("critical" if width < critical_width else "high")
        )
        affected = [corridor.id, *[e.id for e, _ in intersecting_obstacles]]
        pinch_geom = GeometrySpec(
            kind="point",
            coordinates=[round(float(point.x), 4), round(float(point.y), 4)],
        )
        f = _finding(
            layout,
            f"CORRIDOR_CLEARANCE:{corridor.id}",
            "CORRIDOR_CLEARANCE",
            status,
            affected,
            width,
            min_width,
            "No single connected region meets the sampled width throughout. Review the route."
            if status == "INDETERMINATE"
            else f"Minimum sampled navigable corridor width is {width:.3f} m; required {min_width:.3f} m.",
            pinch=(point.x, point.y),
            severity=severity,
            evidence_geometry=[
                FindingEvidenceGeometry(
                    role="pinch_point", geometry=pinch_geom, element_ids=affected
                )
            ],
            evidence_metrics={
                "min_width_m": round(width, 4),
                "required_width_m": min_width,
                "critical_width_m": round(critical_width, 4),
            },
        )
        findings.append(f)
        subjects.append(
            RuleSubjectResult(
                subject_id=corridor.id, status=status, finding_keys=[f.finding_key]
            )
        )

    return RuleEvaluation(
        rule_id="R04",
        status=_aggregate_status([s.status for s in subjects]),
        not_evaluated_reason=None,
        findings=findings,
        subject_results=subjects,
    )


def _evaluate_r07(layout: LayoutDocument, config: RuleConfig) -> RuleEvaluation:
    if config.exit_route_buffer_m is None:
        return RuleEvaluation(
            rule_id="R07",
            status="NOT_EVALUATED",
            not_evaluated_reason="MISSING_PROFILE_THRESHOLD: exit_route_buffer_m is required",
            findings=[],
            subject_results=[],
        )

    buffer_m = config.exit_route_buffer_m
    obstacles = sorted(_obstacles(layout), key=lambda pair: pair[0].id)
    if not obstacles:
        return RuleEvaluation(
            rule_id="R07",
            status="NOT_APPLICABLE",
            not_evaluated_reason="Layout contains no furniture or equipment obstacles.",
            findings=[],
            subject_results=[],
        )

    routes = sorted(
        [
            (e, to_shapely(e.geometry))
            for e in layout.elements
            if e.type == "exit_route"
        ],
        key=lambda pair: pair[0].id,
    )
    if not routes:
        routes = sorted(
            [(e, to_shapely(e.geometry)) for e in layout.elements if e.type == "exit"],
            key=lambda pair: pair[0].id,
        )

    findings: list[RuleFinding] = []
    subjects: list[RuleSubjectResult] = []
    for obstacle, obstacle_geom in obstacles:
        if not routes:
            key = f"EXIT_OBSTRUCTION:NONE:{obstacle.id}"
            f = _finding(
                layout,
                key,
                "EXIT_OBSTRUCTION",
                "INDETERMINATE",
                [obstacle.id],
                None,
                buffer_m,
                f"Obstacle {obstacle.id} has no exit_route or exit geometry to associate.",
                severity="warning",
                evidence_geometry=[
                    FindingEvidenceGeometry(
                        role="obstacle",
                        geometry=obstacle.geometry,
                        element_ids=[obstacle.id],
                    )
                ],
            )
            findings.append(f)
            subjects.append(
                RuleSubjectResult(
                    subject_id=f"NONE:{obstacle.id}",
                    status="INDETERMINATE",
                    finding_keys=[key],
                )
            )
            continue

        # Retain the nearest association for a clear object and report every blocked pair.
        ordered = sorted(
            routes,
            key=lambda pair: (
                round(float(pair[1].distance(obstacle_geom)), 9),
                pair[0].id,
            ),
        )
        blocked = [
            pair for pair in ordered if pair[1].distance(obstacle_geom) <= buffer_m
        ]
        for nearest_route, nearest_geom in blocked or ordered[:1]:
            distance = float(nearest_geom.distance(obstacle_geom))
            status = "FAIL" if distance <= buffer_m else "PASS"
            severity = "critical" if status == "FAIL" else "info"
            key = f"EXIT_OBSTRUCTION:{nearest_route.id}:{obstacle.id}"

            pinch: tuple[float, float] | None = None
            if status == "FAIL":
                if distance == 0.0:
                    overlap = nearest_geom.intersection(obstacle_geom)
                    pt = (
                        overlap.centroid
                        if not overlap.is_empty
                        else nearest_geom.centroid
                    )
                else:
                    pt, _ = nearest_points(nearest_geom, obstacle_geom)
                pinch = (round(float(pt.x), 4), round(float(pt.y), 4))

            p_route, p_obs = nearest_points(nearest_geom, obstacle_geom)
            ev_geom = [
                FindingEvidenceGeometry(
                    role="clearance_segment",
                    geometry=GeometrySpec(
                        kind="linestring",
                        coordinates=[
                            [round(float(p_route.x), 4), round(float(p_route.y), 4)],
                            [round(float(p_obs.x), 4), round(float(p_obs.y), 4)],
                        ],
                    ),
                    element_ids=[nearest_route.id, obstacle.id],
                )
            ]
            f = _finding(
                layout,
                key,
                "EXIT_OBSTRUCTION",
                status,
                [nearest_route.id, obstacle.id],
                distance,
                buffer_m,
                f"Obstacle is {distance:.3f} m from {nearest_route.type} {nearest_route.id}; required clearance is greater than {buffer_m:.3f} m.",
                pinch=pinch,
                severity=severity,
                evidence_geometry=ev_geom,
                evidence_metrics={
                    "selected_route_id": nearest_route.id,
                    "distance_m": round(distance, 4),
                    "buffer_m": buffer_m,
                },
            )
            findings.append(f)
            subjects.append(
                RuleSubjectResult(
                    subject_id=f"{nearest_route.id}:{obstacle.id}",
                    status=status,
                    finding_keys=[key],
                )
            )

    return RuleEvaluation(
        rule_id="R07",
        status=_aggregate_status([s.status for s in subjects]),
        not_evaluated_reason=None,
        findings=findings,
        subject_results=subjects,
    )


def _evaluate_r03(
    layout: LayoutDocument,
    geometry_config: GeometryConfig,
    navigation: NavigationCache | None = None,
) -> RuleEvaluation:
    snap_tol = geometry_config.door_corridor_snap_tolerance_m
    rooms = [e for e in layout.elements if e.type == "room" and e.properties.occupiable]
    if not rooms:
        return RuleEvaluation(
            rule_id="R03",
            status="NOT_APPLICABLE",
            not_evaluated_reason="Layout contains no occupiable rooms.",
            findings=[],
            subject_results=[],
        )

    exits = [e for e in layout.elements if e.type == "exit"]
    nav = (navigation or NavigationCache()).get(layout, snap_tol)
    exit_nodes = [e.id for e in exits]
    findings = []
    subjects = []
    for room in rooms:
        status = nav.status(room.id) if exits else "INDETERMINATE"
        incomplete = status == "INDETERMINATE" and bool(exits)
        reachable = status == "PASS"
        severity = (
            "info" if reachable else ("critical" if status == "FAIL" else "warning")
        )
        key = f"EXIT_REACHABILITY:{room.id}"
        f = _finding(
            layout,
            key,
            "EXIT_REACHABILITY",
            status,
            [
                room.id,
                *exit_nodes,
                *(
                    [
                        e.id
                        for e in layout.elements
                        if e.type in {"furniture", "equipment"} and e.properties.movable
                    ]
                    if not reachable
                    else []
                ),
            ],
            None,
            None,
            "Clearance components connect to an exit at the illustrative 0.90 m width."
            if reachable
            else (
                "Door mapping is incomplete or unsupported."
                if incomplete
                else "A 0.90 m clear connection to an exit could not be established for the whole room."
                if exit_nodes
                else "Layout contains no exit geometry."
            ),
            severity=severity,
            evidence_geometry=[
                FindingEvidenceGeometry(
                    role="room_geometry",
                    geometry=room.geometry,
                    element_ids=[room.id],
                )
            ],
            evidence_metrics={"reachable": reachable, "exit_count": len(exit_nodes)},
        )
        findings.append(f)
        subjects.append(
            RuleSubjectResult(subject_id=room.id, status=status, finding_keys=[key])
        )

    return RuleEvaluation(
        rule_id="R03",
        status=_aggregate_status([s.status for s in subjects]),
        not_evaluated_reason=None,
        findings=findings,
        subject_results=subjects,
    )


def _derive_outcome(
    evaluations: list[RuleEvaluation],
    warnings: list[str],
) -> AssessmentOutcome:
    by_rule = {ev.rule_id: ev for ev in evaluations}
    r01 = by_rule.get("R01")
    r02 = by_rule.get("R02")
    if (r01 and r01.status == "FAIL") or (r02 and r02.status == "FAIL"):
        return "INVALID_INPUT_BLOCKED"

    for ev in evaluations:
        if ev.rule_id in {"R03", "R07"} and any(
            f.status == "FAIL" for f in ev.findings
        ):
            return "CRITICAL_EGRESS_VIOLATION"
        if ev.rule_id == "R04" and any(
            f.status == "FAIL" and f.severity == "critical" for f in ev.findings
        ):
            return "CRITICAL_EGRESS_VIOLATION"

    if any(
        ev.rule_id == "R04" and any(f.status == "FAIL" for f in ev.findings)
        for ev in evaluations
    ):
        return "HIGH_EGRESS_VIOLATION"

    if any(ev.status == "FAIL" for ev in evaluations):
        return "SUPPLEMENTAL_FIRE_SAFETY_FINDINGS"
    if any(ev.status in {"INDETERMINATE", "NOT_EVALUATED"} for ev in evaluations):
        return "INCOMPLETE_REVIEW"

    if warnings:
        return "REVIEW_REQUIRED_WARNINGS"

    return "NO_VIOLATIONS_IN_EVALUATED_CHECKS"


def _validate_enabled_rules(profile: ProfileVersion) -> None:
    bad = [rid for rid in profile.enabled_rule_ids if rid not in ENABLED_DEMO_RULES]
    if bad:
        raise ValueError(
            f"Profile '{profile.profile_version_id}' includes unsupported or deferred rule(s): {', '.join(bad)}"
        )


def _repaired_element_ids(
    original: LayoutDocument, validated: LayoutDocument
) -> set[str]:
    orig_by_id = {el.id: el.geometry for el in original.elements}
    repaired: set[str] = set()
    for el in validated.elements:
        if el.id in orig_by_id and el.geometry != orig_by_id[el.id]:
            repaired.add(el.id)
    return repaired


def _study_rules(layout, navigation):
    from backend.app.engine.study import analyze

    config = layout.study

    def evaluation(
        code, measured, limit, description, unit="m", path=None, uncertain=False
    ):
        status = (
            "INDETERMINATE"
            if uncertain or measured is None
            else "FAIL"
            if measured > limit
            else "PASS"
        )
        evidence = []
        if path and len(path) > 1:
            evidence = [
                FindingEvidenceGeometry(
                    role="walking_path",
                    geometry=GeometrySpec(kind="linestring", coordinates=path),
                    element_ids=[],
                )
            ]
        f = _finding(
            layout,
            code + ":STUDY",
            code,
            status,
            [],
            measured,
            limit,
            description,
            unit=unit,
            evidence_geometry=evidence,
        )
        return RuleEvaluation(
            rule_id=code,
            status=status,
            findings=[f],
            subject_results=[
                RuleSubjectResult(
                    subject_id="STUDY", status=status, finding_keys=[f.finding_key]
                )
            ],
            not_evaluated_reason=None,
        )

    try:
        data = analyze(layout, config, nav=navigation.get(layout))
    except ValueError as exc:
        return [evaluation("STUDY", None, 0, str(exc))]
    trip = data["travel"]
    rows = [
        evaluation(
            "R05",
            trip["maximum"],
            config.travel,
            f"Sampled exit travel at {data['step']} m resolution. {trip['missing']} samples lack a route.",
            path=trip["route"],
            uncertain=bool(trip["missing"] or data["missing_spaces"]),
        )
    ]
    path = data["dead"]
    length = None if path is None else LineString(path).length if path else 0
    rows.append(
        evaluation(
            "R06",
            length,
            config.dead,
            "Longest terminal branch on supplied corridor spines. Incomplete when axes are missing, obstructed or lack exit anchors.",
            path=path,
        )
    )
    if "ext" in data:
        ext = data["ext"]
        citation = {"us-a": "OSHA 1910.157(d)(2)", "custom": "User limit"}.get(
            config.preset, "IS 2190:2024 Table 1 and 7.2.2"
        )
        shortage = max(0, (ext["minimum"] or 0) - len(ext["points"]))
        rows.append(
            evaluation(
                "EXT",
                ext["outside"] + shortage,
                0,
                f"{citation}. {ext['outside']} walk samples exceed {ext['limit']} m or lack access. Unit shortfall {shortage}. Ratings and individual area allocations require review.",
                "count",
                ext["route"],
                bool(data["missing_spaces"]),
            )
        )
    if "sprinkler" in data:
        spray = data["sprinkler"]
        rows.append(
            evaluation(
                "HEADS",
                spray["outside"] + len(spray["conflicts"]),
                0,
                f"Illustrative ceiling geometry only. {spray['outside']} samples outside visible sprinkler coverage. "
                + " · ".join(spray["conflicts"]),
                "count",
                uncertain=not spray["cells"],
            )
        )
    return rows


def assess_layout(
    layout: LayoutDocument, profile: ProfileVersion, *, navigation: NavigationCache | None = None
) -> AssessmentResult:
    """Evaluate all enabled demo rules in `profile` and return a canonical AssessmentResult."""
    navigation = navigation or NavigationCache()
    _validate_enabled_rules(profile)
    checked, warnings = validate_geometry(layout, profile.geometry_config)
    repaired_ids = _repaired_element_ids(layout, checked)

    evaluations_by_id: dict[str, RuleEvaluation] = {}
    enabled_set = set(profile.enabled_rule_ids)

    r01_eval: RuleEvaluation | None = None
    if "R01" in enabled_set:
        r01_eval = _evaluate_r01(checked, profile.rule_config)
        evaluations_by_id["R01"] = r01_eval

    r02_eval: RuleEvaluation | None = None
    if "R02" in enabled_set:
        r02_eval = _evaluate_r02(checked, profile.geometry_config, repaired_ids)
        evaluations_by_id["R02"] = r02_eval

    blocked_reason: str | None = None
    if r01_eval is not None and r01_eval.status in {
        "FAIL",
        "INDETERMINATE",
        "NOT_EVALUATED",
    }:
        blocked_reason = (
            "BLOCKED_BY_R01_UNRESOLVED_UNITS"
            if r01_eval.status == "INDETERMINATE"
            else "BLOCKED_BY_R01_INVALID_INPUT"
        )
    elif r02_eval is not None and r02_eval.status == "FAIL":
        blocked_reason = "BLOCKED_BY_R02_INVALID_GEOMETRY"

    for rid in ("R03", "R04", "R07"):
        if rid not in enabled_set:
            continue
        if blocked_reason is not None:
            evaluations_by_id[rid] = RuleEvaluation(
                rule_id=rid,
                status="NOT_EVALUATED",
                not_evaluated_reason=blocked_reason,
                findings=[],
                subject_results=[],
            )
        elif rid == "R03":
            evaluations_by_id[rid] = _evaluate_r03(checked, profile.geometry_config, navigation)
        elif rid == "R04":
            evaluations_by_id[rid] = _evaluate_r04(
                checked, profile.rule_config, profile.geometry_config
            )
        elif rid == "R07":
            evaluations_by_id[rid] = _evaluate_r07(checked, profile.rule_config)

    ordered_evals = [evaluations_by_id[rid] for rid in profile.enabled_rule_ids]
    if checked.study and not blocked_reason:
        ordered_evals.extend(_study_rules(checked, navigation))
    all_findings = [f for ev in ordered_evals for f in ev.findings]
    outcome = _derive_outcome(ordered_evals, warnings)

    return AssessmentResult(
        layout_version_id=checked.layout_version_id,
        profile_version_id=profile.profile_version_id,
        outcome=outcome,
        rule_evaluations=ordered_evals,
        findings=all_findings,
        warnings=warnings,
    )


@overload
def run_single_rule(
    layout: LayoutDocument, rule_id: str, config_or_profile: ProfileVersion
) -> RuleEvaluation: ...


@overload
def run_single_rule(
    layout: LayoutDocument, rule_id: str, config_or_profile: RuleConfig
) -> list[RuleFinding]: ...


def run_single_rule(
    layout: LayoutDocument,
    rule_id: str,
    config_or_profile: ProfileVersion | RuleConfig,
) -> RuleEvaluation | list[RuleFinding]:
    if isinstance(config_or_profile, ProfileVersion):
        if rule_id not in config_or_profile.enabled_rule_ids:
            raise ValueError(
                f"Rule '{rule_id}' is not enabled in profile '{config_or_profile.profile_version_id}'"
            )
        _validate_enabled_rules(config_or_profile)
        checked, _ = validate_geometry(layout, config_or_profile.geometry_config)
        repaired_ids = _repaired_element_ids(layout, checked)
        if rule_id == "R01":
            return _evaluate_r01(checked, config_or_profile.rule_config)
        if rule_id == "R02":
            return _evaluate_r02(
                checked, config_or_profile.geometry_config, repaired_ids
            )
        if rule_id == "R03":
            return _evaluate_r03(checked, config_or_profile.geometry_config)
        if rule_id == "R04":
            return _evaluate_r04(
                checked,
                config_or_profile.rule_config,
                config_or_profile.geometry_config,
            )
        if rule_id == "R07":
            return _evaluate_r07(checked, config_or_profile.rule_config)
        raise ValueError(f"Unknown rule_id: {rule_id}")

    if rule_id not in LEGACY_RULE_IDS:
        raise ValueError(f"Unknown rule_id: {rule_id}")
    geom_cfg = SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config
    checked, _ = validate_geometry(layout, geom_cfg)
    if rule_id == "CORRIDOR_CLEARANCE":
        return _evaluate_r04(checked, config_or_profile, geom_cfg).findings
    if rule_id == "EXIT_OBSTRUCTION":
        return _evaluate_r07(checked, config_or_profile).findings
    return _evaluate_r03(checked, geom_cfg).findings


@overload
def run_all_rules(
    layout: LayoutDocument, config_or_profile: ProfileVersion
) -> list[RuleEvaluation]: ...


@overload
def run_all_rules(
    layout: LayoutDocument, config_or_profile: RuleConfig
) -> list[RuleFinding]: ...


def run_all_rules(
    layout: LayoutDocument,
    config_or_profile: ProfileVersion | RuleConfig,
) -> list[RuleEvaluation] | list[RuleFinding]:
    if isinstance(config_or_profile, ProfileVersion):
        return assess_layout(layout, config_or_profile).rule_evaluations

    geom_cfg = SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config
    checked, _ = validate_geometry(layout, geom_cfg)
    return [
        *_evaluate_r04(checked, config_or_profile, geom_cfg).findings,
        *_evaluate_r07(checked, config_or_profile).findings,
        *_evaluate_r03(checked, geom_cfg).findings,
    ]
