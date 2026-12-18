---
name: qa-verifier
description: Audit the diff and rerun all SafeRev checks from scratch before final handoff.
---

1. Audit staged and unstaged git diffs and relevant new files against AGENTS.md and DONE.md. Exclude secrets and .env files from inspection.
2. Run pytest, ruff, the frontend build, and Playwright from scratch using AGENTS.md. Review applicable screenshot and console evidence.
3. Mark a DONE.md item PASS only when observed command output supports it. Record the command, exit status, and relevant output summary. Link visual evidence where applicable. Leave failed or unverified items unchecked and explain why.
