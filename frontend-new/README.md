> [Current workflow, setup and deployment notes](../docs/verified-repairs.md). Earlier demo descriptions below are historical where they differ.

# SafeRev frontend

`frontend-new/` is the supported SafeRev web app. Start it from this directory with `npm ci` and `npm run dev`; it serves only at `http://127.0.0.1:5176` and proxies the API to the backend at port `8000`.

For complete setup and verification instructions, use the repository [README](../README.md).

Build check: `npm run build`.
