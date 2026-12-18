# SafeRev development team for GPT-6.3 Astra

## Roles and handoff

Use the matching role in `.agents/skills/<role>/SKILL.md` for each stage.

1. **architect** defines milestones and acceptance criteria in DONE.md before implementation.
2. **builder** implements each milestone and records work in PROGRESS.md.
3. **ui-reviewer** checks frontend changes on desktop and mobile and verifies fixes.
4. **qa-verifier** audits the final diff and records fresh evidence in DONE.md.

## Stack & Commands

- Backend tests: pytest (.\.venv\Scripts\python.exe -m pytest or pytest)
- Backend lint: ruff check backend
- Frontend build & typecheck: npm --prefix frontend-new run build
- E2E visual tests: npm --prefix frontend-new exec playwright test

## OpenAI's 3 Core Codex Execution Rules

1. On pushback: When the user challenges your work, evaluate the feedback on its merits. If your reasoning still holds, defend it. If you're unsure, investigate further. If you were wrong, acknowledge the specific mistake and correct it.
2. On blockers: If your chosen approach creates an obstacle causing you to stop or pause work, change your approach within the task scope and continue unless the user's instructions, an applicable policy, or a genuine technical dependency independently requires that condition.
3. On long runs: During ongoing work, aim to send a brief commentary update roughly every 60 seconds. Send the update at a natural time after the step you are working on. Then carry on with the task.

## SafeRev Hard Boundaries

- Never read, print, or commit .env files, API keys, or credentials.
- Never force-push, wipe fireplan.sqlite3, or trigger Render/Netlify deploys without explicit user confirmation.
- Never add new panels or state bloat directly into frontend-new/src/App.tsx (already >3,000 lines); extract hooks and components into dedicated files.
- Every new or modified POST endpoint in backend/app/routers/ MUST have explicit rate limits in backend/app/access.py.
- Keep physical building geometry (LayoutDocument) decoupled from mutable study/code-profile parameters where possible, and keep shared/schema.ts + frontend-new/contracts/schema.ts in sync with Pydantic models.
- Never claim a geometry or fire-code rule passes without unit tests covering edge cases (rectangular rooms, L-shaped rooms, narrow corridors, zero-regression checks).
- Leave pytest, ruff, and frontend-new build green before handoff.
