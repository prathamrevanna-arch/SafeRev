from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field
from shapely import STRtree
from shapely.geometry import Point
from shapely.ops import unary_union

from backend.app.engine.geometry import to_shapely
from backend.app.engine.profiles import SAFEREV_DEMO_ILLUSTRATIVE_V1
from backend.app.models.layout import (
    LayoutDocument,
    LayoutElement,
    RuleConfig,
    RuleFinding,
)
from backend.app.models.verification import ProposalAction, VerificationStatus

CONTEXT_RADIUS_M = 5.0
MAX_PRIOR_ATTEMPTS = 3
_CONTEXT_ELEMENT_TYPES = frozenset(
    {"room", "wall", "exit_route", "corridor", "door", "exit", "furniture", "equipment"}
)


class PriorAttempt(BaseModel):
    """Summary of one previous proposal-verification iteration."""

    model_config = ConfigDict(extra="forbid")

    iteration: int = Field(ge=1)
    proposal: ProposalAction
    verification_status: VerificationStatus
    summary: str = ""
    new_fail_keys: list[str] = Field(default_factory=list)


class ProposalContext(BaseModel):
    """Deterministic, spatially bounded context passed to Agnes 3.0 Flash."""

    model_config = ConfigDict(extra="forbid")

    layout_version_id: str = Field(min_length=1)
    bounds: tuple[float, float, float, float]
    rule_config: RuleConfig
    target_finding: RuleFinding
    objective: str = ""
    relevant_elements: list[LayoutElement] = Field(default_factory=list)
    prior_attempts: list[PriorAttempt] = Field(default_factory=list)
    context_radius_m: float = CONTEXT_RADIUS_M


def build_proposal_context(
    layout: LayoutDocument,
    finding: RuleFinding,
    rule_config: RuleConfig | None = None,
    prior_attempts: Sequence[PriorAttempt] = (),
    radius_m: float = CONTEXT_RADIUS_M,
    objective: str = "",
) -> ProposalContext:
    """Build deterministic, bounded context within radius_m of the target finding.

    Uses Shapely 2.x STRtree with dwithin(radius_m) and never mutates inputs.
    """
    config = (rule_config or SAFEREV_DEMO_ILLUSTRATIVE_V1.rule_config).model_copy(deep=True)
    finding_copy = finding.model_copy(deep=True)

    elements_by_id = {el.id: el for el in layout.elements}
    geometries = [to_shapely(el.geometry) for el in layout.elements]

    target_geoms = [
        to_shapely(elements_by_id[eid].geometry)
        for eid in finding_copy.affected_elements
        if eid in elements_by_id
    ]
    if finding_copy.pinch_point is not None:
        target_geoms.append(Point(finding_copy.pinch_point))

    selected_ids: set[str] = {
        eid for eid in finding_copy.affected_elements if eid in elements_by_id
    }

    if geometries and target_geoms:
        target_union = unary_union(target_geoms)
        tree = STRtree(geometries)
        nearby_indices = tree.query(target_union, predicate="dwithin", distance=radius_m)
        for idx in nearby_indices:
            el = layout.elements[int(idx)]
            if el.type in _CONTEXT_ELEMENT_TYPES or el.id in selected_ids:
                selected_ids.add(el.id)

    # Ensure connected spaces for any selected door are available.
    for eid in list(selected_ids):
        el = elements_by_id[eid]
        if el.type == "door" and el.properties.connects:
            for connected_id in el.properties.connects:
                if connected_id in elements_by_id:
                    selected_ids.add(connected_id)

    # Ensure exit destination context when no exit_route is in the slice for exit rules.
    if finding_copy.rule_id in ("EXIT_OBSTRUCTION", "EXIT_REACHABILITY"):
        has_route = any(
            elements_by_id[eid].type == "exit_route" for eid in selected_ids
        )
        if not has_route or finding_copy.rule_id == "EXIT_REACHABILITY":
            for el in layout.elements:
                if el.type == "exit":
                    selected_ids.add(el.id)

    relevant_elements = [
        elements_by_id[eid].model_copy(deep=True)
        for eid in sorted(selected_ids)
    ]

    ordered_attempts = sorted(prior_attempts, key=lambda a: a.iteration)
    bounded_attempts = [
        attempt.model_copy(deep=True)
        for attempt in ordered_attempts[-MAX_PRIOR_ATTEMPTS:]
    ]

    return ProposalContext(
        layout_version_id=layout.layout_version_id,
        bounds=layout.bounds,
        rule_config=config,
        target_finding=finding_copy,
        objective=objective,
        relevant_elements=relevant_elements,
        prior_attempts=bounded_attempts,
        context_radius_m=radius_m,
    )
