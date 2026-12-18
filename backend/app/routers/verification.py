from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.access import require_project
from backend.app.ai.agnes_client import (
    AgnesClient,
    AgnesProposalResponse,
    AgnesResponseError,
    AgnesTerminalError,
    AgnesTransientError,
)
from backend.app.ai.context_builder import (
    MAX_PRIOR_ATTEMPTS,
    PriorAttempt,
    build_proposal_context,
)
from backend.app.db import connect
from backend.app.engine.applier import apply_proposal
from backend.app.engine.navigation import NavigationCache
from backend.app.engine.placement import Preferences, placements
from backend.app.engine.profiles import get_demo_profile
from backend.app.engine.rules import assess_layout
from backend.app.engine.scenarios import get_demo_scenario
from backend.app.engine.verifier import (
    evaluate_assessment_verification,
    preserve_r07_target_pair,
)
from backend.app.models.layout import (
    AssessmentResult,
    LayoutDocument,
    RuleFinding,
)
from backend.app.models.verification import ProposalAction, VerificationResult
from backend.app.routers.analysis import _execute_and_persist_assessment

router = APIRouter()
MAX_VERIFICATION_ITERATIONS = MAX_PRIOR_ATTEMPTS


class AgnesRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layout_version_id: str = Field(min_length=1)
    target_finding_key: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    profile_version_id: str = Field(min_length=1)
    ask_provider: bool = True
    preferences: Preferences | None = None
    demo_seed: Literal["scn-10-regression"] | None = None

    @field_validator("objective")
    @classmethod
    def objective_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("objective must not be blank")
        return stripped


class AgnesRunAttempt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_number: int
    status: str
    proposal: ProposalAction | None = None
    feedback: str | None = None
    transport_retries: int = 0
    after_assessment: AssessmentResult | None = None
    verification: VerificationResult | None = None


class VerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_id: str
    proposal_id: str
    finding_id: str
    iteration: int
    profile_version_id: str
    proposal: ProposalAction | None = None
    verification: VerificationResult
    working_copy: LayoutDocument
    before_findings: list[RuleFinding]
    after_findings: list[RuleFinding]
    before_assessment: AssessmentResult | None = None
    after_assessment: AssessmentResult | None = None


class AgnesRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    profile_version_id: str
    objective: str
    alternatives: list[VerifyResponse] = Field(default_factory=list)
    result: VerifyResponse | None = None
    attempts: list[AgnesRunAttempt] = Field(default_factory=list)
    total_transport_retries: int = 0
    model: str | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    cost_status: str | None = None
    stop_reason: str | None = None
    seeded_demo: bool = False
    state: Literal["RUNNING", "COMPLETE", "FAILED", "EXPIRED"] = "COMPLETE"


class ApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    reviewer_note: str = ""


class ApprovalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_id: str
    verification_id: str
    decision: Literal["APPROVED", "REJECTED"]
    reviewer_note: str
    decided_at: str
    adopted_id: str | None = None


def get_agnes_client() -> AgnesClient:
    return AgnesClient()


def _matches_seeded_scenario(
    layout: LayoutDocument, scenario_layout: LayoutDocument
) -> bool:
    """Require the curated plan's actual geometry before allowing its seeded action."""
    if (
        layout.units != scenario_layout.units
        or layout.source_units != scenario_layout.source_units
        or layout.unit_resolution_status != scenario_layout.unit_resolution_status
        or layout.transform != scenario_layout.transform
        or layout.bounds != scenario_layout.bounds
    ):
        return False

    def elements_by_id(source: LayoutDocument) -> dict[str, dict[str, Any]]:
        return {
            element.id: {
                "type": element.type,
                "geometry": element.geometry.model_dump(mode="json"),
                "properties": element.properties.model_dump(
                    mode="json", exclude_none=True
                ),
            }
            for element in source.elements
        }

    return elements_by_id(layout) == elements_by_id(scenario_layout)


def _persist_attempt(
    *,
    run_id: str,
    attempt: AgnesRunAttempt,
    proposal_id: str | None = None,
    verification_id: str | None = None,
) -> None:
    attempt_id = str(uuid.uuid4())
    with connect() as db:
        db.execute(
            """
            INSERT INTO agnes_run_attempts(
                attempt_id,
                run_id,
                attempt_number,
                status,
                proposal_id,
                verification_id,
                proposal_json,
                feedback,
                transport_retries,
                after_assessment_json,
                verification_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                attempt_id,
                run_id,
                attempt.attempt_number,
                attempt.status,
                proposal_id,
                verification_id,
                attempt.proposal.model_dump_json()
                if attempt.proposal is not None
                else None,
                attempt.feedback,
                attempt.transport_retries,
                (
                    attempt.after_assessment.model_dump_json()
                    if attempt.after_assessment is not None
                    else None
                ),
                (
                    attempt.verification.model_dump_json()
                    if attempt.verification is not None
                    else None
                ),
            ),
        )


def _finalize_run(response: AgnesRunResponse) -> AgnesRunResponse:
    with connect() as db:
        db.execute(
            """
            UPDATE agnes_runs
            SET best_verification_id = ?,
                total_transport_retries = ?,
                model = ?,
                usage_json = ?,
                cost_status = ?,
                stop_reason = ?,
                response_json = ?
            WHERE run_id = ?
            """,
            (
                response.result.verification_id
                if response.result is not None
                else None,
                response.total_transport_retries,
                response.model,
                json.dumps(response.usage),
                response.cost_status,
                response.stop_reason,
                response.model_dump_json(),
                response.run_id,
            ),
        )
    return response


@router.post("/agnes/runs", status_code=201, response_model=AgnesRunResponse)
def run_agnes_cycle(
    background: BackgroundTasks,
    payload: AgnesRunRequest,
    agnes_client: Annotated[AgnesClient, Depends(get_agnes_client)],
):
    profile = get_demo_profile(payload.profile_version_id)
    if profile is None:
        raise HTTPException(
            422, f"Unknown profile_version_id: {payload.profile_version_id}"
        )

    with connect() as db:
        layout_row = db.execute(
            "SELECT * FROM layout_versions WHERE layout_version_id = ?",
            (payload.layout_version_id,),
        ).fetchone()
        if layout_row is None:
            raise HTTPException(404, "Layout version not found")
        project_id = layout_row["project_id"]
        require_project(project_id)
        project_row = db.execute(
            "SELECT profile_version_id FROM projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if project_row is not None and project_row["profile_version_id"]:
            if project_row["profile_version_id"] != payload.profile_version_id:
                raise HTTPException(
                    422,
                    f"Requested profile_version_id '{payload.profile_version_id}' does not match project profile '{project_row['profile_version_id']}'.",
                )
        elif project_row is not None:
            db.execute(
                "UPDATE projects SET profile_version_id = ?, rule_config_json = ? WHERE project_id = ?",
                (
                    profile.profile_version_id,
                    profile.rule_config.model_dump_json(),
                    project_id,
                ),
            )

    run_id = str(uuid.uuid4())
    layout = LayoutDocument.model_validate_json(layout_row["layout_json"])
    if payload.demo_seed is not None:
        scenario = get_demo_scenario(payload.demo_seed)
        if scenario is None or not _matches_seeded_scenario(layout, scenario.layout_b):
            raise HTTPException(
                422,
                "The curated regression example can only run on its unchanged sample plan.",
            )
        if payload.target_finding_key != "CORRIDOR_CLEARANCE:CORR-A":
            raise HTTPException(
                422,
                "The curated regression example targets Corridor A's clearance finding.",
            )
    source_nav = NavigationCache()
    before_assessment = assess_layout(layout, profile, navigation=source_nav)

    if before_assessment.outcome == "INVALID_INPUT_BLOCKED":
        initial_response = AgnesRunResponse(
            run_id=run_id,
            profile_version_id=profile.profile_version_id,
            objective=payload.objective,
            result=None,
            attempts=[],
            seeded_demo=payload.demo_seed is not None,
            stop_reason="INVALID_INPUT_BLOCKED: source plan failed unit or geometry validation and requires reviewer input.",
        )
        with connect() as db:
            db.execute(
                """
                INSERT INTO agnes_runs(
                    run_id, project_id, layout_version_id, profile_version_id,
                    target_finding_key, objective, stop_reason, response_json
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    run_id,
                    project_id,
                    layout.layout_version_id,
                    profile.profile_version_id,
                    payload.target_finding_key,
                    payload.objective,
                    initial_response.stop_reason,
                    initial_response.model_dump_json(),
                ),
            )
        return initial_response

    target_finding = next(
        (
            f
            for f in before_assessment.findings
            if f.finding_key == payload.target_finding_key
        ),
        None,
    )
    if target_finding is None:
        raise HTTPException(
            422,
            f"Target finding '{payload.target_finding_key}' not found in assessment.",
        )
    if target_finding.status != "FAIL":
        raise HTTPException(
            422, "Only a currently failing finding can be sent for a fix proposal."
        )

    with connect() as db:
        existing = db.execute(
            "SELECT finding_id FROM rule_findings WHERE project_id = ? AND layout_version_id = ? AND finding_key = ? ORDER BY rowid DESC LIMIT 1",
            (project_id, layout.layout_version_id, target_finding.finding_key),
        ).fetchone()
        if existing is not None:
            target_finding_id = existing["finding_id"]
        else:
            target_finding_id = str(target_finding.finding_id)
            db.execute(
                "INSERT INTO rule_findings(finding_id, finding_key, project_id, layout_version_id, finding_json) VALUES(?,?,?,?,?)",
                (
                    target_finding_id,
                    target_finding.finding_key,
                    project_id,
                    layout.layout_version_id,
                    target_finding.model_dump_json(),
                ),
            )
        placeholder_resp = AgnesRunResponse(
            state="RUNNING",
            run_id=run_id,
            profile_version_id=profile.profile_version_id,
            objective=payload.objective,
            seeded_demo=payload.demo_seed is not None,
        )
        db.execute(
            """
            INSERT INTO agnes_runs(
                run_id, project_id, layout_version_id, profile_version_id,
                target_finding_key, objective, response_json
            ) VALUES(?,?,?,?,?,?,?)
            """,
            (
                run_id,
                project_id,
                layout.layout_version_id,
                profile.profile_version_id,
                payload.target_finding_key,
                payload.objective,
                placeholder_resp.model_dump_json(),
            ),
        )

    if payload.preferences and not payload.demo_seed:
        choices = []
        deadline = time.monotonic() + 6
        options = placements(
            layout, target_finding, payload.preferences, time.monotonic() + 2
        )
        for _, proposal in options[:40]:
            if time.monotonic() > deadline or len(choices) == 3:
                break
            if any(
                c.proposal.element_id == proposal.element_id
                and abs(c.proposal.dx - proposal.dx) + abs(c.proposal.dy - proposal.dy)
                < 0.5
                for c in choices
            ):
                continue
            candidate_nav = NavigationCache()
            applied = apply_proposal(
                layout, proposal, source_nav=source_nav, candidate_nav=candidate_nav
            )
            if not applied.valid or not applied.working_copy:
                continue
            child = applied.working_copy
            after = preserve_r07_target_pair(
                target_finding_key=target_finding.finding_key,
                after_layout=child,
                before_assessment=before_assessment,
                after_assessment=assess_layout(child, profile, navigation=candidate_nav),
                profile=profile,
            )
            check = evaluate_assessment_verification(
                target_finding.finding_key,
                before_assessment,
                after,
                child.layout_version_id,
            )
            if any(
                row.rule_id == "R03" and row.status == "FAIL"
                for row in after.rule_evaluations
            ) and not any(
                row.rule_id == "R03" and row.status == "FAIL"
                for row in before_assessment.rule_evaluations
            ):
                continue
            if check.status != "RESOLVED":
                continue
            pid = str(uuid.uuid4())
            choice = VerifyResponse(
                verification_id=check.verification_id,
                proposal_id=pid,
                finding_id=target_finding_id,
                iteration=len(choices) + 1,
                profile_version_id=profile.profile_version_id,
                proposal=proposal,
                verification=check,
                working_copy=child,
                before_findings=before_assessment.findings,
                after_findings=after.findings,
                before_assessment=before_assessment,
                after_assessment=after,
            )
            with connect() as db:
                db.execute(
                    "INSERT INTO proposals(proposal_id,finding_id,proposal_json,iteration) VALUES(?,?,?,?)",
                    (
                        pid,
                        target_finding_id,
                        proposal.model_dump_json(),
                        choice.iteration,
                    ),
                )
                db.execute(
                    "INSERT INTO verifications(verification_id,proposal_id,verification_json) VALUES(?,?,?)",
                    (check.verification_id, pid, choice.model_dump_json()),
                )
                db.execute(
                    "INSERT INTO candidates VALUES(?,?,?,NULL,?)",
                    (
                        check.verification_id,
                        layout.layout_version_id,
                        child.layout_version_id,
                        "v2",
                    ),
                )
            choices.append(choice)
        if choices and payload.ask_provider:
            preliminary = _finalize_run(
                AgnesRunResponse(
                    run_id=run_id,
                    profile_version_id=profile.profile_version_id,
                    objective=payload.objective
                    + " "
                    + payload.preferences.model_dump_json(),
                    model="Placement search",
                    state="RUNNING",
                    result=choices[0],
                    alternatives=choices,
                    stop_reason="Verified moves ready. Waiting for Agnes to rank them.",
                )
            )
            background.add_task(
                _rank_moves,
                run_id,
                profile,
                payload,
                choices,
                layout,
                target_finding,
                agnes_client,
            )
            return preliminary
        return _rank_moves(
            run_id, profile, payload, choices, layout, target_finding, agnes_client
        )

    if target_finding.status == "INDETERMINATE":
        return _finalize_run(
            AgnesRunResponse(
                run_id=run_id,
                profile_version_id=profile.profile_version_id,
                objective=payload.objective,
                result=None,
                attempts=[],
                stop_reason="INDETERMINATE_TARGET: target finding is indeterminate and requires reviewer input.",
                seeded_demo=payload.demo_seed is not None,
            )
        )

    attempts: list[AgnesRunAttempt] = []
    prior_attempts: list[PriorAttempt] = []
    best_result: VerifyResponse | None = None
    best_rank = -1
    best_layout = layout
    best_assessment = before_assessment
    best_target_finding = target_finding
    total_transport_retries = 0
    total_usage: dict[str, int] = {}
    last_model: str | None = None
    last_cost_status: str | None = None
    stop_reason: str | None = None
    rejected_proposal: ProposalAction | None = None
    validation_feedback: str | None = None

    deadline = time.monotonic() + 25
    if isinstance(agnes_client, AgnesClient):
        agnes_client.deadline = deadline
    for attempt_num in range(1, MAX_VERIFICATION_ITERATIONS + 1):
        if time.monotonic() >= deadline:
            stop_reason = "Review deadline reached"
            break
        context = build_proposal_context(
            layout=best_layout,
            finding=best_target_finding,
            rule_config=profile.rule_config,
            prior_attempts=prior_attempts,
            objective=payload.objective,
        )
        try:
            if payload.demo_seed == "scn-10-regression":
                agnes_resp = AgnesProposalResponse(
                    proposal=ProposalAction(
                        action="move_element",
                        element_id="FURN-012",
                        dx=4.0,
                        dy=0.0,
                        reason=(
                            "Curated demonstration move: clear Corridor A. "
                            "The full verification is expected to catch the new Route B obstruction."
                        ),
                    ),
                    model="curated-regression-fixture",
                    cost_status="not_applicable",
                    estimated_cost_usd=None,
                )
            else:
                agnes_resp = agnes_client.propose_fix(
                    context,
                    rejected_proposal=rejected_proposal,
                    validation_feedback=validation_feedback,
                )
        except AgnesResponseError as exc:
            last_cost_status = "unconfirmed"
            for k, n in getattr(agnes_client, "last_usage", {}).items():
                total_usage[k] = total_usage.get(k, 0) + n
            retries_used = getattr(exc, "transient_retries", 0)
            total_transport_retries += retries_used
            feedback_msg = str(exc)
            invalid_attempt = AgnesRunAttempt(
                attempt_number=attempt_num,
                status="INVALID_PROPOSAL",
                proposal=None,
                feedback=feedback_msg,
                transport_retries=retries_used,
                after_assessment=None,
                verification=None,
            )
            attempts.append(invalid_attempt)
            _persist_attempt(run_id=run_id, attempt=invalid_attempt)
            rejected_proposal = None
            validation_feedback = feedback_msg
            stop_reason = f"INVALID_PROPOSAL: {feedback_msg}"
            continue
        except (AgnesTerminalError, AgnesTransientError) as exc:
            retries_used = getattr(exc, "transient_retries", 0)
            total_transport_retries += retries_used
            err_msg = str(exc)
            failed_attempt = AgnesRunAttempt(
                attempt_number=attempt_num,
                status="PROVIDER_ERROR",
                proposal=None,
                feedback=err_msg,
                transport_retries=retries_used,
                after_assessment=None,
                verification=None,
            )
            attempts.append(failed_attempt)
            _persist_attempt(run_id=run_id, attempt=failed_attempt)
            _finalize_run(
                AgnesRunResponse(
                    run_id=run_id,
                    profile_version_id=profile.profile_version_id,
                    objective=payload.objective,
                    result=best_result,
                    attempts=attempts,
                    total_transport_retries=total_transport_retries,
                    model=last_model,
                    usage=total_usage,
                    cost_status=last_cost_status,
                    stop_reason=err_msg,
                    state="FAILED",
                    seeded_demo=payload.demo_seed is not None,
                )
            )
            if isinstance(exc, AgnesTerminalError):
                raise HTTPException(502, detail=err_msg) from exc
            if "429" in err_msg:
                raise HTTPException(429, detail=err_msg) from exc
            if "timeout" in err_msg.lower() or "timed out" in err_msg.lower():
                raise HTTPException(504, detail=err_msg) from exc
            raise HTTPException(502, detail=err_msg) from exc

        total_transport_retries += agnes_resp.transient_retries
        last_model = agnes_resp.model
        last_cost_status = agnes_resp.cost_status
        for k, v in agnes_resp.usage.items():
            total_usage[k] = total_usage.get(k, 0) + v

        proposal = agnes_resp.proposal
        proposal_id = str(uuid.uuid4())
        with connect() as db:
            db.execute(
                "INSERT INTO proposals(proposal_id, finding_id, proposal_json, iteration) VALUES(?,?,?,?)",
                (
                    proposal_id,
                    target_finding_id,
                    proposal.model_dump_json(),
                    attempt_num,
                ),
            )

        if proposal.action == "flag_for_manual_redesign":
            manual_reason = proposal.reason or "Flagged for manual redesign."
            manual_attempt = AgnesRunAttempt(
                attempt_number=attempt_num,
                status="MANUAL_REDESIGN_REQUIRED",
                proposal=proposal,
                feedback=manual_reason,
                transport_retries=agnes_resp.transient_retries,
                after_assessment=None,
                verification=None,
            )
            attempts.append(manual_attempt)
            _persist_attempt(
                run_id=run_id, attempt=manual_attempt, proposal_id=proposal_id
            )
            stop_reason = manual_reason
            break

        if proposal.action == "remove_element" and not any(
            attempt.proposal is not None
            and attempt.proposal.action in {"move_element", "rotate_element"}
            for attempt in attempts
        ):
            reason = (
                "Removal is a last resort. A move or rotation must be tried first; "
                "if neither can work, provide the specific geometric reason."
            )
            invalid_remove_attempt = AgnesRunAttempt(
                attempt_number=attempt_num,
                status="INVALID_PROPOSAL",
                proposal=proposal,
                feedback=reason,
                transport_retries=agnes_resp.transient_retries,
                after_assessment=None,
                verification=None,
            )
            attempts.append(invalid_remove_attempt)
            _persist_attempt(
                run_id=run_id, attempt=invalid_remove_attempt, proposal_id=proposal_id
            )
            rejected_proposal = proposal
            validation_feedback = reason
            stop_reason = f"INVALID_PROPOSAL: {reason}"
            continue

        apply_result = apply_proposal(best_layout, proposal)
        if not apply_result.valid or apply_result.working_copy is None:
            reason = apply_result.error or "Proposal failed validation."
            invalid_apply_attempt = AgnesRunAttempt(
                attempt_number=attempt_num,
                status="INVALID_PROPOSAL",
                proposal=proposal,
                feedback=reason,
                transport_retries=agnes_resp.transient_retries,
                after_assessment=None,
                verification=None,
            )
            attempts.append(invalid_apply_attempt)
            _persist_attempt(
                run_id=run_id, attempt=invalid_apply_attempt, proposal_id=proposal_id
            )
            rejected_proposal = proposal
            validation_feedback = reason
            stop_reason = f"INVALID_PROPOSAL: {reason}"
            continue

        after_assessment = assess_layout(apply_result.working_copy, profile)
        attempt_before_assessment = best_assessment
        after_assessment = preserve_r07_target_pair(
            target_finding_key=best_target_finding.finding_key,
            after_layout=apply_result.working_copy,
            before_assessment=attempt_before_assessment,
            after_assessment=after_assessment,
            profile=profile,
        )
        verification = evaluate_assessment_verification(
            target_finding_key=best_target_finding.finding_key,
            before_assessment=attempt_before_assessment,
            after_assessment=after_assessment,
            working_copy_version_id=apply_result.working_copy.layout_version_id,
        )
        # VerificationResult owns the identifier used by the approval route and
        # the persisted verification row.
        verification_id = verification.verification_id
        record_payload: dict[str, Any] = {
            "profile_version_id": profile.profile_version_id,
            "verification": verification.model_dump(mode="json"),
            "working_copy": apply_result.working_copy.model_dump(mode="json"),
            "before_findings": [
                f.model_dump(mode="json") for f in attempt_before_assessment.findings
            ],
            "after_findings": [
                f.model_dump(mode="json") for f in after_assessment.findings
            ],
            "before_assessment": attempt_before_assessment.model_dump(mode="json"),
            "after_assessment": after_assessment.model_dump(mode="json"),
        }
        with connect() as db:
            db.execute(
                "INSERT INTO verifications(verification_id, proposal_id, verification_json) VALUES(?,?,?)",
                (verification_id, proposal_id, json.dumps(record_payload)),
            )

            db.execute(
                "INSERT INTO candidates VALUES(?,?,?,NULL,?)",
                (
                    verification_id,
                    layout.layout_version_id,
                    apply_result.working_copy.layout_version_id,
                    "v2",
                ),
            )

        verify_resp = VerifyResponse(
            verification_id=verification_id,
            proposal_id=proposal_id,
            finding_id=target_finding_id,
            iteration=attempt_num,
            profile_version_id=profile.profile_version_id,
            proposal=proposal,
            verification=verification,
            working_copy=apply_result.working_copy,
            before_findings=attempt_before_assessment.findings,
            after_findings=after_assessment.findings,
            before_assessment=attempt_before_assessment,
            after_assessment=after_assessment,
        )
        verified_attempt = AgnesRunAttempt(
            attempt_number=attempt_num,
            status=verification.status,
            proposal=proposal,
            feedback=verification.summary,
            transport_retries=agnes_resp.transient_retries,
            after_assessment=after_assessment,
            verification=verification,
        )
        attempts.append(verified_attempt)
        _persist_attempt(
            run_id=run_id,
            attempt=verified_attempt,
            proposal_id=proposal_id,
            verification_id=verification_id,
        )
        prior_attempts.append(
            PriorAttempt(
                iteration=attempt_num,
                proposal=proposal,
                verification_status=verification.status,
                summary=verification.summary,
                new_fail_keys=verification.new_fail_keys,
            )
        )
        rank = {
            "RESOLVED": 3,
            "PARTIALLY_RESOLVED": 2,
            "UNRESOLVED": 1,
            "REGRESSION": 0,
            "INDETERMINATE": -1,
        }.get(verification.status, 0)
        if best_result is None or rank > best_rank:
            # Keep the best checked candidate visible even if it regresses;
            # a regressing/indeterminate candidate never becomes the retry base.
            best_result = verify_resp
            best_rank = rank
            if verification.status not in {"REGRESSION", "INDETERMINATE"}:
                best_layout = apply_result.working_copy
                best_assessment = after_assessment
                next_target = next(
                    (
                        finding
                        for finding in best_assessment.findings
                        if finding.finding_key == payload.target_finding_key
                        and finding.status == "FAIL"
                    ),
                    None,
                )
                if next_target is not None:
                    best_target_finding = next_target
        if verification.status == "RESOLVED":
            stop_reason = None
            break
        if verification.status == "INDETERMINATE":
            stop_reason = "INDETERMINATE: a required result needs reviewer input; automatic retries stopped."
            break
        if payload.demo_seed is not None:
            stop_reason = (
                "Curated regression example complete. This proposal was seeded for the demo, "
                "not generated by a live Agnes response."
            )
            break
        validation_feedback = verification.summary
        rejected_proposal = proposal
        stop_reason = (
            f"{verification.status}: {verification.summary}"
            if verification.summary
            else verification.status
        )

    return _finalize_run(
        AgnesRunResponse(
            run_id=run_id,
            profile_version_id=profile.profile_version_id,
            objective=payload.objective,
            result=best_result,
            attempts=attempts,
            total_transport_retries=total_transport_retries,
            model=last_model,
            usage=total_usage,
            cost_status=last_cost_status,
            stop_reason=stop_reason,
            seeded_demo=payload.demo_seed is not None,
        )
    )


@router.post(
    "/verifications/{ver_id}/approve", status_code=201, response_model=ApprovalRecord
)
def approve_verification(ver_id: str, payload: ApprovalCreate):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT a.*, c.adopted_id FROM approvals a LEFT JOIN candidates c USING(verification_id) WHERE a.verification_id=? ORDER BY a.rowid DESC LIMIT 1",
            (ver_id,),
        ).fetchone()
        if existing:
            if (
                existing["decision"] != payload.decision
                or existing["reviewer_note"] != payload.reviewer_note.strip()
            ):
                raise HTTPException(
                    409, "A different decision is already recorded for this candidate."
                )
            return ApprovalRecord(**dict(existing))
        ver_row = db.execute(
            "SELECT verification_json FROM verifications WHERE verification_id = ?",
            (ver_id,),
        ).fetchone()
        if ver_row is None:
            raise HTTPException(404, "Verification not found")

        ver_data = json.loads(ver_row["verification_json"])
        v_status = ver_data.get("verification", {}).get("status")
        if (
            payload.decision == "APPROVED"
            and v_status != "RESOLVED"
            and (not payload.reviewer_note or not payload.reviewer_note.strip())
        ):
            raise HTTPException(
                422,
                detail=(
                    f"A non-empty reviewer_note is required when approving a verification "
                    f"with status '{v_status}' (administrative override)."
                ),
            )

        adopted_id = None
        if payload.decision == "APPROVED" and v_status == "RESOLVED":
            base = db.execute(
                """SELECT l.*,c.engine,c.child_id FROM candidates c
                        JOIN layout_versions l ON c.parent_id=l.layout_version_id WHERE c.verification_id=?""",
                (ver_id,),
            ).fetchone()
            if not base or base["engine"] != "v2":
                raise HTTPException(409, "Recheck this older proposal before adoption.")
            pid = base["project_id"]
            current = db.execute(
                "SELECT layout_version_id FROM layout_versions WHERE project_id=? AND version_label=? ORDER BY rowid DESC LIMIT 1",
                (pid, base["version_label"]),
            ).fetchone()
            if current[0] != base["layout_version_id"]:
                raise HTTPException(
                    409, "A newer plan exists. Reopen it and run review again."
                )
            profile = get_demo_profile(ver_data["profile_version_id"])
            prior = LayoutDocument.model_validate_json(base["layout_json"])
            child = LayoutDocument.model_validate(ver_data["working_copy"])
            child.version_label = prior.version_label
            child.layout_version_id = str(uuid.uuid4())
            key = ver_data["verification"]["target_finding_key"]
            before = assess_layout(prior, profile)
            after = preserve_r07_target_pair(
                target_finding_key=key,
                after_layout=child,
                before_assessment=before,
                after_assessment=assess_layout(child, profile),
                profile=profile,
            )
            if (
                evaluate_assessment_verification(key, before, after).status
                != "RESOLVED"
            ):
                raise HTTPException(
                    409, "Reverification against the saved source failed."
                )
            adopted_id = child.layout_version_id
            db.execute(
                "INSERT INTO layout_versions VALUES(?,?,?,?,CURRENT_TIMESTAMP)",
                (adopted_id, pid, child.version_label, child.model_dump_json()),
            )
            _execute_and_persist_assessment(
                pid, child, profile, allow_engine_fallback=False, connection=db
            )
            db.execute(
                "UPDATE candidates SET adopted_id=? WHERE verification_id=?",
                (adopted_id, ver_id),
            )
        approval_id = str(uuid.uuid4())
        decided_at = datetime.now(UTC).isoformat()
        db.execute(
            "INSERT INTO approvals(approval_id, verification_id, decision, reviewer_note, decided_at) VALUES(?,?,?,?,?)",
            (
                approval_id,
                ver_id,
                payload.decision,
                payload.reviewer_note.strip(),
                decided_at,
            ),
        )

    return ApprovalRecord(
        approval_id=approval_id,
        verification_id=ver_id,
        decision=payload.decision,
        reviewer_note=payload.reviewer_note.strip(),
        decided_at=decided_at,
        adopted_id=adopted_id,
    )


@router.get("/projects/{project_id}/report")
def get_project_report(
    project_id: str, offset: int = 0, layout_version_id: str | None = None
):
    offset = max(offset, 0)
    with connect() as db:
        project_row = db.execute(
            "SELECT * FROM projects WHERE project_id = ?", (project_id,)
        ).fetchone()
        if project_row is None:
            raise HTTPException(404, "Project not found")

        version_rows = db.execute(
            "SELECT version_label, layout_version_id FROM layout_versions WHERE project_id = ? ORDER BY rowid",
            (project_id,),
        ).fetchall()
        heads = {row["version_label"]: row["layout_version_id"] for row in version_rows}
        selected = layout_version_id or heads.get("B") or heads.get("A")
        finding_rows = db.execute(
            "SELECT finding_id,finding_json FROM rule_findings WHERE run_id=(SELECT run_id FROM analysis_runs WHERE project_id=? AND layout_version_id=? ORDER BY rowid DESC LIMIT 1) ORDER BY rowid",
            (project_id, selected),
        ).fetchall()
        proposal_rows = db.execute(
            """
            SELECT p.proposal_id, p.finding_id, p.proposal_json, p.created_at
            FROM proposals p
            JOIN rule_findings f ON f.finding_id = p.finding_id
            WHERE f.project_id = ?
            ORDER BY p.rowid DESC LIMIT 20 OFFSET ?
            """,
            (project_id, offset),
        ).fetchall()[::-1]
        revision_rows = db.execute(
            """
            SELECT diff_id, layout_a_version_id, layout_b_version_id,
                   diff_json, impact_trace_json, created_at
            FROM revision_diffs
            WHERE project_id = ?
            ORDER BY rowid DESC LIMIT 20 OFFSET ?
            """,
            (project_id, offset),
        ).fetchall()[::-1]
        verification_rows = db.execute(
            """
            SELECT v.verification_id, v.proposal_id, v.verification_json, v.created_at
            FROM verifications v
            JOIN proposals p ON p.proposal_id = v.proposal_id
            JOIN rule_findings f ON f.finding_id = p.finding_id
            WHERE f.project_id = ?
            ORDER BY v.rowid DESC LIMIT 20 OFFSET ?
            """,
            (project_id, offset),
        ).fetchall()[::-1]
        approval_rows = db.execute(
            """
            SELECT (SELECT adopted_id FROM candidates c WHERE c.verification_id=a.verification_id) adopted_id,a.approval_id, a.verification_id, a.decision, a.reviewer_note, a.decided_at
            FROM approvals a
            JOIN verifications v ON v.verification_id = a.verification_id
            JOIN proposals p ON p.proposal_id = v.proposal_id
            JOIN rule_findings f ON f.finding_id = p.finding_id
            WHERE f.project_id = ?
            ORDER BY a.rowid DESC LIMIT 20 OFFSET ?
            """,
            (project_id, offset),
        ).fetchall()[::-1]
        agnes_run_rows = db.execute(
            "SELECT response_json, created_at, (unixepoch()-unixepoch(created_at)) age FROM agnes_runs WHERE project_id = ? ORDER BY rowid DESC LIMIT 20 OFFSET ?",
            (project_id, offset),
        ).fetchall()[::-1]

    latest_versions = {
        row["version_label"]: row["layout_version_id"] for row in version_rows
    }
    project_keys = set(project_row.keys()) if hasattr(project_row, "keys") else set()
    profile_id = (
        project_row["profile_version_id"]
        if "profile_version_id" in project_keys
        else None
    )
    profile = get_demo_profile(profile_id) if profile_id else None
    return {
        "project_id": project_row["project_id"],
        "name": project_row["name"],
        "profile_version_id": profile_id,
        "rule_config": (
            profile.rule_config.model_dump(mode="json") if profile is not None else None
        ),
        "layout_a_version_id": latest_versions.get("A"),
        "layout_b_version_id": latest_versions.get("B"),
        "selected_version_id": selected,
        "offset": offset,
        "findings": [json.loads(r["finding_json"]) for r in finding_rows],
        "revision_comparisons": [
            {
                "diff_id": r["diff_id"],
                "layout_a_version_id": r["layout_a_version_id"],
                "layout_b_version_id": r["layout_b_version_id"],
                **json.loads(r["diff_json"]),
                "impact_trace": (
                    json.loads(r["impact_trace_json"])
                    if r["impact_trace_json"] and r["impact_trace_json"] != "{}"
                    else {
                        "changed_element_ids": [],
                        "potentially_affected_rules": [],
                        "full_evaluation_note": "Impact details were not recorded for this earlier comparison.",
                    }
                ),
                "created_at": r["created_at"],
            }
            for r in revision_rows
        ],
        "proposals": [
            {
                "proposal_id": r["proposal_id"],
                "finding_id": r["finding_id"],
                "proposal": json.loads(r["proposal_json"]),
                "created_at": r["created_at"],
            }
            for r in proposal_rows
        ],
        "verifications": [
            {
                "verification_id": r["verification_id"],
                "proposal_id": r["proposal_id"],
                **json.loads(r["verification_json"]),
                "created_at": r["created_at"],
            }
            for r in verification_rows
        ],
        "approvals": [
            {
                "approval_id": r["approval_id"],
                "verification_id": r["verification_id"],
                "decision": r["decision"],
                "adopted_id": r["adopted_id"],
                "reviewer_note": r["reviewer_note"],
                "decided_at": r["decided_at"],
            }
            for r in approval_rows
        ],
        "agnes_runs": [
            {
                **json.loads(r["response_json"]),
                **(
                    {"state": "EXPIRED"}
                    if r["age"] > 60
                    and json.loads(r["response_json"]).get("state") == "RUNNING"
                    else {}
                ),
                "created_at": r["created_at"],
            }
            for r in agnes_run_rows
        ],
    }


@router.get("/projects/{project_id}/ranking/{run_id}", response_model=AgnesRunResponse)
def ranking(project_id: str, run_id: str):
    with connect() as db:
        row = db.execute(
            "SELECT response_json FROM agnes_runs WHERE project_id=? AND run_id=?",
            (project_id, run_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    return AgnesRunResponse.model_validate_json(row[0])


def _rank_moves(
    run_id, profile, payload, choices, layout, target_finding, agnes_client
):
    model = "Placement search"
    status = "not_applicable"
    usage = {}
    note = None
    retries = 0
    if choices and payload.ask_provider:
        objective = (
            payload.objective
            + " Select one exact action from this checked list and explain why. Preserve element_id, dx, dy and angle_deg. "
            + json.dumps([c.proposal.model_dump() for c in choices])
        )
        context = build_proposal_context(
            layout, target_finding, profile.rule_config, objective=objective
        )
        if isinstance(agnes_client, AgnesClient):
            agnes_client.deadline = time.monotonic() + 12
        try:
            reply = agnes_client.propose_fix(context)
            usage = reply.usage
            status = reply.cost_status
            retries = reply.transient_retries
            act = reply.proposal
            match = next(
                (
                    i
                    for i, c in enumerate(choices)
                    if act.action == "move_element"
                    and (act.element_id, act.dx, act.dy, act.angle_deg or 0)
                    == (
                        c.proposal.element_id,
                        c.proposal.dx,
                        c.proposal.dy,
                        c.proposal.angle_deg or 0,
                    )
                ),
                None,
            )
            if match is not None:
                model = reply.model
                choices = [choices[match], *choices[:match], *choices[match + 1 :]]
                note = "Agnes recommends option 1 · " + act.reason
            else:
                note = "Agnes did not select an exact checked move. Showing ranked geometric options."
        except (AgnesTerminalError, AgnesTransientError, AgnesResponseError) as exc:
            note = "Agnes unavailable. Showing ranked geometric options."
            retries = exc.transient_retries
            status = "unconfirmed"
            usage = getattr(agnes_client, "last_usage", {})
    return _finalize_run(
        AgnesRunResponse(
            run_id=run_id,
            profile_version_id=profile.profile_version_id,
            objective=payload.objective + " " + payload.preferences.model_dump_json(),
            model=model,
            cost_status=status,
            usage=usage,
            total_transport_retries=retries,
            result=choices[0] if choices else None,
            alternatives=choices,
            stop_reason=note
            if choices
            else "No verified placement found within the search limits. Review locked items, allowed room, access space or maximum distance.",
        )
    )
