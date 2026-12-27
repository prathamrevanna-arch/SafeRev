# SafeRev acceptance checklist

## Outcome

Builder owns implementation and backend/tests regressions in milestone order. QA records PASS only against fresh evidence.

- [x] PASS M1 study.py — centered 4x3 m head passes the requested limits with both tested presets. Validate rectangular S*L, spacing, perpendicular wall limits, open seams vs real walls, L shapes, columns, true gaps and narrow corridors. Propose distinct reachable stations through the 500 m² minimum even at zero uncovered samples.
- [x] PASS M2 egress.py and applier.py — honor width_m, ignore only mounting contact, retain real collisions. Signs see across open corridor seams and low objects, respect walls and explicit full-height barriers.
- [x] PASS M3 access.py, verification.py, applier.py, navigation.py, rules.py and study.py — /egress returns 429 over budget. Reuse baseline navigation across up to 40 candidates and share compatible R03/study navigation. Verify construction counts and unchanged results.
- [x] PASS M4 verification.py, useRanking.ts and extracted frontend module — promote Agnes's exact choice and select its result through polling. Preserve fallback and stale-run protections. Extract a hook or panel with zero added App.tsx lines.

## Automated Checks

- [x] PASS New pytest regressions cover M1–M4 including negative controls, ranking selection and rate limiting. Existing contracts and schema parity remain intact.
- [x] PASS Full pytest exits 0.
- [x] PASS ruff check backend exits 0.
- [x] PASS npm --prefix frontend-new run build exits 0.
- [x] PASS Run frontend Playwright suite from scratch and audit staged, unstaged and new files against AGENTS.md.

## Visual Checks

- [x] PASS Playwright MCP desktop 1440x900 — exercise changed UI, review layout, contrast, canvas and overflow, capture fresh screenshot and zero console errors.
- [x] PASS Playwright MCP mobile 390x844 — repeat the same checks and capture fresh screenshot and zero console errors.

## Out of Scope

No secrets, deployment configuration, deployments, production data changes, new API contracts or formal code certification.

## QA evidence for 2026-12-18

Ran against an isolated checkout of the working sources with fresh test databases. SHA-256 matched all 15 changed source and test files. No schema or deploy configuration changed. The API kept its existing response shape. The navigation changes belong in navigation.py and the verification router. The separate verifier.py entry point needed no edit.

| Command | Exit | Observed output |
| --- | --- | --- |
| `python -m pytest -q` | 0 | `154 passed, 1 warning in 12.62s` |
| `python -m pytest -q backend/tests/test_core_regressions.py backend/tests/test_workspace.py::test_ranking_promotes_second_checked_move` | 0 | `13 passed, 1 warning in 3.81s` |
| `ruff check backend` | 0 | `All checks passed!` |
| `npm.cmd --prefix frontend-new run build` | 0 | `✓ 241 modules transformed.` and `✓ built in 2.88s` |
| `npm.cmd exec playwright test` from frontend-new | 0 | `7 passed (1.1m)` |
| `git diff --check` and `git diff --cached --check` | 0 | No whitespace errors. Git emitted LF to CRLF notices. |
| `git diff --numstat frontend-new/src/App.tsx` | 0 | 0 added, 13 deleted |

### Regression observations

- The full illustrative assessment returned `('HEADS', 'PASS')` for the centered 4 by 3 m room with moderate and us-a. These presets use the same sprinkler inputs. The tests verify the requested geometry limits, without certifying either standard. The isolated room has no exit, so its travel assessments were indeterminate.
- The 500 m² moderate hall started with one station and zero outside samples. Three distinct additions met the minimum of four. The ninth egress POST returned 429 after eight 200s.
- Station checks and R03/study evaluation constructed three graphs for the baseline and two different moves. A different snap tolerance produced a separate graph.
- The provider double chose the second checked move. The API promoted it to first and persisted it as the result. Playwright simulated the ranked reply over real checked placements and verified the pressed option. Review controls wait for ranking to finish or expire.
- Both MCP runs reported `Total messages: 3 (Errors: 0, Warnings: 0)`. Desktop document width was 1425 px and mobile was 375 px. The selected option was legible, both 3D comparisons rendered, and neither viewport overflowed.

[Desktop selection](.playwright-mcp/saferev-desktop.png) · [Desktop canvas](.playwright-mcp/page-2026-12-18T14-40-31-413Z.jpeg) · [Mobile selection](.playwright-mcp/saferev-mobile.png) · [Mobile canvas](.playwright-mcp/page-2026-12-18T14-40-47-933Z.jpeg)

### Frontend build output

```text
> saferev-new-frontend@0.1.0 build
> tsc --noEmit && vite build

vite v6.4.6 building for production...
transforming...
✓ 241 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                        0.61 kB │ gzip:   0.38 kB
dist/assets/PlanViewer-CpW0zVVV.css    2.95 kB │ gzip:   1.12 kB
dist/assets/index-DgE4fzD1.css        80.14 kB │ gzip:  16.70 kB
dist/assets/index-BuU9Wynt.js        526.77 kB │ gzip: 156.71 kB
dist/assets/PlanViewer-DQ6P_ZKI.js   690.61 kB │ gzip: 179.16 kB

(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 2.88s
```

### Pytest output

```text
........................................................................ [ 46%]
........................................................................ [ 93%]
..........                                                               [100%]
============================== warnings summary ===============================
.venv\Lib\site-packages\fastapi\testclient.py:1
  C:\Users\Pratham\AppData\Local\Temp\SafeRev-QA-1956\.venv\Lib\site-packages\fastapi\testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
154 passed, 1 warning in 12.62s
```

### Playwright output

```text
npm.cmd : [WebServer] INFO:     Started server process [9064]
At line:16 char:1
+ npm.cmd exec playwright test > ../playwright.log 2>&1
+ ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : NotSpecified: ([WebServer] INF... process [9064]:String) [], RemoteException
    + FullyQualifiedErrorId : NativeCommandError
 
[WebServer] INFO:     Waiting for application startup.
[WebServer] INFO:     Application startup complete.
[WebServer] INFO:     Uvicorn running on http://127.0.0.1:8251 (Press CTRL+C to quit)
[WebServer] (node:23924) Warning: The 'NO_COLOR' env is ignored due to the 'FORCE_COLOR' env being set.
[WebServer] (Use `node --trace-warnings ...` to show where the warning was created)

Running 7 tests using 1 worker

(node:5784) Warning: The 'NO_COLOR' env is ignored due to the 'FORCE_COLOR' env being set.
(Use `node --trace-warnings ...` to show where the warning was created)
  ✓  1 tests\review.spec.ts:14:1 › revision review, constrained repair, adoption, export and reopen (14.8s)
  ✓  2 tests\review.spec.ts:120:1 › one workspace, independent cameras and example equipment (6.4s)
  ✓  3 tests\review.spec.ts:210:1 › single plan uses the equipment draft for Agnes and explains its markers (8.0s)
  ✓  4 tests\review.spec.ts:280:1 › 3D route scenarios use an uploaded plan and keep the source intact (6.0s)
  ✓  5 tests\review.spec.ts:351:1 › two exits, blocked equipment and sign relays (7.7s)
  ✓  6 tests\review.spec.ts:414:1 › mobile review explains door settings and keeps them out of the default view (5.8s)
  ✓  7 tests\review.spec.ts:479:1 › polling selects the promoted checked move (5.5s)

  7 passed (1.1m)
```

## Mission A — conditional furniture repair
Architect gates before implementation. Local research/conditional-repair only, no push or deploy. No changes to main, secrets, persistence, approval, existing route behavior or App state.

- [x] PASS A1 Builder • engine/conditional.py and tests/test_conditional_repair.py. Freeze one plan/profile/check set and 1–3 distinct ranked furniture moves. Validate explicit door, swing_side, allowed values, source and confirmation. Reject empty/invalid sets. Exhaust paired before/after rules and audit_doors with navigation reuse. Prove immutable input, target clearance, no new/worse faults or uncertainty, rectangular/L-shaped spaces and narrow corridor controls. Single-floor exit obstruction fixture A PASSES_ALL_TESTED 2/2, B DEPENDS_ON_ANSWER 1/2 with exact D2 contrast, C REJECTED 0/2 with reasons. Missing hinge, incomplete coverage, unbounded geometry or timeout yield NOT_VERIFIED.
- [x] PASS A2 Builder after A1 • router, access.py, shared/schema.ts and frontend-new/contracts/schema.ts. Opt-in POST /api/v1/conditional-repair returns frozen moves, scope, tested counts, evidence and decisive question. Verify validation, parity and HTTP 429.
- [x] PASS A3 Builder after A2 • ConditionalPanel.tsx beside CandidatePanel, scoped styles and browser test. Explicit preview only, confirmed/missing details, status badges, check and case counts, paired evidence with decisive 3D door focus, answer and I don't know preserve original plan. No approval action or claims beyond tested scope.
- [x] PASS UI Reviewer after A3 • Playwright MCP desktop 1440x900 and mobile 390x844. Inspect screenshots, interaction, canvas size, contrast and overflow, zero console errors. Repeat after fixes.
- [x] PASS QA Verifier • fresh full pytest, ruff check backend, npm --prefix frontend-new run build and Playwright all exit 0. Audit staged, unstaged and new files and local branch, log evidence and any limitations. Builder runs pytest/build each milestone and logs progress at least every 30 min and handoff.

### Mission A local QA sign-off | 2026-12-19 IST

All five gates passed for the local prototype, including the quarter-turn correction. Evidence below is local and ignored by Git.

| Command | Exit | Observed output |
| --- | --- | --- |
| `python -m pytest -q` | 0 | [167 passed, 1 warning in 34.63s](.venv/signoff-pytest.log) |
| `ruff check backend` | 0 | [All checks passed!](.venv/signoff-ruff.log) |
| `npm --prefix frontend-new run build` | 0 | [243 modules transformed, built in 3.20s](.venv/signoff-build.log) |
| `npm --prefix frontend-new exec -- playwright test -c .venv/playwright.config.ts --output .venv/signoff-screens` | 0 | [9 passed (2.0m)](.venv/signoff-playwright.log) |
| `node .venv/connected.cjs <local @playwright/mcp path>` | 0 | [Both consoles recorded Total messages: 0 (Errors: 0, Warnings: 0)](.venv/mcp-review.log) |

The backend tests cover the three D2 outcomes, missing evidence, the HTTP 429 quota, preservation of the original plan, a second obstructed route and quarter-turn geometry. The browser tests exercised the D2 example. Spot B cleared the target in both cases and hit the cabinet only on the left swing. Choosing Left and then I don't know restored both cases and the missing swing label.

| Playwright MCP review | Canvas in CSS pixels | Panel overflow | Screenshots inspected |
| --- | --- | --- | --- |
| Desktop 1440x900 | 1174 x 429 | 0 px | [Cases](.venv/mcp-shots/cases-1440.png) and [D2](.venv/mcp-shots/door-1440.png) |
| Mobile 390x844 | 290 x 404.11 | 0 px | [Cases](.venv/mcp-shots/cases-390.png) and [D2](.venv/mcp-shots/door-390.png) |

The badges and controls were readable on both screens. The viewer responded to dragging and displayed the selected swing in blue. The local MCP package used an isolated Chrome context supplied through createConnection after its standalone Chrome launcher failed.

**Test scope.** Loopback restrictions required a local test harness. Playwright served the production bundle from disk with system fonts and sent API calls to FastAPI TestClient using temporary SQLite databases. The polling test used the same transport for its intercepted request. Python used the localpipe test adapter for asyncio wakeups. Live HTTP, the Vite proxy and remote font loading remain unverified. Starlette reported an httpx deprecation and Vite reported two chunks above 500 kB.

**Diff audit.** No staged changes or upstream on research/conditional-repair. Main and HEAD remained at dfa5a31. Reviewed the new engine, tests, panel, styles and browser spec plus the route, quota, client, shared contract and candidate wiring. The frontend contract re-exports shared/schema.ts. App.tsx, DB schema, existing approval flows and deployment configuration are unchanged. No commit, push or deployment.

## Mission B — Architect
One integrated milestone with three dependent deliverables. Builder owns implementation and regression tests.
- [x] PASS Engine and projects route. Freeze ≤3 moves, bound Cartesian swing and hinge cases, fail closed on unknowns, count and time. Rank by outcome flips with deterministic witnesses and interacting sets. Compare decision depth with a small exact oracle. Reject stale source, answer, profile and move fingerprints.
- [x] PASS Shared schema, API and ConditionalPanel depend on that report. Keep opt-in and preview only. UI reviewer checks contrast, stale blocking, overflow, canvas drag and console at 1440×900 and 390×844.
- [x] PASS Offline replay depends on engine. Six named scenarios × four strategies, byte-identical CSV on rerun and measured question, wrong and withheld totals.
- [x] PASS QA verifier audits changes and reruns pytest (including rectangle, L, narrow and regressions), ruff, build, Playwright and replay. Exclude App.tsx, approval writes, secrets, publishing and Git history changes.

### Mission B implementation and evidence

The existing rate-limited POST /api/v1/conditional-repair accepts the original swing detail and additional swing or hinge fields. Each preview evaluates up to three fixed moves over at most 16 completions. The server stops its worker after 10 seconds, including worker startup. Unresolved geometry, timeouts and excess completions return NOT_VERIFIED with reasons. Invalid request structure still returns 422. The route retains 8 requests per identity and 30 globally per minute in backend/app/access.py.

Each field scores one point per candidate pass/fail pair differing only in that field. Highest score wins, then ascending field ID. Candidate contrasts map each influential field to zero-based passing and failing case indices. Multiple influential fields identify interactions. On a complete Cartesian product, any nonconstant binary outcome has a single-field flip somewhere along a path between opposite outcomes. That flip need not settle the move for every setting of the other fields. The exact test oracle minimizes worst-case questions to classify all candidates. It matched the heuristic at depth two for opposing swings, the joint case and the joint case with a third irrelevant door. This is fixture-specific.

The v2 SHA-256 fingerprint covers the full typed plan, answers, profile, target and ordered move definitions. Opening evidence resubmits expected_fingerprint. A changed review or pending answer hides the old evidence. TestClient with temporary SQLite returned stale=false for the original and stale=true with empty NOT_VERIFIED cases after either a changed swing answer or moved exit (exit 0). A separate real worker run with a 10 ms test deadline stopped in 15 ms and withheld all moves (exit 0). Conditional results have no approval or persistence path. Ordinary review approvals remain independent.

### UI review

Playwright MCP via node .venv/b-connected.cjs with local @playwright/mcp exited 0. [Console log](.venv/b-mcp.log) recorded zero errors and warnings at both sizes. Reviewed the [contact sheet](.venv/b-contact.png) after fixing text encoding. Both views showed readable contrast pairs and controls, 0 px horizontal overflow and a draggable canvas with the selected door highlighted.

| Viewport | Canvas | Screenshots |
| --- | --- | --- |
| 1440 x 900 | 1174 x 429 | [Joint](.venv/b-mcp-shots/joint-1440.png), [cases](.venv/b-mcp-shots/cases-1440.png), [drawing](.venv/b-mcp-shots/door-1440.png) |
| 390 x 844 | 290 x 404 | [Joint](.venv/b-mcp-shots/joint-390.png), [cases](.venv/b-mcp-shots/cases-390.png), [drawing](.venv/b-mcp-shots/door-390.png) |

### Offline replay v1

Run from repository root with the venv interpreter. The CLI uses the same ordered moves and hidden answers for each method. Single-plan runs verify_proposal on the incomplete drawing. Assume-default fills right swings. Checklist reveals all fields. Selective stops when any move passes every remaining completion or no field can change the verdict. The first qualifying move wins. Wrong means the move failed the fully revealed deterministic checker. These six synthetic examples use the illustrative profile and do not estimate field accuracy.

| Method | Questions | Wrong | Withheld |
| --- | ---: | ---: | ---: |
| Single-plan | 0 | 3 | 0 |
| Assume-default | 0 | 3 | 1 |
| Ask-everything | 8 | 0 | 1 |
| Selective | 3 | 0 | 1 |

### QA Verifier

| Command | Exit | Evidence |
| --- | ---: | --- |
| python -m pytest -p localpipe -q | 0 | [175 passed in 51.62 s](.venv/b-final-tests.log), one Starlette deprecation. Covers geometry regressions, contrasts, bounded oracle, cap, timeout, stale inputs, quota and byte-identical replay |
| ruff check backend | 0 | All checks passed |
| npm --prefix frontend-new run build | 0 | [TypeScript and Vite](.venv/b-final-build.log) succeeded. Two minified chunks above 500 kB |
| python -m backend.scripts.benchmark_conditional --output .venv/conditional-v1.csv | 0 | [24 rows](.venv/conditional-v1.csv), SHA-256 ACF28BF3EFA49C403A24A3FA6E4F4A0386E7A12B258F67A73C07253A861AF59F |
| npm --prefix frontend-new exec -- playwright test -c .venv/playwright.config.ts --output .venv/b-final-shots | 0 | [9 passed in 2.2 min](.venv/b-final-pw.log). Both conditional flows had empty error arrays, including changed answers and the two-door follow-up |

The first run lost a viewer chunk when a rebuild overlapped polling. The complete rerun used one fixed production bundle. The local harness uses SR_ROOT set to the repo, PYTHONPATH including root and .venv, NODE_PATH pointing to frontend-new/node_modules, Chrome, system fonts, TestClient and temporary databases. Live HTTP, the proxy and remote fonts remain untested.

Audit covered the engine, worker, route, tests, replay, shared contract re-export, API and panel changes. No staged diff. git diff --check exited 0. Local research/conditional-repair at 0810efd has no configured upstream or matching remote-tracking branch. App.tsx, ordinary approvals, deployment settings and Git history unchanged.

## Mission C | 2026-12-19 | Architect

One integrated milestone with three dependent acceptance checks.
1. Builder owns conditional.py and the shared sector construction in egress.py. Compare internal exhaustive and request-local reuse modes. Only erase disconnected swing/hinge inputs with proven empty influence on the exact inspected layout. Bypass for studies, overlap, shared corridor, unsupported geometry or changed signature. Retain limits, stale guard, placement and per-case verification.
2. Builder owns benchmark_conditional.py and regression tests. Compare entire semantic reports for A/B, 8/16 completions, overlap and negative controls. Preserve the 24-row replay byte-for-byte. Separate timed inspections, hits and overhead from question counts.
3. Shared report metadata and a compact ConditionalPanel count only if readable. UI review at 1440×900 and 390×844, canvas, overflow and console checks. QA audit, fresh pytest, Ruff, production build, Playwright and measured CSV required. No persistence, deployment, branch changes or App.tsx edits.

### Builder | Equivalence argument and scope

The reusable unit is one whole inspect call (baseline or candidate assessment, navigation and door audit). Each run owns a separate cache and fixed profile. The exact sorted JSON key preserves element order, validated coordinates, moved footprint, all clearance and route inputs, and every relevant door parameter. No rounded coordinates or hash-only comparison. The only omitted inputs are hinge and swing of a disconnected door whose checked sweep has empty influence.

* With study absent, navigation and the enabled assessment rules use closed leaves. The door audit uses the same sector constructor as the signature guard. Its sector must be covered by the placement sweep. Both must be valid. The sweep must be disjoint from every obstacle, exit point, route, corridor and other sweep for the door to be projected out. There are no station checks without study, and no connected-room calculation for that door. Thus its reported hits and pinches are empty and it cannot affect other doors. The raw arc is never presented from the cache.
* Equal projected keys therefore imply identical observable inspection inputs or proven empty interactions. Each successful class is inspected once. Each case still gets its own placement collision check, target verification, answers, contrast selection and evidence. No candidate verdict is cached. The full unprojected request and profile still determine the stale fingerprint.
* A changed key requires a separate inspection. Overlap (including touching sweeps), multiple sweeps on one corridor, study settings and unsupported signatures bypass reuse. Existing unknown, 16-completion and 10-second guards remain. This argument is specific to the current inspection dependencies. Revisit it if rules start consuming arcs or swing direction.
* Tests compare complete ordered reports except compute metadata. This covers all case pass bits, tested and passed totals, status, reason, next field, contrasts, interacting sets and fingerprints. Overlap is independently checked by spying on real inspections. Additional cases include partial baseline reuse, a new route obstruction, L-shaped room, narrow hall, shared corridor, unsupported signature, stale input and caps.

### UI Reviewer and QA Verifier | 2026-12-19

| Gate | Exit | Observed evidence |
| --- | ---: | --- |
| python -m pytest -p localpipe -q | 0 | [191 passed in 61.51 s](.venv/c-final-tests.log), including 16 new differential and control tests. One Starlette deprecation warning |
| ruff check backend | 0 | All checks passed |
| npm --prefix frontend-new run build | 0 | [TypeScript and Vite passed](.venv/c-final-build.log). Two chunks over 500 kB |
| npm --prefix frontend-new exec -- playwright test -c .venv/playwright.config.ts --output .venv/c-shots | 0 | [9 passed](.venv/c-pw.log) before final counter wording |
| npm --prefix frontend-new exec -- playwright test -c .venv/playwright.config.ts conditional.spec.ts --workers=2 --output .venv/c-final-shots | 0 | [Both reruns passed](.venv/c-final-pw.log), zero console or page errors at both widths |
| python -m backend.scripts.benchmark_conditional --output .venv/c-baselines.csv --perf-output .venv/c-perf.csv | 0 | [24 baseline rows](.venv/c-baselines.csv) identical to Mission B SHA-256 ACF28BF3EFA49C403A24A3FA6E4F4A0386E7A12B258F67A73C07253A861AF59F. [16 compute rows](.venv/c-perf.csv), zero mismatches |

Reviewed [desktop 1440×900](.venv/c-final-shots/conditional-conditional-preview-1440/paired.png) and [mobile 390×844](.venv/c-final-shots/conditional-conditional-preview-390/paired.png). The counter fits on one line, profile wraps and controls remain readable. Overflow assertions and canvas drag passed at 1174×429 and 290×404. Existing offline Chrome harness uses TestClient, temporary databases and system fonts. Live HTTP, remote fonts and proxy untested.

| Mode across 8 scenarios | Whole inspections | Reused | Runtime ms | Signature/cache ms | Mismatches |
| --- | ---: | ---: | ---: | ---: | ---: |
| exhaustive | 132 | 0 | 3257.23 | 0 | 0 |
| equivalence_reuse | 72 | 60 | 1923.84 | 82.23 | 0 |

Single local run per mode, including overhead and excluding subprocess startup. Four distant-door fixture (one local, three distant) saved 56 of 64 inspections. Disconnected door saved 4 of 8. Overlap retained all 16. Question counts remain separate at 0, 0, 8 and 3 in baseline order.

Audited staged (empty), unstaged and new mission files. Local research/conditional-repair at 0810efd has no configured upstream or matching remote-tracking branch. Preview POST retains 8 per identity and 30 global per minute. Shared types re-exported by frontend. App.tsx untouched. No commit, push or deployment.

## Mission D — architect acceptance plan
1. Benchmark owner (backend/scripts/benchmark_conditional.py, reuse tests): create 30–50 doors, 10+ rooms and branching corridors. Compare complete reports excluding telemetry for 16 completions, fail on incomplete cases or disagreement. Record five alternating pairs and medians.
2. Intake owner (importers/ifc_importer.py, routers/projects.py, access.py, fixture and API tests): bounded single-floor STEP, metric placement, declared operations and explicit nulls, warnings, invalid input and 429. Persist validated B only. Reuse existing layout contracts.
3. UI owner (api, extracted uploader, ConditionalPanel and Playwright): import single plan without mapping, surface warnings and opt in to preview for a real route obstruction. Preserve caps, stale checks and no approvals. Review desktop/mobile screenshots, canvas and error logs.
4. QA: audit diff and rerun pytest, ruff, build and Playwright. Local branch only, no credentials, deployment or certification.

### Mission D implementation and benchmark

- [x] **Import IFC** uploads directly as B with existing project access controls and geometry validation. Limits are 8 per identity and 30 overall per minute. Import persists the plan and triggers standard review. **Check Unknown Doors** and evidence request conditional previews only.
- [x] Deterministic STEP subset because IfcOpenShell was unavailable offline. One floor, 4 MiB, SI m/cm/mm, planar nested placements, polylines and vertical rectangle or closed polyline extrusions. Requires door widths. No general solid modelling or multi-storey selection. Corridor and exit labels, Exit route annotations and fixed/built-in names drive classification. Verify inferred connections and furniture mobility. Only unambiguous single-swing operations resolve the hand. Missing or conflicting values retain null hinge and swing, UNKNOWN direction and named warnings. Existing shared contracts suffice.
- [x] [Synthetic fixture](fixtures/layouts/sample_office.ifc) contains six rooms, one corridor, six walls, eight doors, two exits and six furniture items. D1 and D2 each need swing and hinge. A cabinet obstructs the annotated route. Direct previews probe two opposite translations perpendicular to the dominant route axis. Checks remain illustrative, capped at 16 combinations and 10 seconds. No approval or certification. Existing proposal previews retain their moves.
- [x] Ran `python -m backend.scripts.benchmark_conditional --office` with exit 0. Five pairs alternated which mode ran first. The 35 m × 15 m synthetic floor has 15 rooms, main and branch corridors, two exits and 30 doors. D2 and D3 jointly affect the candidate. Two distant links have unresolved connectivity. Each mode completed 16 combinations per pair. Compared full ordered reports excluding compute telemetry. A mismatch or incomplete result aborts the run.

| Mode | Median runtime ms | Whole checks | Reused checks | Median cache overhead ms | Mismatches |
| --- | ---: | ---: | ---: | ---: | ---: |
| exhaustive | 3839.31 | 32 | 0 | 0.00 | 0 |
| equivalence_reuse | 3565.29 | 32 | 0 | 22.55 | 0 |

In-process runtime includes cache overhead and excludes worker startup. The adjacent local sweeps touch and several doors share a corridor. Mission C conservatively falls back to independent inspections. This run establishes agreement on this fixture only. No speedup from reuse was demonstrated.

### Mission D QA

| Gate | Exit | Fresh evidence |
| --- | ---: | --- |
| `python -m pytest -p localpipe -q` | 0 | [203 passed in 75.99 s](.venv/d-final-tests.log), 191 prior tests plus 11 IFC cases and the large-plan oracle. Includes unknown/conflicting operations, type metadata, m/cm/mm, rotation, narrow hall, L-room, malformed input, persistence and HTTP 429. One Starlette deprecation. |
| `ruff check backend` | 0 | All checks passed |
| `npm --prefix frontend-new run build` | 0 | [TypeScript and Vite passed](.venv/d-final-build.log). Two existing bundle size warnings above 500 kB. |
| `npm --prefix frontend-new exec -- playwright test --config=.venv/playwright.config.ts --output=.venv/d-signoff --workers=2` | 0 | [11 passed in 2.7 minutes](.venv/d-signoff.log) after scoping old selectors to the proposal details and JSON file input. Superseded run stopped. |
| `git diff --check` and `git diff --cached --check` | 0 | Audited unstaged and new mission files. No staged changes. Branch research/conditional-repair, no upstream or matching remote tracking ref. No commits, pushes or deploys. |

UI evidence from Playwright CLI with system Chrome and a fixed production bundle. Loopback restrictions required the offline harness, temporary SQLite databases and FastAPI TestClient with the localpipe adapter. The harness materializes browser-encoded FormData as bytes before interception because Chrome omitted file-backed bytes. System fonts used. Live network, proxy and remote fonts unverified.

- [x] Desktop 1440×900 [upload](.venv/d-signoff/ifc-IFC-office-preview-1440/upload.png), [preview](.venv/d-signoff/ifc-IFC-office-preview-1440/preview.png), [3D](.venv/d-signoff/ifc-IFC-office-preview-1440/evidence.png). Canvas 1195×429.
- [x] Mobile 390×844 [upload](.venv/d-signoff/ifc-IFC-office-preview-390/upload.png), [preview](.venv/d-signoff/ifc-IFC-office-preview-390/preview.png), [3D](.venv/d-signoff/ifc-IFC-office-preview-390/evidence.png). Canvas 289×404. Controls wrap and panel fits. Labels are dense at mobile scale.
- [x] Both IFC runs checked HTTP 201, two warnings, plan identity, all four missing fields, two complete 16-case previews, evidence recheck, canvas drag, no approval requests and zero console/page errors.

### Mission D follow-up: IFC evidence and unsupported operations
- [ ] Architect/Builder: distinguish supported, unknown, conflicting, and known unsupported IFC door operations; do not send unsupported geometry into hinged-door verification.
- [ ] Architect/Builder: use explicit IFC FireExit flags and room/door space boundaries where available; surface unresolved geometry and inferred connectivity, do not certify exits from names.
- [ ] UI Reviewer: verify missing-hinge flow still works and unsupported operations are plainly reported.
- [ ] QA Verifier: regression tests and fresh backend/build/browser checks; record exact results and any limits. Local research branch only; no commits, pushes, deployments or environment secrets.

#### Mission D follow-up: IFC intake limits
- Missing single-leaf hinge/swing data may enter the conditional preview. Declared unsupported or conflicting operations instead withhold hinged-door checking; the finding panel explains why.
- A door name does not create an exit. The importer reads the typed IFC Pset_DoorCommon FireExit flag and adds a modeled exit marker only when one modeled space can be linked. Two interior links remain a two-space door. Check the destination in the source model; a flag alone is not professional verification.
- Direct physical IfcRelSpaceBoundary records for a door take priority over the tight geometric fallback. Without explicit links, inferred links carry a warning and larger unmatched gaps require review. No general IFC certification, opening traversal, or multi-storey support is implied.
- Backend final rerun: 208 passed, one existing Starlette/httpx deprecation (90.64 s), with the read-only-secret test configuration and localpipe. Ruff passed. Final TypeScript/Vite build passed with the existing chunk-size warning.

- [x] PASS local offline browser verification on final build: IFC office and unsupported sliding-door scenarios at 1440x900 and 390x844 (4 passed in 49.0 s). The warning is visible with no preview button for the sliding-door case; the ordinary missing-door flow retains the evidence viewer. No console/page errors in these four cases. Screens in .venv/d-followup-final.
- [x] PASS broader browser regressions across runs: 10 passed in the initial suite and 1 route case passed on its stable-build rerun (11.6 s). The initial route case was interrupted because a concurrent rebuild temporarily removed dist/index.html. The final four focused browser tests ran after that build.
- [x] PASS backend and build gates: 208 tests, Ruff and TypeScript/Vite, on the local branch. No independently exported production IFC acceptance test was run. No commits, pushes, main changes, or deployments.

## Public release acceptance
- Architect and builder. Reconcile the local branch and all uncommitted SafeRev source with GitHub main. Rebuild generated contracts before CI. Exclude private data, credentials, local databases and test output.
- UI and QA. Exercise IFC, unsupported operations, conditional repair and existing reviews at desktop and mobile widths. Check pytest, Ruff, production build and Git tree identity.
- Release. Publish the verified tree without overwriting remote work. Check GitHub main, deployment state, public frontend and backend separately. Record limitations.

### Release candidate verification, 27 December 2026
- [x] Rebuilt responses.json using python -m scripts.contracts to include the IFC operation field in generated schemas. Reviewed the 27-file delta against GitHub main at dfa5a31, including all five new IFC files. git diff --check passed.
- [x] python -m pytest -p localpipe -q exited 0 with 208 passing in 100.35 s and one Starlette deprecation. ruff check backend and npm --prefix frontend-new run build exited 0. Vite flagged two chunks above 500 kB.
- [x] Playwright with local Chrome, temporary SQLite and TestClient. The parallel suite exited 1 with 11 passing and two IFC failures (offline route interception and the 10-second deadline). Repeating ifc.spec.ts separately exited 0 with both passing and no browser errors. All 13 scenarios passed across runs. The timeout remains enforced under load. Local [desktop](.venv/public-ifc/ifc-IFC-office-preview-1440/preview.png) and [mobile](.venv/public-ifc/ifc-IFC-office-preview-390/evidence.png) evidence is excluded from the repository.
- Release authorization supersedes earlier local-only handoffs. Production status must be verified separately from these local checks.
