from __future__ import annotations

import math
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.engine.geometry import GeometryValidationError
from backend.app.engine.profiles import SAFEREV_DEMO_ILLUSTRATIVE_V1
from backend.app.engine.rules import assess_layout
from backend.app.main import app
from backend.app.models.layout import LayoutDocument

ALL_DEFERRED_RULE_IDS = ("R05", "R06", "R08", "R09", "R10")


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[list[list[float]]]:
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]


def _rotate_pt(
    x: float, y: float, angle_deg: float, origin: tuple[float, float] = (10.0, 10.0)
) -> list[float]:
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    ox, oy = origin
    dx, dy = x - ox, y - oy
    return [
        ox + dx * cos_a - dy * sin_a,
        oy + dx * sin_a + dy * cos_a,
    ]


def _rotated_rect(
    x0: float, y0: float, x1: float, y1: float, angle_deg: float
) -> list[list[list[float]]]:
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return [[_rotate_pt(x, y, angle_deg) for x, y in corners]]


def _independent_layout(
    *,
    corridor_width_m: float = 2.2,
    obstacle_coords: list[list[list[float]]] | None = None,
    route_y: float = 5.1,
    door_connects: list[str] | None = None,
    door_coords: list[list[float]] | None = None,
    source_units: str = "m",
    unit_resolution_status: str = "DECLARED",
    scale_factor_to_m: float = 1.0,
    bounds: list[float] | None = None,
    extra_elements: list[dict] | None = None,
) -> LayoutDocument:
    """Build a synthetic layout with completely independent element IDs and geometry."""
    corr_y0 = 4.0
    corr_y1 = corr_y0 + corridor_width_m
    if obstacle_coords is None:
        # Parked off the exit route and outside the corridor
        obstacle_coords = _rect(5.0, corr_y1 + 0.5, 6.2, corr_y1 + 1.1)

    elements: list[dict] = [
        {
            "id": "SUITE-WEST",
            "type": "room",
            "geometry": {"kind": "polygon", "coordinates": _rect(1.0, 0.5, 5.0, 4.0)},
            "properties": {"name": "West Suite", "occupiable": True},
            "source_ref": {"format": "json", "confidence": 1.0},
        },
        {
            "id": "HALL-ALPHA",
            "type": "corridor",
            "geometry": {"kind": "polygon", "coordinates": _rect(1.0, corr_y0, 14.0, corr_y1)},
            "properties": {"name": "North Hall"},
            "source_ref": {"format": "json", "confidence": 1.0},
        },
        {
            "id": "GATE-NORTH",
            "type": "door",
            "geometry": {
                "kind": "linestring",
                "coordinates": door_coords or [[2.2, corr_y0], [3.1, corr_y0]],
            },
            "properties": {
                "width_m": 0.9,
                "connects": ["SUITE-WEST", "HALL-ALPHA"]
                if door_connects is None
                else door_connects,
            },
            "source_ref": {"format": "json", "confidence": 1.0},
        },
        {
            "id": "EGRESS-LEFT",
            "type": "exit_route",
            "geometry": {"kind": "linestring", "coordinates": [[2.65, route_y], [14.0, route_y]]},
            "properties": {},
            "source_ref": {"format": "json", "confidence": 1.0},
        },
        {
            "id": "STAIR-EXIT",
            "type": "exit",
            "geometry": {"kind": "point", "coordinates": [14.0, route_y]},
            "properties": {"name": "Stair Exit"},
            "source_ref": {"format": "json", "confidence": 1.0},
        },
        {
            "id": "PRINTER-Z",
            "type": "equipment",
            "geometry": {"kind": "polygon", "coordinates": obstacle_coords},
            "properties": {"name": "Plotter", "movable": True},
            "source_ref": {"format": "json", "confidence": 1.0},
        },
    ]
    if extra_elements:
        elements.extend(extra_elements)

    return LayoutDocument.model_validate(
        {
            "layout_version_id": f"synth-{uuid.uuid4().hex[:8]}",
            "version_label": "B",
            "units": "m",
            "source_units": source_units,
            "unit_resolution_status": unit_resolution_status,
            "transform": {
                "scale_factor_to_m": scale_factor_to_m,
                "origin_offset_m": [0.0, 0.0],
                "rotation_deg": 0.0,
                "is_mirrored": False,
            },
            "bounds": bounds or [0.0, 0.0, 16.0, 10.0],
            "elements": elements,
            "warnings": [],
        }
    )


def _eval_by_id(result) -> dict[str, object]:
    return {ev.rule_id: ev for ev in result.rule_evaluations}


def _assert_five_rule_scope(result) -> None:
    evaluated_ids = [ev.rule_id for ev in result.rule_evaluations]
    assert evaluated_ids == ["R01", "R02", "R03", "R04", "R07"]
    for deferred in ALL_DEFERRED_RULE_IDS:
        assert deferred not in evaluated_ids


def test_corridor_width_metamorphic_pass_to_fail_without_sample_ids() -> None:
    wide_layout = _independent_layout(corridor_width_m=2.2)
    wide_res = assess_layout(wide_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(wide_res)
    wide_evals = _eval_by_id(wide_res)
    assert wide_res.outcome == "NO_VIOLATIONS_IN_EVALUATED_CHECKS"
    assert wide_evals["R04"].status == "PASS"
    assert wide_evals["R04"].findings[0].finding_key == "CORRIDOR_CLEARANCE:HALL-ALPHA"
    assert wide_evals["R04"].findings[0].measured_value == pytest.approx(2.2, abs=1e-3)

    narrow_layout = _independent_layout(corridor_width_m=1.0, route_y=4.5)
    narrow_res = assess_layout(narrow_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(narrow_res)
    narrow_evals = _eval_by_id(narrow_res)
    assert narrow_evals["R04"].status == "FAIL"
    assert narrow_evals["R04"].findings[0].finding_key == "CORRIDOR_CLEARANCE:HALL-ALPHA"
    assert narrow_evals["R04"].findings[0].measured_value == pytest.approx(1.0, abs=1e-3)
    assert narrow_res.outcome == "HIGH_EGRESS_VIOLATION"

    # Below critical threshold (0.75 * 1.20 = 0.90 m) escalates to CRITICAL_EGRESS_VIOLATION
    critical_layout = _independent_layout(corridor_width_m=0.85, route_y=4.425)
    critical_res = assess_layout(critical_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(critical_res)["R04"].status == "FAIL"
    assert critical_res.outcome == "CRITICAL_EGRESS_VIOLATION"


def test_corridor_clearance_obstacle_pinch_metamorphic_pair() -> None:
    # Wide 2.4m corridor; cabinet leaves 1.3m when tucked at edge (PASS), 0.9m when moved inward (FAIL)
    pass_layout = _independent_layout(
        corridor_width_m=2.4,
        route_y=4.6,
        obstacle_coords=_rect(6.0, 5.3, 7.2, 6.4),
    )
    pass_res = assess_layout(pass_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(pass_res)["R04"].status == "PASS"
    assert _eval_by_id(pass_res)["R04"].findings[0].measured_value == pytest.approx(1.3, abs=1e-2)

    fail_layout = _independent_layout(
        corridor_width_m=2.4,
        route_y=4.5,
        obstacle_coords=_rect(6.0, 4.9, 7.2, 6.4),
    )
    fail_res = assess_layout(fail_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(fail_res)["R04"].status == "FAIL"
    assert _eval_by_id(fail_res)["R04"].findings[0].measured_value == pytest.approx(0.9, abs=1e-2)


def test_exit_route_obstruction_metamorphic_pair() -> None:
    clear_layout = _independent_layout(
        corridor_width_m=2.2,
        route_y=5.1,
        obstacle_coords=_rect(7.0, 5.6, 8.0, 6.1),
    )
    clear_res = assess_layout(clear_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(clear_res)
    assert _eval_by_id(clear_res)["R07"].status == "PASS"
    assert _eval_by_id(clear_res)["R07"].findings[0].measured_value == pytest.approx(0.5, abs=1e-3)

    blocked_layout = _independent_layout(
        corridor_width_m=2.2,
        route_y=5.1,
        obstacle_coords=_rect(7.0, 4.8, 8.0, 5.4),
    )
    blocked_res = assess_layout(blocked_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(blocked_res)
    r07 = _eval_by_id(blocked_res)["R07"]
    assert r07.status == "FAIL"
    assert r07.findings[0].finding_key == "EXIT_OBSTRUCTION:EGRESS-LEFT:PRINTER-Z"
    assert r07.findings[0].measured_value == 0.0
    assert r07.findings[0].required_value == 0.0


def test_exit_reachability_metamorphic_door_connections_and_corridor_split() -> None:
    connected = _independent_layout()
    connected_res = assess_layout(connected, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(connected_res)["R03"].status == "PASS"
    assert _eval_by_id(connected_res)["R03"].findings[0].finding_key == "EXIT_REACHABILITY:SUITE-WEST"

    # Disconnecting the declared connects mapping makes room unreachable (never inferred from overlap alone)
    with pytest.raises(ValueError,match="invalid door references"):
        _independent_layout(door_connects=["SUITE-WEST", "OTHER-LOBBY"])

    # Omitting door properties.connects also refuses to guess connectivity from geometry overlap
    no_connects_dict = _independent_layout().model_dump(mode="json")
    no_connects_dict["elements"][2]["properties"].pop("connects")
    no_connects_res = assess_layout(
        LayoutDocument.model_validate(no_connects_dict), SAFEREV_DEMO_ILLUSTRATIVE_V1
    )
    assert _eval_by_id(no_connects_res)["R03"].status == "INDETERMINATE"

    # Moving the door geometry past snap tolerance disconnects the room
    detached_door = _independent_layout(door_coords=[[2.2, 3.6], [3.1, 3.6]])
    detached_res = assess_layout(detached_door, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(detached_res)["R03"].status == "FAIL"

    # Blocking the full width of the corridor splits it into disconnected components
    full_block = _independent_layout(
        corridor_width_m=2.2,
        obstacle_coords=_rect(8.0, 4.0, 9.0, 6.2),
    )
    blocked_res = assess_layout(full_block, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(blocked_res)["R03"].status == "FAIL"


def test_r01_and_r02_respond_to_valid_and_invalid_units_scales_and_geometry() -> None:
    # Valid non-meter source_units ("mm") with exact declared scale factor 0.001 passes R01 & R02
    mm_layout = _independent_layout(source_units="mm", scale_factor_to_m=0.001)
    mm_res = assess_layout(mm_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(mm_res)
    assert _eval_by_id(mm_res)["R01"].status == "PASS"
    assert _eval_by_id(mm_res)["R02"].status == "PASS"

    # Invalid scale factor for declared source_units fails R01 and blocks R03/R04/R07
    bad_scale = _independent_layout(source_units="mm", scale_factor_to_m=0.01)
    bad_scale_res = assess_layout(bad_scale, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(bad_scale_res)
    assert bad_scale_res.outcome == "INVALID_INPUT_BLOCKED"
    assert _eval_by_id(bad_scale_res)["R01"].status == "FAIL"
    assert any(
        f.finding_key == "UNITS_VALIDATION:INVALID_SCALE_FACTOR"
        for f in _eval_by_id(bad_scale_res)["R01"].findings
    )
    for blocked_id in ("R03", "R04", "R07"):
        assert _eval_by_id(bad_scale_res)[blocked_id].status == "NOT_EVALUATED"

    # Unknown/unresolved units mark R01 INDETERMINATE -> INCOMPLETE_REVIEW
    unresolved = _independent_layout(
        source_units="UNKNOWN", unit_resolution_status="UNRESOLVED"
    )
    unresolved_res = assess_layout(unresolved, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert unresolved_res.outcome == "INCOMPLETE_REVIEW"
    assert _eval_by_id(unresolved_res)["R01"].status == "INDETERMINATE"
    for blocked_id in ("R03", "R04", "R07"):
        assert _eval_by_id(unresolved_res)[blocked_id].status == "NOT_EVALUATED"

    # Below-minimum polygon area fails R02 and blocks R03/R04/R07
    tiny_poly = _independent_layout(
        extra_elements=[
            {
                "id": "MICRO-PROP",
                "type": "furniture",
                "geometry": {"kind": "polygon", "coordinates": _rect(14.5, 1.0, 14.54, 1.04)},
                "properties": {"movable": True},
                "source_ref": {"format": "json", "confidence": 1.0},
            }
        ]
    )
    tiny_res = assess_layout(tiny_poly, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert tiny_res.outcome == "INVALID_INPUT_BLOCKED"
    assert _eval_by_id(tiny_res)["R02"].status == "FAIL"
    assert any(
        f.finding_key == "GEOMETRY_VALIDATION:MICRO-PROP:BELOW_MIN_POLYGON_AREA"
        for f in _eval_by_id(tiny_res)["R02"].findings
    )

    # Irreparable self-intersecting bowtie raises GeometryValidationError
    bowtie = _independent_layout(
        extra_elements=[
            {
                "id": "BAD-BOWTIE",
                "type": "furniture",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [[[12.0, 1.0], [14.0, 3.0], [14.0, 1.0], [12.0, 3.0], [12.0, 1.0]]],
                },
                "properties": {"movable": True},
                "source_ref": {"format": "json", "confidence": 1.0},
            }
        ]
    )
    with pytest.raises(GeometryValidationError):
        assess_layout(bowtie, SAFEREV_DEMO_ILLUSTRATIVE_V1)


def test_non_axis_aligned_layout_and_concave_corridor_handling() -> None:
    angle = 30.0
    wide_rot = LayoutDocument.model_validate(
        {
            "layout_version_id": "rot-wide-30deg",
            "version_label": "B",
            "units": "m",
            "source_units": "m",
            "unit_resolution_status": "DECLARED",
            "transform": {
                "scale_factor_to_m": 1.0,
                "origin_offset_m": [0.0, 0.0],
                "rotation_deg": angle,
                "is_mirrored": False,
            },
            "bounds": [-5.0, -5.0, 25.0, 25.0],
            "elements": [
                {
                    "id": "WING-ROTATED",
                    "type": "room",
                    "geometry": {"kind": "polygon", "coordinates": _rotated_rect(1.0, 0.5, 5.0, 4.0, angle)},
                    "properties": {"occupiable": True},
                    "source_ref": {"format": "json", "confidence": 1.0},
                },
                {
                    "id": "RAMP-ANGLED",
                    "type": "corridor",
                    "geometry": {"kind": "polygon", "coordinates": _rotated_rect(1.0, 4.0, 13.0, 6.2, angle)},
                    "properties": {},
                    "source_ref": {"format": "json", "confidence": 1.0},
                },
                {
                    "id": "PORTAL-SLANT",
                    "type": "door",
                    "geometry": {
                        "kind": "linestring",
                        "coordinates": [_rotate_pt(2.0, 4.0, angle), _rotate_pt(2.9, 4.0, angle)],
                    },
                    "properties": {"width_m": 0.9, "connects": ["WING-ROTATED", "RAMP-ANGLED"]},
                    "source_ref": {"format": "json", "confidence": 1.0},
                },
                {
                    "id": "PATH-ANGLED",
                    "type": "exit_route",
                    "geometry": {
                        "kind": "linestring",
                        "coordinates": [_rotate_pt(2.45, 5.1, angle), _rotate_pt(13.0, 5.1, angle)],
                    },
                    "properties": {},
                    "source_ref": {"format": "json", "confidence": 1.0},
                },
                {
                    "id": "STAIR-ANGLED",
                    "type": "exit",
                    "geometry": {"kind": "point", "coordinates": _rotate_pt(13.0, 5.1, angle)},
                    "properties": {},
                    "source_ref": {"format": "json", "confidence": 1.0},
                },
                {
                    "id": "BENCH-ROT",
                    "type": "furniture",
                    "geometry": {"kind": "polygon", "coordinates": _rotated_rect(6.0, 6.8, 7.0, 7.4, angle)},
                    "properties": {"movable": True},
                    "source_ref": {"format": "json", "confidence": 1.0},
                },
            ],
            "warnings": [],
        }
    )
    wide_res = assess_layout(wide_rot, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    _assert_five_rule_scope(wide_res)
    assert wide_res.outcome == "NO_VIOLATIONS_IN_EVALUATED_CHECKS"
    assert _eval_by_id(wide_res)["R04"].findings[0].measured_value == pytest.approx(2.2, abs=1e-2)

    # Narrow the same 30-deg rotated corridor to 0.95 m -> R04 FAIL cleanly
    narrow_rot = wide_rot.model_copy(deep=True)
    narrow_rot.elements[1].geometry.coordinates = _rotated_rect(1.0, 4.0, 13.0, 4.95, angle)
    narrow_rot.elements[3].geometry.coordinates = [
        _rotate_pt(2.45, 4.5, angle),
        _rotate_pt(13.0, 4.5, angle),
    ]
    narrow_rot.elements[4].geometry.coordinates = _rotate_pt(13.0, 4.5, angle)
    narrow_res = assess_layout(narrow_rot, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(narrow_res)["R04"].status == "FAIL"
    assert _eval_by_id(narrow_res)["R04"].findings[0].measured_value == pytest.approx(0.95, abs=1e-2)

    # Move rotated obstacle onto the rotated exit route -> R07 FAIL
    obstructed_rot = wide_rot.model_copy(deep=True)
    obstructed_rot.elements[5].geometry.coordinates = _rotated_rect(6.0, 4.7, 7.0, 5.5, angle)
    obstructed_res = assess_layout(obstructed_rot, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(obstructed_res)["R07"].status == "FAIL"
    assert (
        _eval_by_id(obstructed_res)["R07"].findings[0].finding_key
        == "EXIT_OBSTRUCTION:PATH-ANGLED:BENCH-ROT"
    )

    # Concave L-shaped corridor without properties.spine is marked INDETERMINATE cleanly
    l_coords = [[[1.0, 4.0], [10.0, 4.0], [10.0, 9.0], [8.0, 9.0], [8.0, 6.0], [1.0, 6.0], [1.0, 4.0]]]
    l_no_spine = LayoutDocument.model_validate(
        {
            "layout_version_id": "concave-no-spine",
            "version_label": "B",
            "units": "m",
            "source_units": "m",
            "unit_resolution_status": "DECLARED",
            "transform": {
                "scale_factor_to_m": 1.0,
                "origin_offset_m": [0.0, 0.0],
                "rotation_deg": 0.0,
                "is_mirrored": False,
            },
            "bounds": [0.0, 0.0, 12.0, 11.0],
            "elements": [
                {
                    "id": "L-GALLERY",
                    "type": "corridor",
                    "geometry": {"kind": "polygon", "coordinates": l_coords},
                    "properties": {},
                    "source_ref": {"format": "json", "confidence": 1.0},
                }
            ],
            "warnings": [],
        }
    )
    indet_res = assess_layout(l_no_spine, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert indet_res.outcome == "INCOMPLETE_REVIEW"
    assert _eval_by_id(indet_res)["R04"].status == "INDETERMINATE"
    assert "explicit spine" in _eval_by_id(indet_res)["R04"].findings[0].explanation.lower()

    # Providing properties.spine makes the same concave corridor measurable -> PASS
    l_with_spine = l_no_spine.model_copy(deep=True)
    l_with_spine.elements[0].properties.spine = [[1.0, 5.0], [9.0, 5.0], [9.0, 9.0]]
    pass_l_res = assess_layout(l_with_spine, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(pass_l_res)["R04"].status == "PASS"


def test_partial_spine_cannot_pass_longer_or_narrowing_corridor() -> None:
    # 1. Stepped corridor: wide 2.2 m for x in [0, 12], narrow 0.9 m for x in [12, 20]
    stepped_coords = [
        [
            [0.0, 0.0],
            [20.0, 0.0],
            [20.0, 0.9],
            [12.0, 0.9],
            [12.0, 2.2],
            [0.0, 2.2],
            [0.0, 0.0],
        ]
    ]

    def _stepped_doc(spine: list[list[float]]) -> LayoutDocument:
        return LayoutDocument.model_validate(
            {
                "layout_version_id": f"step-{uuid.uuid4().hex[:8]}",
                "version_label": "B",
                "units": "m",
                "source_units": "m",
                "unit_resolution_status": "DECLARED",
                "transform": {
                    "scale_factor_to_m": 1.0,
                    "origin_offset_m": [0.0, 0.0],
                    "rotation_deg": 0.0,
                    "is_mirrored": False,
                },
                "bounds": [-1.0, -1.0, 21.0, 4.0],
                "elements": [
                    {
                        "id": "STEP-CORR",
                        "type": "corridor",
                        "geometry": {"kind": "polygon", "coordinates": stepped_coords},
                        "properties": {"spine": spine},
                        "source_ref": {"format": "json", "confidence": 1.0},
                    }
                ],
                "warnings": [],
            }
        )

    # Partial spine stopping inside wide section must return INDETERMINATE (never PASS)
    partial_short = assess_layout(_stepped_doc([[0.0, 1.1], [10.0, 1.1]]), SAFEREV_DEMO_ILLUSTRATIVE_V1)
    r04_short = _eval_by_id(partial_short)["R04"]
    assert r04_short.status == "INDETERMINATE"
    assert partial_short.outcome == "INCOMPLETE_REVIEW"
    assert "boundary" in r04_short.findings[0].explanation.lower()

    # Partial spine ending right at the step boundary edge x=12 still leaves [12, 20] uncovered -> INDETERMINATE
    partial_at_step = assess_layout(_stepped_doc([[0.0, 1.1], [12.0, 1.1]]), SAFEREV_DEMO_ILLUSTRATIVE_V1)
    r04_step = _eval_by_id(partial_at_step)["R04"]
    assert r04_step.status == "INDETERMINATE"
    assert partial_at_step.outcome == "INCOMPLETE_REVIEW"
    assert "part of the corridor" in r04_step.findings[0].explanation.lower()

    # Complete spine traversing the entire stepped corridor detects the 0.9 m narrow tail -> FAIL
    full_narrow = assess_layout(
        _stepped_doc([[0.0, 1.1], [11.5, 1.1], [12.5, 0.45], [20.0, 0.45]]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    r04_full = _eval_by_id(full_narrow)["R04"]
    assert r04_full.status == "FAIL"
    assert r04_full.findings[0].finding_key == "CORRIDOR_CLEARANCE:STEP-CORR"
    assert r04_full.findings[0].measured_value == pytest.approx(0.9, abs=1e-2)

    # 2. Long corridor with pinch obstacle past a partial spine -> INDETERMINATE until full spine provided
    long_pinched = _independent_layout(
        corridor_width_m=2.2,
        bounds=[0.0, 0.0, 22.0, 10.0],
        obstacle_coords=_rect(15.0, 4.0, 16.0, 5.3),
    )
    long_pinched.elements[1].geometry.coordinates = _rect(1.0, 4.0, 21.0, 6.2)
    long_pinched.elements[1].properties.spine = [[1.0, 5.1], [10.0, 5.1]]
    long_partial_res = assess_layout(long_pinched, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(long_partial_res)["R04"].status == "INDETERMINATE"

    long_pinched_full = long_pinched.model_copy(deep=True)
    long_pinched_full.elements[1].properties.spine = [[1.0, 5.1], [21.0, 5.1]]
    long_full_res = assess_layout(long_pinched_full, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(long_full_res)["R04"].status == "FAIL"
    assert _eval_by_id(long_full_res)["R04"].findings[0].measured_value == pytest.approx(0.9, abs=1e-2)

    # 3. L-shaped corridor with narrow 0.9 m vertical arm: partial 1-segment horizontal spine -> INDETERMINATE;
    #    full 2-segment L-spine -> detects the 0.9 m pinch (FAIL)
    l_narrow_coords = [
        [[1.0, 4.0], [10.0, 4.0], [10.0, 9.0], [9.1, 9.0], [9.1, 6.0], [1.0, 6.0], [1.0, 4.0]]
    ]
    l_base = LayoutDocument.model_validate(
        {
            "layout_version_id": "l-partial-branch",
            "version_label": "B",
            "units": "m",
            "source_units": "m",
            "unit_resolution_status": "DECLARED",
            "transform": {
                "scale_factor_to_m": 1.0,
                "origin_offset_m": [0.0, 0.0],
                "rotation_deg": 0.0,
                "is_mirrored": False,
            },
            "bounds": [0.0, 0.0, 12.0, 11.0],
            "elements": [
                {
                    "id": "L-NARROW",
                    "type": "corridor",
                    "geometry": {"kind": "polygon", "coordinates": l_narrow_coords},
                    "properties": {"spine": [[1.0, 5.0], [10.0, 5.0]]},
                    "source_ref": {"format": "json", "confidence": 1.0},
                }
            ],
            "warnings": [],
        }
    )
    l_partial_res = assess_layout(l_base, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(l_partial_res)["R04"].status == "INDETERMINATE"
    assert "branch" in _eval_by_id(l_partial_res)["R04"].findings[0].explanation.lower()

    l_full = l_base.model_copy(deep=True)
    l_full.elements[0].properties.spine = [[1.0, 5.0], [9.55, 5.0], [9.55, 9.0]]
    l_full_res = assess_layout(l_full, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert _eval_by_id(l_full_res)["R04"].status == "FAIL"
    assert _eval_by_id(l_full_res)["R04"].findings[0].measured_value == pytest.approx(0.9, abs=1e-2)


def test_sub_millimeter_short_spine_returns_indeterminate_with_control_and_rotated_cases() -> None:
    def _corridor_doc(coords: list[list[list[float]]], spine: list[list[float]]) -> LayoutDocument:
        return LayoutDocument.model_validate(
            {
                "layout_version_id": f"cov-{uuid.uuid4().hex[:8]}",
                "version_label": "B",
                "units": "m",
                "source_units": "m",
                "unit_resolution_status": "DECLARED",
                "transform": {
                    "scale_factor_to_m": 1.0,
                    "origin_offset_m": [0.0, 0.0],
                    "rotation_deg": 0.0,
                    "is_mirrored": False,
                },
                "bounds": [-5.0, -5.0, 25.0, 25.0],
                "elements": [
                    {
                        "id": "CORR-TEST",
                        "type": "corridor",
                        "geometry": {"kind": "polygon", "coordinates": coords},
                        "properties": {"spine": spine},
                        "source_ref": {"format": "json", "confidence": 1.0},
                    }
                ],
                "warnings": [],
            }
        )

    # 1. 0.9 m-wide corridor whose spine stops 0.5 mm short at both ends must NOT pass (INDETERMINATE)
    narrow_09 = _rect(0.0, 0.0, 10.0, 0.9)
    short_05mm_res = assess_layout(
        _corridor_doc(narrow_09, [[0.0005, 0.45], [9.9995, 0.45]]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(short_05mm_res)["R04"].status == "INDETERMINATE"
    assert short_05mm_res.outcome == "INCOMPLETE_REVIEW"

    # Also test a 2.0 m-wide corridor stopping 0.5 mm short at both ends -> INDETERMINATE (never PASS)
    wide_20 = _rect(0.0, 0.0, 10.0, 2.0)
    wide_short_05mm_res = assess_layout(
        _corridor_doc(wide_20, [[0.0005, 1.0], [9.9995, 1.0]]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(wide_short_05mm_res)["R04"].status == "INDETERMINATE"

    # 2. Complete-boundary-spine control cases (0.9 m -> FAIL, 2.0 m -> PASS)
    control_fail = assess_layout(
        _corridor_doc(narrow_09, [[0.0, 0.45], [10.0, 0.45]]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(control_fail)["R04"].status == "FAIL"
    assert _eval_by_id(control_fail)["R04"].findings[0].measured_value == pytest.approx(0.9, abs=1e-3)

    control_pass = assess_layout(
        _corridor_doc(wide_20, [[0.0, 1.0], [10.0, 1.0]]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(control_pass)["R04"].status == "PASS"
    assert _eval_by_id(control_pass)["R04"].findings[0].measured_value == pytest.approx(2.0, abs=1e-3)

    # 3. Dedicated explicit-spine coverage test on a 30-deg rotated corridor (complete vs incomplete)
    angle = 30.0
    rot_wide = _rotated_rect(1.0, 4.0, 13.0, 6.2, angle)
    rot_complete_res = assess_layout(
        _corridor_doc(rot_wide, [_rotate_pt(1.0, 5.1, angle), _rotate_pt(13.0, 5.1, angle)]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(rot_complete_res)["R04"].status == "PASS"
    assert _eval_by_id(rot_complete_res)["R04"].findings[0].measured_value == pytest.approx(2.2, abs=1e-2)

    rot_narrow = _rotated_rect(1.0, 4.0, 13.0, 4.95, angle)
    rot_narrow_complete = assess_layout(
        _corridor_doc(rot_narrow, [_rotate_pt(1.0, 4.475, angle), _rotate_pt(13.0, 4.475, angle)]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(rot_narrow_complete)["R04"].status == "FAIL"
    assert _eval_by_id(rot_narrow_complete)["R04"].findings[0].measured_value == pytest.approx(0.95, abs=1e-2)

    # Incomplete explicit spines on the rotated wide corridor (0.5 mm short or partial section) -> INDETERMINATE
    rot_short_ends = assess_layout(
        _corridor_doc(rot_wide, [_rotate_pt(1.0005, 5.1, angle), _rotate_pt(12.9995, 5.1, angle)]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(rot_short_ends)["R04"].status == "INDETERMINATE"
    assert rot_short_ends.outcome == "INCOMPLETE_REVIEW"

    rot_half_spine = assess_layout(
        _corridor_doc(rot_wide, [_rotate_pt(1.0, 5.1, angle), _rotate_pt(7.0, 5.1, angle)]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1,
    )
    assert _eval_by_id(rot_half_spine)["R04"].status == "INDETERMINATE"
    assert rot_half_spine.outcome == "INCOMPLETE_REVIEW"


def test_http_rejects_malformed_or_unsupported_json_without_silent_inference(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "schema-check.sqlite3")
    db.init_db()
    client = TestClient(app)
    created = client.post(
        "/api/v1/projects",
        json={
            "name": "Generalization Schema Check",
            "profile_version_id": SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id,
        },
    )
    assert created.status_code == 201
    project_id = created.json()["project_id"]

    # 1. Missing source_units / unit_resolution_status / transform
    missing_units_meta = {
        "layout_version_id": "missing-meta-1",
        "version_label": "B",
        "units": "m",
        "bounds": [0, 0, 10, 6],
        "elements": [],
        "warnings": [],
    }
    res_missing = client.post(
        f"/api/v1/projects/{project_id}/layouts", json=missing_units_meta
    )
    assert res_missing.status_code == 422

    # 2. Unsupported normalized units ("ft") - must reject rather than silently scaling
    non_metric_units = _independent_layout().model_dump(mode="json")
    non_metric_units["units"] = "ft"
    res_non_metric = client.post(
        f"/api/v1/projects/{project_id}/layouts", json=non_metric_units
    )
    assert res_non_metric.status_code == 422

    # 3. Arbitrary CAD/DXF-like JSON payload
    arbitrary_json = {
        "schema": "custom-cad-v9",
        "layers": {"CORRIDORS": [[0, 0], [10, 0]]},
    }
    res_arbitrary = client.post(
        f"/api/v1/projects/{project_id}/layouts", json=arbitrary_json
    )
    assert res_arbitrary.status_code == 422
