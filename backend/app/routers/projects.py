from __future__ import annotations

import math
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from backend.app.access import identity
from backend.app.db import connect
from backend.app.engine import conditional
from backend.app.engine.egress import EgressRequest
from backend.app.engine.egress import run as run_egress
from backend.app.engine.geometry import GeometryValidationError, validate_geometry
from backend.app.engine.profiles import get_demo_profile, list_demo_profiles
from backend.app.engine.scenarios import get_demo_scenario, list_demo_scenarios
from backend.app.importers.dxf_importer import (
    MAX_DXF_BYTES,
    DxfImportError,
    StagedDxfError,
    StagedDxfExpired,
    StagedDxfProjectMismatch,
    discard_staged_dxf,
    get_staged_dxf,
    import_staged_dxf,
    stage_dxf,
)
from backend.app.importers.ifc_importer import MAX_BYTES, import_ifc
from backend.app.models.layout import (
    DemoScenario,
    DemoScenarioDetail,
    ElementType,
    LayoutDocument,
    ProfileVersion,
)

router = APIRouter()


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1)
    profile_version_id: str | None = Field(default=None, min_length=1)


class LayoutUpload(BaseModel):
    version_label: Literal["A", "B"]
    layout_document: LayoutDocument


class DxfImportRequest(BaseModel):
    temp_file_id: uuid.UUID
    version_label: Literal["A", "B"]
    unit_scale: float | None = Field(
        default=None,
        gt=0,
        le=1_000_000,
        description="Meters per drawing unit; omit to use a recognized DXF $INSUNITS value.",
    )
    layer_map: dict[str, ElementType]

    @field_validator("unit_scale")
    @classmethod
    def unit_scale_is_finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("unit_scale must be finite")
        return value

    @field_validator("layer_map")
    @classmethod
    def layer_names_are_nonempty(
        cls, value: dict[str, ElementType]
    ) -> dict[str, ElementType]:
        if any(not name.strip() for name in value):
            raise ValueError("layer_map keys must be non-empty DXF layer names")
        return value


@router.get("/profiles", response_model=list[ProfileVersion])
def get_profiles() -> list[ProfileVersion]:
    return list_demo_profiles()


@router.get("/demo/scenarios", response_model=list[DemoScenario])
def get_demo_scenarios() -> list[DemoScenario]:
    try:
        return list_demo_scenarios()
    except Exception as exc:
        raise HTTPException(
            500, detail=f"Failed to load demo scenarios: {exc}"
        ) from exc


@router.get("/demo/scenarios/{scenario_id}", response_model=DemoScenarioDetail)
def get_demo_scenario_detail(scenario_id: str) -> DemoScenarioDetail:
    try:
        detail = get_demo_scenario(scenario_id)
    except Exception as exc:
        raise HTTPException(500, detail=f"Failed to load demo scenario: {exc}") from exc
    if detail is None:
        raise HTTPException(404, detail=f"Unknown scenario_id: {scenario_id}")
    return detail


@router.get("/projects")
def list_projects(offset: int = 0, limit: int = 50):
    """Return saved projects with their most recently saved A and B plan IDs."""
    with connect() as db:
        rows = db.execute(
            """
            SELECT
                p.project_id,
                p.name,
                p.profile_version_id,
                p.created_at,
                (
                    SELECT lv.layout_version_id
                    FROM layout_versions AS lv
                    WHERE lv.project_id = p.project_id AND lv.version_label = 'A'
                    ORDER BY lv.created_at DESC, lv.rowid DESC
                    LIMIT 1
                ) AS layout_a_version_id,
                (
                    SELECT lv.layout_version_id
                    FROM layout_versions AS lv
                    WHERE lv.project_id = p.project_id AND lv.version_label = 'B'
                    ORDER BY lv.created_at DESC, lv.rowid DESC
                    LIMIT 1
                ) AS layout_b_version_id
            FROM projects AS p JOIN owners o USING(project_id) WHERE o.identity=?
            ORDER BY p.created_at DESC, p.rowid DESC LIMIT ? OFFSET ?
            """,
            (identity.get(), max(1, min(limit, 100)), max(0, offset)),
        ).fetchall()
    return [dict(row) for row in rows]


@router.post("/projects", status_code=201)
def create_project(payload: ProjectCreate):
    pid = str(uuid.uuid4())
    profile = None
    if payload.profile_version_id is not None:
        profile = get_demo_profile(payload.profile_version_id)
        if profile is None:
            raise HTTPException(
                422, f"Unknown profile_version_id: {payload.profile_version_id}"
            )
    rule_config_json = (
        profile.rule_config.model_dump_json() if profile is not None else "{}"
    )
    with connect() as db:
        db.execute(
            "INSERT INTO projects(project_id,name,rule_config_json,profile_version_id) VALUES(?,?,?,?)",
            (pid, payload.name, rule_config_json, payload.profile_version_id),
        )
        db.execute("INSERT INTO owners VALUES(?,?)", (pid, identity.get()))
    return {
        "project_id": pid,
        "name": payload.name,
        "profile_version_id": payload.profile_version_id,
        "rule_config": profile.rule_config if profile is not None else None,
        "created_at": datetime.now(UTC).isoformat(),
    }


@router.get("/projects/{project_id}")
def get_project(project_id: str):
    with connect() as db:
        p = db.execute(
            "SELECT * FROM projects WHERE project_id=?", (project_id,)
        ).fetchone()
        if p is None:
            raise HTTPException(404, "Project not found")
        versions = db.execute(
            "SELECT version_label,layout_version_id FROM layout_versions WHERE project_id=? ORDER BY rowid",
            (project_id,),
        ).fetchall()
    latest = {row["version_label"]: row["layout_version_id"] for row in versions}
    profile_id = p["profile_version_id"]
    profile = get_demo_profile(profile_id) if profile_id else None
    return {
        "project_id": p["project_id"],
        "name": p["name"],
        "profile_version_id": profile_id,
        "rule_config": profile.rule_config if profile is not None else None,
        "layout_a_version_id": latest.get("A"),
        "layout_b_version_id": latest.get("B"),
    }


@router.get("/projects/{project_id}/layouts")
def list_layouts(project_id: str):
    """Return every saved layout version of a project, oldest first."""
    with connect() as db:
        if (
            db.execute(
                "SELECT 1 FROM projects WHERE project_id=?", (project_id,)
            ).fetchone()
            is None
        ):
            raise HTTPException(404, "Project not found")
        rows = db.execute(
            """
            SELECT layout_version_id, version_label, layout_json, created_at, (SELECT parent_id FROM candidates WHERE adopted_id=layout_version_id) parent_id
            FROM layout_versions
            WHERE project_id=?
            ORDER BY created_at ASC, rowid ASC
            """,
            (project_id,),
        ).fetchall()
    layouts = []
    for row in rows:
        document = LayoutDocument.model_validate_json(row["layout_json"])
        _, warnings = validate_geometry(document)
        layouts.append(
            {
                "layout_version_id": row["layout_version_id"],
                "version_label": row["version_label"],
                "warnings": warnings,
                "created_at": row["created_at"],
                "layout": document,
                "parent_id": row["parent_id"],
            }
        )
    return {"project_id": project_id, "layouts": layouts}


@router.post("/projects/{project_id}/layouts", status_code=201)
def upload_layout(project_id: str, payload: LayoutUpload):
    with connect() as db:
        if (
            db.execute(
                "SELECT 1 FROM projects WHERE project_id=?", (project_id,)
            ).fetchone()
            is None
        ):
            raise HTTPException(404, "Project not found")
    if payload.layout_document.version_label == "WORKING_COPY":
        raise HTTPException(
            422, "Working copies cannot be uploaded as immutable versions"
        )
    layout_doc = payload.layout_document.model_copy(
        update={"version_label": payload.version_label}
    )
    try:
        normalized, warnings = validate_geometry(layout_doc)
    except (GeometryValidationError, ValueError) as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO layout_versions VALUES(?,?,?,?,CURRENT_TIMESTAMP)",
                (
                    normalized.layout_version_id,
                    project_id,
                    normalized.version_label,
                    normalized.model_dump_json(),
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "This layout_version_id is already saved") from exc
    return {
        "layout_version_id": normalized.layout_version_id,
        "version_label": normalized.version_label,
        "warnings": warnings,
    }


@router.post("/projects/{project_id}/layouts/ifc/import", status_code=201)
def import_ifc_upload(project_id: str, file: Annotated[UploadFile, File()]):
    get_project(project_id)
    if Path(file.filename or "").suffix.lower() != ".ifc":
        raise HTTPException(415, "Upload a .ifc file.")
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "IFC uploads are limited to 4 MiB.")
    try:
        layout, _ = validate_geometry(import_ifc(content))
    except (GeometryValidationError, ValueError) as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    saved = upload_layout(project_id, LayoutUpload(version_label="B", layout_document=layout))
    return {**saved, "layout": layout}


@router.post("/projects/{project_id}/layouts/dxf/inspect")
def inspect_dxf_upload(project_id: str, file: Annotated[UploadFile, File()]):
    get_project(project_id)
    filename = Path(file.filename or "").name
    try:
        if not filename or Path(filename).suffix.lower() != ".dxf":
            raise HTTPException(415, "Upload a .dxf file.")
        # FastAPI runs sync upload handlers in its thread pool. UploadFile is already
        # spooled to disk/memory, so a synchronous read avoids blocking the event loop.
        content = file.file.read(MAX_DXF_BYTES + 1)
        if len(content) > MAX_DXF_BYTES:
            raise HTTPException(
                413, f"DXF uploads are limited to {MAX_DXF_BYTES // (1024 * 1024)} MiB."
            )
        temp_file_id, inspection, expires_at = stage_dxf(project_id, filename, content)
    except DxfImportError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    finally:
        file.file.close()
    return {
        **inspection,
        "temp_file_id": temp_file_id,
        "expires_at": expires_at.isoformat(),
    }


@router.post("/projects/{project_id}/layouts/dxf/import", status_code=201)
def import_dxf_upload(project_id: str, payload: DxfImportRequest):
    get_project(project_id)
    try:
        staged = get_staged_dxf(str(payload.temp_file_id), project_id)
        layout, warnings, applied_scale = import_staged_dxf(
            staged,
            version_label=payload.version_label,
            unit_scale=payload.unit_scale,
            layer_map=payload.layer_map,
        )
        normalized, geometry_warnings = validate_geometry(layout)
    except StagedDxfProjectMismatch as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    except StagedDxfExpired as exc:
        raise HTTPException(410, detail=str(exc)) from exc
    except StagedDxfError as exc:
        raise HTTPException(410, detail=str(exc)) from exc
    except DxfImportError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except (GeometryValidationError, ValueError) as exc:
        raise HTTPException(
            422, detail=f"Imported DXF geometry is invalid: {exc}"
        ) from exc

    try:
        with connect() as connection:
            connection.execute(
                "INSERT INTO layout_versions VALUES(?,?,?,?,CURRENT_TIMESTAMP)",
                (
                    normalized.layout_version_id,
                    project_id,
                    normalized.version_label,
                    normalized.model_dump_json(),
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "This layout version could not be saved.") from exc
    discard_staged_dxf(str(payload.temp_file_id))
    all_warnings = list(dict.fromkeys([*warnings, *geometry_warnings]))
    return {
        "layout_version_id": normalized.layout_version_id,
        "version_label": normalized.version_label,
        "unit_scale_m_per_drawing_unit": applied_scale,
        "layout": normalized.model_dump(mode="json"),
        "warnings": all_warnings,
    }


@router.post("/conditional-repair")
def preview_conditional(
    request: conditional.Preview | conditional.Example,
    expected_fingerprint: str | None = None,
) -> conditional.Report:
    if isinstance(request, conditional.Example):
        request = (
            conditional.joint_fixture()
            if request.example == "joint"
            else conditional.fixture(request.answer)
        )
    return conditional.bounded_preview(request, expected_fingerprint)


@router.post("/egress")
def preview_egress(request: EgressRequest):
    try:
        normalized, _ = validate_geometry(request.plan)
        if normalized.unit_resolution_status == "UNRESOLVED":
            raise ValueError("Confirm drawing units before running this check.")
        return run_egress(request.model_copy(update={"plan": normalized}))
    except (ValueError, GeometryValidationError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/study")
def preview_study(
    layout: LayoutDocument, x: float | None = None, y: float | None = None
):
    from backend.app.engine.study import analyze

    if layout.study is None:
        raise HTTPException(422, "Select study inputs")
    try:
        normalized, _ = validate_geometry(layout)
        if normalized.unit_resolution_status == "UNRESOLVED":
            raise ValueError("Confirm units first")
        import math

        if (x is None) != (y is None) or (
            x is not None and not (math.isfinite(x) and math.isfinite(y))
        ):
            raise ValueError("Select a valid point on the plan.")
        return analyze(
            normalized, layout.study, True, (x, y) if x is not None else None
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
