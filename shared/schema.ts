export type Point2D = [number, number];
export type GeometrySpec =
  | { kind: "point"; coordinates: Point2D }
  | { kind: "linestring"; coordinates: Point2D[] }
  | { kind: "polygon"; coordinates: Point2D[][] };

export type ElementType =
  | "wall" | "room" | "corridor" | "door" | "furniture"
  | "equipment" | "exit" | "exit_route";
export type VersionLabel = "A" | "B" | "WORKING_COPY";

export interface ElementProperties {
  front_face?: "N"|"E"|"S"|"W"|null;
  hinge?: "start"|"end"|null;
  swing_side?: "left"|"right"|null;
  ifc_door_operation_issue?: "UNSUPPORTED" | "CONFLICTING" | null;
  movable?: boolean | null;
  thickness_m?: number | null;
  width_m?: number | null;
  connects?: [string, string] | null;
  occupiable?: boolean | null;
  occupancy_count?: number | null;
  swing_direction?: "INWARD" | "OUTWARD_TO_EXIT" | "UNKNOWN" | null;
  spine?: Point2D[] | null;
  equipment_kind?: string | null;
  [key: string]: unknown;
}

export interface SourceRef {
  format: string;
  layer?: string | null;
  handle?: string | null;
  confidence: number;
  [key: string]: unknown;
}

export type SourceUnits = "mm" | "cm" | "m" | "ft" | "in" | "UNKNOWN";
export type UnitResolutionStatus = "DECLARED" | "CONFIRMED_IN_PREFLIGHT" | "UNRESOLVED";

export interface SourceTransform {
  scale_factor_to_m: number;
  origin_offset_m: Point2D;
  rotation_deg: number;
  is_mirrored: boolean;
}

export interface LayoutElement {
  id: string;
  type: ElementType;
  geometry: GeometrySpec;
  properties: ElementProperties;
  source_ref: SourceRef;
}

export interface Study {
 preset:"light"|"moderate"|"high"|"us-a"|"custom";
 travel:number; dead:number; distance:number; radius:number; area:number; minimum:number; offset:number; span:number; wall_limit:number;
 exclude:string[]; extinguishers:Point2D[]|null;heads:Point2D[]|null;
}
export interface LayoutDocument {
  study?: Study|null;
  layout_version_id: string;
  version_label: VersionLabel;
  units: "m";
  source_units: SourceUnits;
  unit_resolution_status: UnitResolutionStatus;
  transform: SourceTransform;
  bounds: [number, number, number, number];
  elements: LayoutElement[];
  warnings: string[];
}

export interface RuleConfig {
  min_plan_extent_m: number | null;
  max_plan_extent_m: number | null;
  min_corridor_clearance_m: number | null;
  critical_width_ratio: number | null;
  max_travel_distance_m: number | null;
  max_dead_end_m: number | null;
  min_door_width_m: number | null;
  outward_swing_occupancy_threshold: number | null;
  two_exit_min_occupancy: number | null;
  two_exit_min_area_m2: number | null;
  min_exit_remoteness_ratio: number | null;
  exit_route_buffer_m: number | null;
  max_equipment_access_distance_by_kind_m: Record<string, number>;
  equipment_path_model_version: string | null;
}

export interface GeometryConfig {
  precision_m: number;
  revision_diff_epsilon_m: number;
  door_corridor_snap_tolerance_m: number;
  corridor_max_sample_step_m: number;
  junction_exclusion_radius_m: number;
  width_tolerance_m: number;
  distance_tolerance_m: number;
  min_polygon_area_m2: number;
  repair_area_tolerance_ratio: number;
}

export type RuleFindingStatus = "PASS" | "FAIL" | "INDETERMINATE" | "NOT_APPLICABLE";
export type MeasurementUnit = "m" | "m2" | "ratio" | "count";

export interface FindingEvidenceGeometry {
  role: string;
  geometry: GeometrySpec;
  element_ids: string[];
}

export interface RuleFinding {
  finding_id: string;
  finding_key: string;
  rule_id: string;
  status: RuleFindingStatus;
  severity: string;
  affected_elements: string[];
  measured_value: number | null;
  required_value: number | null;
  unit: MeasurementUnit;
  pinch_point: Point2D | null;
  evidence_geometry: FindingEvidenceGeometry[];
  evidence_metrics: Record<string, number | string | boolean | null>;
  explanation: string;
  layout_version_id: string;
}

export type RuleEvaluationStatus =
  | "PASS"
  | "FAIL"
  | "INDETERMINATE"
  | "NOT_APPLICABLE"
  | "NOT_EVALUATED";

export interface RuleSubjectResult {
  subject_id: string;
  status: RuleEvaluationStatus;
  finding_keys: string[];
}

export interface RuleEvaluation {
  rule_id: string;
  status: RuleEvaluationStatus;
  not_evaluated_reason: string | null;
  findings: RuleFinding[];
  subject_results: RuleSubjectResult[];
}

export interface ProfileVersion {
  profile_version_id: string;
  name: string;
  version_number: number;
  rule_config_version: string;
  geometry_config_version: string;
  jurisdiction: string | null;
  code_edition: string | null;
  verification_status: "ILLUSTRATIVE_UNVERIFIED" | "PROFESSIONALLY_REVIEWED";
  enabled_rule_ids: string[];
  rule_config: RuleConfig;
  geometry_config: GeometryConfig;
}

export type AssessmentOutcome =
  | "INVALID_INPUT_BLOCKED"
  | "CRITICAL_EGRESS_VIOLATION"
  | "HIGH_EGRESS_VIOLATION"
  | "SUPPLEMENTAL_FIRE_SAFETY_FINDINGS"
  | "INCOMPLETE_REVIEW"
  | "REVIEW_REQUIRED_WARNINGS"
  | "NO_VIOLATIONS_IN_EVALUATED_CHECKS";

export interface AssessmentResult {
  layout_version_id: string;
  profile_version_id: string;
  outcome: AssessmentOutcome;
  rule_evaluations: RuleEvaluation[];
  findings: RuleFinding[];
  warnings: string[];
}

export type VerificationStatus =
  | "RESOLVED"
  | "PARTIALLY_RESOLVED"
  | "UNRESOLVED"
  | "REGRESSION"
  | "INVALID_PROPOSAL"
  | "INDETERMINATE";

export interface VerificationResult {
  worsened_findings?: {key:string,before:number|null,after:number|null,unit:string}[];
  verification_id: string;
  status: VerificationStatus;
  target_finding_key: string;
  target_subject_id: string;
  before_fail_keys: string[];
  after_fail_keys: string[];
  new_fail_keys: string[];
  before_indeterminate_keys: string[];
  after_indeterminate_keys: string[];
  relevant_indeterminate_keys: string[];
  /** Compatibility alias; prefer relevant_indeterminate_keys. */
  indeterminate_keys: string[];
  working_copy_version_id: string | null;
  summary: string;
}

export type ProposalActionType =
  | "move_element"
  | "rotate_element"
  | "remove_element"
  | "flag_for_manual_redesign";

export interface ProposalAction {
  action: ProposalActionType;
  element_id: string;
  dx?: number | null;
  dy?: number | null;
  angle_deg?: number | null;
  reason?: string;
}

export interface AgnesRunAttempt {
  attempt_number: number;
  status: string;
  proposal: ProposalAction | null;
  feedback: string | null;
  transport_retries: number;
  after_assessment: AssessmentResult | null;
  verification: VerificationResult | null;
}

export interface ProposalVerificationResponse {
  verification_id: string;
  proposal_id: string;
  finding_id: string;
  iteration: number;
  profile_version_id: string;
  proposal: ProposalAction | null;
  verification: VerificationResult;
  working_copy: LayoutDocument;
  before_findings: RuleFinding[];
  after_findings: RuleFinding[];
  before_assessment: AssessmentResult | null;
  after_assessment: AssessmentResult | null;
}

export type DemoScenarioFlow = "single_plan" | "ab_revision";

export interface DemoScenario {
  scenario_id: string;
  title: string;
  description: string;
  purpose: string;
  supported_flow: DemoScenarioFlow;
  profile_version_id: string;
  enabled_rule_ids: string[];
  deferred_rule_ids: string[];
  layout_a_version_id: string | null;
  layout_b_version_id: string;
  plan_labels: VersionLabel[];
  limitations: string;
  fixture_files: string[];
}

export interface DemoScenarioDetail extends DemoScenario {
  layout_a: LayoutDocument | null;
  layout_b: LayoutDocument;
}

export interface AgnesRunResponse {
  alternatives?: ProposalVerificationResponse[];
  state?:string;
  run_id: string;
  profile_version_id: string;
  objective: string;
  result: ProposalVerificationResponse | null;
  attempts: AgnesRunAttempt[];
  total_transport_retries: number;
  model: string | null;
  usage: Record<string, number>;
  cost_status: string | null;
  stop_reason: string | null;
  seeded_demo?: boolean;
}

export type ApprovalDecision = "APPROVED" | "REJECTED";

export interface ApprovalRecord {
  adopted_id?: string | null;
  approval_id: string;
  verification_id: string;
  decision: ApprovalDecision;
  reviewer_note: string;
  decided_at: string;
}

export type DiffStatus = "ADDED" | "REMOVED" | "MODIFIED" | "RELOCATED" | "UNCHANGED" | "UNCERTAIN";

export interface DiffEntry {
  status: DiffStatus;
  before_element_id: string | null;
  after_element_id: string | null;
  element_type: string;
  confidence: number;
  reason: string;
  candidate_ids: string[];
}

export interface RevisionDiff {
  layout_a_version_id: string;
  layout_b_version_id: string;
  changes: DiffEntry[];
}

export interface RuleImpact {
  rule_id: string;
  changed_element_ids: string[];
  reasons: string[];
}

export interface RevisionImpactTrace {
  changed_element_ids: string[];
  potentially_affected_rules: RuleImpact[];
  full_evaluation_note: string;
}

export type SwingSide = "left" | "right";
export interface RepairMove { id: string; dx: number; dy: number; angle_deg?: 0 | 90 | 180 | 270 }
export interface RepairPreview {
  plan: LayoutDocument;
  furniture_id: string;
  route_id: string;
  detail: {
    door_id: string;
    field: "swing_side";
    allowed_values: SwingSide[];
    source: string;
    confirmed: boolean;
  };
  additional?: (RepairPreview["detail"] | {
    door_id: string;
    field: "hinge";
    allowed_values: ("start" | "end")[];
    source: string;
    confirmed: boolean;
  })[];
  moves: RepairMove[];
}
export interface RepairEvidence {
  failed: string[];
  doors: { id: string; hits: string[]; pinches: { id: string; original: number; remaining: number; point: Point2D }[] }[];
}
export interface RepairReport {
  compute: {
    mode: "exhaustive" | "equivalence_reuse";
    whole_checks: number;
    reused_checks: number;
    overhead_ms: number;
    runtime_ms: number;
  };
  request: RepairPreview;
  fingerprint: string;
  stale: boolean;
  next_field: string | null;
  profile_id: string;
  checks: string[];
  question: string | null;
  candidates: {
    move: RepairMove;
    status: "PASSES_ALL_TESTED" | "DEPENDS_ON_ANSWER" | "REJECTED" | "NOT_VERIFIED";
    reason: string | null;
    interacting: string[];
    contrasts: Record<string, [number, number]>;
    cases: { answers: Record<string, string>; moved: LayoutElement; swing_side: SwingSide; passed: boolean; reasons: string[]; before: RepairEvidence; after: RepairEvidence }[];
  }[];
}
