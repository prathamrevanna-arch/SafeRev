> [Current workflow, setup and deployment notes](../../docs/verified-repairs.md). Earlier demo descriptions below are historical where they differ.

# SafeRev frontend API contract snapshot

Base path: `/api/v1`. `GET /health` is outside the versioned prefix.

This inventory was derived from the registered FastAPI routers in `backend/app/main.py` and the route implementations in `backend/app/routers/`. Treat live `/openapi.json` and backend Pydantic request/response models as the authority if they differ from this snapshot. `schema.ts` alongside this file is copied from `shared/schema.ts` as the initial TypeScript domain contract snapshot.

## Endpoints

| Method | Path | Request / purpose | Scope |
|---|---|---|---|
| GET | `/health` | Backend health status | Core |
| GET | `/api/v1/profiles` | Returns `ProfileVersion[]` | Core |
| GET | `/api/v1/demo/scenarios` | Returns `DemoScenario[]` | Core |
| GET | `/api/v1/demo/scenarios/{scenario_id}` | Returns `DemoScenarioDetail` | Core |
| POST | `/api/v1/projects` | `{name, profile_version_id?}`; creates project | Core |
| GET | `/api/v1/projects` | Recent saved projects with latest A/B version IDs | Workspace project picker |
| GET | `/api/v1/projects/{project_id}` | Project info and latest A/B IDs | Core |
| GET | `/api/v1/projects/{project_id}/layouts` | Saved immutable versions with their `LayoutDocument` geometry | Reopen, select, and compare saved plans |
| POST | `/api/v1/projects/{project_id}/layouts` | `{version_label: "A" | "B", layout_document: LayoutDocument}` | Core |
| POST | `/api/v1/projects/{project_id}/check` | `{layout_version_id?, profile_version_id}` | Core single-plan review |
| POST | `/api/v1/projects/{project_id}/compare` | `{layout_a_version_id?, layout_b_version_id?, profile_version_id?}` | Compatibility A/B route |
| POST | `/api/v1/revision-comparisons` | Same comparison IDs; requires both layout IDs and profile ID | Core A/B review; canonical route used by the frontend |
| POST | `/api/v1/layouts/{layout_version_id}/analysis-runs` | `{profile_version_id}` | Alternate single-plan analysis route |
| GET | `/api/v1/projects/{project_id}/findings` | Optional `layout_version_id` query | Core results/history |
| POST | `/api/v1/agnes/runs` | `{layout_version_id, target_finding_key, objective, profile_version_id, demo_seed?}`; `demo_seed` currently only allows `scn-10-regression` | Core AI assistance |
| POST | `/api/v1/verifications/{ver_id}/approve` | `{decision: "APPROVED" | "REJECTED", reviewer_note}` | Core explicit human decision |
| GET | `/api/v1/projects/{project_id}/report` | Project report | Core results/history |
| POST | `/api/v1/projects/{project_id}/layouts/dxf/inspect` | Multipart field `file` containing a DXF; stages it for inspection | Frontend import flow |
| POST | `/api/v1/projects/{project_id}/layouts/dxf/import` | `{temp_file_id, version_label, unit_scale?, layer_map}` | Frontend import flow |

## Contract rules

- API payload keys are snake_case. Do not copy camelCase wrappers from a frontend.
- `LayoutDocument` is validated by the backend. Keep the complete document shape and use the saved `layout_version_id` returned by the upload endpoint for subsequent requests.
- The backend owns geometry validation, comparisons, measurements, rule statuses, assessments, and proposal verification. The browser may render returned data but must not calculate or invent safety results.
- Agnes credentials stay server-side. Agnes responses are proposals and verified working copies; they are not human approvals and must never silently replace saved A/B layouts.
- The demo enables only R01, R02, R03, R04, and R07. R05, R06, R08, R09, R10 are deferred. Outcomes and profiles have illustrative, unverified thresholds; do not claim code compliance or certify a plan as safe.
- DXF import is exposed as an explicit, two-step workflow: inspect a staged file, map supported layers by hand, confirm drawing units, then import and review. Staged files expire after 15 minutes; unsupported or unmapped geometry is reported by backend warnings. Do not infer mappings or geometry in the browser.
- Do not implement proposed endpoints such as `/findings/{id}/propose` or `/proposals/{id}/verify` unless registered in current OpenAPI.
- FastAPI errors generally include a `detail` field; preserve it for actionable UI feedback. Treat network/HTTP failure and `INDETERMINATE` as not-clear states, never as passes.

## Response typing

Read backend route response construction and `/openapi.json` before defining endpoint response types. Reuse the snapshot in `schema.ts` for domain types such as `LayoutDocument`, `ProfileVersion`, `DemoScenario`, `AssessmentResult`, `RuleFinding`, `RevisionDiff`, `RevisionImpactTrace`, `AgnesRunResponse`, `VerificationResult`, and `ApprovalRecord`. If backend OpenAPI and the TypeScript snapshot disagree, stop and record the mismatch rather than hiding it with a cast.
