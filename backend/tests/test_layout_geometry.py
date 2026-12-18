import json
from pathlib import Path

import pytest

from backend.app.engine.geometry import (
    GeometryValidationError,
    from_shapely,
    to_shapely,
    validate_geometry,
)
from backend.app.engine.rules import run_all_rules, run_single_rule
from backend.app.models.layout import (
    GeometrySpec,
    LayoutDocument,
    RuleFinding,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "layouts"


def test_both_c03_layouts_load_with_the_shared_model():
    version_a = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vA.json").read_text(encoding="utf-8-sig")
    )
    version_b = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    )
    assert version_a.version_label == "A"
    assert version_b.version_label == "B"
    assert version_a.units == version_b.units == "m"
    assert (
        next(
            element for element in version_a.elements if element.type == "room"
        ).properties.occupiable
        is True
    )
    assert (
        next(
            element for element in version_b.elements if element.id == "FURN-012"
        ).properties.movable
        is True
    )


def test_polygon_conversion_round_trips_without_changing_coordinates():
    spec = GeometrySpec(
        kind="polygon", coordinates=[[[0, 0], [3, 0], [3, 2], [0, 2], [0, 0]]]
    )
    converted = to_shapely(spec)
    returned = from_shapely(converted)
    assert returned.kind == "polygon"
    assert returned.coordinates == spec.coordinates


def test_layout_validation_returns_a_copy_and_does_not_change_source():
    source = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    )
    validated, warnings = validate_geometry(source)
    assert validated is not source
    assert validated.elements[0] is not source.elements[0]
    assert warnings == []
    assert source.warnings == []


def test_multi_piece_bow_tie_repair_is_rejected():
    raw = {
        "layout_version_id": "invalid-layout",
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
        "bounds": [0, 0, 3, 3],
        "warnings": [],
        "elements": [
            {
                "id": "BAD-POLY",
                "type": "room",
                "geometry": {
                    "kind": "polygon",
                    "coordinates": [[[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]]],
                },
            }
        ],
    }
    layout = LayoutDocument.model_validate(raw)
    with pytest.raises(
        GeometryValidationError, match="cannot be repaired as one valid Polygon"
    ):
        validate_geometry(layout)


def test_geometry_kind_is_restricted_to_the_agreed_lowercase_values():
    with pytest.raises(ValueError):
        GeometrySpec.model_validate(
            {"kind": "line_string", "coordinates": [[0, 0], [1, 1]]}
        )


def test_duplicate_element_ids_are_rejected():
    raw = json.loads((FIXTURES / "c03_vA.json").read_text(encoding="utf-8-sig"))
    raw["elements"].append(raw["elements"][0])
    with pytest.raises(ValueError, match="unique"):
        LayoutDocument.model_validate(raw)


def test_rule_finding_matches_the_shared_contract():
    finding = RuleFinding.model_validate(
        {
            "finding_id": "60d1d933-8b41-4937-9162-548012702e6e",
            "finding_key": "CORRIDOR_CLEARANCE:CORR-01",
            "rule_id": "CORRIDOR_CLEARANCE",
            "status": "FAIL",
            "severity": "high",
            "affected_elements": ["CORR-01"],
            "measured_value": 0.8,
            "required_value": 1.2,
            "unit": "m",
            "pinch_point": [4.2, 7.1],
            "evidence_geometry": [],
            "evidence_metrics": {},
            "explanation": "The corridor is below its configured clearance.",
            "layout_version_id": "c03-vA",
        }
    )
    assert finding.status == "FAIL"
    assert str(finding.finding_id) == "60d1d933-8b41-4937-9162-548012702e6e"
    assert finding.layout_version_id == "c03-vA"


@pytest.mark.parametrize(
    "kind,coordinates",
    [
        ("linestring", [[1, 1], [1, 1]]),
        ("polygon", [[[1, 1], [1, 1], [1, 1], [1, 1]]]),
    ],
)
def test_zero_size_geometry_is_rejected(kind, coordinates):
    layout = LayoutDocument.model_validate(
        {
            "layout_version_id": "degenerate",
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
            "bounds": [0, 0, 3, 3],
            "warnings": [],
            "elements": [
                {
                    "id": "DEGENERATE",
                    "type": "wall" if kind == "linestring" else "room",
                    "geometry": {"kind": kind, "coordinates": coordinates},
                }
            ],
        }
    )
    with pytest.raises(
        GeometryValidationError, match="unusable|empty|cannot be repaired"
    ):
        validate_geometry(layout)


from fastapi import HTTPException

from backend.app import db
from backend.app.routers.projects import (
    LayoutUpload,
    ProjectCreate,
    create_project,
    upload_layout,
)
from backend.tests.mocks import default_rule_config


def test_layout_upload_returns_422_for_repair_that_splits_geometry(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.sqlite3")
    db.init_db()
    project = create_project(ProjectCreate(name="geometry-test"))
    layout = LayoutDocument.model_validate(
        {
            "layout_version_id": "bad-vb",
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
            "bounds": [0, 0, 3, 3],
            "warnings": [],
            "elements": [
                {
                    "id": "bowtie",
                    "type": "room",
                    "geometry": {
                        "kind": "polygon",
                        "coordinates": [[[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]]],
                    },
                }
            ],
        }
    )
    with pytest.raises(HTTPException) as error:
        upload_layout(
            project["project_id"],
            LayoutUpload(version_label="B", layout_document=layout),
        )
    assert error.value.status_code == 422


def test_project_response_uses_layout_version_id_names(tmp_path, monkeypatch):
    from backend.app import db
    from backend.app.routers.projects import ProjectCreate, create_project, get_project

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "project-response.sqlite3")
    db.init_db()
    created = create_project(ProjectCreate(name="response-test"))
    result = get_project(created["project_id"])
    assert result["layout_a_version_id"] is None
    assert result["layout_b_version_id"] is None
    assert "layout_a_id" not in result
    assert "layout_b_id" not in result


def test_c03_open_plan_passes_all_three_rules():
    layout = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vA.json").read_text(encoding="utf-8-sig")
    )
    findings = run_all_rules(layout, default_rule_config())
    assert {finding.rule_id for finding in findings} == {
        "CORRIDOR_CLEARANCE",
        "EXIT_OBSTRUCTION",
        "EXIT_REACHABILITY",
    }
    assert all(finding.status == "PASS" for finding in findings)
    assert all(
        finding.layout_version_id == layout.layout_version_id for finding in findings
    )


def test_c03_revised_plan_reports_stable_corridor_and_exit_failures():
    layout = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    )
    findings = run_all_rules(layout, default_rule_config())
    failing = {finding.finding_key for finding in findings if finding.status == "FAIL"}
    assert "CORRIDOR_CLEARANCE:CORR-01" in failing
    assert "EXIT_OBSTRUCTION:ROUTE-01:FURN-012" in failing
    assert "EXIT_REACHABILITY:ROOM-01" in failing
    assert "EXIT_REACHABILITY:ROOM-02" not in failing


def test_exit_obstruction_uses_buffer_without_revision_epsilon():
    layout = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    )
    # Route/furniture gap is exactly zero in this fixture; any positive buffer fails.
    findings = run_single_rule(
        layout, "EXIT_OBSTRUCTION", default_rule_config(exit_route_buffer_m=0.001)
    )
    assert findings[0].status == "FAIL"
    assert findings[0].measured_value == 0


def test_rules_do_not_change_the_input_layout():
    layout = LayoutDocument.model_validate_json(
        (FIXTURES / "c03_vB.json").read_text(encoding="utf-8-sig")
    )
    before = layout.model_dump(mode="json")
    run_all_rules(layout, default_rule_config())
    assert layout.model_dump(mode="json") == before


def test_r03_rejects_a_portal_narrower_than_body_width():
    layout = LayoutDocument.model_validate(
        {
            "layout_version_id": "r03-no-r08-width",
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
            "bounds": [0, 0, 12, 4],
            "warnings": [],
            "elements": [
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
                },
                {
                    "id": "DOOR-NARROW",
                    "type": "door",
                    "geometry": {
                        "kind": "linestring",
                        "coordinates": [[4, 1.7], [4, 2.3]],
                    },
                    "properties": {"width_m": 0.60, "connects": ["ROOM-01", "CORR-01"]},
                },
                {
                    "id": "EXIT-01",
                    "type": "exit",
                    "geometry": {"kind": "point", "coordinates": [10, 2]},
                },
            ],
        }
    )

    findings = run_single_rule(layout, "EXIT_REACHABILITY", default_rule_config())
    assert len(findings) == 1
    assert findings[0].finding_key == "EXIT_REACHABILITY:ROOM-01"
    assert findings[0].status == "FAIL"

    # Even if a legacy RuleConfig supplies min_door_width_m, R03 ignores it.
    findings_with_legacy = run_single_rule(
        layout, "EXIT_REACHABILITY", default_rule_config(min_door_width_m=0.85)
    )
    assert findings_with_legacy[0].status == "FAIL"
