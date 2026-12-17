from __future__ import annotations

from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from backend.app import db
from backend.app.ai.agnes_client import AgnesProposalResponse
from backend.app.engine.applier import apply_proposal
from backend.app.engine.profiles import get_demo_profile
from backend.app.engine.rules import assess_layout
from backend.app.engine.verifier import (
    evaluate_assessment_verification,
    preserve_r07_target_pair,
)
from backend.app.main import app
from backend.app.models.layout import (
    AssessmentResult,
    LayoutDocument,
    RuleEvaluation,
    RuleFinding,
    RuleSubjectResult,
)
from backend.app.models.verification import ProposalAction
from backend.app.routers.verification import get_agnes_client

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "layouts"
PROFILE_ID = "saferev-demo-illustrative-v1"


def _corridor_finding(corridor_id: str, status: str, version_id: str) -> RuleFinding:
    return RuleFinding(
        finding_id=UUID(int=(1 if corridor_id == "CORR-A" else 2)),
        finding_key=f"CORRIDOR_CLEARANCE:{corridor_id}",
        rule_id="R04",
        status=status,  # type: ignore[arg-type]
        severity="critical" if status == "FAIL" else "info",
        affected_elements=[corridor_id],
        measured_value=0.2 if status == "FAIL" else 2.0,
        required_value=1.2,
        unit="m",
        pinch_point=None,
        evidence_geometry=[],
        evidence_metrics={},
        explanation=f"{corridor_id} result is {status}.",
        layout_version_id=version_id,
    )


def _two_corridor_assessment(
    *, version_id: str, corridor_a: str, corridor_b: str
) -> AssessmentResult:
    findings = [
        _corridor_finding("CORR-A", corridor_a, version_id),
        _corridor_finding("CORR-B", corridor_b, version_id),
    ]
    r04 = RuleEvaluation(
        rule_id="R04",
        status="FAIL" if "FAIL" in {corridor_a, corridor_b} else "PASS",
        not_evaluated_reason=None,
        findings=findings,
        subject_results=[
            RuleSubjectResult(
                subject_id="CORR-A",
                status=corridor_a,  # type: ignore[arg-type]
                finding_keys=["CORRIDOR_CLEARANCE:CORR-A"],
            ),
            RuleSubjectResult(
                subject_id="CORR-B",
                status=corridor_b,  # type: ignore[arg-type]
                finding_keys=["CORRIDOR_CLEARANCE:CORR-B"],
            ),
        ],
    )
    other_rules = [
        RuleEvaluation(
            rule_id=rule_id,
            status="PASS",
            not_evaluated_reason=None,
            findings=[],
            subject_results=[RuleSubjectResult(subject_id="LAYOUT", status="PASS", finding_keys=[])],
        )
        for rule_id in ("R01", "R02", "R03")
    ]
    # An unchanged unknown in another rule remains visible but does not block
    # a Corridor A proposal because R07 is outside the R04 dependency set.
    r07 = RuleEvaluation(
        rule_id="R07",
        status="NOT_EVALUATED",
        not_evaluated_reason="No configured equipment profile.",
        findings=[],
        subject_results=[],
    )
    evaluations = [*other_rules, r04, r07]
    return AssessmentResult(
        layout_version_id=version_id,
        profile_version_id=PROFILE_ID,
        outcome="HIGH_EGRESS_VIOLATION",
        rule_evaluations=evaluations,
        findings=[finding for evaluation in evaluations for finding in evaluation.findings],
        warnings=[],
    )


def test_corridor_subject_can_resolve_while_another_corridor_still_fails():
    before = _two_corridor_assessment(version_id="before", corridor_a="FAIL", corridor_b="FAIL")
    after = _two_corridor_assessment(version_id="after", corridor_a="PASS", corridor_b="FAIL")

    result = evaluate_assessment_verification(
        "CORRIDOR_CLEARANCE:CORR-A", before, after, "working-copy"
    )

    assert result.status == "RESOLVED"
    assert result.after_fail_keys == ["CORRIDOR_CLEARANCE:CORR-B"]
    assert result.relevant_indeterminate_keys == []


def test_new_uncertainty_blocks_resolution():
    before = _two_corridor_assessment(version_id="before", corridor_a="FAIL", corridor_b="FAIL")
    after = _two_corridor_assessment(
        version_id="after", corridor_a="PASS", corridor_b="INDETERMINATE"
    )

    result = evaluate_assessment_verification(
        "CORRIDOR_CLEARANCE:CORR-A", before, after, "working-copy"
    )

    assert result.status == "INDETERMINATE"
    assert result.after_fail_keys == []
    assert result.relevant_indeterminate_keys == ["CORRIDOR_CLEARANCE:CORR-B"]


def _scn10_layout() -> LayoutDocument:
    return LayoutDocument.model_validate_json(
        (FIXTURES / "scn10_regression_b.json").read_text(encoding="utf-8-sig")
    )


def test_r07_route_reassociation_is_a_regression_and_original_pair_is_kept():
    profile = get_demo_profile(PROFILE_ID)
    assert profile is not None
    layout = _scn10_layout()
    before = assess_layout(layout, profile)
    target = "EXIT_OBSTRUCTION:ROUTE-A:FURN-012"
    assert target in {f.finding_key for f in before.findings if f.status == "FAIL"}

    applied = apply_proposal(
        layout,
        ProposalAction(action="move_element", element_id="FURN-012", dx=4.0, dy=0.0),
    )
    assert applied.valid and applied.working_copy is not None
    after = assess_layout(applied.working_copy, profile)
    after = preserve_r07_target_pair(target, applied.working_copy, before, after, profile)
    result = evaluate_assessment_verification(target, before, after)

    subject = next(
        item
        for item in next(ev for ev in after.rule_evaluations if ev.rule_id == "R07").subject_results
        if item.subject_id == "ROUTE-A:FURN-012"
    )
    assert subject.status == "PASS"
    assert "EXIT_OBSTRUCTION:ROUTE-B:FURN-012" in {
        f.finding_key for f in after.findings if f.status == "FAIL"
    }
    assert result.status == "REGRESSION"
    assert "EXIT_OBSTRUCTION:ROUTE-B:FURN-012" in result.new_fail_keys


def test_r07_removal_preserves_original_pair_as_pass():
    profile = get_demo_profile(PROFILE_ID)
    assert profile is not None
    layout = _scn10_layout()
    before = assess_layout(layout, profile)
    target = "EXIT_OBSTRUCTION:ROUTE-A:FURN-012"

    applied = apply_proposal(
        layout,
        ProposalAction(action="remove_element", element_id="FURN-012"),
    )
    assert applied.valid and applied.working_copy is not None
    after = assess_layout(applied.working_copy, profile)
    after = preserve_r07_target_pair(target, applied.working_copy, before, after, profile)
    result = evaluate_assessment_verification(target, before, after)

    subject = next(
        item
        for item in next(ev for ev in after.rule_evaluations if ev.rule_id == "R07").subject_results
        if item.subject_id == "ROUTE-A:FURN-012"
    )
    assert subject.status == "PASS"
    assert result.status == "RESOLVED"


@pytest.fixture()
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "scn10.sqlite3")
    db.init_db()
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def test_seeded_scn10_route_runs_without_calling_live_agnes(isolated_database):
    class AgnesMustNotRun:
        def propose_fix(self, *args, **kwargs):
            raise AssertionError("The seeded regression must not call the live Agnes API")

    app.dependency_overrides[get_agnes_client] = lambda: AgnesMustNotRun()
    client = TestClient(app)
    profile_id = PROFILE_ID
    project = client.post(
        "/api/v1/projects",
        json={"name": "Seeded SCN-10", "profile_version_id": profile_id},
    )
    assert project.status_code == 201
    project_id = project.json()["project_id"]
    layout = _scn10_layout()
    upload = client.post(
        f"/api/v1/projects/{project_id}/layouts",
        json={"version_label": "B", "layout_document": layout.model_dump(mode="json")},
    )
    assert upload.status_code == 201
    layout_version_id = upload.json()["layout_version_id"]

    response = client.post(
        "/api/v1/agnes/runs",
        json={
            "layout_version_id": layout_version_id,
            "target_finding_key": "CORRIDOR_CLEARANCE:CORR-A",
            "objective": "Clear Corridor A without blocking another exit route",
            "profile_version_id": profile_id,
            "demo_seed": "scn-10-regression",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["seeded_demo"] is True
    assert len(body["attempts"]) == 1
    assert body["result"] is not None, body["attempts"]
    assert body["result"]["verification"]["status"] == "REGRESSION"
    assert "EXIT_OBSTRUCTION:ROUTE-B:FURN-012" in body["result"]["verification"]["new_fail_keys"]
    assert body["result"]["verification"]["target_finding_key"] == "CORRIDOR_CLEARANCE:CORR-A"
    assert body["result"]["after_assessment"]["rule_evaluations"]


def test_agnes_retries_from_best_safe_copy_and_rejects_early_removal(isolated_database):
    class AgnesSequence:
        def __init__(self):
            self.proposals = [
                ProposalAction(
                    action="remove_element", element_id="FURN-012", reason="Remove obstruction"
                ),
                ProposalAction(
                    action="move_element",
                    element_id="FURN-012",
                    dx=-1.5,
                    dy=0.0,
                    reason="Move it away from the route",
                ),
                ProposalAction(
                    action="move_element",
                    element_id="FURN-012",
                    dx=-5.0,
                    dy=0.0,
                    reason="Move it fully into Room A",
                ),
            ]
            self.context_layout_ids: list[str] = []

        def propose_fix(self, context, **_kwargs):
            self.context_layout_ids.append(context.layout_version_id)
            return AgnesProposalResponse(proposal=self.proposals.pop(0))

    agnes = AgnesSequence()
    app.dependency_overrides[get_agnes_client] = lambda: agnes
    client = TestClient(app)
    project = client.post(
        "/api/v1/projects",
        json={"name": "Retry Working Copy", "profile_version_id": PROFILE_ID},
    )
    assert project.status_code == 201
    project_id = project.json()["project_id"]
    layout = _scn10_layout()
    upload = client.post(
        f"/api/v1/projects/{project_id}/layouts",
        json={"version_label": "B", "layout_document": layout.model_dump(mode="json")},
    )
    assert upload.status_code == 201

    response = client.post(
        "/api/v1/agnes/runs",
        json={
            "layout_version_id": upload.json()["layout_version_id"],
            "target_finding_key": "CORRIDOR_CLEARANCE:CORR-A",
            "objective": "Clear Corridor A while keeping the exit route clear",
            "profile_version_id": PROFILE_ID,
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert [attempt["status"] for attempt in body["attempts"]] == [
        "INVALID_PROPOSAL",
        "UNRESOLVED",
        "RESOLVED",
    ]
    assert "move or rotation must be tried first" in body["attempts"][0]["feedback"]
    assert agnes.context_layout_ids[0] == agnes.context_layout_ids[1]
    assert agnes.context_layout_ids[2] != agnes.context_layout_ids[1]
    assert body["result"]["verification"]["status"] == "RESOLVED"
    moved = next(
        element
        for element in body["result"]["working_copy"]["elements"]
        if element["id"] == "FURN-012"
    )
    xs = [point[0] for ring in moved["geometry"]["coordinates"] for point in ring]
    assert min(xs) == pytest.approx(1.5)
    assert max(xs) == pytest.approx(3.0)


def test_worsening_existing_corridor_failure_blocks_adoption():
    before = _two_corridor_assessment(version_id="before", corridor_a="FAIL", corridor_b="FAIL")
    after = _two_corridor_assessment(version_id="after", corridor_a="PASS", corridor_b="FAIL")
    before.findings[1].measured_value = 0.2
    after.findings[1].measured_value = 0.01
    result = evaluate_assessment_verification("CORRIDOR_CLEARANCE:CORR-A", before, after)
    assert result.status == "REGRESSION"
    assert result.new_fail_keys == []
    assert result.worsened_findings[0]["after"] == 0.01
