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
