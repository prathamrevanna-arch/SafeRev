# SafeRev

Compare building plan revisions, inspect deterministic five-rule review checks, and review bounded AI suggestions in one workspace.

> **Demo Scope & Disclaimer:** SafeRev is an engineering review aid for synthetic demo plans using **illustrative, unverified** thresholds (`SafeRev Demo Illustrative v1`). It does **not** certify a building, establish code compliance, guarantee safe egress, or direct emergency response.
>
> - **Enabled demo rules (exact scope):** `R01` (Units & plan bounds), `R02` (Supported geometry validation), `R03` (Room-to-exit reachability), `R04` (Corridor clear width), `R07` (Exit-route obstruction).
> - **Deferred (not enabled, evaluated, or counted in this demo):** `R05`, `R06`, `R08` (door width), `R09`, and `R10`. DXF input is available only through the explicit inspection, layer-mapping, and scale-confirmation workflow in `frontend-new/`.

---

## Supported frontend

`frontend-new/` is the current SafeRev web app. Use it for local work and deployment builds. The older `frontend/` and `frontend-3d/` directories are retained as legacy work and are excluded from the current run instructions and CI.

## Prerequisites

- **Python 3.11+** (verified locally on Python 3.11.16; GitHub Actions CI in `.github/workflows/pytest.yml` runs Python 3.12)
- **Node.js 24** and `npm` (the supported `frontend-new/` app is built by GitHub Actions).
- **Platform:** Instructions below target a fresh checkout on **Windows (PowerShell)**. CI verifies the backend `pytest` suite and builds `frontend-new/` on `ubuntu-latest`.

## First run

From the repository root on Windows PowerShell:

1. Create your private local `.env` file from `.env.example`:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   `.env.example` defines:
   - `AGNES_API_KEY` — optional for offline deterministic review; required only if you want live AI suggestions via `POST /api/v1/agnes/runs`. Keep `.env` local (it is ignored by Git and secrets are never sent to the browser).
   - `AGNES_BASE_URL` — defaults to `https://apihub.agnes-ai.com/v1` in both `.env.example` and `backend/app/ai/agnes_client.py`.
   - `FIREPLAN_DB_PATH` — defaults to `fireplan.sqlite3` in the current working directory.

   The model used by `backend/app/ai/agnes_client.py` is the fixed constant `AGNES_MODEL = "agnes-3.0-flash"` (there is no `AGNES_MODEL_ID` environment variable). Deterministic scenarios, JSON plan uploads, A/B comparisons, and R01/R02/R03/R04/R07 rule assessments run completely offline without an Agnes key.

2. Create and activate a Python virtual environment, verify that it uses Python 3.11+, and install backend dependencies:

   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python --version
   ```

   Confirm `python --version` prints **3.11 or higher** (such as `Python 3.11.x` or `Python 3.12.x`). If it prints a version below 3.11, run `deactivate` and `Remove-Item -Recurse -Force .venv`, then install Python 3.11+ (or run `py -3.12 -m venv .venv` / `py -3.11 -m venv .venv` if multiple Python versions are installed, or `python -m venv .venv` if the `py` launcher is unavailable) and recreate `.venv` before continuing. Once Python 3.11+ is confirmed inside the activated environment, install dependencies:

   ```powershell
   python -m pip install -r backend/requirements.txt
   ```

   *(If PowerShell blocks script activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first, or invoke `.venv\Scripts\python.exe` directly. On Linux/macOS shells where Python 3.11+ is `python3`, the equivalent virtual environment step is `python3 -m venv .venv && source .venv/bin/activate`.)*

## Run locally

In Terminal 1 (from the repository root, with `.venv` activated), start the FastAPI backend:

```powershell
python -m uvicorn backend.app.main:app --reload
```

In Terminal 2, start the supported React/Vite frontend:

```powershell
Set-Location frontend-new
npm ci
npm run dev
```

Open `http://127.0.0.1:5176`. This is the only frontend CI builds; its Vite proxy sends `/health` and `/api` requests to the backend on port `8000`. Use the project workflow to create or open a project, add a sample or plan file, and run a single-plan review or A/B comparison.

Custom JSON plans must match SafeRev’s canonical `LayoutDocument` schema (`layout_version_id`, `units: "m"`, `source_units`, `unit_resolution_status`, `transform`, ordered `bounds`, and valid `elements` with closed meter-based coordinates). DXF files use a separate inspection and explicit layer-mapping/scale-confirmation flow before the backend normalizes them. Non-rectangular corridors require a complete `properties.spine`; branching T/Y corridors must be split into non-overlapping mapped corridor segments or supplied with a complete supported spine, otherwise `R04` may return `INDETERMINATE`. Arbitrary JSON schemas are **not** supported (`422` / schema error), and only the five enabled demo rules (`R01`, `R02`, `R03`, `R04`, `R07`) are evaluated (`R05`, `R06`, `R08`, `R09`, `R10` remain deferred).

### Architecture & authority boundaries

- **Deterministic core owns validity and status:** Geometry validation, unit/scale checks (`R01`), shape validity (`R02`), egress graph checks (`R03`, `R04`, `R07`), verification (`RESOLVED` / `PARTIALLY_RESOLVED` / `UNRESOLVED` / `REGRESSION` / `INDETERMINATE`), and revision diff impact traces are assigned exclusively by Python backend code.
- **Profile thresholds:** Both scenarios bind explicitly to immutable profile `saferev-demo-illustrative-v1` (`R01` bounds `1.0–100.0 m`, `R04` min corridor clear width `1.20 m` / `critical_width_ratio = 0.75`, `R07` buffer `0.00 m`, `junction_exclusion_radius_m = 0.40 m`, `corridor_max_sample_step_m = 0.25 m`, `precision_m = 0.001 m`, `min_polygon_area_m2 = 0.01 m²`, max repair area change `1%`). Thresholds are read-only in the UI.
- **Agnes authority (`POST /api/v1/agnes/runs`, fixed model `agnes-3.0-flash`):** The server owns the bounded propose → working-copy preview → 5-rule verification → retry loop (max `3` proposal attempts per objective; max `2` transient transport retries per provider call kept distinct from proposal attempts; invalid/manual-redesign attempts produce `after_assessment = null`; no `widen_opening` action). Agnes outputs are untrusted proposals and cannot set rule statuses or approve candidates. Human approval (`POST /api/v1/verifications/{ver_id}/approve`) remains a separate explicit step and never mutates A/B originals.

### Verification commands

From the repository root with `.venv` activated (no live paid Agnes calls):

```powershell
# Backend deterministic & API test suite
python -m pytest

# Backend linter
python -m ruff check backend
```

From `frontend-new/` after `npm ci`:

```powershell
# Frontend TypeScript check and production build (also run in CI)
npm run build
```

---

## Demo Evidence

This section records the reproducible verification protocol and benchmark evidence table for the frozen synthetic demo scenarios against the **Manual Five-Rule Review v1** baseline defined in the demo blueprint (`docs/saferev_v3-demo-build-blueprint_final`, §13.1 & §18.2).

### Baseline method: Manual Five-Rule Review v1

1. **Identical inputs & scope:** Both the human manual reviewer and SafeRev receive the exact same frozen synthetic fixture JSON(s) (`c03_vB.json` for `c03-single-plan`; `c03_vA.json` + `c03_vB.json` for `c03-ab-revision`) and identical illustrative profile parameters (`SafeRev Demo Illustrative v1`, enabled rules `R01`, `R02`, `R03`, `R04`, `R07` only; `R05`, `R06`, `R08`, `R09`, `R10` excluded).
2. **Correctness reference:** Pre-authored frozen expected `AssessmentResult` JSON files (`fixtures/expected/c03_single_plan.assessment.json` and `fixtures/expected/c03_ab_revision_b.assessment.json`) are the sole source of truth for expected detections, outcomes, and subject statuses. The manual reviewer serves strictly as a workflow/elapsed-time baseline, not the oracle for geometric truth.
3. **Alternating replay & timing protocol:** Replay each frozen scenario three times per reviewer in alternating order (`Manual → SafeRev`, then `SafeRev → Manual`) while recording wall-clock elapsed review seconds from opening the task to recording the final checklist / SafeRev decision, along with number of review actions, detections, misses, false positives, uncertainty handling, Agnes proposal attempts (max 3), invalid proposals, transport retries (max 2), provider errors, reviewer decisions, and API token/cost fields.
4. **Practice and recall effects note (timing caveats):** Repeating the identical synthetic plans creates recall and practice effects across alternating trials. Treat all timing comparisons as exploratory only; when only one reviewer or fewer than three alternating replays are available, report that limitation explicitly. Do not claim expert validation or broad speed/accuracy gains from this small synthetic sample.

#### Manual Five-Rule Review v1 Checklist

Use this identical five-rule sheet when collecting manual baseline observations (do **not** evaluate deferred rules `R05`, `R06`, `R08`, `R09`, `R10`):

- [ ] **R01 — Units & plan bounds:** Confirm `source_units`, `unit_resolution_status`, exact `scale_factor_to_m` match, and normalized bounds extent (`1.0–100.0 m`). Flag unresolved units as `INDETERMINATE`; invalid scale/bounds as failing.
- [ ] **R02 — Supported geometry validity:** Inspect room, corridor, door, route, exit, and furniture coordinates for degenerate/empty/self-intersecting or sub-`0.01 m²` polygons.
- [ ] **R03 — Room reachability:** Trace connected room → door → corridor → exit paths (`EXIT_REACHABILITY:{room_id}`); mark uncertain/broken connectivity rather than assuming pass.
- [ ] **R04 — Corridor clear width:** Check clear navigable corridor width outside the `0.40 m` junction exclusion zone against `1.20 m` (`critical < 0.90 m`), including obstacle pinches (`CORRIDOR_CLEARANCE:{corridor_id}`).
- [ ] **R07 — Exit-route obstruction:** Check shortest distance between every obstacle (`furniture` / `equipment`) and its nearest `exit_route` (or nearest `exit`) against `0.00 m` buffer (`EXIT_OBSTRUCTION:{route_or_exit_id}:{obstacle_id}`).

### Repeatable deterministic replay (no live paid Agnes calls)

To verify reproducible deterministic scenario loading, A/B diffing, and 100% parity against the frozen expected `AssessmentResult` JSONs cleanly without spending Agnes tokens (with `.venv` activated at the repository root):

```powershell
python scripts/replay_demo_scenarios.py
# Or structured JSON output:
python scripts/replay_demo_scenarios.py --format json
```

Verified offline replay output (`c03-single-plan` & `c03-ab-revision` against the frozen `fixtures/expected/` snapshots):

| Scenario | Flow | Profile | Outcome | Rules (eval / applicable) | Fail keys | Diff | Matches frozen expected |
|---|---|---|---|---|---|---|---|
| `c03-single-plan` | `single_plan` | `saferev-demo-illustrative-v1` | `CRITICAL_EGRESS_VIOLATION` | 5 / 5 (`R01` PASS, `R02` PASS, `R03` PASS, `R04` FAIL, `R07` FAIL) | `CORRIDOR_CLEARANCE:CORR-01`, `EXIT_OBSTRUCTION:ROUTE-01:FURN-012` | N/A (`single_plan`) | PASS (`fixtures/expected/c03_single_plan.assessment.json`) |
| `c03-ab-revision` | `ab_revision` | `saferev-demo-illustrative-v1` | `CRITICAL_EGRESS_VIOLATION` | 5 / 5 (`R01` PASS, `R02` PASS, `R03` PASS, `R04` FAIL, `R07` FAIL) | `CORRIDOR_CLEARANCE:CORR-01`, `EXIT_OBSTRUCTION:ROUTE-01:FURN-012` | 8 total (1 `MODIFIED`: `FURN-012`, 7 `UNCHANGED`) | PASS (`fixtures/expected/c03_ab_revision_b.assessment.json`) |

### Curated regression walkthrough (not a live Agnes result)

The optional `scn-10-regression` scenario starts with movable `FURN-012` narrowing `CORR-A` and blocking `ROUTE-A`. Its clearly labelled **Play curated regression example** action applies one fixed move that clears `CORR-A` but places the cabinet across `ROUTE-B`. SafeRev runs the complete enabled rule set on that working copy and reports the new `EXIT_OBSTRUCTION:ROUTE-B:FURN-012` as a regression. This proposal is seeded fixture data, not a response from Agnes; it is not included in the C03 frozen-parity table or in measured human/live-Agnes metrics.

### Manual baseline & interactive SafeRev evidence table

Measurements below reflect only verified offline facts; human manual-baseline timing, manual accuracy counts, and live Agnes API run observations are explicitly marked **`Not measured`** until collected by the team (see [Practice and recall effects note](#baseline-method-manual-five-rule-review-v1) before interpreting any future timing column).

| Metric (per task across frozen scenarios) | Manual Five-Rule Review v1 (`c03-single-plan`) | SafeRev (`c03-single-plan`) | Manual Five-Rule Review v1 (`c03-ab-revision`) | SafeRev (`c03-ab-revision`) |
|---|---|---|---|---|
| **In-scope rule evaluations (eval / applicable / indet / not-eval)** | Not measured | `5 / 5 / 0 / 0` (offline verified) | Not measured | `5 / 5 / 0 / 0` (offline verified) |
| **Finding detections vs frozen expected (TP / FP / FN of 2 expected FAIL, 11 PASS)** | Not measured | `2 / 0 / 0` against frozen expected (offline verified) | Not measured | `2 / 0 / 0` against frozen expected (offline verified) |
| **Uncertain / missing-input cases handled correctly** | Not measured | N/A in synthetic `c03_vB.json` (verified on R01/R02/R03/R04 unit tests) | Not measured | N/A in synthetic `c03_vA`/`c03_vB` pair |
| **Reviewer elapsed time (s, 3× alternating trials; *exploratory due to practice/recall effects*)** | Not measured | Not measured | Not measured | Not measured |
| **Reviewer action count** | Not measured | Not measured | Not measured | Not measured |
| **Live Agnes proposal attempts (1–3) / invalid outputs / target-resolved / regressions** | N/A | Not measured | N/A | Not measured |
| **Live Agnes transport retries (0–2) / provider errors (`429`/`502`/`504`)** | N/A | Not measured | N/A | Not measured |
| **Live Agnes model / token usage / cost status** | N/A | Not measured (configured `agnes-3.0-flash`) | N/A | Not measured (configured `agnes-3.0-flash`) |
| **Human reviewer decision (`APPROVED` / `REJECTED`)** | N/A | Not measured | N/A | Not measured |

### Limitations & deferred post-demo capabilities

- All curated scenarios (`fixtures/layouts/c03_vA.json`, `fixtures/layouts/c03_vB.json`) use synthetic coordinates and unverified illustrative thresholds (`ILLUSTRATIVE_UNVERIFIED`); results are not validated against any real building or adopted building code.
- Branching T/Y corridors must be split into non-overlapping mapped `corridor` segments or supplied with a complete supported `properties.spine`; otherwise `R04` may return `INDETERMINATE`.
- Rules `R05`, `R06`, `R08`, `R09`, and `R10` are deferred and excluded from all denominators, profile runs, and UI counts.
- DXF drawing import (`fixtures/layouts/dxf_sample_mm.dxf` and `/layouts/dxf/{inspect,import}` backend routes) is **deferred post-demo** and inaccessible from the demo UI.
