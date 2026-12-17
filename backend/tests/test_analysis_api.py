from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.engine.profiles import SAFEREV_DEMO_ILLUSTRATIVE_V1
from backend.app.main import app
from backend.app.models.layout import LayoutDocument
from backend.app.routers.analysis import (
    CheckRequest,
    CompareRequest,
    check_project,
    compare_project,
    get_findings,
)
from backend.app.routers.projects import (
    LayoutUpload,
    ProjectCreate,
    create_project,
    upload_layout,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "api.sqlite3")
    db.init_db()
    return create_project(
        ProjectCreate(
            name="api-test",
            profile_version_id=SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id,
        )
    )["project_id"]


def _upload(project_id: str, filename: str, version_label: str | None = None) -> dict:
    layout = LayoutDocument.model_validate_json(
        (ROOT / "fixtures/layouts" / filename).read_text(encoding="utf-8-sig")
    )
    label = version_label or ("A" if layout.version_label == "A" else "B")
    return upload_layout(project_id, LayoutUpload(version_label=label, layout_document=layout))


def test_upload_compare_check_and_findings_round_trip(project):
    saved_a = _upload(project, "c03_vA.json")
    saved_b = _upload(project, "c03_vB.json")

    comparison = compare_project(project, None)
    assert comparison["layout_a_version_id"] == saved_a["layout_version_id"]
    assert comparison["layout_b_version_id"] == saved_b["layout_version_id"]
    assert any(change["before_element_id"] == "FURN-012" for change in comparison["changes"])
    assert "FURN-012" in comparison["impact_trace"]["changed_element_ids"]
    assert {
        item["rule_id"] for item in comparison["impact_trace"]["potentially_affected_rules"]
    } >= {"R03", "R04", "R07"}
    assert "Every enabled applicable rule" in comparison["impact_trace"]["full_evaluation_note"]
    assert [item["rule_id"] for item in comparison["assessment"]["rule_evaluations"]] == [
        "R01",
        "R02",
        "R03",
        "R04",
        "R07",
    ]

    checked = check_project(
        project,
        CheckRequest(profile_version_id=SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id),
    )
    assert checked["status"] == "COMPLETE"
    assert checked["layout_version_id"] == saved_b["layout_version_id"]
    assert {finding["status"] for finding in checked["findings"]} >= {"FAIL"}
    assert all(finding["finding_id"] for finding in checked["findings"])

    loaded = get_findings(project, saved_b["layout_version_id"])
    # Revision comparison performs its own complete assessment, so the project
    # finding endpoint also contains the comparison-run findings. It must include
    # the explicit check run, while preserving earlier run history.
    assert {
        f["finding_id"] for f in checked["findings"]
    } <= {f["finding_id"] for f in loaded["findings"]}


def test_compare_requires_both_saved_versions(project):
    with pytest.raises(HTTPException) as error:
        compare_project(project, CompareRequest())
    assert error.value.status_code == 422


def test_layout_versions_are_immutable_and_duplicate_ids_conflict(project):
    _upload(project, "c03_vA.json")
    layout = LayoutDocument.model_validate_json(
        (ROOT / "fixtures/layouts/c03_vA.json").read_text(encoding="utf-8-sig")
    )
    with pytest.raises(HTTPException) as error:
        upload_layout(project, LayoutUpload(version_label="A", layout_document=layout))
    assert error.value.status_code == 409


def test_single_plan_upload_and_check_without_compare(project):
    saved_b = _upload(project, "c03_vB.json", version_label="B")
    assert saved_b["version_label"] == "B"

    checked = check_project(
        project,
        CheckRequest(
            layout_version_id=saved_b["layout_version_id"],
            profile_version_id=SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id,
        ),
    )
    assert checked["status"] == "COMPLETE"
    assert checked["layout_version_id"] == saved_b["layout_version_id"]
    assert any(f["status"] == "FAIL" for f in checked["findings"])


def test_missing_project_returns_404(project):
    for operation in (
        lambda: compare_project("missing-project", None),
        lambda: check_project(
            "missing-project",
            CheckRequest(profile_version_id=SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id),
        ),
        lambda: get_findings("missing-project"),
    ):
        with pytest.raises(HTTPException) as error:
            operation()
        assert error.value.status_code == 404


def test_rule_engine_failure_is_saved_as_indeterminate(project, monkeypatch):
    _upload(project, "c03_vB.json")

    def fail_engine(*_args, **_kwargs):
        raise RuntimeError("simulated engine failure")

    monkeypatch.setattr("backend.app.routers.analysis.run_all_rules", fail_engine)
    result = check_project(
        project,
        CheckRequest(profile_version_id=SAFEREV_DEMO_ILLUSTRATIVE_V1.profile_version_id),
    )
    assert result["status"] == "INDETERMINATE"


def test_check_endpoint_requires_explicit_profile_version_id(project):
    _upload(project, "c03_vB.json")
    client = TestClient(app)
    project = client.post("/api/v1/projects",json={"name":"Profile validation"}).json()["project_id"]
    missing_profile = client.post(f"/api/v1/projects/{project}/check", json={})
    assert missing_profile.status_code == 422

    unknown_profile = client.post(
        f"/api/v1/projects/{project}/check",
        json={"profile_version_id": "unknown-profile"},
    )
    assert unknown_profile.status_code == 422


def test_all_step_four_routes_are_mounted():
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/layouts" in paths
    assert "/api/v1/projects/{project_id}/compare" in paths
    assert "/api/v1/projects/{project_id}/check" in paths
    assert "/api/v1/projects/{project_id}/findings" in paths
