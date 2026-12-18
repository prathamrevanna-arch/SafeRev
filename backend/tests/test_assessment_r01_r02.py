from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.engine.geometry import GeometryValidationError, validate_geometry
from backend.app.engine.profiles import SAFEREV_DEMO_ILLUSTRATIVE_V1
from backend.app.engine.rules import assess_layout, run_all_rules, run_single_rule
from backend.app.main import app
from backend.app.models.layout import AssessmentResult, LayoutDocument

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "layouts"
PROFILE_ID = SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id


def _base_layout(
    *,
    layout_version_id: str = "r01-r02-test",
    source_units: str = "m",
    unit_resolution_status: str = "DECLARED",
    scale_factor_to_m: float = 1.0,
    bounds: list[float] | None = None,
    elements: list[dict] | None = None,
) -> LayoutDocument:
    return LayoutDocument.model_validate(
        {
            "layout_version_id": layout_version_id,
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
            "bounds": bounds if bounds is not None else [0, 0, 14, 4],
            "warnings": [],
            "elements": elements
            if elements is not None
            else [
                {
                    "id": "ROOM-01",
                    "type": "room",
                    "geometry": {
                        "kind": "polygon",
                        "coordinates": [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]],
                    },
                },
                {
                    "id": "CORR-01",
                    "type": "corridor",
                    "geometry": {
                        "kind": "polygon",
                        "coordinates": [[[4, 1], [10, 1], [10, 3], [4, 3], [4, 1]]],
                    },
                    "properties": {"spine": [[4, 2], [10, 2]]},
                },
                {
                    "id": "DOOR-01",
                    "type": "door",
                    "geometry": {
                        "kind": "linestring",
                        "coordinates": [[4, 1.5], [4, 2.5]],
                    },
                    "properties": {"connects": ["ROOM-01", "CORR-01"]},
                },
                {
                    "id": "EXIT-01",
                    "type": "exit",
                    "geometry": {"kind": "point", "coordinates": [10, 2]},
                },
                {
                    "id": "ROUTE-01",
                    "type": "exit_route",
                    "geometry": {
                        "kind": "polygon",
                        "coordinates": [[[7, 1], [10, 1], [10, 3], [7, 3], [7, 1]]],
                    },
                },
                {
                    "id": "FURN-01",
                    "type": "furniture",
                    "geometry": {
                        "kind": "polygon",
                        "coordinates": [[[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]],
                    },
                    "properties": {"movable": True},
                },
            ],
        }
    )


def test_analysis_runs_evaluates_exact_five_demo_rules_via_api(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "assessment.sqlite3")
    db.init_db()
    client = TestClient(app)

    proj = client.post("/api/v1/projects", json={"name": "Single-Plan Demo"}).json()
    project_id = proj["project_id"]

    raw_b = json.loads((FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig"))
    up = client.post(
        f"/api/v1/projects/{project_id}/layouts",
        json={"version_label": "B", "layout_document": raw_b},
    )
    assert up.status_code == 201
    version_id = up.json()["layout_version_id"]

    resp = client.post(
        f"/api/v1/layouts/{version_id}/analysis-runs",
        json={"profile_version_id": PROFILE_ID},
    )
    assert resp.status_code == 201 or resp.status_code == 200
    body = resp.json()

    assert body["enabled_rule_ids"] == ["R01", "R02", "R03", "R04", "R07"]
    assert body["deferred_rule_ids"] == ["R05", "R06", "R08", "R09", "R10"]
    assert [ev["rule_id"] for ev in body["rule_evaluations"]] == [
        "R01",
        "R02",
        "R03",
        "R04",
        "R07",
    ]
    evaluated_ids = {ev["rule_id"] for ev in body["rule_evaluations"]}
    assert evaluated_ids.isdisjoint({"R05", "R06", "R08", "R09", "R10"})

    assessment = AssessmentResult.model_validate(
        {
            "layout_version_id": body["layout_version_id"],
            "profile_version_id": body["profile_version_id"],
            "outcome": body["outcome"],
            "rule_evaluations": body["rule_evaluations"],
            "findings": body["findings"],
            "warnings": body["warnings"],
        }
    )
    assert assessment.outcome == "CRITICAL_EGRESS_VIOLATION"
    by_rule = {ev.rule_id: ev for ev in assessment.rule_evaluations}
    assert by_rule["R01"].status == "PASS"
    assert by_rule["R02"].status == "PASS"
    assert by_rule["R03"].status == "FAIL"
    assert by_rule["R04"].status == "FAIL"
    assert by_rule["R07"].status == "FAIL"

    # Unknown profile returns 422
    bad_prof = client.post(
        f"/api/v1/layouts/{version_id}/analysis-runs",
        json={"profile_version_id": "nonexistent-profile"},
    )
    assert bad_prof.status_code == 422


def test_r01_unknown_and_unresolved_units_produce_indeterminate_and_block_dependents():
    unknown_layout = _base_layout(
        layout_version_id="r01-unknown",
        source_units="UNKNOWN",
        unit_resolution_status="UNRESOLVED",
    )
    result = assess_layout(unknown_layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    by_rule = {ev.rule_id: ev for ev in result.rule_evaluations}

    assert result.outcome == "INCOMPLETE_REVIEW"
    assert by_rule["R01"].status == "INDETERMINATE"
    assert (
        by_rule["R01"].findings[0].finding_key
        == "UNITS_VALIDATION:UNRESOLVED_SOURCE_UNITS"
    )
    assert by_rule["R01"].findings[0].unit == "count"
    assert by_rule["R02"].status == "PASS"
    for blocked in ("R03", "R04", "R07"):
        assert by_rule[blocked].status == "NOT_EVALUATED"
        assert (
            by_rule[blocked].not_evaluated_reason == "BLOCKED_BY_R01_UNRESOLVED_UNITS"
        )


def test_r01_invalid_scale_and_out_of_bounds_extent_produce_invalid_input_blocked():
    bad_scale = _base_layout(
        layout_version_id="r01-bad-scale",
        source_units="mm",
        scale_factor_to_m=1.0,  # mismatched with mm (expects 0.001)
    )
    res_scale = assess_layout(bad_scale, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    by_rule_scale = {ev.rule_id: ev for ev in res_scale.rule_evaluations}
    assert res_scale.outcome == "INVALID_INPUT_BLOCKED"
    assert by_rule_scale["R01"].status == "FAIL"
    assert (
        by_rule_scale["R01"].findings[0].finding_key
        == "UNITS_VALIDATION:INVALID_SCALE_FACTOR"
    )
    assert by_rule_scale["R01"].findings[0].unit == "count"
    for blocked in ("R03", "R04", "R07"):
        assert by_rule_scale[blocked].status == "NOT_EVALUATED"

    oversize = _base_layout(
        layout_version_id="r01-oversize",
        bounds=[0, 0, 120, 40],  # 120 m > max_plan_extent_m (100 m)
    )
    res_bounds = assess_layout(oversize, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    by_rule_bounds = {ev.rule_id: ev for ev in res_bounds.rule_evaluations}
    assert res_bounds.outcome == "INVALID_INPUT_BLOCKED"
    assert by_rule_bounds["R01"].status == "FAIL"
    assert (
        by_rule_bounds["R01"].findings[0].finding_key
        == "UNITS_VALIDATION:PLAN_EXTENT_OUT_OF_RANGE"
    )
    assert by_rule_bounds["R01"].findings[0].unit == "m"
    assert by_rule_bounds["R01"].findings[0].measured_value == 120.0


def test_r02_valid_small_area_failure_and_422_repair_area_policy(tmp_path, monkeypatch):
    # 1. Valid polygon below 0.01 m² fails R02
    tiny_poly = _base_layout(
        layout_version_id="r02-tiny",
        elements=[
            {
                "id": "FURN-TINY",
                "type": "furniture",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [
                        [[1, 1], [1.05, 1], [1.05, 1.05], [1, 1.05], [1, 1]]
                    ],
                },
            }
        ],
    )
    res_tiny = assess_layout(tiny_poly, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    assert res_tiny.outcome == "INVALID_INPUT_BLOCKED"
    assert res_tiny.outcome != "HIGH_EGRESS_VIOLATION"
    r02_tiny = next(ev for ev in res_tiny.rule_evaluations if ev.rule_id == "R02")
    assert r02_tiny.status == "FAIL"
    assert (
        r02_tiny.findings[0].finding_key
        == "GEOMETRY_VALIDATION:FURN-TINY:BELOW_MIN_POLYGON_AREA"
    )
    for blocked_rule in ("R03", "R04", "R07"):
        ev = next(
            item for item in res_tiny.rule_evaluations if item.rule_id == blocked_rule
        )
        assert ev.status == "NOT_EVALUATED"
        assert ev.not_evaluated_reason == "BLOCKED_BY_R02_INVALID_GEOMETRY"

    # 2. Polygon repair changing area by >1% raises GeometryValidationError -> HTTP 422
    # Self-intersecting polygon: large main loop [0..10, 0..10] + 2x2 negative-area bow-tie twist (>1% area drift)
    high_drift = LayoutDocument.model_validate(
        {
            "layout_version_id": "r02-drift",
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
            "bounds": [0, 0, 12, 12],
            "warnings": [],
            "elements": [
                {
                    "id": "BAD-DRIFT",
                    "type": "room",
                    "geometry": {
                        "kind": "polygon",
                        "coordinates": [
                            [
                                [0, 0],
                                [10, 0],
                                [10, 10],
                                [8, 10],
                                [10, 8],
                                [0, 8],
                                [0, 0],
                            ]
                        ],
                    },
                }
            ],
        }
    )
    with pytest.raises(GeometryValidationError, match="tolerance|Polygon"):
        validate_geometry(high_drift, SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config)

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "r02-422.sqlite3")
    db.init_db()
    client = TestClient(app)
    pid = client.post("/api/v1/projects", json={"name": "R02 422"}).json()["project_id"]
    bad_upload = client.post(
        f"/api/v1/projects/{pid}/layouts",
        json={
            "version_label": "B",
            "layout_document": high_drift.model_dump(mode="json"),
        },
    )
    assert bad_upload.status_code == 422


def test_r04_between_sample_pinch_and_r07_nearest_route_tie_break():
    # Obstacle spans x=[4.60, 4.65] strictly between regular 0.25 m steps (4.50 and 4.75)
    # and two equidistant routes ROUTE-B and ROUTE-A both at y-distance 0.5 m.
    layout = _base_layout(
        layout_version_id="pinch-and-tie",
        elements=[
            {
                "id": "ROOM-01",
                "type": "room",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]],
                },
            },
            {
                "id": "CORR-01",
                "type": "corridor",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [[[4, 1], [10, 1], [10, 3], [4, 3], [4, 1]]],
                },
                "properties": {"spine": [[4, 2], [10, 2]]},
            },
            {
                "id": "DOOR-01",
                "type": "door",
                "geometry": {"kind": "linestring", "coordinates": [[4, 1.5], [4, 2.5]]},
                "properties": {"connects": ["ROOM-01", "CORR-01"]},
            },
            {
                "id": "EXIT-01",
                "type": "exit",
                "geometry": {"kind": "point", "coordinates": [10, 2]},
            },
            {
                "id": "ROUTE-B",
                "type": "exit_route",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [[[6, 2.5], [10, 2.5], [10, 3], [6, 3], [6, 2.5]]],
                },
            },
            {
                "id": "ROUTE-A",
                "type": "exit_route",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [[[6, 1], [10, 1], [10, 1.5], [6, 1.5], [6, 1]]],
                },
            },
            {
                "id": "FURN-PINCH",
                "type": "furniture",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [
                        [
                            [5.55, 1.8],
                            [5.65, 1.8],
                            [5.65, 2.2],
                            [5.55, 2.2],
                            [5.55, 1.8],
                        ]
                    ],
                },
            },
        ],
    )
    evals = run_all_rules(layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    by_rule = {ev.rule_id: ev for ev in evals}

    # R04 catches the between-sample pinch (at x=5.55..5.65, navigable width is 0.0 / < 1.2 m)
    assert by_rule["R04"].status == "FAIL"
    assert by_rule["R04"].findings[0].measured_value < 1.2

    # R07 ties equally at 0.3 m from ROUTE-A (y=1.5) and ROUTE-B (y=2.5) -> chooses ROUTE-A
    r07_findings = by_rule["R07"].findings
    assert len(r07_findings) == 1
    assert r07_findings[0].finding_key == "EXIT_OBSTRUCTION:ROUTE-A:FURN-PINCH"


def test_deferred_rules_cannot_be_enabled_or_evaluated():
    layout = _base_layout()
    for deferred in ("R05", "R06", "R08", "R09", "R10"):
        with pytest.raises(ValueError):
            run_single_rule(layout, deferred, SAFEREV_DEMO_ILLUSTRATIVE_V1)

    bad_profile = SAFEREV_DEMO_ILLUSTRATIVE_V1.model_copy(
        update={"enabled_rule_ids": ["R01", "R02", "R03", "R04", "R07", "R08"]},
        deep=True,
    )
    with pytest.raises(ValueError, match="deferred"):
        assess_layout(layout, bad_profile)


def test_r01_rejects_slight_scale_mismatch_without_five_percent_allowance():
    for mismatched_scale in (0.00102, 0.001 + 1e-13):
        layout = _base_layout(
            source_units="mm",
            scale_factor_to_m=mismatched_scale,
            unit_resolution_status="DECLARED",
        )

        result = assess_layout(layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
        assert result.outcome == "INVALID_INPUT_BLOCKED"
        r01 = next(ev for ev in result.rule_evaluations if ev.rule_id == "R01")
        assert r01.status == "FAIL"
        assert r01.findings[0].finding_key == "UNITS_VALIDATION:INVALID_SCALE_FACTOR"


def test_r04_uses_configured_junction_exclusion_and_evaluates_short_corridors():
    from shapely.geometry import LineString

    from backend.app.engine.rules import _sample_distances

    # 1.5 m corridor (width 0.90 m): old hardcoded 1.0 m endpoint exclusion skipped sampling completely.
    short_15 = _base_layout()
    corr_15 = next(el for el in short_15.elements if el.id == "CORR-01")
    corr_15.geometry.coordinates = [
        [[4.0, 1.55], [5.5, 1.55], [5.5, 2.45], [4.0, 2.45], [4.0, 1.55]]
    ]
    corr_15.properties.spine = [[4.0, 2.0], [5.5, 2.0]]
    samples_15 = _sample_distances(
        LineString([[4.0, 2.0], [5.5, 2.0]]),
        SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config.corridor_max_sample_step_m,
        SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config.junction_exclusion_radius_m,
        SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config.precision_m,
    )
    assert samples_15
    assert all(0.40 <= d <= 1.10 for d in samples_15)
    res_15 = assess_layout(short_15, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    r04_15 = next(ev for ev in res_15.rule_evaluations if ev.rule_id == "R04")
    assert r04_15.status == "FAIL"
    assert r04_15.findings[0].finding_key == "CORRIDOR_CLEARANCE:CORR-01"

    # 0.6 m corridor (<= 2 * 0.40 m exclusion): no measurable interior outside exclusion zone -> INDETERMINATE (never PASS).
    short_06 = _base_layout()
    corr_06 = next(el for el in short_06.elements if el.id == "CORR-01")
    corr_06.geometry.coordinates = [
        [[4.0, 1.55], [4.6, 1.55], [4.6, 2.45], [4.0, 2.45], [4.0, 1.55]]
    ]
    corr_06.properties.spine = [[4.0, 2.0], [4.6, 2.0]]
    assert (
        _sample_distances(
            LineString([[4.0, 2.0], [4.6, 2.0]]),
            SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config.corridor_max_sample_step_m,
            SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config.junction_exclusion_radius_m,
            SAFEREV_DEMO_ILLUSTRATIVE_V1.geometry_config.precision_m,
        )
        == []
    )
    res_06 = assess_layout(short_06, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    r04_06 = next(ev for ev in res_06.rule_evaluations if ev.rule_id == "R04")
    assert r04_06.status == "INDETERMINATE"
    assert r04_06.subject_results[0].status == "INDETERMINATE"
    assert r04_06.findings[0].finding_key == "CORRIDOR_CLEARANCE:CORR-01"
    assert "exclusion radius" in r04_06.findings[0].explanation

    # Degenerate zero-length corridor spine cannot be sampled -> INDETERMINATE with reason.
    zero_len = _base_layout()
    corr_zero = next(el for el in zero_len.elements if el.id == "CORR-01")
    corr_zero.properties.spine = [[4.0, 2.0], [4.0, 2.0]]
    res_zero = assess_layout(zero_len, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    r04_zero = next(ev for ev in res_zero.rule_evaluations if ev.rule_id == "R04")
    assert r04_zero.status == "INDETERMINATE"
    assert r04_zero.subject_results[0].status == "INDETERMINATE"


def test_r04_overlapping_corridors_record_both_subject_results_and_findings():
    layout = _base_layout()
    corr_a = next(el for el in layout.elements if el.id == "CORR-01")
    corr_b = corr_a.model_copy(
        update={
            "id": "CORR-B",
        },
        deep=True,
    )
    layout.elements.append(corr_b)

    result = assess_layout(layout, SAFEREV_DEMO_ILLUSTRATIVE_V1)
    r04 = next(ev for ev in result.rule_evaluations if ev.rule_id == "R04")
    assert r04.status == "INDETERMINATE"
    subject_map = {item.subject_id: item.status for item in r04.subject_results}
    assert subject_map.get("CORR-01") == "INDETERMINATE"
    assert subject_map.get("CORR-B") == "INDETERMINATE"
    finding_keys = {f.finding_key for f in r04.findings}
    assert "CORRIDOR_CLEARANCE:CORR-01" in finding_keys
    assert "CORRIDOR_CLEARANCE:CORR-B" in finding_keys
