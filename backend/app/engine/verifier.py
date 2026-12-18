from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from shapely.ops import nearest_points

from backend.app.engine.applier import apply_proposal
from backend.app.engine.geometry import to_shapely
from backend.app.models.layout import (
    AssessmentResult,
    FindingEvidenceGeometry,
    GeometrySpec,
    LayoutDocument,
    ProfileVersion,
    RuleConfig,
    RuleEvaluation,
    RuleFinding,
    RuleSubjectResult,
)
from backend.app.models.verification import ProposalAction, VerificationResult

RulesRunner = Callable[[LayoutDocument, RuleConfig], list[RuleFinding]]

# Explicit rule-specific improvement directions for numeric measured_value.
# Rules absent from this mapping (e.g. boolean reachability) are never marked
# PARTIALLY_RESOLVED.
IMPROVEMENT_DIRECTION: dict[str, Literal["higher", "lower"]] = {
    "CORRIDOR_CLEARANCE": "higher",
    "EXIT_OBSTRUCTION": "higher",
    "R04": "higher",
    "R05": "lower",
    "R06": "lower",
    "EXT": "lower",
    "HEADS": "lower",
    "R07": "higher",
}

_IMPROVEMENT_EPSILON = 1e-9


def _find_by_key(findings: list[RuleFinding], finding_key: str) -> RuleFinding | None:
    return next((f for f in findings if f.finding_key == finding_key), None)


def _measured_value_improved(
    before_finding: RuleFinding | None,
    after_finding: RuleFinding | None,
) -> bool:
    if before_finding is None or after_finding is None:
        return False
    direction = IMPROVEMENT_DIRECTION.get(after_finding.rule_id)
    if direction is None:
        return False
    if before_finding.measured_value is None or after_finding.measured_value is None:
        return False
    if direction == "higher":
        return (
            after_finding.measured_value
            > before_finding.measured_value + _IMPROVEMENT_EPSILON
        )
    return (
        after_finding.measured_value
        < before_finding.measured_value - _IMPROVEMENT_EPSILON
    )


_FINDING_RULE_IDS: dict[str, str] = {
    "CORRIDOR_CLEARANCE": "R04",
    "EXIT_OBSTRUCTION": "R07",
    "EXIT_REACHABILITY": "R03",
    "UNITS_VALIDATION": "R01",
    "GEOMETRY_VALIDATION": "R02",
}

_DEPENDENCIES: dict[str, set[str]] = {
    "R01": {"R01"},
    "R02": {"R01", "R02"},
    "R03": {"R01", "R02", "R03"},
    "R04": {"R01", "R02", "R04"},
    "R07": {"R01", "R02", "R07"},
}


def _key_parts(finding_key: str) -> tuple[str, list[str]]:
    rule, *parts = finding_key.split(":")
    return _FINDING_RULE_IDS.get(rule, rule), parts


def _target_subject_id(finding_key: str) -> str | None:
    rule_id, parts = _key_parts(finding_key)
    if rule_id == "R01":
        return "LAYOUT"
    if rule_id == "R02":
        # R02 keys include an issue code after the element ID.
        return parts[0] if parts else None
    if rule_id == "R03":
        return parts[0] if parts else None
    if rule_id == "R04":
        return parts[0] if parts else None
    if rule_id == "R07" and len(parts) >= 2:
        return f"{parts[0]}:{parts[1]}"
    return None


def _rule_evaluation(
    assessment: AssessmentResult, rule_id: str
) -> RuleEvaluation | None:
    return next(
        (ev for ev in assessment.rule_evaluations if ev.rule_id == rule_id), None
    )


def _subject_result(
    evaluation: RuleEvaluation | None, subject_id: str | None
) -> RuleSubjectResult | None:
    if evaluation is None or subject_id is None:
        return None
    return next(
        (s for s in evaluation.subject_results if s.subject_id == subject_id), None
    )


def _finding_keys(assessment: AssessmentResult, status: str) -> set[str]:
    return {f.finding_key for f in assessment.findings if f.status == status}


def _indeterminate_keys(assessment: AssessmentResult) -> set[str]:
    keys = {f.finding_key for f in assessment.findings if f.status == "INDETERMINATE"}
    for evaluation in assessment.rule_evaluations:
        if evaluation.status == "NOT_EVALUATED":
            keys.add(evaluation.rule_id)
    return keys


def _relevant_indeterminacy(
    before: AssessmentResult,
    after: AssessmentResult,
    target_rule_id: str,
    target_subject_id: str | None,
) -> set[str]:
    """Return new or target-relevant uncertainty, ignoring unchanged unrelated unknowns."""
    before_unknown = _indeterminate_keys(before)
    after_unknown = _indeterminate_keys(after)
    new_unknown = after_unknown - before_unknown
    relevant_rules = set(_DEPENDENCIES.get(target_rule_id, {target_rule_id})) | {
        "STUDY",
        "R05",
        "R06",
        "EXT",
        "HEADS",
    }
    relevant: set[str] = set()

    for evaluation in after.rule_evaluations:
        if evaluation.rule_id not in relevant_rules:
            continue
        if evaluation.status == "NOT_EVALUATED":
            before_eval = _rule_evaluation(before, evaluation.rule_id)
            if evaluation.rule_id != target_rule_id and (
                before_eval is None or before_eval.status != "NOT_EVALUATED"
            ):
                relevant.add(evaluation.rule_id)
            continue
        for finding in evaluation.findings:
            if finding.status != "INDETERMINATE":
                continue
            if evaluation.rule_id == target_rule_id:
                # A sibling room/corridor/route can remain uncertain without
                # blocking a different target subject that was checked PASS.
                finding_is_target = (
                    target_subject_id is not None
                    and _target_subject_id(finding.finding_key) == target_subject_id
                )
                if finding_is_target:
                    relevant.add(finding.finding_key)
            elif finding.finding_key in new_unknown:
                relevant.add(finding.finding_key)

    # Missing/unevaluated target results are handled separately as target uncertainty.
    return relevant | new_unknown


def worsening(before, after):
    by_key = {f.finding_key: f for f in before if f.status == "FAIL"}
    levels = {"info": 0, "warning": 1, "medium": 2, "high": 3, "critical": 4}
    changes = []
    for f in after:
        old = by_key.get(f.finding_key)
        if (
            old
            and f.status == "FAIL"
            and (
                _measured_value_improved(f, old)
                or levels.get(f.severity.lower(), 0)
                > levels.get(old.severity.lower(), 0)
            )
        ):
            changes.append(
                {
                    "key": f.finding_key,
                    "before": old.measured_value,
                    "after": f.measured_value,
                    "unit": f.unit,
                    "before_severity": old.severity,
                    "after_severity": f.severity,
                }
            )
    return changes


def evaluate_assessment_verification(
    target_finding_key: str,
    before_assessment: AssessmentResult,
    after_assessment: AssessmentResult,
    working_copy_version_id: str | None = None,
) -> VerificationResult:
    """Verify a proposal using complete rule evaluations and target subject results."""
    target_rule_id, _ = _key_parts(target_finding_key)
    subject_id = _target_subject_id(target_finding_key)
    before_eval = _rule_evaluation(before_assessment, target_rule_id)
    after_eval = _rule_evaluation(after_assessment, target_rule_id)
    before_subject = _subject_result(before_eval, subject_id)
    after_subject = _subject_result(after_eval, subject_id)
    before_indeterminate = _indeterminate_keys(before_assessment)
    after_indeterminate = _indeterminate_keys(after_assessment)
    relevant_unknown = _relevant_indeterminacy(
        before_assessment, after_assessment, target_rule_id, subject_id
    )
    before_fails = _finding_keys(before_assessment, "FAIL")
    after_fails = _finding_keys(after_assessment, "FAIL")
    new_fail_keys = sorted(after_fails - before_fails)
    before_fail_list = sorted(before_fails)
    after_fail_list = sorted(after_fails)
    after_target_fails = target_finding_key in after_fails

    worse = worsening(before_assessment.findings, after_assessment.findings)

    def result(
        status: str,
        summary: str,
        indeterminate: set[str] | None = None,
    ) -> VerificationResult:
        relevant = set(relevant_unknown)
        relevant.update(indeterminate or set())
        return VerificationResult(
            status=status,  # type: ignore[arg-type]
            target_finding_key=target_finding_key,
            target_subject_id=subject_id or "UNKNOWN",
            before_fail_keys=before_fail_list,
            after_fail_keys=after_fail_list,
            new_fail_keys=new_fail_keys,
            worsened_findings=worse,
            before_indeterminate_keys=sorted(before_indeterminate),
            after_indeterminate_keys=sorted(after_indeterminate),
            relevant_indeterminate_keys=sorted(relevant),
            # Retained as a compatibility field for the current UI and saved reports.
            indeterminate_keys=sorted(relevant),
            working_copy_version_id=working_copy_version_id,
            summary=summary,
        )

    if before_eval is None or before_subject is None:
        return result(
            "INDETERMINATE",
            "The target rule or subject was not evaluated in the baseline.",
            {target_finding_key},
        )
    if target_finding_key not in before_fails:
        return result(
            "UNRESOLVED",
            "The selected target was not a failing finding in the baseline.",
        )
    if after_eval is None or after_subject is None:
        return result(
            "INDETERMINATE",
            "The target rule or subject is missing from the proposed-plan assessment.",
            {target_finding_key},
        )
    if after_subject.status in {"INDETERMINATE", "NOT_EVALUATED"}:
        keys = set(after_subject.finding_keys) or {target_finding_key}
        return result(
            "INDETERMINATE",
            "The target subject could not be confirmed after the proposal.",
            keys,
        )
    if (
        after_subject.status == "NOT_APPLICABLE"
        and before_subject.status != "NOT_APPLICABLE"
    ):
        return result(
            "INDETERMINATE",
            "The target subject became not applicable and cannot be called resolved.",
            {target_finding_key},
        )

    if worse:
        return result("REGRESSION", "An existing failure worsened.")
    if relevant_unknown:
        return result(
            "INDETERMINATE",
            "Relevant checks remain indeterminate after the proposal.",
            relevant_unknown,
        )
    if new_fail_keys:
        return result(
            "REGRESSION",
            f"New failing finding(s) introduced: {', '.join(new_fail_keys)}",
        )
    if not after_target_fails and after_subject.status == "PASS":
        return result(
            "RESOLVED",
            f"Target subject {subject_id or target_finding_key} passed with no new failures.",
        )

    before_target = _find_by_key(before_assessment.findings, target_finding_key)
    after_target = _find_by_key(after_assessment.findings, target_finding_key)
    if _measured_value_improved(before_target, after_target):
        return result(
            "PARTIALLY_RESOLVED",
            f"Target finding {target_finding_key} improved from {before_target.measured_value} to {after_target.measured_value}.",
        )
    return result(
        "UNRESOLVED", f"Target finding {target_finding_key} remains unresolved."
    )


def preserve_r07_target_pair(
    target_finding_key: str,
    after_layout: LayoutDocument,
    before_assessment: AssessmentResult,
    after_assessment: AssessmentResult,
    profile: ProfileVersion,
) -> AssessmentResult:
    """Keep the original R07 route/obstacle subject evaluable after edits.

    The ordinary R07 run associates each obstacle with its nearest route. Proposal
    verification additionally evaluates the original target pair, so a changed
    nearest-route association cannot make the target disappear and look resolved.
    """
    rule_id, parts = _key_parts(target_finding_key)
    if rule_id != "R07" or len(parts) != 2:
        return after_assessment
    route_id, obstacle_id = parts
    subject_id = f"{route_id}:{obstacle_id}"
    before_eval = _rule_evaluation(before_assessment, "R07")
    if _subject_result(before_eval, subject_id) is None:
        return after_assessment
    after_eval = _rule_evaluation(after_assessment, "R07")
    if after_eval is None:
        return after_assessment

    route = next(
        (
            e
            for e in after_layout.elements
            if e.id == route_id and e.type in {"exit_route", "exit"}
        ),
        None,
    )
    before_target = _find_by_key(before_assessment.findings, target_finding_key)
    if route is None:
        status = "INDETERMINATE"
        measured = None
        explanation = (
            "The original exit route or exit is missing from the proposed plan."
        )
        evidence = before_target.evidence_geometry if before_target else []
    else:
        obstacle = next(
            (
                e
                for e in after_layout.elements
                if e.id == obstacle_id and e.type in {"furniture", "equipment"}
            ),
            None,
        )
        if obstacle is None:
            status = "PASS"
            measured = None
            explanation = "The target obstacle was removed; its original route/obstacle pair is resolved."
            evidence = []
        else:
            route_geom = to_shapely(route.geometry)
            obstacle_geom = to_shapely(obstacle.geometry)
            measured = float(route_geom.distance(obstacle_geom))
            buffer_m = profile.rule_config.exit_route_buffer_m
            if buffer_m is None:
                # NOT_EVALUATED belongs to RuleEvaluation, while a subject
                # finding can only be PASS/FAIL/INDETERMINATE.
                status = "INDETERMINATE"
                explanation = "The profile has no configured exit-route buffer."
            else:
                status = "FAIL" if measured <= buffer_m else "PASS"
                explanation = (
                    f"Original target route distance is {measured:.3f} m; "
                    f"configured illustrative buffer is {buffer_m:.3f} m."
                )
            p_route, p_obstacle = nearest_points(route_geom, obstacle_geom)
            evidence = [
                FindingEvidenceGeometry(
                    role="clearance_segment",
                    geometry=GeometrySpec(
                        kind="linestring",
                        coordinates=[
                            [round(float(p_route.x), 4), round(float(p_route.y), 4)],
                            [
                                round(float(p_obstacle.x), 4),
                                round(float(p_obstacle.y), 4),
                            ],
                        ],
                    ),
                    element_ids=[route_id, obstacle_id],
                )
            ]

    if before_target is not None:
        target_finding = before_target.model_copy(
            update={
                "status": status,
                "measured_value": measured,
                "explanation": explanation,
                "layout_version_id": after_layout.layout_version_id,
                "evidence_geometry": evidence,
                "pinch_point": (
                    (round(float(p_route.x), 4), round(float(p_route.y), 4))
                    if route is not None and obstacle is not None and measured == 0.0
                    else None
                ),
                "evidence_metrics": {
                    **before_target.evidence_metrics,
                    "selected_route_id": route_id,
                    "obstacle_id": obstacle_id,
                    "target_pair_preserved": True,
                    "obstacle_removed": not any(
                        e.id == obstacle_id for e in after_layout.elements
                    ),
                    **(
                        {"distance_m": round(measured, 4)}
                        if measured is not None
                        else {}
                    ),
                    **(
                        {"buffer_m": profile.rule_config.exit_route_buffer_m}
                        if profile.rule_config.exit_route_buffer_m is not None
                        else {}
                    ),
                },
            }
        )
    else:
        target_finding = None

    subjects = [s for s in after_eval.subject_results if s.subject_id != subject_id]
    subjects.append(
        RuleSubjectResult(
            subject_id=subject_id,
            status=status,
            finding_keys=[target_finding_key],
        )
    )
    findings = [f for f in after_eval.findings if f.finding_key != target_finding_key]
    if target_finding is not None:
        findings.append(target_finding)
    statuses = [s.status for s in subjects]
    aggregate = (
        "FAIL"
        if "FAIL" in statuses
        else "INDETERMINATE"
        if "INDETERMINATE" in statuses
        else "NOT_EVALUATED"
        if "NOT_EVALUATED" in statuses
        else "PASS"
    )
    updated_eval = after_eval.model_copy(
        update={"subject_results": subjects, "findings": findings, "status": aggregate}
    )
    updated_evals = [
        updated_eval if ev.rule_id == "R07" else ev
        for ev in after_assessment.rule_evaluations
    ]
    all_findings = [f for ev in updated_evals for f in ev.findings]
    return after_assessment.model_copy(
        update={"rule_evaluations": updated_evals, "findings": all_findings}
    )


def evaluate_verification(
    target_finding_key: str,
    before_findings: list[RuleFinding],
    after_findings: list[RuleFinding],
    working_copy_version_id: str | None = None,
) -> VerificationResult:
    """Evaluate verification status from before/after rule findings.

    Precedence:
    1. Any INDETERMINATE finding after proposal -> INDETERMINATE
    2. Any new failing finding key -> REGRESSION
    3. Target key absent from after failures -> RESOLVED
    4. Target still failing, no new failures, comparable measure improved -> PARTIALLY_RESOLVED
    5. Otherwise -> UNRESOLVED
    """
    before_fails = {f.finding_key for f in before_findings if f.status == "FAIL"}
    after_fails = {f.finding_key for f in after_findings if f.status == "FAIL"}
    new_fail_keys = sorted(after_fails - before_fails)
    indeterminate_keys = sorted(
        {f.finding_key for f in after_findings if f.status == "INDETERMINATE"}
    )

    before_fail_list = sorted(before_fails)
    after_fail_list = sorted(after_fails)

    worse = worsening(before_findings, after_findings)
    if worse:
        return VerificationResult(
            status="REGRESSION",
            target_finding_key=target_finding_key,
            worsened_findings=worse,
            before_fail_keys=before_fail_list,
            after_fail_keys=after_fail_list,
            new_fail_keys=new_fail_keys,
            working_copy_version_id=working_copy_version_id,
            summary="An existing failure worsened.",
        )
    if indeterminate_keys:
        return VerificationResult(
            status="INDETERMINATE",
            target_finding_key=target_finding_key,
            before_fail_keys=before_fail_list,
            after_fail_keys=after_fail_list,
            new_fail_keys=new_fail_keys,
            indeterminate_keys=indeterminate_keys,
            working_copy_version_id=working_copy_version_id,
            summary=f"Indeterminate finding(s) after proposal: {', '.join(indeterminate_keys)}",
        )

    if new_fail_keys:
        return VerificationResult(
            status="REGRESSION",
            target_finding_key=target_finding_key,
            before_fail_keys=before_fail_list,
            after_fail_keys=after_fail_list,
            new_fail_keys=new_fail_keys,
            working_copy_version_id=working_copy_version_id,
            summary=f"New failing finding(s) introduced: {', '.join(new_fail_keys)}",
        )

    if target_finding_key not in after_fails:
        return VerificationResult(
            status="RESOLVED",
            target_finding_key=target_finding_key,
            before_fail_keys=before_fail_list,
            after_fail_keys=after_fail_list,
            working_copy_version_id=working_copy_version_id,
            summary=f"Target finding {target_finding_key} resolved with no regressions.",
        )

    before_target = _find_by_key(before_findings, target_finding_key)
    after_target = _find_by_key(after_findings, target_finding_key)
    if _measured_value_improved(before_target, after_target):
        return VerificationResult(
            status="PARTIALLY_RESOLVED",
            target_finding_key=target_finding_key,
            before_fail_keys=before_fail_list,
            after_fail_keys=after_fail_list,
            working_copy_version_id=working_copy_version_id,
            summary=(
                f"Target finding {target_finding_key} improved from "
                f"{before_target.measured_value} to {after_target.measured_value}."
            ),
        )

    return VerificationResult(
        status="UNRESOLVED",
        target_finding_key=target_finding_key,
        before_fail_keys=before_fail_list,
        after_fail_keys=after_fail_list,
        working_copy_version_id=working_copy_version_id,
        summary=f"Target finding {target_finding_key} remains unresolved.",
    )


def verify_proposal(
    layout: LayoutDocument,
    proposal: ProposalAction | dict[str, Any],
    target_finding_key: str,
    config: RuleConfig,
    rules_runner: RulesRunner,
    before_findings: list[RuleFinding] | None = None,
) -> VerificationResult:
    """Apply a proposal to a working copy and deterministically verify it."""
    apply_result = apply_proposal(layout, proposal)
    if not apply_result.valid or apply_result.working_copy is None:
        return VerificationResult(
            status="INVALID_PROPOSAL",
            target_finding_key=target_finding_key,
            summary=apply_result.error or "Proposal failed validation.",
        )

    baseline_findings = (
        before_findings if before_findings is not None else rules_runner(layout, config)
    )
    after_findings = rules_runner(apply_result.working_copy, config)
    return evaluate_verification(
        target_finding_key=target_finding_key,
        before_findings=baseline_findings,
        after_findings=after_findings,
        working_copy_version_id=apply_result.working_copy.layout_version_id,
    )
