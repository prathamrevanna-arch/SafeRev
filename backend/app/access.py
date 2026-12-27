"""Opaque, browser-local demo sessions. Only a digest is persisted."""

import hashlib
import secrets
import time
from contextvars import ContextVar

from fastapi import HTTPException, Request
from starlette.responses import JSONResponse

from backend.app.db import connect

identity = ContextVar("identity", default="")


def require_project(project_id):
    with connect() as db:
        if not db.execute(
            "SELECT 1 FROM owners WHERE project_id=? AND identity=?",
            (project_id, identity.get()),
        ).fetchone():
            raise HTTPException(404, "Project not found")


def guard(request: Request):
    params = request.path_params
    if "project_id" in params:
        require_project(params["project_id"])
    if "layout_version_id" in params or "ver_id" in params:
        with connect() as db:
            row = (
                db.execute(
                    "SELECT project_id FROM layout_versions WHERE layout_version_id=?",
                    (params["layout_version_id"],),
                )
                if "layout_version_id" in params
                else db.execute(
                    "SELECT f.project_id FROM verifications v JOIN proposals p USING(proposal_id) JOIN rule_findings f USING(finding_id) WHERE v.verification_id=?",
                    (params["ver_id"],),
                )
            ).fetchone()
        if row:
            require_project(row[0])
    if request.method == "POST":
        expensive = request.url.path.endswith(("/agnes/runs", "/alternatives", "/egress"))
        conditional = request.url.path.rstrip("/").endswith("/conditional-repair")
        ifc = request.url.path.rstrip("/").endswith("/layouts/ifc/import")
        study = request.url.path.endswith("/study")
        minute = int(time.time() // 60)
        with connect() as db:
            db.execute("DELETE FROM quotas WHERE window<?", (minute - 1,))
            for bucket, limit in [
                (identity.get(), 120),
                *(
                    [("all-conditional", 30), ("conditional-" + identity.get(), 8)]
                    if conditional
                    else []
                ),
                *(
                    [("all-ifc", 30), ("ifc-" + identity.get(), 8)]
                    if ifc
                    else []
                ),
                *(
                    [("all-studies", 90), ("studies-" + identity.get(), 24)]
                    if study
                    else []
                ),
                *(
                    [("all-provider-runs", 30), ("runs-" + identity.get(), 8)]
                    if expensive
                    else []
                ),
            ]:
                row = db.execute(
                    "INSERT INTO quotas VALUES(?,?,1) ON CONFLICT(bucket,window) DO UPDATE SET calls=calls+1 RETURNING calls",
                    (bucket, minute),
                ).fetchone()
                if row[0] > limit:
                    raise HTTPException(429, "Review limit reached. Retry next minute.")


async def session(request, call_next):
    cookie = request.cookies.get("sr_session")
    key = cookie or secrets.token_urlsafe(32)
    token = identity.set(hashlib.sha256(key.encode()).hexdigest())
    try:
        if request.method == "POST":
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-site requests blocked"}, 403)
            limit = (
                (21 if request.url.path.endswith("/dxf/inspect") else 5) * 1024 * 1024
            )
            size = 0
            chunks = []
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    return JSONResponse({"detail": "Upload too large"}, 413)
                chunks.append(chunk)
            request._body = b"".join(chunks)
        response = await call_next(request)
        if not cookie and request.url.path.startswith("/api/"):
            response.set_cookie(
                "sr_session",
                key,
                httponly=True,
                samesite="strict",
                secure=request.url.scheme == "https"
                or request.headers.get("x-forwarded-proto") == "https",
                max_age=2592000,
            )
        if request.url.path.startswith("/api/"):
            response.headers["cache-control"] = "private, no-store"
        return response
    finally:
        identity.reset(token)
