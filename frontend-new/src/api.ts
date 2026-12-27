import type {
  AgnesRunResponse,
  ApprovalRecord,
  DemoScenario,
  DemoScenarioDetail,
  ElementType,
  LayoutDocument,
  ProfileVersion,
  RevisionDiff,
  RevisionImpactTrace,
  AssessmentResult,
  RuleFinding,
} from "../contracts/schema";

import Ajv from "ajv/dist/2020";
import addFormats from "ajv-formats";
import schemas from "../contracts/responses.json";
const validator = addFormats(new Ajv({ strict: false }));
const checks = Object.fromEntries(
  Object.entries(schemas).map(([key, schema]) => [
    key,
    validator.compile(schema),
  ]),
);
function validate(path: string, value: unknown) {
  const body = value as Record<string, unknown>;
  const assert = (kind: string, item: unknown) => {
    const check = checks[kind];
    if (!check(item))
      throw new ApiError(
        "Invalid " +
          kind +
          " response at " +
          (check.errors?.[0]?.instancePath || "root"),
      );
  };
  if (!body || typeof body !== "object")
    throw new ApiError("Expected structured review data.");
  if (path.endsWith("/check") || path.endsWith("/analysis-runs")) {
    const {
      run_id,
      status,
      enabled_rule_ids,
      deferred_rule_ids,
      ...assessment
    } = body;
    assert("AssessmentResult", assessment);
  } else if (path.endsWith("/compare") || path === "/revision-comparisons") {
    validate("/check", body.assessment);
    assert("AssessmentResult", body.baseline);
    if (!Array.isArray(body.changes)) throw new ApiError("Missing change list");
  } else if (path === "/agnes/runs" || path.includes("/ranking/"))
    assert("AgnesRunResponse", body);
  else if (path.endsWith("/approve")) assert("ApprovalRecord", body);
  else if (path.includes("/findings") || path.includes("/report")) {
    if (!Array.isArray(body.findings))
      throw new ApiError("Missing finding list");
    for (const row of body.findings) assert("RuleFinding", row);
  } else if (path.endsWith("/layouts") && body.layouts) {
    if (!Array.isArray(body.layouts)) throw new ApiError("Missing layouts");
    for (const row of body.layouts) assert("LayoutDocument", row.layout);
  }
}
const API = "/api/v1";
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
export interface CreatedProject {
  project_id: string;
  name: string;
  profile_version_id: string | null;
}
export interface ProjectRecord {
  project_id: string;
  name: string;
  profile_version_id: string | null;
  layout_a_version_id: string | null;
  layout_b_version_id: string | null;
}
export interface ProjectListRecord extends ProjectRecord {
  created_at: string;
}
export interface SavedLayout {
  layout_version_id: string;
  version_label: "A" | "B";
  warnings: string[];
}
export interface StoredLayout extends SavedLayout {
  parent_id?: string | null;
  created_at: string;
  layout: LayoutDocument;
}
export interface ProjectLayouts {
  project_id: string;
  layouts: StoredLayout[];
}
export interface Assessment extends AssessmentResult {
  run_id?: string;
  status?: "COMPLETE" | "INDETERMINATE";
  enabled_rule_ids?: string[];
  deferred_rule_ids?: string[];
}
export interface Comparison extends RevisionDiff {
  baseline?: Assessment;
  diff_id: string;
  impact_trace: RevisionImpactTrace;
  assessment: Assessment;
}
export interface FindingsResponse {
  project_id: string;
  findings: RuleFinding[];
}
export interface DxfLayer {
  name: string;
  entity_counts: Record<string, number>;
  supported_entity_count: number;
  requires_mapping: boolean;
}
export interface DxfInspection {
  filename: string;
  size_bytes: number;
  source_unit_code: number | null;
  source_unit_name: string | null;
  meters_per_unit: number | null;
  layers: DxfLayer[];
  supported_entity_counts: Record<string, number>;
  unsupported_entity_counts: Record<string, number>;
  entity_count: number;
  warnings: string[];
  temp_file_id: string;
  expires_at: string;
}
export interface DxfImportResult {
  layout_version_id: string;
  version_label: "A" | "B";
  unit_scale_m_per_drawing_unit: number;
  layout: LayoutDocument;
  warnings: string[];
}
export type DxfElementType = Extract<
  ElementType,
  | "wall"
  | "room"
  | "corridor"
  | "door"
  | "furniture"
  | "equipment"
  | "exit"
  | "exit_route"
>;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API}${path}`, {
      ...init,
      headers: {
        ...(init?.body instanceof FormData
          ? {}
          : { "Content-Type": "application/json" }),
        ...(init?.headers ?? {}),
      },
    });
  } catch (cause) {
    throw new ApiError(
      `Could not reach the review service. ${cause instanceof Error ? cause.message : "Check that the backend is running."}`,
    );
  }
  const raw = await response.text();
  let body: unknown = null;
  try {
    body = raw ? JSON.parse(raw) : null;
  } catch {
    body = raw;
  }
  if (!response.ok) {
    const rawDetail =
      body && typeof body === "object" && "detail" in body
        ? (body as { detail: unknown }).detail
        : null;
    const detail = Array.isArray(rawDetail)
      ? rawDetail
          .map((item) => {
            if (!item || typeof item !== "object") return String(item);
            const issue = item as { loc?: unknown[]; msg?: unknown };
            return `${issue.loc?.map(String).join(".") ?? "Input"}: ${String(issue.msg ?? "is invalid")}`;
          })
          .join("; ")
      : typeof rawDetail === "string"
        ? rawDetail
        : `The server returned HTTP ${response.status}.`;
    throw new ApiError(detail, response.status);
  }
  validate(path, body);
  return body as T;
}

export const api = {
  conditional: (body: import("../contracts/schema").RepairPreview | {example: "D2" | "joint"}, signal: AbortSignal, expected?: string) =>
    request<import("../contracts/schema").RepairReport>("/conditional-repair" + (expected ? "?expected_fingerprint=" + encodeURIComponent(expected) : ""), {
      method: "POST", body: JSON.stringify(body), signal,
    }),
  egress: (
    body: {
      plan: LayoutDocument;
      mode: "block" | "doors" | "signs";
      center: [number, number] | null;
      closed: string | null;
      radius: number;
      reach: number;
      threshold: number | null;
    },
    signal: AbortSignal,
  ) =>
    request<import("./ExitTools").Report>("/egress", {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    }),
  study: (
    plan: LayoutDocument,
    start?: [number, number] | null,
    signal?: AbortSignal,
  ) =>
    request<import("./StudyPanel").MapData>(
      "/study" + (start ? "?x=" + start[0] + "&y=" + start[1] : ""),
      { signal, method: "POST", body: JSON.stringify(plan) },
    ),
  ranking: (project: string, run: string) =>
    request<AgnesRunResponse>(
      "/projects/" +
        encodeURIComponent(project) +
        "/ranking/" +
        encodeURIComponent(run),
    ),
  health: async () => {
    let response: Response;
    try {
      response = await fetch("/health");
    } catch (cause) {
      throw new ApiError(
        `Could not reach the review service. ${cause instanceof Error ? cause.message : "Check that the backend is running."}`,
      );
    }
    if (!response.ok)
      throw new ApiError(
        `The health endpoint returned HTTP ${response.status}.`,
        response.status,
      );
    return (await response.json()) as { status: string };
  },
  profiles: () => request<ProfileVersion[]>("/profiles"),
  scenarios: () => request<DemoScenario[]>("/demo/scenarios"),
  scenario: (id: string) =>
    request<DemoScenarioDetail>(`/demo/scenarios/${encodeURIComponent(id)}`),
  createProject: (name: string, profile_version_id: string) =>
    request<CreatedProject>("/projects", {
      method: "POST",
      body: JSON.stringify({ name, profile_version_id }),
    }),
  projects: async () => {
    const all: ProjectListRecord[] = [];
    for (;;) {
      const page = await request<ProjectListRecord[]>(
        "/projects?offset=" + all.length,
      );
      all.push(...page);
      if (page.length < 50) return all;
    }
  },
  project: (project_id: string) =>
    request<ProjectRecord>(`/projects/${encodeURIComponent(project_id)}`),
  layouts: (project_id: string) =>
    request<ProjectLayouts>(
      `/projects/${encodeURIComponent(project_id)}/layouts`,
    ),
  upload: (
    project_id: string,
    version_label: "A" | "B",
    layout: LayoutDocument,
  ) => {
    const id =
      globalThis.crypto?.randomUUID?.() ??
      `ui-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const layout_document = { ...layout, layout_version_id: id, version_label };
    return request<SavedLayout>(
      `/projects/${encodeURIComponent(project_id)}/layouts`,
      {
        method: "POST",
        body: JSON.stringify({ version_label, layout_document }),
      },
    );
  },
  check: (
    project_id: string,
    layout_version_id: string,
    profile_version_id: string,
  ) =>
    request<Assessment>(`/projects/${encodeURIComponent(project_id)}/check`, {
      method: "POST",
      body: JSON.stringify({ layout_version_id, profile_version_id }),
    }),
  compare: (
    project_id: string,
    layout_a_version_id: string,
    layout_b_version_id: string,
    profile_version_id: string,
  ) =>
    request<Comparison>(`/projects/${encodeURIComponent(project_id)}/compare`, {
      method: "POST",
      body: JSON.stringify({
        layout_a_version_id,
        layout_b_version_id,
        profile_version_id,
      }),
    }),
  compareSavedLayouts: (
    layout_a_version_id: string,
    layout_b_version_id: string,
    profile_version_id: string,
  ) =>
    request<Comparison>("/revision-comparisons", {
      method: "POST",
      body: JSON.stringify({
        layout_a_version_id,
        layout_b_version_id,
        profile_version_id,
      }),
    }),
  findings: (project_id: string, layout_version_id?: string) =>
    request<FindingsResponse>(
      `/projects/${encodeURIComponent(project_id)}/findings${layout_version_id ? `?layout_version_id=${encodeURIComponent(layout_version_id)}` : ""}`,
    ),
  agnes: (
    body: {
      layout_version_id: string;
      target_finding_key: string;
      objective: string;
      profile_version_id: string;
    },
    signal?: AbortSignal,
  ) =>
    request<AgnesRunResponse>("/agnes/runs", {
      signal,
      method: "POST",
      body: JSON.stringify(body),
    }),
  approve: (
    id: string,
    decision: "APPROVED" | "REJECTED",
    reviewer_note: string,
  ) =>
    request<ApprovalRecord>(
      `/verifications/${encodeURIComponent(id)}/approve`,
      { method: "POST", body: JSON.stringify({ decision, reviewer_note }) },
    ),
  report: (project_id: string, version = "", offset = 0) =>
    request<Record<string, unknown>>(
      `/projects/${encodeURIComponent(project_id)}/report?offset=${offset}${version ? "&layout_version_id=" + encodeURIComponent(version) : ""}`,
    ),
  importIfc: (projectId: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<SavedLayout & { layout: LayoutDocument }>(
      `/projects/${encodeURIComponent(projectId)}/layouts/ifc/import`,
      { method: "POST", body },
    );
  },
  inspectDxf: (project_id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<DxfInspection>(
      `/projects/${encodeURIComponent(project_id)}/layouts/dxf/inspect`,
      { method: "POST", body },
    );
  },
  importDxf: (
    project_id: string,
    temp_file_id: string,
    version_label: "A" | "B",
    layer_map: Partial<Record<string, DxfElementType>>,
    unit_scale?: number,
  ) =>
    request<DxfImportResult>(
      `/projects/${encodeURIComponent(project_id)}/layouts/dxf/import`,
      {
        method: "POST",
        body: JSON.stringify({
          temp_file_id,
          version_label,
          ...(unit_scale === undefined ? {} : { unit_scale }),
          layer_map,
        }),
      },
    ),
};

export async function parseLayout(
  file: File,
  version_label: "A" | "B",
): Promise<LayoutDocument> {
  let value: unknown;
  try {
    value = JSON.parse(await file.text());
  } catch {
    throw new ApiError(`${file.name} is not valid JSON.`);
  }
  if (
    !value ||
    typeof value !== "object" ||
    !("elements" in value) ||
    !Array.isArray((value as { elements?: unknown }).elements) ||
    !("layout_version_id" in value) ||
    typeof (value as { layout_version_id?: unknown }).layout_version_id !==
      "string"
  )
    throw new ApiError(
      `${file.name} must be a SafeRev LayoutDocument JSON file with a layout_version_id and elements array.`,
    );
  return { ...(value as LayoutDocument), version_label };
}
