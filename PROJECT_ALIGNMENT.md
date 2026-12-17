> [Current workflow, setup and deployment notes](docs/verified-repairs.md). Earlier demo descriptions below are historical where they differ.

Here is the **complete, locked agreement and execution plan** formatted so you can paste it directly into ChatGPT as your authoritative project reference, followed by your exact step-by-step action list as **Developer B**.

### Part A: Copy-Paste Reference for ChatGPT (`PROJECT_ALIGNMENT.md` Summary)

> **Project:** SafeRev (CODERED ’26 — Agnes AI Track)
>
> **Core Principle:** AI proposes → Deterministic engine verifies → AI revises on regression → Human approves. Agnes never judges its own geometry and never mutates Version A or Version B.
>
> **Team & Branches:**
>
> * `main` (protected by `pytest`)
>
> * Developer A (`dev-a/spatial-dxf-viewer`): Layout model, Shapely geometry/rules, 2-tier revision diff, `ezdxf` importer, A's routes, `FloorPlanViewer.tsx`, `DiffList.tsx`
>
> * Developer B (`dev-b/agnes-verification`): Context Builder, Agnes 3.0 Flash client, Proposal Applier, Verifier & Regression Detector, Baseline A + Eval harness, B's routes, `ProposalPanel.tsx`, `VerificationView.tsx`
>
> * **Joint Step 0 Commit on `main` (before feature work):** `backend/app/models/`, `shared/schema.ts`, `backend/app/db.py`, `backend/app/main.py` (with router mounts), `backend/app/routers/projects.py`, `fixtures/layouts/c03_vA.json`, `fixtures/layouts/c03_vB.json`.
>
> **Locked Conventions & Geometry:**
>
> * 2D right-handed Cartesian in **meters** (`+X` right, `+Y` up, origin `(0,0)`), CCW degrees around centroid, `1e-3 m` geometry precision, `0.01 m` diff epsilon.
>
> * Geometry `kind` enum (lowercase everywhere): `"point" | "linestring" | "polygon"`.
>
> * `LayoutElement.type`: `"wall" | "room" | "corridor" | "door" | "furniture" | "equipment" | "exit" | "exit_route"`. Both `"furniture"` and `"equipment"` act as obstacles. `properties.occupiable` defaults to `True` for `"room"`.
>
> * **Pin `shapely>=2.1.0,<3.0.0`** so `make_valid(geom, method="structure", keep_collapsed=False)` is available. If `make_valid` returns empty, `MultiPolygon`, or `GeometryCollection`, **reject with HTTP `422`** (never silently drop smaller pieces).
>
> * L-shaped corridors require either `properties.spine` (polyline) or **non-overlapping** abutting corridor segments.
>
> * Split corridors (`MultiPolygon` after obstacle subtraction) become separate graph nodes (`{corridor_id}__part_{i}`); doors connect only to parts within `0.2 m`. Use `networkx` (`nx.Graph`, `nx.has_path`).
>
> **Locked Shared Schemas & Statuses:**
>
> * `LayoutDocument`: `layout_version_id` (single unified ID everywhere), `version_label` (`"A" | "B" | "WORKING_COPY"` — single authoritative source), `units: "m"`, `bounds`, `elements`, `warnings`.
>
> * `RuleConfig`: `min_corridor_clearance_m = 1.2`, `min_door_width_m = 0.85`, `exit_route_buffer_m = 0.0` (illustrative demo parameters, not certified NBC/NOC compliance).
>
> * `RuleFinding`: `finding_id` (DB UUID), `finding_key` (deterministic: `CORRIDOR_CLEARANCE:{corridor_id}`, `EXIT_OBSTRUCTION:{route_or_exit_id}:{obstacle_id}`, `EXIT_REACHABILITY:{room_id}`), `rule_id`, `status` (`PASS | FAIL | INDETERMINATE | NOT_APPLICABLE`), `severity`, `affected_elements`, `measured_value`, `required_value`, `unit: "m"`, `pinch_point`, `explanation`, `layout_version_id`.
>
> * `RevisionDiff` statuses: `ADDED | REMOVED | MODIFIED | RELOCATED | UNCHANGED | UNCERTAIN`.
>
> * `VerificationResult` statuses: `RESOLVED | PARTIALLY_RESOLVED | UNRESOLVED | REGRESSION | INVALID_PROPOSAL | INDETERMINATE`.
>
> * **Verifier Regression Rule:** Let `before_fails = {f.finding_key for f in before if f.status == "FAIL"}`, `after_fails = {f.finding_key for f in after if f.status == "FAIL"}`, `new_fail_keys = after_fails - before_fails`. Any `INDETERMINATE` in `after` → `INDETERMINATE`; `len(new_fail_keys) > 0` → `REGRESSION`; `target_key not in after_fails` and `len(new_fail_keys) == 0` → `RESOLVED`; `target_key in after_fails`, `len(new_fail_keys) == 0`, and `measured_value` improved → `PARTIALLY_RESOLVED`; else `UNRESOLVED`.
>
> **Locked Geometry Interface (Dev A → Dev B):**
>
> * `validate_geometry(layout: LayoutDocument) -> tuple[LayoutDocument, list[str]]`
>
> * `run_all_rules(layout: LayoutDocument, config: RuleConfig) -> list[RuleFinding]`
>
> * `run_single_rule(layout: LayoutDocument, rule_id: str, config: RuleConfig) -> list[RuleFinding]`
>
> * `compare_revisions(layout_a: LayoutDocument, layout_b: LayoutDocument) -> RevisionDiff`
>
> **Locked Agnes 3.0 Flash Integration (Dev B):**
>
> * Model: `agnes-3.0-flash` (`agnes-2.5-flash` retires Nov 30, 2026).
>
> * Base URL: `AGNES_BASE_URL=[https://apihub.agnes-ai.com/v1](https://apihub.agnes-ai.com/v1)`, call `POST {AGNES_BASE_URL}/chat/completions` with `Authorization: Bearer $AGNES_API_KEY` (`.env` only).
>
> * `max_tokens=2048` (our setting; retry once at `4096` if `finish_reason == "length"`). Prompt-enforced JSON + Pydantic validation + 1 repair retry. Exponential backoff + jitter (`1s, 2s, 4s`, max 3 retries) on `429`/`5xx`/timeouts.
>
> * Allowed proposal actions: `move_element`, `rotate_element`, `remove_element` (`movable=True` only), `widen_opening` (doors only), `flag_for_manual_redesign`. Cap feedback loop at `max_iterations = 3`.
>
> **Locked API Endpoints (`/api/v1`):**
>
> * Joint: `POST /projects`, `GET /projects/{id}` returns `layout_a_version_id` and `layout_b_version_id` (nullable when not uploaded).
>
> * Dev A: `POST /projects/{id}/layouts` (body: `{ "layout": LayoutDocument }`), `POST /projects/{id}/layouts/dxf/inspect`, `POST /projects/{id}/layouts/dxf/import`, `POST /projects/{id}/compare`, `POST /projects/{id}/check`, `GET /projects/{id}/findings`
>
> * Dev B: `POST /findings/{finding_id}/propose`, `POST /proposals/{proposal_id}/verify`, `POST /verifications/{ver_id}/approve`, `GET /projects/{id}/report`

### Part B: What You (Developer B) Need to Do Step-by-Step

1. **Step 0 — Joint `main` Setup (With Developer A):**

   * Put `models/`, `shared/schema.ts`, `db.py`, `main.py`, `routers/projects.py`, `.env.example`, `backend/requirements.txt` (with `shapely>=2.1.0,<3.0.0`, `networkx`, `fastapi`, `pydantic`, `httpx`, `ezdxf`), and `fixtures/layouts/c03_vA.json` + `c03_vB.json` on `main`.

   * Switch to your branch: `git checkout dev-b/agnes-verification && git merge main`.

2. **Step 1 — Verify Agnes 3.0 Flash Access:**

   * Create `.env` locally with `AGNES_API_KEY=...` and `AGNES_BASE_URL=[https://apihub.agnes-ai.com/v1](https://apihub.agnes-ai.com/v1)`.

   * Run a 10-line smoke test against `POST /chat/completions` with `model: "agnes-3.0-flash"` to verify your key, token usage fields, and JSON output reliability.

3. **Step 2 — Build B's Core Engine Against a Mock `run_all_rules`:**

   * Create `tests/mocks.py` with a deterministic mock `run_all_rules(layout, config)` for `C03` (returns `EXIT_OBSTRUCTION` when `FURN-012` is on `ROUTE-01`, `CORRIDOR_CLEARANCE` `FAIL` when `FURN-012` moves into `CORR-01`, and all `PASS` when `FURN-012` moves to `ROOM-02`).

   * Implement in order:

     1. `backend/app/engine/applier.py` (whitelist check, `model_copy(deep=True)`, `shapely.affinity.translate/rotate`, `validate_geometry` check).

     2. `backend/app/engine/verifier.py` (the exact `before_fails` / `after_fails` / `new_fail_keys` set logic).

     3. `backend/app/ai/context_builder.py` (`5.0 m` `STRtree` slice + `previous_attempts`).

     4. `backend/app/ai/agnes_client.py` (retries, backoff, Pydantic validation + 1 repair retry, token/cost logging).

     5. `backend/app/engine/baseline.py` (Approach A: deterministic normal-vector shift heuristic).

     6. `backend/app/routers/verification.py` (your 4 routes: `propose`, `verify`, `approve`, `report`).

4. **Step 3 — Build B's Frontend & Tests:**

   * Write `ProposalPanel.tsx` and `VerificationView.tsx`, passing the working-copy element coordinates to Dev A's `<FloorPlanViewer proposedOverlay={...} />`.

   * Write `pytest` tests for mocked `429`/timeout/bad-JSON, prohibited actions, deep-copy immutability, and the full `C03` regression loop.

5. **Step 4 — Swap Mock for Dev A's Real Engine & Run Benchmark:**

   * Merge `dev-a/spatial-dxf-viewer` and `dev-b/agnes-verification` into `main` via PRs.

   * Replace the mocked `run_all_rules` import in `verifier.py` with Dev A's `backend/app/engine/rules.py`.

   * Run `eval/run_benchmark.py` across Approaches A, B, and C on `C01`–`C08+` (including Dev A's DXF fixtures) to generate your final evaluation metrics.

