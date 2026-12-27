from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Point2D = tuple[float, float]
GeometryKind = Literal["point", "linestring", "polygon"]
ElementType = Literal[
    "wall", "room", "corridor", "door", "furniture", "equipment", "exit", "exit_route"
]
VersionLabel = Literal["A", "B", "WORKING_COPY"]
SourceUnits = Literal["mm", "cm", "m", "ft", "in", "UNKNOWN"]
UnitResolutionStatus = Literal["DECLARED", "CONFIRMED_IN_PREFLIGHT", "UNRESOLVED"]
RuleFindingStatus = Literal["PASS", "FAIL", "INDETERMINATE", "NOT_APPLICABLE"]
MeasurementUnit = Literal["m", "m2", "ratio", "count"]
RuleEvaluationStatus = Literal[
    "PASS", "FAIL", "INDETERMINATE", "NOT_APPLICABLE", "NOT_EVALUATED"
]
AssessmentOutcome = Literal[
    "INVALID_INPUT_BLOCKED",
    "CRITICAL_EGRESS_VIOLATION",
    "HIGH_EGRESS_VIOLATION",
    "SUPPLEMENTAL_FIRE_SAFETY_FINDINGS",
    "INCOMPLETE_REVIEW",
    "REVIEW_REQUIRED_WARNINGS",
    "NO_VIOLATIONS_IN_EVALUATED_CHECKS",
]
DemoScenarioFlow = Literal["single_plan", "ab_revision"]


class GeometrySpec(BaseModel):
    """One 2D shape in the project's meter-based coordinate system."""

    model_config = ConfigDict(extra="forbid")
    kind: GeometryKind
    coordinates: Any

    @field_validator("coordinates")
    @classmethod
    def coordinates_must_be_finite_numbers(cls, value: Any) -> Any:
        count = 0

        def walk(item: Any, depth: int = 0) -> None:
            nonlocal count
            if depth > 3 or count > 16384:
                raise ValueError("Geometry exceeds vertex or nesting limit")
            if isinstance(item, (list, tuple)):
                for child in item:
                    walk(child, depth + 1)
                return
            count += 1
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError("coordinates must contain only numeric x/y values")  # noqa: TRY004 - Pydantic converts ValueError to 422
            if not (-1e12 <= item <= 1e12):
                raise ValueError("coordinates must be finite")

        walk(value)
        return value

    @model_validator(mode="after")
    def shape_matches_kind(self) -> GeometrySpec:
        coords = self.coordinates
        if self.kind == "point":
            if (
                not isinstance(coords, (list, tuple))
                or len(coords) != 2
                or any(isinstance(v, (list, tuple)) for v in coords)
            ):
                raise ValueError("point coordinates must be [x, y]")
        elif self.kind == "linestring":
            if not isinstance(coords, (list, tuple)) or len(coords) < 2:
                raise ValueError(
                    "linestring coordinates must contain at least two [x, y] points"
                )
            if any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in coords):
                raise ValueError("each linestring point must be [x, y]")
        else:
            if not isinstance(coords, (list, tuple)) or not coords:
                raise ValueError("polygon coordinates must contain an exterior ring")
            for ring in coords:
                if not isinstance(ring, (list, tuple)) or len(ring) < 4:
                    raise ValueError(
                        "each polygon ring must contain at least four points"
                    )
                if any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in ring):
                    raise ValueError("each polygon point must be [x, y]")
                if list(ring[0]) != list(ring[-1]):
                    raise ValueError(
                        "polygon rings must be closed (first point equals last point)"
                    )
        return self


class ElementProperties(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)
    front_face: Literal["N", "E", "S", "W"] | None = None
    hinge: Literal["start", "end"] | None = None
    swing_side: Literal["left", "right"] | None = None
    movable: bool | None = None
    thickness_m: float | None = Field(default=None, gt=0)
    width_m: float | None = Field(default=None, gt=0)
    connects: tuple[str, str] | None = None
    occupiable: bool | None = None
    occupancy_count: int | None = Field(default=None, ge=0)
    ifc_door_operation_issue: Literal["UNSUPPORTED", "CONFLICTING"] | None = None
    swing_direction: Literal["INWARD", "OUTWARD_TO_EXIT", "UNKNOWN"] | None = None
    spine: list[Point2D] | None = Field(default=None, max_length=1024)
    equipment_kind: str | None = None

    @model_validator(mode="after")
    def check_spine(self) -> ElementProperties:
        if self.spine is not None and len(self.spine) < 2:
            raise ValueError("a corridor spine must have at least two points")
        return self


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="allow")
    format: str = "json"
    layer: str | None = None
    handle: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


def geometry_compatible(element_type: str, geometry_kind: str) -> bool:
    allowed = {
        "wall": {"linestring", "polygon"},
        "room": {"polygon"},
        "corridor": {"polygon"},
        "door": {"point", "linestring"},
        "furniture": {"polygon"},
        "equipment": {"polygon"},
        "exit": {"point", "linestring"},
        "exit_route": {"linestring", "polygon"},
    }
    return geometry_kind in allowed[element_type]


class LayoutElement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    type: ElementType
    geometry: GeometrySpec
    properties: ElementProperties = Field(default_factory=ElementProperties)
    source_ref: SourceRef = Field(default_factory=SourceRef)

    @model_validator(mode="after")
    def default_room_occupiable(self) -> LayoutElement:
        if not geometry_compatible(self.type, self.geometry.kind):
            raise ValueError(f"{self.type} cannot use {self.geometry.kind} geometry")
        if self.type == "room" and self.properties.occupiable is None:
            self.properties.occupiable = True
        return self


class SourceTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scale_factor_to_m: float
    origin_offset_m: Point2D
    rotation_deg: float
    is_mirrored: bool

    @field_validator("scale_factor_to_m", "rotation_deg")
    @classmethod
    def scalar_must_be_finite(cls, value: float) -> float:
        if not (-float("inf") < float(value) < float("inf")):
            raise ValueError("transform values must be finite")
        return value

    @field_validator("origin_offset_m")
    @classmethod
    def offset_must_be_finite(cls, value: Point2D) -> Point2D:
        if not all(-float("inf") < float(v) < float("inf") for v in value):
            raise ValueError("origin_offset_m must be finite")
        return value


class RuleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_plan_extent_m: float | None = Field(gt=0)
    max_plan_extent_m: float | None = Field(gt=0)
    min_corridor_clearance_m: float | None = Field(gt=0)
    critical_width_ratio: float | None = Field(gt=0, le=1.0)
    max_travel_distance_m: float | None = Field(gt=0)
    max_dead_end_m: float | None = Field(gt=0)
    min_door_width_m: float | None = Field(gt=0)
    outward_swing_occupancy_threshold: int | None = Field(ge=0)
    two_exit_min_occupancy: int | None = Field(ge=0)
    two_exit_min_area_m2: float | None = Field(gt=0)
    min_exit_remoteness_ratio: float | None = Field(gt=0, le=1.0)
    exit_route_buffer_m: float | None = Field(ge=0)
    max_equipment_access_distance_by_kind_m: dict[str, float]
    equipment_path_model_version: str | None


class GeometryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    precision_m: float = Field(gt=0)
    revision_diff_epsilon_m: float = Field(gt=0)
    door_corridor_snap_tolerance_m: float = Field(gt=0)
    corridor_max_sample_step_m: float = Field(gt=0)
    junction_exclusion_radius_m: float = Field(gt=0)
    width_tolerance_m: float = Field(gt=0)
    distance_tolerance_m: float = Field(gt=0)
    min_polygon_area_m2: float = Field(gt=0)
    repair_area_tolerance_ratio: float = Field(gt=0, le=1.0)


class FindingEvidenceGeometry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(min_length=1)
    geometry: GeometrySpec
    element_ids: list[str]


class RuleFinding(BaseModel):
    """One deterministic rule result attached to a specific layout version."""

    model_config = ConfigDict(extra="forbid")
    finding_id: UUID
    finding_key: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    status: RuleFindingStatus
    severity: str = Field(min_length=1)
    affected_elements: list[str]
    measured_value: float | None
    required_value: float | None
    unit: MeasurementUnit
    pinch_point: Point2D | None
    evidence_geometry: list[FindingEvidenceGeometry]
    evidence_metrics: dict[str, int | float | str | bool | None]
    explanation: str = Field(min_length=1)
    layout_version_id: str = Field(min_length=1)


class RuleSubjectResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_id: str = Field(min_length=1)
    status: RuleEvaluationStatus
    finding_keys: list[str]


class RuleEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_id: str = Field(min_length=1)
    status: RuleEvaluationStatus
    not_evaluated_reason: str | None
    findings: list[RuleFinding]
    subject_results: list[RuleSubjectResult]


class ProfileVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_version_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version_number: int = Field(ge=1)
    rule_config_version: str = Field(min_length=1)
    geometry_config_version: str = Field(min_length=1)
    jurisdiction: str | None
    code_edition: str | None
    verification_status: Literal["ILLUSTRATIVE_UNVERIFIED", "PROFESSIONALLY_REVIEWED"]
    enabled_rule_ids: list[str]
    rule_config: RuleConfig
    geometry_config: GeometryConfig


class AssessmentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout_version_id: str = Field(min_length=1)
    profile_version_id: str = Field(min_length=1)
    outcome: AssessmentOutcome
    rule_evaluations: list[RuleEvaluation]
    findings: list[RuleFinding]
    warnings: list[str]


class Study(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    preset: Literal["light", "moderate", "high", "us-a", "custom"] = "custom"
    travel: float = Field(30, gt=0, le=1000)
    dead: float = Field(6, gt=0, le=100)
    distance: float = Field(15, gt=0, le=1000)
    radius: float = Field(2, gt=0, le=20)
    area: float = Field(12, gt=0, le=500)
    span: float = Field(4, gt=0, le=30)
    wall_limit: float = Field(2, gt=0, le=20)
    minimum: float = Field(1.8, gt=0, le=20)
    offset: float = Field(0.1, ge=0, le=10)
    exclude: list[str] = Field(default_factory=list, max_length=500)
    extinguishers: list[Point2D] | None = Field(None, max_length=50)
    heads: list[Point2D] | None = Field(None, max_length=100)


class LayoutDocument(BaseModel):
    study: Study | None = None
    model_config = ConfigDict(extra="forbid")
    layout_version_id: str = Field(min_length=1)
    version_label: VersionLabel
    units: Literal["m"]
    source_units: SourceUnits
    unit_resolution_status: UnitResolutionStatus
    transform: SourceTransform
    bounds: tuple[float, float, float, float]
    elements: list[LayoutElement] = Field(max_length=10000)
    warnings: list[str]

    @field_validator("bounds")
    @classmethod
    def bounds_are_ordered(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        min_x, min_y, max_x, max_y = value
        if not all(-float("inf") < v < float("inf") for v in value):
            raise ValueError("bounds must be finite")
        if min_x >= max_x or min_y >= max_y:
            raise ValueError(
                "bounds must be ordered as min_x, min_y, max_x, max_y with positive area"
            )
        return value

    @model_validator(mode="after")
    def element_ids_are_unique(self) -> LayoutDocument:
        ids = [element.id for element in self.elements]
        kinds = {e.id: e.type for e in self.elements}
        for e in self.elements:
            if e.properties.connects:
                left, right = e.properties.connects
                if left == right or any(
                    kinds.get(ref) not in {"room", "corridor", "exit"}
                    for ref in (left, right)
                ):
                    raise ValueError(f"{e.id} has invalid door references")
        if (
            sum(
                1 for e in self.elements if e.type in {"corridor", "exit_route", "room"}
            )
            * len(ids)
            > 1500000
        ):
            raise ValueError(
                "Too many spatial comparisons. Split the plan into smaller drawings."
            )
        for el in self.elements:
            if (
                el.properties.spine
                and sum(
                    ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
                    for (x1, y1), (x2, y2) in zip(
                        el.properties.spine, el.properties.spine[1:], strict=False
                    )
                )
                > 2000
            ):
                raise ValueError("Corridor spine exceeds analysis limit")
        if len(ids) != len(set(ids)):
            raise ValueError("element IDs must be unique within a layout")
        return self


class DemoScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    supported_flow: DemoScenarioFlow
    profile_version_id: str = Field(min_length=1)
    enabled_rule_ids: list[str]
    deferred_rule_ids: list[str]
    layout_a_version_id: str | None
    layout_b_version_id: str = Field(min_length=1)
    plan_labels: list[VersionLabel]
    limitations: str = Field(min_length=1)
    fixture_files: list[str]


class DemoScenarioDetail(DemoScenario):
    layout_a: LayoutDocument | None
    layout_b: LayoutDocument
