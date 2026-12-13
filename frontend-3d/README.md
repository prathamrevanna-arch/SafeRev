# SafeRev 3D plan review

> **Legacy build — not the supported app.** The current SafeRev frontend is in [../frontend-new](../frontend-new). Follow the repository [README](../README.md); do not start this app for the current site.

This is an isolated React, TypeScript, Vite, and Three.js frontend for the SafeRev Round 2 plan-viewing step. It lives in its own folder and does not replace or edit the existing `frontend/` app or backend.

## What it does

- Loads curated SafeRev sample plans through the existing backend.
- Accepts SafeRev `LayoutDocument` JSON for one-plan review or earlier/current comparison.
- Saves plans through the existing project and layout routes, then asks the backend to run the existing check or compare operation.
- Shows one 3D scene for a single review; comparison plans appear as two separate scenes stacked earlier above current.
- Uses actual returned finding, revision-diff, impact-trace, and (when requested) Agnes verification data. Agnes requests go to the backend; no browser-side API key is used.
- Shows a verified Agnes working copy separately and labels it as unapproved. It does not replace the saved plan.

## Run it locally

Start the existing backend from the project checkout where its normal Python environment and server-side secret configuration live. Keep the API key there; this frontend never reads or sends it. For example, if the backend listens on port `8013`, set that address in the frontend terminal below. Use a separate local database path if you want to keep demo uploads away from your usual database.

```powershell
# In the backend checkout, after activating its Python environment:
New-Item -ItemType Directory -Force tmp | Out-Null
$env:FIREPLAN_DB_PATH = "$PWD\tmp\saferev-3d-preview.sqlite3"
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8013
```

In a second terminal:

```powershell
Set-Location frontend-3d
npm install
$env:SAFEREV_API_PROXY_TARGET = "http://127.0.0.1:8013"
npm run dev -- --port 5178
```

Open `http://127.0.0.1:5178`. If the backend already listens on port `8000`, the frontend proxy uses that by default. Keep using the backend's own secret configuration for server-side Agnes access. Do not put API keys in this frontend, source files, or Git.

## Viewer controls

- Drag with the primary mouse button to orbit and right-drag to pan.
- Use the visible `−` and `+` buttons, or focus a 3D scene and press `-` / `+` to zoom. Arrow keys orbit; `W`/`A`/`S`/`D` pan. Reset and Top view are keyboard accessible.
- The mouse wheel and vertical touch swipes continue to scroll the review page, including over the model. On touch screens, drag horizontally to orbit and use the on-screen zoom controls.
- In a comparison, the two cameras start linked. Turn off **Views linked** to inspect each scene independently.
- Select a finding or a revision change to highlight the associated elements in the relevant scene.

## Geometry and safety limitations

SafeRev's current input is meter-based 2D geometry, not a BIM model. The viewer places plan coordinates on the 3D ground plane and uses vertical height only for display. A supplied positive `properties.height_m` is used when present. Otherwise, wall, furniture, and equipment heights use explicitly illustrative defaults; the height slider changes display only. Missing walls, ceilings, structural members, door swing arcs, and other unprovided details are not reconstructed.

The 3D scene does not calculate or change fire-safety results. Statuses and measurements come from the existing backend. In comparison mode, the impact trace is explanatory: the backend still evaluates the complete current plan according to its existing behavior.

Supported user files are SafeRev `LayoutDocument` JSON only. Arbitrary JSON, DXF, CAD, and BIM import are not supported by this frontend.

## Checks

```powershell
npm test
npm run build
```
