from __future__ import annotations

import json
import uuid
from contextlib import nullcontext

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.app.access import require_project
from backend.app.db import connect
from backend.app.engine.diff import compare_revisions
from backend.app.engine.geometry import GeometryValidationError
from backend.app.engine.impact import build_revision_impact_trace
from backend.app.engine.profiles import get_demo_profile
from backend.app.engine.rules import (
    DEFERRED_DEMO_RULES,
    _derive_outcome,
    assess_layout,
    run_all_rules,
)
from backend.app.models.layout import (
    AssessmentResult,
    LayoutDocument,
    ProfileVersion,
    RuleEvaluation,
    RuleFinding,
)

router = APIRouter()
_CANONICAL_RUN_ALL_RULES = run_all_rules


class CompareRequest(BaseModel):
    layout_a_version_id: str | None = Field(default=None, min_length=1)
    layout_b_version_id: str | None = Field(default=None, min_length=1)
    profile_version_id: str | None = Field(default=None, min_length=1)


class CheckRequest(BaseModel):
    layout_version_id: str | None = Field(default=None, min_length=1)
    profile_version_id: str = Field(min_length=1)


class AnalysisRunRequest(BaseModel):
    profile_version_id: str = Field(min_length=1)


def _project(project_id: str):
    with connect() as db:
        row = db.execute(
            "SELECT * FROM projects WHERE project_id=?", (project_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Project not found")
    return row


def _version(project_id: str, version_id: str | None, label: str | None = None):
    with connect() as db:
        if version_id is None:
            if label is None:
                raise ValueError("A version label or ID is required")
            row = db.execute(
                "SELECT * FROM layout_versions WHERE project_id=? AND version_label=? ORDER BY rowid DESC LIMIT 1",
                (project_id, label),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM layout_versions WHERE project_id=? AND layout_version_id=?",
                (project_id, version_id),
            ).fetchone()
    if row is None:
        if version_id is None:
            raise HTTPException(422, f"Version {label} has not been uploaded")
        raise HTTPException(404, "Saved layout version not found in this project")
    if label and row["version_label"] != label:
        raise HTTPException(422, f"Expected a Version {label} layout")
    try:
        return LayoutDocument.model_validate_json(row["layout_json"])
    except ValueError as exc:
        raise HTTPException(422, f"Saved layout is invalid: {exc}") from exc


def _resolve_profile(profile_version_id: str) -> ProfileVersion:
    profile = get_demo_profile(profile_version_id)
    if profile is None:
        raise HTTPException(422, f"Unknown profile_version_id: {profile_version_id}")
    return profile


def _indeterminate(layout: LayoutDocument, message: str) -> RuleFinding:
    return RuleFinding(
        finding_id=uuid.uuid4(),
        finding_key=f"ENGINE:LAYOUT:{layout.layout_version_id}",
        rule_id="ENGINE",
        status="INDETERMINATE",
        severity="warning",
        affected_elements=[],
        measured_value=None,
        required_value=None,
        unit="m",
        pinch_point=None,
        evidence_geometry=[],
        evidence_metrics={},
        explanation=message,
        layout_version_id=layout.layout_version_id,
    )


def _execute_and_persist_assessment(
    project_id: str,
    layout: LayoutDocument,
    profile: ProfileVersion,
    *,
    allow_engine_fallback: bool = True,
    connection=None,
) -> dict:
    status = "COMPLETE"
    warnings = list(layout.warnings)
    assessment: AssessmentResult | None = None

    try:
        if run_all_rules is _CANONICAL_RUN_ALL_RULES:
            assessment = assess_layout(layout, profile)
            warnings = list(assessment.warnings)
        else:
            raw_results = run_all_rules(layout, profile)
            if raw_results and isinstance(raw_results[0], RuleEvaluation):
                evals = list(raw_results)
                findings = [f for ev in evals for f in ev.findings]
                assessment = AssessmentResult(
                    layout_version_id=layout.layout_version_id,
                    profile_version_id=profile.profile_version_id,
                    outcome=_derive_outcome(evals, warnings),
                    rule_evaluations=evals,
                    findings=findings,
                    warnings=warnings,
                )
            else:
                findings = list(raw_results)
                evals = []
                assessment = AssessmentResult(
                    layout_version_id=layout.layout_version_id,
                    profile_version_id=profile.profile_version_id,
                    outcome="INCOMPLETE_REVIEW",
                    rule_evaluations=evals,
                    findings=findings,
                    warnings=warnings,
                )
    except GeometryValidationError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except Exception as exc:
        if not allow_engine_fallback:
            raise HTTPException(500, detail=f"Rule analysis failed: {exc}") from exc
        fallback = _indeterminate(
            layout,
            f"Rule analysis could not be completed: {type(exc).__name__}: {exc}",
        )
        status = "INDETERMINATE"
        warnings.append("Rule engine failed; this result is not a safety pass.")
        assessment = AssessmentResult(
            layout_version_id=layout.layout_version_id,
            profile_version_id=profile.profile_version_id,
            outcome="INCOMPLETE_REVIEW",
            rule_evaluations=[],
            findings=[fallback],
            warnings=warnings,
        )

    if any(
        ev.status in {"INDETERMINATE", "NOT_EVALUATED"}
        for ev in assessment.rule_evaluations
    ):
        status = "INDETERMINATE"

    persisted_findings: list[RuleFinding] = []
    persisted_evals: list[RuleEvaluation] = []
    for ev in assessment.rule_evaluations:
        ev_findings = [
            f.model_copy(update={"finding_id": uuid.uuid4()}) for f in ev.findings
        ]
        persisted_findings.extend(ev_findings)
        persisted_evals.append(ev.model_copy(update={"findings": ev_findings}))

    if not persisted_evals and assessment.findings:
        persisted_findings = [
            f.model_copy(update={"finding_id": uuid.uuid4()})
            for f in assessment.findings
        ]

    persisted_assessment = assessment.model_copy(
        update={"rule_evaluations": persisted_evals, "findings": persisted_findings}
    )

    run_id = str(uuid.uuid4())
    with nullcontext(connection) if connection is not None else connect() as db:
        db.execute(
            "UPDATE projects SET profile_version_id=?, rule_config_json=? WHERE project_id=?",
            (
                profile.profile_version_id,
                profile.rule_config.model_dump_json(),
                project_id,
            ),
        )
        db.execute(
            "INSERT INTO analysis_runs VALUES(?,?,?,?,?,?,CURRENT_TIMESTAMP)",
            (
                run_id,
                project_id,
                persisted_assessment.layout_version_id,
                persisted_assessment.profile_version_id,
                persisted_assessment.outcome,
                persisted_assessment.model_dump_json(),
            ),
        )
        for ev in persisted_assessment.rule_evaluations:
            db.execute(
                "INSERT INTO rule_evaluations VALUES(?,?,?,?,?,CURRENT_TIMESTAMP)",
                (
                    str(uuid.uuid4()),
                    run_id,
                    ev.rule_id,
                    ev.status,
                    ev.model_dump_json(),
                ),
            )
        for persisted in persisted_findings:
            db.execute(
                "INSERT INTO rule_findings(finding_id, finding_key, project_id, layout_version_id, run_id, finding_json, created_at) VALUES(?,?,?,?,?,?,CURRENT_TIMESTAMP)",
                (
                    str(persisted.finding_id),
                    persisted.finding_key,
                    project_id,
                    persisted.layout_version_id,
                    run_id,
                    persisted.model_dump_json(),
                ),
            )

    return {
        "run_id": run_id,
        "status": status,
        **persisted_assessment.model_dump(mode="json"),
        "enabled_rule_ids": [e.rule_id for e in persisted_assessment.rule_evaluations],
        "deferred_rule_ids": [
            rid
            for rid in DEFERRED_DEMO_RULES
            if rid not in {e.rule_id for e in persisted_assessment.rule_evaluations}
        ],
    }


@router.post("/projects/{project_id}/compare")
def compare_project(project_id: str, payload: CompareRequest | None = None):
    project = _project(project_id)
    request = payload or CompareRequest()
    try:
        layout_a = _version(project_id, request.layout_a_version_id, "A")
        layout_b = _version(project_id, request.layout_b_version_id, "B")

    except (GeometryValidationError, ValueError) as exc:
        raise HTTPException(422, f"Could not compare layouts: {exc}") from exc
    profile_version_id = request.profile_version_id or project["profile_version_id"]
    if not profile_version_id:
        raise HTTPException(
            422, "A profile_version_id is required for a full revision review"
        )
    if (
        project["profile_version_id"]
        and project["profile_version_id"] != profile_version_id
    ):
        raise HTTPException(
            422,
            f"Requested profile_version_id '{profile_version_id}' does not match the project's selected profile.",
        )
    profile = _resolve_profile(profile_version_id)
    try:
        diff = compare_revisions(
            layout_a, layout_b, profile.geometry_config.revision_diff_epsilon_m
        )
    except (GeometryValidationError, ValueError) as exc:
        raise HTTPException(422, f"Could not compare layouts: {exc}") from exc
    impact_trace = build_revision_impact_trace(layout_a, layout_b, diff, profile)
    # The impact trace explains scope; it never skips rules. Run and persist the
    # complete enabled assessment for the proposed/current plan.
    assessment = _execute_and_persist_assessment(project_id, layout_b, profile)
    diff_id = str(uuid.uuid4())
    with connect() as db:
        db.execute(
            "INSERT INTO revision_diffs(diff_id, project_id, layout_a_version_id, layout_b_version_id, diff_json, impact_trace_json) VALUES(?,?,?,?,?,?)",
            (
                diff_id,
                project_id,
                diff.layout_a_version_id,
                diff.layout_b_version_id,
                diff.model_dump_json(),
                impact_trace.model_dump_json(),
            ),
        )
    return {
        "diff_id": diff_id,
        **diff.model_dump(mode="json"),
        "impact_trace": impact_trace.model_dump(mode="json"),
        "assessment": assessment,
        "baseline": assess_layout(layout_a, profile).model_dump(mode="json"),
    }


@router.post("/revision-comparisons")
def compare_layout_versions(payload: CompareRequest):
    """Canonical comparison route; project-scoped route remains for compatibility."""
    if not payload.layout_a_version_id or not payload.layout_b_version_id:
        raise HTTPException(
            422, "layout_a_version_id and layout_b_version_id are required"
        )
    if not payload.profile_version_id:
        raise HTTPException(
            422, "profile_version_id is required for a full revision review"
        )
    with connect() as db:
        rows = db.execute(
            "SELECT layout_version_id, project_id FROM layout_versions WHERE layout_version_id IN (?, ?)",
            (payload.layout_a_version_id, payload.layout_b_version_id),
        ).fetchall()
    project_ids = {row["project_id"] for row in rows}
    if len(rows) != 2:
        raise HTTPException(404, "One or both saved layout versions were not found")
    if len(project_ids) != 1:
        raise HTTPException(422, "Both layout versions must belong to the same project")
    project_id = next(iter(project_ids))
    require_project(project_id)
    return compare_project(project_id, payload)


@router.post("/projects/{project_id}/check")
def check_project(project_id: str, payload: CheckRequest):
    _project(project_id)
    layout = _version(
        project_id,
        payload.layout_version_id,
        "B" if payload.layout_version_id is None else None,
    )
    profile = _resolve_profile(payload.profile_version_id)
    return _execute_and_persist_assessment(project_id, layout, profile)


@router.post("/layouts/{layout_version_id}/analysis-runs")
def run_layout_analysis(layout_version_id: str, payload: AnalysisRunRequest):
    with connect() as db:
        row = db.execute(
            "SELECT project_id, layout_json FROM layout_versions WHERE layout_version_id=?",
            (layout_version_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Saved layout version not found")
    try:
        layout = LayoutDocument.model_validate_json(row["layout_json"])
    except ValueError as exc:
        raise HTTPException(422, f"Saved layout is invalid: {exc}") from exc
    profile = _resolve_profile(payload.profile_version_id)
    return _execute_and_persist_assessment(
        row["project_id"],
        layout,
        profile,
        allow_engine_fallback=False,
    )


@router.get("/projects/{project_id}/findings")
def get_findings(
    project_id: str, layout_version_id: str | None = None, run_id: str | None = None
):
    _project(project_id)
    with connect() as db:
        if (
            layout_version_id
            and not db.execute(
                "SELECT 1 FROM layout_versions WHERE project_id=? AND layout_version_id=?",
                (project_id, layout_version_id),
            ).fetchone()
        ):
            raise HTTPException(404, "Saved layout version not found in this project")
        run = db.execute(
            """SELECT run_id,assessment_json FROM analysis_runs WHERE project_id=?
            AND (? IS NULL OR layout_version_id=?) AND (? IS NULL OR run_id=?) ORDER BY rowid DESC LIMIT 1""",
            (project_id, layout_version_id, layout_version_id, run_id, run_id),
        ).fetchone()
        if run_id and not run:
            raise HTTPException(404, "Assessment not found")
        return {
            "project_id": project_id,
            "run_id": run[0] if run else None,
            "findings": json.loads(run[1])["findings"] if run else [],
        }


@router.get("/projects/{project_id}/history")
def history(project_id: str, offset: int = 0):
    with connect() as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT run_id,layout_version_id,profile_version_id,outcome,created_at FROM analysis_runs WHERE project_id=? ORDER BY rowid DESC LIMIT 50 OFFSET ?",
                (project_id, max(offset, 0)),
            )
        ]
